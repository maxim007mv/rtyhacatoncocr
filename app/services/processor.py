from __future__ import annotations

import asyncio
import base64
import inspect
import io
import json
import math
import re
import time
from collections import Counter
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Awaitable, Callable, Iterable

import fitz
from PIL import Image

from app.config import Settings
from app.prompts import PromptLibrary
from app.schemas import (
    BatchReportEntry,
    ChatAnswer,
    ChatModelAnswer,
    ChunkExtraction,
    DocumentRecord,
    PageText,
    ProcessingJob,
    ProcessingStats,
    StructuredExtraction,
)
from app.services.catalog import DocumentCatalog
from app.services.ollama_client import OllamaClient, OllamaError
from app.services.storage import StorageManager

ProgressCallback = Callable[[ProcessingJob], Awaitable[None] | None]


class DocumentProcessor:
    def __init__(
        self,
        settings: Settings,
        storage: StorageManager,
        catalog: DocumentCatalog,
        ollama: OllamaClient,
        prompts: PromptLibrary,
    ) -> None:
        self.settings = settings
        self.storage = storage
        self.catalog = catalog
        self.ollama = ollama
        self.prompts = prompts

    async def process_document(
        self,
        document: DocumentRecord,
        *,
        force: bool = False,
        progress_callback: ProgressCallback | None = None,
    ) -> StructuredExtraction:
        started = time.perf_counter()
        ocr_seconds = 0.0
        structuring_seconds = 0.0
        resumed_from_cache = False
        page_entries: list[PageText] = []
        vision_warmed = False
        page_count = 0

        await self._report(
            progress_callback,
            ProcessingJob(
                id="",
                document_id=document.id,
                status="preprocessing",
                started_at=_utcnow(),
                updated_at=_utcnow(),
            ),
        )

        try:
            with fitz.open(document.path) as pdf:
                page_count = pdf.page_count
                for page_index in range(page_count):
                    page_number = page_index + 1
                    cached = None if force else self.storage.read_json(self.storage.page_result_path(document.id, page_number))
                    if cached:
                        resumed_from_cache = True
                        page_entries.append(PageText.model_validate(cached))
                        continue

                    page = pdf.load_page(page_index)
                    text_layer = _normalize_text(page.get_text("text"))
                    if len(text_layer) >= self.settings.text_layer_min_chars:
                        entry = PageText(
                            page_number=page_number,
                            text=text_layer,
                            source="text-layer",
                            chars=len(text_layer),
                        )
                        self.storage.write_json(self.storage.page_result_path(document.id, page_number), entry)
                        page_entries.append(entry)
                        await self._report(
                            progress_callback,
                            ProcessingJob(
                                id="",
                                document_id=document.id,
                                status="ocr",
                                current_page=page_number,
                                total_pages=page_count,
                                note="text-layer",
                                updated_at=_utcnow(),
                            ),
                        )
                        continue

                    if not vision_warmed:
                        await self.ollama.warm_model(self.settings.vision_model)
                        vision_warmed = True

                    image_path = self.storage.page_image_path(document.id, page_number)
                    self._render_page_image(page, image_path)

                    ocr_started = time.perf_counter()
                    ocr_text = await self._ocr_page(image_path, page_number)
                    ocr_seconds += time.perf_counter() - ocr_started

                    entry = PageText(
                        page_number=page_number,
                        text=ocr_text,
                        source="vision-ocr",
                        chars=len(ocr_text),
                        image_path=self.storage.relative_to_base(image_path),
                    )
                    self.storage.write_json(self.storage.page_result_path(document.id, page_number), entry)
                    page_entries.append(entry)
                    await self._report(
                        progress_callback,
                        ProcessingJob(
                            id="",
                            document_id=document.id,
                            status="ocr",
                            current_page=page_number,
                            total_pages=page_count,
                            note="vision-ocr",
                            updated_at=_utcnow(),
                        ),
                    )

            page_entries.sort(key=lambda item: item.page_number)
            raw_text = self._join_pages(page_entries)

            await self._report(
                progress_callback,
                ProcessingJob(
                    id="",
                    document_id=document.id,
                    status="structuring",
                    current_page=page_count,
                    total_pages=page_count,
                    updated_at=_utcnow(),
                ),
            )

            structuring_started = time.perf_counter()
            extraction = await self._build_structured_extraction(raw_text, page_entries)
            structuring_seconds = time.perf_counter() - structuring_started

            extraction.raw_text = raw_text
            extraction.page_texts = page_entries
            extraction.processing_stats = ProcessingStats(
                page_count=page_count,
                text_layer_pages=sum(1 for item in page_entries if item.source == "text-layer"),
                ocr_pages=sum(1 for item in page_entries if item.source == "vision-ocr"),
                total_seconds=time.perf_counter() - started,
                ocr_seconds=ocr_seconds,
                structuring_seconds=structuring_seconds,
                resumed_from_cache=resumed_from_cache,
            )

            payload = extraction.model_dump()
            payload["processed_at"] = _utcnow()
            self.storage.write_json(self.storage.extraction_path(document.id), payload)
            return extraction
        finally:
            await self.ollama.unload_model(self.settings.vision_model)
            await self.ollama.unload_model(self.settings.text_model)

    async def answer_question(self, document: DocumentRecord, question: str) -> ChatAnswer:
        extraction = self.load_extraction(document.id)
        if extraction is None:
            raise RuntimeError("Документ ещё не обработан. Сначала запустите анализ.")

        structured_answer = build_structured_chat_answer(extraction, question)
        if structured_answer is not None:
            return structured_answer

        ranked_pages = self._rank_pages(question, extraction.page_texts)
        selected_pages = ranked_pages[: self.settings.chat_retrieval_pages]
        retrieval_context = self._build_chat_context(selected_pages)

        text_answer = await self._ask_json_model(
            model=self.settings.text_model,
            system_prompt=self.prompts.get("chat_system"),
            user_prompt=self.prompts.get("chat_user").format(
                question=question.strip(),
                context=retrieval_context,
                summary=extraction.summary,
                structured=json.dumps(
                    {
                        "document_type": extraction.document_type,
                        "title": extraction.title,
                        "supplier": extraction.supplier,
                        "buyer": extraction.buyer,
                        "tax_ids": extraction.tax_ids,
                        "numbers": extraction.numbers[:20],
                        "dates": extraction.dates[:20],
                        "amounts": extraction.amounts[:20],
                    },
                    ensure_ascii=False,
                    indent=2,
                ),
            ),
            schema_model=ChatModelAnswer,
            timeout_sec=self.settings.text_timeout_sec,
        )

        if (
            text_answer.needs_visual_fallback
            or not text_answer.answer.strip()
        ):
            visual_answer = await self._answer_with_visual_fallback(document, question, selected_pages)
            if visual_answer and visual_answer.answer.strip():
                return ChatAnswer(
                    answer=visual_answer.answer,
                    evidence_pages=visual_answer.evidence_pages,
                    confidence=visual_answer.confidence,
                    used_visual_fallback=True,
                    diagnostics=visual_answer.diagnostics,
                )

        return ChatAnswer(
            answer=text_answer.answer,
            evidence_pages=text_answer.evidence_pages,
            confidence=text_answer.confidence,
            used_visual_fallback=False,
            diagnostics=text_answer.diagnostics,
        )

    def load_extraction(self, document_id: str) -> StructuredExtraction | None:
        payload = self.storage.read_json(self.storage.extraction_path(document_id))
        if not payload:
            return None
        payload = dict(payload)
        payload.pop("processed_at", None)
        return StructuredExtraction.model_validate(payload)

    async def _build_structured_extraction(
        self,
        raw_text: str,
        page_entries: list[PageText],
    ) -> StructuredExtraction:
        chunks = self._chunk_pages(page_entries)
        partials: list[ChunkExtraction] = []

        await self.ollama.warm_model(self.settings.text_model)

        for pages, chunk_text in chunks:
            try:
                partial = await self._ask_json_model(
                    model=self.settings.text_model,
                    system_prompt=self.prompts.get("chunk_extract_system"),
                    user_prompt=self.prompts.get("chunk_extract_user").format(
                        page_range=_page_range_label(pages),
                        chunk_text=chunk_text,
                    ),
                    schema_model=ChunkExtraction,
                    timeout_sec=self.settings.text_timeout_sec,
                )
            except Exception as exc:
                partial = self._heuristic_extract(chunk_text, pages)
                partial.warnings.append(f"LLM chunk fallback: {exc}")
            partials.append(partial)

        final_partial: ChunkExtraction
        if len(partials) == 1:
            final_partial = partials[0]
        else:
            try:
                final_partial = await self._ask_json_model(
                    model=self.settings.text_model,
                    system_prompt=self.prompts.get("reduce_extract_system"),
                    user_prompt=self.prompts.get("reduce_extract_user").format(
                        partials_json=json.dumps(
                            [partial.model_dump() for partial in partials],
                            ensure_ascii=False,
                            indent=2,
                        ),
                        raw_excerpt=self._truncate(raw_text, 4000),
                    ),
                    schema_model=ChunkExtraction,
                    timeout_sec=self.settings.text_timeout_sec,
                )
            except Exception as exc:
                final_partial = self._merge_partials(partials)
                final_partial.warnings.append(f"Reducer fallback: {exc}")

        heuristic = self._heuristic_extract(raw_text, [item.page_number for item in page_entries])
        final = self._merge_chunk_and_heuristic(final_partial, heuristic)
        return StructuredExtraction(
            document_type=final.document_type,
            title=final.title,
            supplier=final.supplier,
            buyer=final.buyer,
            people=_dedupe(final.people),
            tax_ids={key: _dedupe(values) for key, values in final.tax_ids.items()},
            numbers=_dedupe(final.numbers),
            dates=_dedupe(final.dates),
            amounts=_dedupe(final.amounts),
            summary=final.summary,
            warnings=_dedupe(final.warnings),
            evidence_pages=sorted(set(final.evidence_pages)),
            field_evidence={key: sorted(set(values)) for key, values in final.field_evidence.items()},
        )

    async def _ocr_page(self, image_path: Path, page_number: int) -> str:
        with image_path.open("rb") as file_handle:
            image_b64 = base64.b64encode(file_handle.read()).decode("ascii")

        response = await self.ollama.chat(
            model=self.settings.vision_model,
            messages=[
                {
                    "role": "user",
                    "content": self.prompts.get("vision_ocr").format(page_number=page_number),
                    "images": [image_b64],
                }
            ],
            options={
                "num_ctx": self.settings.num_ctx,
                "temperature": 0,
                "num_predict": self.settings.ocr_num_predict,
            },
            keep_alive=self.settings.ollama_keep_alive_busy,
            timeout_sec=self.settings.ocr_timeout_sec,
        )
        return _normalize_text(response["message"]["content"])

    async def _ask_json_model(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        schema_model: type[ChunkExtraction] | type[ChatModelAnswer],
        timeout_sec: int,
    ) -> Any:
        response = await self.ollama.chat(
            model=model,
            messages=[
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": user_prompt},
            ],
            format_schema=schema_model.model_json_schema(),
            options={
                "num_ctx": self.settings.num_ctx,
                "temperature": 0,
                "num_predict": self.settings.text_num_predict,
            },
            keep_alive=self.settings.ollama_keep_alive_busy,
            timeout_sec=timeout_sec,
        )
        content = response["message"]["content"]
        payload = _extract_json_payload(content)
        return schema_model.model_validate(payload)

    async def _answer_with_visual_fallback(
        self,
        document: DocumentRecord,
        question: str,
        selected_pages: list[PageText],
    ) -> ChatAnswer | None:
        if not selected_pages:
            return None

        await self.ollama.warm_model(self.settings.vision_model)

        encoded_images: list[str] = []
        evidence_pages: list[int] = []

        with fitz.open(document.path) as pdf:
            for page in selected_pages[: self.settings.chat_visual_fallback_pages]:
                page_number = page.page_number
                page_path = self.storage.page_image_path(document.id, page_number)
                if not page_path.exists():
                    rendered = pdf.load_page(page_number - 1)
                    self._render_page_image(rendered, page_path)
                with page_path.open("rb") as file_handle:
                    encoded_images.append(base64.b64encode(file_handle.read()).decode("ascii"))
                evidence_pages.append(page_number)

        if not encoded_images:
            return None

        response = await self.ollama.chat(
            model=self.settings.vision_model,
            messages=[
                {
                    "role": "system",
                    "content": self.prompts.get("chat_visual_system"),
                },
                {
                    "role": "user",
                    "content": self.prompts.get("chat_visual_user").format(
                        question=question.strip(),
                        pages=", ".join(str(page) for page in evidence_pages),
                        snippets=self._build_chat_context(selected_pages[: self.settings.chat_visual_fallback_pages]),
                    ),
                    "images": encoded_images,
                },
            ],
            format_schema=ChatModelAnswer.model_json_schema(),
            options={
                "num_ctx": self.settings.num_ctx,
                "temperature": 0,
                "num_predict": self.settings.text_num_predict,
            },
            keep_alive=self.settings.ollama_keep_alive_busy,
            timeout_sec=self.settings.ocr_timeout_sec,
        )
        payload = ChatModelAnswer.model_validate(_extract_json_payload(response["message"]["content"]))
        return ChatAnswer(
            answer=payload.answer,
            evidence_pages=payload.evidence_pages or evidence_pages,
            confidence=payload.confidence,
            used_visual_fallback=True,
            diagnostics=payload.diagnostics,
        )

    def _render_page_image(self, page: fitz.Page, image_path: Path) -> None:
        pixmap = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
        image = Image.open(io.BytesIO(pixmap.tobytes("png")))
        width, height = image.size
        scale = min(1.0, self.settings.max_image_side / max(width, height))
        if width * height * scale * scale > self.settings.max_image_pixels:
            scale = min(scale, math.sqrt(self.settings.max_image_pixels / float(width * height)))

        if scale < 1.0:
            new_size = (max(1, int(width * scale)), max(1, int(height * scale)))
            image = image.resize(new_size, Image.LANCZOS)

        image_path.parent.mkdir(parents=True, exist_ok=True)
        image.save(image_path, format="PNG", optimize=True)

    def _join_pages(self, page_entries: list[PageText]) -> str:
        return "\n\n".join(
            f"[Page {entry.page_number}]\n{entry.text.strip()}" for entry in page_entries if entry.text.strip()
        )

    def _chunk_pages(self, page_entries: list[PageText]) -> list[tuple[list[int], str]]:
        chunks: list[tuple[list[int], str]] = []
        current_pages: list[int] = []
        current_text: list[str] = []
        current_size = 0

        for entry in page_entries:
            entry_text = f"[Page {entry.page_number}]\n{entry.text.strip()}\n"
            if current_pages and current_size + len(entry_text) > self.settings.chunk_max_chars:
                chunks.append((current_pages[:], "".join(current_text).strip()))
                current_pages.clear()
                current_text.clear()
                current_size = 0
            current_pages.append(entry.page_number)
            current_text.append(entry_text)
            current_size += len(entry_text)

        if current_pages:
            chunks.append((current_pages[:], "".join(current_text).strip()))

        return chunks

    def _heuristic_extract(self, text: str, pages: list[int]) -> ChunkExtraction:
        tax_ids = {
            "inn": _find_all(r"(?:ИНН|INN)\s*[:№]?\s*(\d{10,12})", text),
            "kpp": _find_all(r"(?:КПП|KPP)\s*[:№]?\s*(\d{9})", text),
            "ogrn": _find_all(r"(?:ОГРН|OGRN)\s*[:№]?\s*(\d{13,15})", text),
        }
        numbers = _dedupe(_find_all(r"(?:№|N[Oo])\s*([A-Za-zА-Яа-я0-9\-\/]+)", text))
        dates = _dedupe(_find_all(r"\b\d{2}[./]\d{2}[./]\d{2,4}\b", text))
        amounts = _dedupe(_find_all(r"\b\d[\d ]*(?:[.,]\d{2})\b", text))

        title = ""
        for line in text.splitlines():
            candidate = line.strip()
            if candidate.startswith("[Page "):
                continue
            if 4 <= len(candidate) <= 160:
                title = candidate
                break

        document_type = _guess_document_type(text, title)
        supplier = _first_match(
            [
                r"(?:Поставщик|Исполнитель)\s*[:\-]\s*(.+)",
                r"ООО\s+[«\"].+?[»\"]",
            ],
            text,
        )
        buyer = _first_match(
            [
                r"(?:Покупатель|Заказчик)\s*[:\-]\s*(.+)",
                r"ГУФССП.+",
            ],
            text,
        )
        people = _dedupe(
            _find_all(
                r"\b[А-ЯЁ][а-яё]+(?:\s+[А-ЯЁ][а-яё]+){1,2}\b",
                text,
            )
        )[:10]

        summary_parts = [part for part in [document_type, title, supplier, buyer] if part]
        warnings: list[str] = []
        if not tax_ids["inn"]:
            warnings.append("ИНН не найден эвристикой.")

        return ChunkExtraction(
            document_type=document_type,
            title=title,
            supplier=supplier,
            buyer=buyer,
            people=people,
            tax_ids={key: values for key, values in tax_ids.items() if values},
            numbers=numbers[:30],
            dates=dates[:30],
            amounts=amounts[:30],
            summary=" | ".join(summary_parts[:4]),
            warnings=warnings,
            evidence_pages=pages[:],
            field_evidence={
                key: pages[:]
                for key, value in {
                    "title": title,
                    "supplier": supplier,
                    "buyer": buyer,
                    "inn": tax_ids.get("inn"),
                    "kpp": tax_ids.get("kpp"),
                    "ogrn": tax_ids.get("ogrn"),
                }.items()
                if value
            },
        )

    def _merge_partials(self, partials: Iterable[ChunkExtraction]) -> ChunkExtraction:
        merged = ChunkExtraction()
        for partial in partials:
            if not merged.document_type and partial.document_type:
                merged.document_type = partial.document_type
            if not merged.title and partial.title:
                merged.title = partial.title
            if not merged.supplier and partial.supplier:
                merged.supplier = partial.supplier
            if not merged.buyer and partial.buyer:
                merged.buyer = partial.buyer
            merged.people = _dedupe([*merged.people, *partial.people])
            merged.numbers = _dedupe([*merged.numbers, *partial.numbers])
            merged.dates = _dedupe([*merged.dates, *partial.dates])
            merged.amounts = _dedupe([*merged.amounts, *partial.amounts])
            merged.warnings = _dedupe([*merged.warnings, *partial.warnings])
            merged.evidence_pages = sorted(set([*merged.evidence_pages, *partial.evidence_pages]))
            if not merged.summary and partial.summary:
                merged.summary = partial.summary
            for key, values in partial.tax_ids.items():
                merged.tax_ids[key] = _dedupe([*merged.tax_ids.get(key, []), *values])
            for key, values in partial.field_evidence.items():
                merged.field_evidence[key] = sorted(set([*merged.field_evidence.get(key, []), *values]))
        return merged

    def _merge_chunk_and_heuristic(
        self,
        primary: ChunkExtraction,
        heuristic: ChunkExtraction,
    ) -> ChunkExtraction:
        merged = self._merge_partials([primary, heuristic])
        if (not primary.document_type or primary.document_type == "Документ") and heuristic.document_type:
            merged.document_type = heuristic.document_type
        if (not primary.title or primary.title.startswith("[Page ")) and heuristic.title:
            merged.title = heuristic.title
        if not merged.summary:
            merged.summary = heuristic.summary
        return merged


    def _rank_pages(self, question: str, pages: list[PageText]) -> list[PageText]:
        tokens = [token for token in re.findall(r"[0-9A-Za-zА-Яа-яЁё]{3,}", question.lower())]
        if not tokens:
            return pages[: self.settings.chat_retrieval_pages]

        scored: list[tuple[int, PageText]] = []
        for page in pages:
            text = page.text.lower()
            counter = Counter(token for token in tokens if token in text)
            score = sum(counter.values())
            if re.search(r"\bинн\b", question.lower()) and "инн" in text:
                score += 2
            if re.search(r"\bсумм", question.lower()) and ("руб" in text or "сумма" in text):
                score += 2
            scored.append((score, page))

        scored.sort(key=lambda item: (item[0], -item[1].page_number), reverse=True)
        top = [page for score, page in scored if score > 0]
        return top or pages[: self.settings.chat_retrieval_pages]

    def _build_chat_context(self, pages: list[PageText]) -> str:
        parts = []
        for page in pages:
            parts.append(f"[Page {page.page_number}]\n{self._truncate(page.text, 2500)}")
        return "\n\n".join(parts)

    def _truncate(self, text: str, limit: int) -> str:
        if len(text) <= limit:
            return text
        return text[:limit].rstrip() + "\n...[truncated]"

    async def _report(self, callback: ProgressCallback | None, job: ProcessingJob) -> None:
        if callback is None:
            return
        result = callback(job)
        if inspect.isawaitable(result):
            await result


class JobManager:
    def __init__(
        self,
        storage: StorageManager,
        catalog: DocumentCatalog,
        processor: DocumentProcessor,
    ) -> None:
        self.storage = storage
        self.catalog = catalog
        self.processor = processor
        self.queue: asyncio.Queue[tuple[str, bool, str]] = asyncio.Queue()
        self.jobs: dict[str, ProcessingJob] = {}
        self.active_by_document: dict[str, str] = {}
        self._worker_task: asyncio.Task[None] | None = None
        self._stopping = asyncio.Event()

    def start(self) -> None:
        if self._worker_task is None:
            self._worker_task = asyncio.create_task(self._worker_loop())

    async def stop(self) -> None:
        self._stopping.set()
        if self._worker_task is not None:
            self._worker_task.cancel()
            try:
                await self._worker_task
            except asyncio.CancelledError:
                pass

    async def enqueue(self, document_id: str, force: bool = False) -> ProcessingJob:
        existing_job_id = self.active_by_document.get(document_id)
        if existing_job_id:
            return self.jobs[existing_job_id]

        job = ProcessingJob(
            id=f"job-{datetime.now(UTC).strftime('%Y%m%d%H%M%S%f')}",
            document_id=document_id,
            status="queued",
            started_at=_utcnow(),
            updated_at=_utcnow(),
        )
        self.jobs[job.id] = job
        self.active_by_document[document_id] = job.id
        self.storage.write_json(self.storage.job_path(document_id), job)
        await self.queue.put((document_id, force, job.id))
        return job

    def get_job(self, job_id: str) -> ProcessingJob | None:
        return self.jobs.get(job_id)

    def get_document_job(self, document_id: str) -> ProcessingJob | None:
        job_id = self.active_by_document.get(document_id)
        if not job_id:
            cached = self.storage.read_json(self.storage.job_path(document_id))
            if cached:
                return ProcessingJob.model_validate(cached)
            return None
        return self.jobs.get(job_id)

    async def _worker_loop(self) -> None:
        while not self._stopping.is_set():
            document_id, force, job_id = await self.queue.get()
            job = self.jobs[job_id]
            try:
                document = self.catalog.get_document(document_id)
                if document is None:
                    raise RuntimeError(f"Документ {document_id} не найден.")

                async def progress_callback(update: ProcessingJob) -> None:
                    job.status = update.status
                    job.current_page = update.current_page
                    job.total_pages = update.total_pages
                    job.note = update.note
                    job.error = update.error
                    job.updated_at = _utcnow()
                    self.storage.write_json(self.storage.job_path(document_id), job)

                await progress_callback(
                    ProcessingJob(
                        id=job.id,
                        document_id=document_id,
                        status="preprocessing",
                    )
                )
                await self.processor.process_document(document, force=force, progress_callback=progress_callback)
                job.status = "ready"
                job.updated_at = _utcnow()
                self.storage.write_json(self.storage.job_path(document_id), job)
            except Exception as exc:
                job.status = "error"
                job.error = str(exc)
                job.updated_at = _utcnow()
                self.storage.write_json(self.storage.job_path(document_id), job)
            finally:
                self.active_by_document.pop(document_id, None)
                self.queue.task_done()


def build_batch_entry(document: DocumentRecord, extraction: StructuredExtraction | None, error: str | None = None) -> BatchReportEntry:
    if extraction:
        stats = extraction.processing_stats
        return BatchReportEntry(
            document_id=document.id,
            name=document.name,
            status="success",
            page_count=stats.page_count,
            text_layer_pages=stats.text_layer_pages,
            ocr_pages=stats.ocr_pages,
            total_seconds=stats.total_seconds,
            metadata={"warnings": extraction.warnings[:20]},
        )
    return BatchReportEntry(
        document_id=document.id,
        name=document.name,
        status="error",
        error=error,
    )


def _normalize_text(text: str) -> str:
    text = text.replace("\r", "")
    text = re.sub(r"[ \t]+\n", "\n", text)
    text = re.sub(r"\n{3,}", "\n\n", text)
    return text.strip()


def _find_all(pattern: str, text: str) -> list[str]:
    return _dedupe([match.strip() for match in re.findall(pattern, text, flags=re.IGNORECASE | re.MULTILINE)])


def _first_match(patterns: list[str], text: str) -> str:
    for pattern in patterns:
        match = re.search(pattern, text, flags=re.IGNORECASE | re.MULTILINE)
        if match:
            return _normalize_text(match.group(1) if match.groups() else match.group(0))[:240]
    return ""


def _guess_document_type(text: str, title: str) -> str:
    lowered = f"{title}\n{text[:2000]}".lower()
    mapping = [
        ("платежное поручение", "Платежное поручение"),
        ("акт", "Акт"),
        ("счет", "Счет"),
        ("накладн", "Товарная накладная"),
        ("договор", "Договор"),
        ("контракт", "Контракт"),
        ("экспертиз", "Экспертиза"),
        ("соглашение", "Соглашение"),
        ("выписка", "Выписка"),
    ]
    for needle, label in mapping:
        if needle in lowered:
            return label
    return "Документ"


def _dedupe(values: Iterable[str]) -> list[str]:
    result: list[str] = []
    seen: set[str] = set()
    for value in values:
        clean = value.strip()
        if not clean:
            continue
        key = clean.lower()
        if key in seen:
            continue
        seen.add(key)
        result.append(clean)
    return result


def _extract_json_payload(content: str) -> dict[str, Any]:
    text = content.strip()
    if not text:
        return {}
    try:
        return json.loads(text)
    except json.JSONDecodeError:
        pass

    match = re.search(r"\{.*\}", text, flags=re.DOTALL)
    if not match:
        raise ValueError(f"Не удалось извлечь JSON из ответа модели: {content[:400]}")
    return json.loads(match.group(0))


def _page_range_label(pages: list[int]) -> str:
    if not pages:
        return "unknown"
    if len(pages) == 1:
        return str(pages[0])
    return f"{pages[0]}-{pages[-1]}"


def _utcnow() -> str:
    return datetime.now(UTC).isoformat()


def build_structured_chat_answer(
    extraction: StructuredExtraction,
    question: str,
) -> ChatAnswer | None:
    lowered = question.lower()
    generic_pages = extraction.evidence_pages or [page.page_number for page in extraction.page_texts[:2]]

    if "инн" in lowered:
        if "постав" in lowered or "исполн" in lowered:
            values = extraction.tax_ids.get("supplier") or extraction.tax_ids.get("inn", [])
            evidence = extraction.field_evidence.get("supplier") or extraction.field_evidence.get("inn") or generic_pages
            if values:
                return ChatAnswer(
                    answer=f"ИНН поставщика: {', '.join(values)}",
                    evidence_pages=evidence,
                    confidence=0.96,
                    used_visual_fallback=False,
                    diagnostics=["structured-heuristic"],
                )
        elif "покуп" in lowered or "заказч" in lowered:
            values = extraction.tax_ids.get("buyer") or extraction.tax_ids.get("inn", [])
            evidence = extraction.field_evidence.get("buyer") or extraction.field_evidence.get("inn") or generic_pages
            if values:
                return ChatAnswer(
                    answer=f"ИНН покупателя: {', '.join(values)}",
                    evidence_pages=evidence,
                    confidence=0.96,
                    used_visual_fallback=False,
                    diagnostics=["structured-heuristic"],
                )
        elif extraction.tax_ids.get("inn"):
            return ChatAnswer(
                answer=f"Найденные ИНН: {', '.join(extraction.tax_ids['inn'])}",
                evidence_pages=extraction.field_evidence.get("inn") or generic_pages,
                confidence=0.9,
                used_visual_fallback=False,
                diagnostics=["structured-heuristic"],
            )

    if ("постав" in lowered or "исполн" in lowered) and extraction.supplier:
        return ChatAnswer(
            answer=f"Поставщик: {extraction.supplier}",
            evidence_pages=extraction.field_evidence.get("supplier") or generic_pages,
            confidence=0.95,
            diagnostics=["structured-heuristic"],
        )

    if ("покуп" in lowered or "заказч" in lowered) and extraction.buyer:
        return ChatAnswer(
            answer=f"Покупатель: {extraction.buyer}",
            evidence_pages=extraction.field_evidence.get("buyer") or generic_pages,
            confidence=0.95,
            diagnostics=["structured-heuristic"],
        )

    if any(word in lowered for word in ("что за документ", "тип документа", "что это", "о чем документ")):
        return ChatAnswer(
            answer=extraction.summary or extraction.document_type or extraction.title,
            evidence_pages=generic_pages,
            confidence=0.9,
            diagnostics=["structured-heuristic"],
        )

    return None
