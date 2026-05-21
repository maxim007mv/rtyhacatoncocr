from __future__ import annotations

import inspect
import io
import logging
import os
import re
from dataclasses import dataclass
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from typing import Any

import fitz
from celery import Task
from minio import Minio
from psycopg import connect
from psycopg.rows import dict_row
from pydantic import ValidationError

from celery_app import celery_app
from llm_client import OllamaClient
from models import (
    ExtractedDocument,
    LineItem,
    MathCheck,
    MinimumDocumentFields,
    MinimumFinanceFields,
    MinimumPartyFields,
    MinimumRequiredFields,
    SemanticMatch,
    ServiceMetadata,
)

try:
    from pgvector.psycopg import register_vector
except Exception:  # pragma: no cover
    register_vector = None

try:
    from sentence_transformers import SentenceTransformer
except Exception:  # pragma: no cover
    SentenceTransformer = None

try:
    from paddleocr import PaddleOCR
except Exception:  # pragma: no cover
    PaddleOCR = None


logger = logging.getLogger(__name__)
logging.basicConfig(level=logging.INFO)


@dataclass(frozen=True)
class Settings:
    postgres_host: str
    postgres_port: str
    postgres_user: str
    postgres_password: str
    postgres_db: str
    minio_endpoint: str
    minio_access_key: str
    minio_secret_key: str
    minio_bucket: str
    minio_use_ssl: bool
    ocr_disable_real_model: bool
    ocr_use_gpu: bool
    ocr_lang: str
    enable_semantic_matching: bool
    sentence_transformer_model: str
    ollama_vision_model: str
    vision_render_scale: float
    vision_max_pages: int
    vision_header_pages: int

    @classmethod
    def from_env(cls) -> "Settings":
        return cls(
            postgres_host=os.getenv("POSTGRES_HOST", "localhost"),
            postgres_port=os.getenv("POSTGRES_PORT", "5432"),
            postgres_user=os.getenv("POSTGRES_USER", "ocr"),
            postgres_password=os.getenv("POSTGRES_PASSWORD", "ocr"),
            postgres_db=os.getenv("POSTGRES_DB", "ocr_platform"),
            minio_endpoint=os.getenv("MINIO_ENDPOINT", "localhost:9000"),
            minio_access_key=os.getenv("MINIO_ROOT_USER", "minioadmin"),
            minio_secret_key=os.getenv("MINIO_ROOT_PASSWORD", "minioadmin"),
            minio_bucket=os.getenv("MINIO_BUCKET", "documents"),
            minio_use_ssl=os.getenv("MINIO_USE_SSL", "false").lower() == "true",
            ocr_disable_real_model=os.getenv("OCR_DISABLE_REAL_MODEL", "true").lower() == "true",
            ocr_use_gpu=os.getenv("OCR_USE_GPU", "false").lower() == "true",
            ocr_lang=os.getenv("OCR_LANG", "ru"),
            enable_semantic_matching=os.getenv("ENABLE_SEMANTIC_MATCHING", "false").lower() == "true",
            sentence_transformer_model=os.getenv(
                "SENTENCE_TRANSFORMER_MODEL",
                "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
            ),
            ollama_vision_model=os.getenv("OLLAMA_VISION_MODEL", "").strip(),
            vision_render_scale=float(os.getenv("VISION_RENDER_SCALE", "1.75")),
            vision_max_pages=int(os.getenv("VISION_MAX_PAGES", "8")),
            vision_header_pages=int(os.getenv("VISION_HEADER_PAGES", "2")),
        )

    @property
    def postgres_dsn(self) -> str:
        return (
            f"host={self.postgres_host} port={self.postgres_port} "
            f"user={self.postgres_user} password={self.postgres_password} "
            f"dbname={self.postgres_db} sslmode=disable"
        )


SETTINGS = Settings.from_env()
LLM = OllamaClient()
_OCR_ENGINE: Any = None
_SEMANTIC_MODEL: Any = None

PAYMENT_ORDER_TITLE_PATTERN = r"(?:платежное поручение|платёжное поручение|пл\.?\s*пор(?:уч(?:ение)?)?|плат\.?\s*пор(?:уч(?:ение)?)?|п/?п|п\.п\.|пп)"
PAYMENT_ROLE_FIELDS = {
    "supplier_name",
    "supplier_inn",
    "supplier_kpp",
    "supplier_account",
    "supplier_bank",
    "supplier_bik",
    "buyer_name",
    "buyer_inn",
    "buyer_kpp",
    "buyer_account",
    "buyer_bank",
    "buyer_bik",
}
CONTRACT_SCHEDULE_TOKENS = (
    "январ",
    "феврал",
    "март",
    "апрел",
    "май",
    "июн",
    "июл",
    "август",
    "сентябр",
    "октябр",
    "ноябр",
    "декабр",
    "квартал",
    "отоплен",
    "вентиляц",
    "гвс",
    "хвс",
    "пар",
)
FEW_SHOT_PLACEHOLDER_NAMES = {
    "supplier_name": {'ООО "Ромашка"', "ООО «Ромашка»"},
    "buyer_name": {"ФССП России"},
}
FEW_SHOT_PLACEHOLDER_IDENTIFIERS = {
    "supplier_inn": {"7701234567"},
    "buyer_inn": {"7700000000"},
}

FIELD_NOT_FOUND = "нет в файле"


class DatabaseClient:
    def __init__(self, dsn: str) -> None:
        self.dsn = dsn

    def update_task(
        self,
        task_id: str,
        *,
        status: str,
        result_data: dict[str, Any] | None = None,
        validation_errors: dict[str, Any] | None = None,
        error_message: str = "",
    ) -> None:
        with connect(self.dsn) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    UPDATE document_jobs
                    SET status = %s,
                        result_data = COALESCE(%s::jsonb, result_data),
                        validation_errors = COALESCE(%s::jsonb, validation_errors),
                        error_message = %s
                    WHERE id = %s
                    """,
                    (
                        status,
                        _json_dump(result_data),
                        _json_dump(validation_errors),
                        error_message,
                        task_id,
                    ),
                )
            conn.commit()


class ObjectStorage:
    def __init__(self, settings: Settings) -> None:
        self.bucket = settings.minio_bucket
        self.client = Minio(
            settings.minio_endpoint,
            access_key=settings.minio_access_key,
            secret_key=settings.minio_secret_key,
            secure=settings.minio_use_ssl,
        )

    def download(self, object_key: str) -> bytes:
        response = self.client.get_object(self.bucket, object_key)
        try:
            return response.read()
        finally:
            response.close()
            response.release_conn()


class SemanticMatcher:
    def __init__(self, settings: Settings) -> None:
        self.enabled = settings.enable_semantic_matching and SentenceTransformer is not None and register_vector is not None
        self.model_name = settings.sentence_transformer_model

    def annotate(self, line_items: list[LineItem]) -> None:
        if not self.enabled or not line_items:
            return

        model = self._get_model()
        descriptions = [item.description for item in line_items if item.description]
        if not descriptions:
            return

        embeddings = model.encode(descriptions, normalize_embeddings=True)

        with connect(SETTINGS.postgres_dsn, row_factory=dict_row) as conn:
            register_vector(conn)
            with conn.cursor() as cur:
                for item, embedding in zip(line_items, embeddings, strict=False):
                    cur.execute(
                        """
                        SELECT title, external_code, 1 - (embedding <=> %s::vector) AS score
                        FROM nomenclature_dict
                        WHERE embedding IS NOT NULL
                        ORDER BY embedding <=> %s::vector
                        LIMIT 3
                        """,
                        (embedding, embedding),
                    )
                    rows = cur.fetchall()
                    matches = [
                        SemanticMatch(
                            title=row["title"],
                            external_code=row["external_code"],
                            score=float(row["score"]),
                        )
                        for row in rows
                    ]
                    item.semantic_matches = matches
                    if matches:
                        item.canonical_name = matches[0].title

    def _get_model(self) -> Any:
        global _SEMANTIC_MODEL
        if _SEMANTIC_MODEL is None:
            _SEMANTIC_MODEL = SentenceTransformer(self.model_name)
        return _SEMANTIC_MODEL


DB = DatabaseClient(SETTINGS.postgres_dsn)
STORAGE = ObjectStorage(SETTINGS)
MATCHER = SemanticMatcher(SETTINGS)


@celery_app.task(
    name="worker.process_document",
    bind=True,
    autoretry_for=(ConnectionError, TimeoutError),
    retry_backoff=True,
    retry_kwargs={"max_retries": 3},
)
def process_document(
    self: Task,
    task_id: str,
    object_key: str,
    original_filename: str | None = None,
) -> dict[str, Any]:
    logger.info("processing task %s from %s (%s)", task_id, object_key, original_filename or "unknown filename")
    DB.update_task(task_id, status="PROCESSING", error_message="")

    try:
        pdf_bytes = STORAGE.download(object_key)
        raw_text = extract_pdf_text(pdf_bytes)
        source_name = normalize_source_name(original_filename)
        source_context = build_source_context(raw_text, source_name=source_name)
        llm_hint_text = build_llm_hint_text(pdf_bytes, raw_text, source_name=source_name)
        images = render_pdf_pages(
            pdf_bytes,
            scale=SETTINGS.vision_render_scale,
            max_pages=SETTINGS.vision_max_pages,
        )
        header_images = render_pdf_pages(
            pdf_bytes,
            scale=max(SETTINGS.vision_render_scale, 2.0),
            max_pages=SETTINGS.vision_header_pages,
            clip_ratio=(0.0, 0.48),
        )
        table_images = render_pdf_pages(
            pdf_bytes,
            scale=max(SETTINGS.vision_render_scale, 2.1),
            max_pages=SETTINGS.vision_header_pages,
            clip_ratio=(0.18, 0.78),
        )
        structured = build_structured_document(
            raw_text=source_context,
            llm_hint_text=llm_hint_text,
            images=images,
            header_images=header_images,
            table_images=table_images,
        )

        document = ExtractedDocument.model_validate(structured)
        document.raw_text = raw_text
        repair_document_consistency(document, source_context)

        apply_math_checks(document)
        MATCHER.annotate(document.line_items)

        validation_payload = {
            "math_conflicts": [check.model_dump(mode="json") for check in document.math_checks if not check.passed]
        }
        status = "REQUIRES_REVIEW" if document.requires_review else "DONE"
        annotate_output_metadata(document, raw_text=raw_text, status=status, validation_payload=validation_payload)

        DB.update_task(
            task_id,
            status=status,
            result_data=document.model_dump(mode="json"),
            validation_errors=validation_payload,
        )
        return {"task_id": task_id, "status": status}

    except ValidationError as exc:
        logger.exception("schema validation failed for task %s", task_id)
        DB.update_task(
            task_id,
            status="FAILED",
            validation_errors={"llm_validation_errors": exc.errors()},
            error_message="LLM response did not match schema",
        )
        raise
    except Exception as exc:
        logger.exception("task %s failed", task_id)
        DB.update_task(
            task_id,
            status="FAILED",
            validation_errors={"runtime_error": str(exc)},
            error_message=str(exc),
        )
        raise


def build_structured_document(
    raw_text: str,
    images: list[bytes],
    header_images: list[bytes] | None = None,
    table_images: list[bytes] | None = None,
    llm_hint_text: str | None = None,
) -> dict[str, Any]:
    hint_text = llm_hint_text or raw_text
    text_result: dict[str, Any] | None = None
    vision_result: dict[str, Any] | None = None
    header_result: dict[str, Any] | None = None
    table_result: dict[str, Any] | None = None

    if is_meaningful_text(hint_text):
        try:
            text_result = LLM.extract_document(hint_text)
        except Exception:
            logger.exception("text extraction failed")

    if SETTINGS.ollama_vision_model and LLM.has_vision_model() and images:
        try:
            vision_result = LLM.extract_document_from_images(images, hint_text=hint_text)
        except Exception:
            logger.exception("vision extraction failed")

        try:
            header_result = LLM.extract_document_header_from_images(
                header_images or images[: SETTINGS.vision_header_pages],
                hint_text=hint_text,
            )
        except Exception:
            logger.exception("vision header extraction failed")

        try:
            table_result = LLM.extract_document_line_items_from_images(
                table_images or images[: SETTINGS.vision_header_pages],
                hint_text=hint_text,
            )
        except Exception:
            logger.exception("vision table extraction failed")

    merged = merge_extraction_candidates(text_result, vision_result, table_result, header_result, raw_text)
    return merged or {"document_type": "other", "currency": "RUB", "line_items": []}


def is_meaningful_text(text: str | None) -> bool:
    if not text:
        return False
    cleaned = text.strip()
    if cleaned in {"OCR fallback produced no text.", "OCR produced no text."}:
        return False
    return len(re.findall(r"[\wА-Яа-яЁё]", cleaned)) >= 24


def needs_header_pass(payload: dict[str, Any] | None) -> bool:
    if not payload:
        return True
    return not any(
        payload.get(field)
        for field in ("invoice_number", "invoice_date", "contract_number", "contract_date", "supplier_name", "buyer_name")
    )


def merge_extraction_candidates(
    text_result: dict[str, Any] | None,
    vision_result: dict[str, Any] | None,
    table_result: dict[str, Any] | None,
    header_result: dict[str, Any] | None,
    raw_text: str,
) -> dict[str, Any]:
    merged = _new_document_payload()

    _apply_candidate(merged, text_result, preferred_fields={"supplier_name", "buyer_name", "signer_name", "signer_position"})
    _apply_candidate(
        merged,
        vision_result,
        preferred_fields={"document_type", "currency", "subtotal", "tax", "tax_rate", "total", "line_items"},
    )
    _apply_candidate(
        merged,
        table_result,
        preferred_fields={"currency", "subtotal", "tax", "tax_rate", "total", "line_items"},
    )
    _apply_candidate(
        merged,
        header_result,
        preferred_fields={
            "document_type",
            "invoice_number",
            "invoice_date",
            "contract_number",
            "contract_date",
            "supplier_name",
            "supplier_inn",
            "supplier_kpp",
            "supplier_account",
            "supplier_address",
            "buyer_name",
            "buyer_inn",
            "buyer_kpp",
            "buyer_account",
            "buyer_address",
            "supplier_bank",
            "supplier_bik",
            "buyer_bank",
            "buyer_bik",
        },
    )

    enrich_from_raw_text(merged, raw_text)
    return merged


def _new_document_payload() -> dict[str, Any]:
    return {
        "document_type": "other",
        "invoice_number": None,
        "invoice_date": None,
        "contract_number": None,
        "contract_date": None,
        "supplier_name": None,
        "supplier_inn": None,
        "supplier_kpp": None,
        "supplier_account": None,
        "supplier_address": None,
        "supplier_bank": None,
        "supplier_bik": None,
        "buyer_name": None,
        "buyer_inn": None,
        "buyer_kpp": None,
        "buyer_account": None,
        "buyer_address": None,
        "buyer_bank": None,
        "buyer_bik": None,
        "signer_name": None,
        "signer_position": None,
        "signer_basis": None,
        "currency": "RUB",
        "subtotal": None,
        "tax": None,
        "tax_rate": None,
        "total": None,
        "line_items": [],
    }


def _apply_candidate(merged: dict[str, Any], candidate: dict[str, Any] | None, *, preferred_fields: set[str]) -> None:
    if not candidate:
        return

    for field, value in candidate.items():
        if field == "line_items":
            if score_line_items(value) >= score_line_items(merged.get("line_items")):
                merged["line_items"] = [_copy_line_item(item) for item in value or [] if isinstance(item, dict)]
            continue

        current = merged.get(field)
        if field in preferred_fields:
            if _should_replace_value(field, current, value, prefer_candidate=True):
                merged[field] = value
            continue

        if _should_replace_value(field, current, value, prefer_candidate=False):
            merged[field] = value


def _copy_line_item(item: dict[str, Any]) -> dict[str, Any]:
    return {
        "description": item.get("description") or "",
        "quantity": item.get("quantity"),
        "unit": item.get("unit"),
        "unit_price": item.get("unit_price"),
        "line_total": item.get("line_total"),
        "tax_rate": item.get("tax_rate"),
    }


def _should_replace_value(field: str, current: Any, candidate: Any, *, prefer_candidate: bool) -> bool:
    if _is_empty_value(candidate):
        return False
    if _is_empty_value(current):
        return True
    if field in {"subtotal", "tax", "tax_rate", "total"}:
        return prefer_candidate
    if field in {"invoice_number", "contract_number", "invoice_date", "contract_date"}:
        return prefer_candidate or len(str(candidate)) >= len(str(current))
    if field == "document_type":
        return current == "other" or prefer_candidate
    if isinstance(candidate, str) and isinstance(current, str):
        return prefer_candidate or len(candidate) > len(current)
    return prefer_candidate


def _is_empty_value(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return value.strip() == ""
    if isinstance(value, list):
        return len(value) == 0
    return False


def score_line_items(items: Any) -> int:
    if not isinstance(items, list):
        return -1

    score = 0
    for item in items:
        if not isinstance(item, dict):
            continue
        if item.get("description"):
            score += 3
        if item.get("quantity") is not None:
            score += 1
        if item.get("unit"):
            score += 1
        if item.get("unit_price") is not None:
            score += 1
        if item.get("line_total") is not None:
            score += 2

        quantity = item.get("quantity")
        unit_price = item.get("unit_price")
        line_total = item.get("line_total")
        if quantity is not None and unit_price is not None and line_total is not None:
            expected = money(quantity) * money(unit_price)
            if abs(expected - money(line_total)) <= Decimal("0.01"):
                score += 3
            elif quantity > 1000 and abs(money(unit_price) - money(line_total)) <= Decimal("0.01"):
                score -= 2

    return score


def extract_pdf_text(pdf_bytes: bytes) -> str:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    page_texts: list[str] = []
    embedded_texts = [page.get_text("text", sort=True).strip() for page in document]

    if SETTINGS.ocr_disable_real_model or PaddleOCR is None:
        combined_embedded = "\n\n".join(text for text in embedded_texts if text)
        return combined_embedded if combined_embedded else "OCR fallback produced no text."

    try:
        engine = get_ocr_engine()
    except Exception:
        logger.exception("failed to initialize OCR engine, falling back to embedded PDF text")
        combined_embedded = "\n\n".join(text for text in embedded_texts if text)
        return combined_embedded if combined_embedded else "OCR fallback produced no text."

    for index, (page, embedded_text) in enumerate(zip(document, embedded_texts, strict=False)):
        if is_meaningful_text(embedded_text):
            page_texts.append(embedded_text)
            continue

        try:
            pix = page.get_pixmap(matrix=fitz.Matrix(2, 2), alpha=False)
            ocr_text = run_ocr(engine, pix.tobytes("png"))
        except Exception:
            logger.exception("OCR failed for page %s, using embedded text fallback for current document", page.number + 1)
            ocr_text = ""
            page_texts.append(ocr_text.strip() or embedded_text)
            page_texts.extend(embedded_texts[index + 1 :])
            break

        page_texts.append(ocr_text.strip() or embedded_text)

    combined = "\n\n".join(text for text in page_texts if text.strip())
    if combined.strip():
        return combined

    combined_embedded = "\n\n".join(text for text in embedded_texts if text)
    return combined_embedded if combined_embedded else "OCR produced no text."


def normalize_source_name(original_filename: str | None) -> str:
    if not original_filename:
        return ""
    base = os.path.basename(original_filename.strip())
    if not base:
        return ""
    base = re.sub(r"(?i)\.pdf$", "", base)
    base = base.replace("_", " ")
    base = LLM._repair_text(base)
    base = re.sub(r"^\d+\s*", "", base)
    base = re.sub(
        rf"(?im)^\s*{PAYMENT_ORDER_TITLE_PATTERN}\b",
        "Платежное поручение",
        base,
        count=1,
    )
    return re.sub(r"\s+", " ", base).strip()


def build_source_context(raw_text: str, *, source_name: str | None = None) -> str:
    sections: list[str] = []
    if source_name:
        sections.append(source_name.strip())
    if raw_text.strip():
        sections.append(raw_text.strip())
    return "\n\n".join(section for section in sections if section).strip()


def build_llm_hint_text(pdf_bytes: bytes, raw_text: str, *, source_name: str | None = None) -> str:
    sections: list[str] = []
    if source_name:
        sections.append(f"Filename hint:\n{source_name}")
    if raw_text.strip():
        sections.append(raw_text.strip())

    block_hint = extract_pdf_block_hint(pdf_bytes, max_pages=min(SETTINGS.vision_header_pages, 2))
    if block_hint:
        sections.append(f"PDF blocks:\n{block_hint}")

    table_hint = extract_pdf_tables_markdown(pdf_bytes, max_pages=SETTINGS.vision_max_pages)
    if table_hint:
        sections.append(f"Markdown tables:\n{table_hint}")

    return "\n\n".join(section for section in sections if section).strip()


def extract_pdf_block_hint(pdf_bytes: bytes, max_pages: int = 2) -> str:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    lines: list[str] = []
    for page_index, page in enumerate(document):
        if page_index >= max_pages:
            break
        for block in page.get_text("blocks", sort=True):
            text = re.sub(r"\s+", " ", str(block[4])).strip()
            if len(text) < 4:
                continue
            lines.append(f"[page {page_index + 1}] {text}")
            if len(lines) >= 60:
                return "\n".join(lines)
    return "\n".join(lines)


def extract_pdf_tables_markdown(pdf_bytes: bytes, max_pages: int | None = None) -> str:
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    chunks: list[str] = []
    for page_index, page in enumerate(document):
        if max_pages is not None and page_index >= max_pages:
            break
        try:
            tables = page.find_tables()
        except Exception:
            continue
        for table_index, table in enumerate(getattr(tables, "tables", []), start=1):
            try:
                rows = table.extract()
            except Exception:
                continue
            markdown = _table_rows_to_markdown(rows)
            if markdown:
                chunks.append(f"Page {page_index + 1}, table {table_index}:\n{markdown}")
    return "\n\n".join(chunks)


def _table_rows_to_markdown(rows: list[list[Any]]) -> str:
    cleaned_rows: list[list[str]] = []
    for row in rows:
        cleaned = [re.sub(r"\s+", " ", str(cell or "")).strip() for cell in row]
        if any(cell for cell in cleaned):
            cleaned_rows.append(cleaned)

    if not cleaned_rows:
        return ""

    width = max(len(row) for row in cleaned_rows)
    normalized_rows = [row + [""] * (width - len(row)) for row in cleaned_rows]
    header = normalized_rows[0]
    separator = ["---"] * width
    body = normalized_rows[1:]
    markdown_rows = ["| " + " | ".join(header) + " |", "| " + " | ".join(separator) + " |"]
    markdown_rows.extend("| " + " | ".join(row) + " |" for row in body)
    return "\n".join(markdown_rows)


def render_pdf_pages(
    pdf_bytes: bytes,
    scale: float = 2.0,
    max_pages: int | None = None,
    clip_ratio: tuple[float, float] | None = None,
) -> list[bytes]:
    """Render PDF pages as PNG images for vision model input."""
    document = fitz.open(stream=pdf_bytes, filetype="pdf")
    images: list[bytes] = []
    for index, page in enumerate(document):
        if max_pages is not None and index >= max_pages:
            break
        clip = None
        if clip_ratio is not None:
            y0_ratio, y1_ratio = clip_ratio
            rect = page.rect
            clip = fitz.Rect(rect.x0, rect.y0 + rect.height * y0_ratio, rect.x1, rect.y0 + rect.height * y1_ratio)
        pix = page.get_pixmap(matrix=fitz.Matrix(scale, scale), clip=clip, alpha=False)
        images.append(pix.tobytes("png"))
    return images


def get_ocr_engine() -> Any:
    global _OCR_ENGINE
    if _OCR_ENGINE is None:
        init_kwargs = build_paddleocr_init_kwargs()
        _OCR_ENGINE = PaddleOCR(**init_kwargs)
    return _OCR_ENGINE


def run_ocr(engine: Any, image_bytes: bytes) -> str:
    import numpy as np
    from PIL import Image

    image = Image.open(io.BytesIO(image_bytes)).convert("RGB")
    predictor = getattr(engine, "predict", None)
    if callable(predictor):
        result = predictor(np.array(image), **build_paddleocr_predict_kwargs(engine))
    else:
        result = engine.ocr(np.array(image), **build_paddleocr_predict_kwargs(engine))
    return "\n".join(extract_ocr_lines(result))


def build_paddleocr_init_kwargs() -> dict[str, Any]:
    if PaddleOCR is None:
        return {}

    parameters = inspect.signature(PaddleOCR.__init__).parameters
    if "device" in parameters:
        init_kwargs = {
            "lang": SETTINGS.ocr_lang,
            "use_textline_orientation": True,
            "device": "gpu:0" if SETTINGS.ocr_use_gpu else "cpu",
        }
        if "use_doc_orientation_classify" in parameters:
            init_kwargs["use_doc_orientation_classify"] = True
        return init_kwargs

    init_kwargs: dict[str, Any] = {
        "lang": SETTINGS.ocr_lang,
        "use_angle_cls": True,
    }
    if "use_doc_orientation_classify" in parameters:
        init_kwargs["use_doc_orientation_classify"] = True
    if "use_gpu" in parameters:
        init_kwargs["use_gpu"] = SETTINGS.ocr_use_gpu
    if "show_log" in parameters:
        init_kwargs["show_log"] = False
    return init_kwargs


def build_paddleocr_predict_kwargs(engine: Any) -> dict[str, Any]:
    predictor = getattr(engine, "predict", None)
    if predictor is None:
        return {"cls": True}

    parameters = inspect.signature(predictor).parameters
    predict_kwargs: dict[str, Any] = {}
    if "cls" in parameters:
        predict_kwargs["cls"] = True
    if "use_doc_orientation_classify" in parameters:
        predict_kwargs["use_doc_orientation_classify"] = True
    if "use_textline_orientation" in parameters:
        predict_kwargs["use_textline_orientation"] = True
    return predict_kwargs


def extract_ocr_lines(payload: Any) -> list[str]:
    lines: list[str] = []
    seen_lines: set[str] = set()
    visited: set[int] = set()

    def add_line(value: Any) -> None:
        if not isinstance(value, str):
            return
        text = value.strip()
        if not text or text in seen_lines:
            return
        seen_lines.add(text)
        lines.append(text)

    def visit(value: Any) -> None:
        if value is None:
            return

        if isinstance(value, str):
            add_line(value)
            return

        if isinstance(value, dict):
            current_id = id(value)
            if current_id in visited:
                return
            visited.add(current_id)

            rec_texts = value.get("rec_texts")
            if isinstance(rec_texts, list):
                for item in rec_texts:
                    add_line(item)

            for key, item in value.items():
                if key == "rec_texts":
                    continue
                visit(item)
            return

        rec_texts = getattr(value, "rec_texts", None)
        if isinstance(rec_texts, list):
            for item in rec_texts:
                add_line(item)

        if hasattr(value, "__dict__"):
            current_id = id(value)
            if current_id in visited:
                return
            visited.add(current_id)
            visit(vars(value))
            return

        if isinstance(value, (list, tuple)):
            current_id = id(value)
            if current_id in visited:
                return
            visited.add(current_id)

            if (
                len(value) >= 2
                and isinstance(value[1], (list, tuple))
                and len(value[1]) >= 1
                and isinstance(value[1][0], str)
            ):
                add_line(value[1][0])
                return

            for item in value:
                visit(item)

    visit(payload)
    return lines


def enrich_from_raw_text(document: dict[str, Any], raw_text: str) -> None:
    if not is_meaningful_text(raw_text):
        return

    head = normalize_ocr_source_text(raw_text[:12000])
    title_region = head[:2000].lower()

    if "платежное поручение" in title_region or "платёжное поручение" in title_region:
        document["document_type"] = "other"
        return

    if document.get("document_type") in {None, "", "other"}:
        if "государственный контракт" in title_region or "договор" in title_region or "контракт" in title_region:
            document["document_type"] = "contract"
        elif "акт" in title_region:
            document["document_type"] = "act"
        elif "счет" in title_region or "счёт" in title_region:
            document["document_type"] = "invoice"
        elif "упд" in title_region or "универсальный передаточный документ" in title_region:
            document["document_type"] = "upd"

    party_pairs = _extract_party_pairs(head)
    if party_pairs:
        if not document.get("supplier_name"):
            document["supplier_name"] = party_pairs[0]["name"]
        if not document.get("supplier_inn"):
            document["supplier_inn"] = party_pairs[0]["inn"]
        if not document.get("supplier_kpp") and party_pairs[0].get("kpp"):
            document["supplier_kpp"] = party_pairs[0]["kpp"]
        if len(party_pairs) > 1:
            if not document.get("buyer_name"):
                document["buyer_name"] = party_pairs[1]["name"]
            if not document.get("buyer_inn"):
                document["buyer_inn"] = party_pairs[1]["inn"]
            if not document.get("buyer_kpp") and party_pairs[1].get("kpp"):
                document["buyer_kpp"] = party_pairs[1]["kpp"]

    if not document.get("contract_number"):
        contract_number = _extract_best_identifier(
            head,
            [
                r"(?is)(?:основание\s*:\s*)?(?:государственный\s+контракт|контракт|договор)[^\n]{0,120}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
                r"(?is)(?:основание\s*:\s*)?(?:госконтракт|гк)[^\n]{0,40}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            ],
        )
        if contract_number:
            document["contract_number"] = contract_number

    if not document.get("contract_date"):
        contract_date = _extract_first_group(
            head,
            [
                r"(?is)(?:государственный\s+контракт|контракт|договор)[^\n]{0,120}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                r"(?is)(?:государственный\s+контракт|контракт|договор)[^\n]{0,120}?от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
            ],
        )
        if contract_date:
            document["contract_date"] = LLM._normalize_date(contract_date)

    if not document.get("invoice_number"):
        invoice_number = _extract_best_identifier(
            head,
            [
                r"(?im)^(?:акт|счет|счёт|упд)[^\n]{0,80}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
                r"(?im)^№\s*([A-ZА-Я0-9\-/]+)",
            ],
        )
        if invoice_number:
            document["invoice_number"] = invoice_number

    if not document.get("invoice_date"):
        invoice_date = _extract_first_group(
            head,
            [
                r"(?im)^(?:акт|счет|счёт|упд)[^\n]{0,120}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                r"(?im)^(?:акт|счет|счёт|упд)[^\n]{0,120}?от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
            ],
        )
        if invoice_date:
            document["invoice_date"] = LLM._normalize_date(invoice_date)

    if not document.get("supplier_name"):
        supplier_name = _extract_party_name(
            head,
            [
                r"(?im)^(?:исполнитель|поставщик)\s*[:\-]\s*(.+)$",
                r"(?is)([A-ZА-ЯЁ0-9\"«][^,\n]{3,220}?),\s*инн\s*[0-9A-ZА-ЯЁ]+",
                r"(?is)(.+?),\s*именуем\w*\s+в\s+дальнейшем\s+[«\"]Исполнитель[»\"]",
            ],
        )
        if supplier_name:
            document["supplier_name"] = supplier_name

    if not document.get("buyer_name"):
        buyer_name = _extract_party_name(
            head,
            [
                r"(?im)^(?:заказчик|покупатель)\s*[:\-]\s*(.+)$",
                r"(?is)(?:заказчик[:\s]+)?([A-ZА-ЯЁ0-9\"«][^,\n]{3,220}?),\s*инн\s*[0-9A-ZА-ЯЁ]+",
                r"(?is)(.+?),\s*именуем\w*\s+в\s+дальнейшем\s+[«\"]Заказчик[»\"]",
            ],
        )
        if buyer_name:
            document["buyer_name"] = buyer_name

    if not document.get("supplier_inn"):
        supplier_inn = _extract_first_group(head, [r"(?is)(?:исполнитель|поставщик)?[^.\n]{0,120}?инн\s*([0-9A-ZА-ЯЁ]{8,14})"])
        if supplier_inn:
            document["supplier_inn"] = LLM._normalize_inn(supplier_inn)

    if not document.get("supplier_kpp"):
        supplier_kpp = _extract_first_group(
            head,
            [r"(?is)(?:РёСЃРїРѕР»РЅРёС‚РµР»СЊ|РїРѕСЃС‚Р°РІС‰РёРє)?[^.\n]{0,180}?РєРїРї\s*([0-9A-ZРђ-РЇРЃ]{9,12})"],
        )
        if supplier_kpp:
            document["supplier_kpp"] = LLM._normalize_numeric_identifier(supplier_kpp, expected_lengths=(9,))

    if not document.get("buyer_inn"):
        buyer_inn = _extract_first_group(head, [r"(?is)(?:заказчик|покупатель)?[^.\n]{0,160}?инн\s*([0-9A-ZА-ЯЁ]{8,14})"])
        if buyer_inn:
            document["buyer_inn"] = LLM._normalize_inn(buyer_inn)

    if not document.get("buyer_kpp"):
        buyer_kpp = _extract_first_group(
            head,
            [r"(?is)(?:Р·Р°РєР°Р·С‡РёРє|РїРѕРєСѓРїР°С‚РµР»СЊ)?[^.\n]{0,220}?РєРїРї\s*([0-9A-ZРђ-РЇРЃ]{9,12})"],
        )
        if buyer_kpp:
            document["buyer_kpp"] = LLM._normalize_numeric_identifier(buyer_kpp, expected_lengths=(9,))

    if document.get("total") is None:
        total = _extract_amount(
            head,
            [
                r"(?is)(?:итого|всего\s+оказано\s+услуг[^\n]{0,40}на\s+сумму|цена\s+контракта\s+составляет)[^\d]{0,24}(\d[\d\s.,]*)",
            ],
        )
        if total is not None:
            document["total"] = total


def repair_document_consistency(document: ExtractedDocument, raw_text: str) -> None:
    normalized_raw_text = normalize_ocr_source_text(LLM._repair_text(raw_text))

    if document.currency:
        document.currency = document.currency.upper()

    if document.contract_number:
        document.contract_number = re.sub(r"(?<=-|/|№)3(?=[КK])", "З", document.contract_number)
    if document.invoice_number:
        document.invoice_number = LLM._normalize_identifier(document.invoice_number)
    if document.supplier_inn:
        document.supplier_inn = LLM._normalize_inn(document.supplier_inn)
    if document.buyer_inn:
        document.buyer_inn = LLM._normalize_inn(document.buyer_inn)
    if document.supplier_kpp:
        document.supplier_kpp = LLM._normalize_numeric_identifier(document.supplier_kpp, expected_lengths=(9,))
    if document.buyer_kpp:
        document.buyer_kpp = LLM._normalize_numeric_identifier(document.buyer_kpp, expected_lengths=(9,))

    title_number = _extract_first_group(
        normalized_raw_text[:3000],
        [
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,80}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            r"(?im)^№\s*([A-ZА-Я0-9\-/]+)",
        ],
    )
    title_date = _extract_first_group(
        normalized_raw_text[:3000],
        [
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?\s+от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?\s+от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
        ],
    )
    if title_number and document.document_type in {"act", "invoice", "upd", "other"}:
        document.invoice_number = LLM._normalize_identifier(title_number)
    if title_date and document.document_type in {"act", "invoice", "upd", "other"}:
        normalized_title_date = LLM._normalize_date(title_date)
        if normalized_title_date:
            document.invoice_date = date.fromisoformat(normalized_title_date)

    has_structured_line_totals = any(item.line_total is not None for item in document.line_items)
    if document.document_type == "act" and document.contract_number and not document.invoice_number and not has_structured_line_totals:
        document.document_type = "contract"

    if len(document.line_items) == 1:
        item = document.line_items[0]
        if item.quantity is None and item.unit_price is not None and item.line_total is not None:
            if abs(money(item.unit_price) - money(item.line_total)) <= Decimal("0.01"):
                item.quantity = 1.0

        if item.quantity is not None and item.unit_price is not None and item.line_total is not None:
            line_total = money(item.line_total)
            unit_price = money(item.unit_price)
            if (
                item.quantity > 1
                and abs(unit_price - line_total) <= Decimal("0.01")
                and document.total is not None
                and abs(money(document.total) - line_total) <= Decimal("0.01")
            ):
                item.quantity = 1.0
            if item.quantity > 1000 and abs(unit_price - line_total) <= Decimal("0.01"):
                count_hint = _extract_amount(normalized_raw_text, [r"(?is)всего\s+оказано\s+услуг\s+(\d+)"])
                if count_hint and count_hint <= 100:
                    item.quantity = count_hint
                elif item.unit in {None, "шт", "усл. ед.", "ед"}:
                    item.quantity = 1.0

        if document.subtotal is None and item.line_total is not None:
            document.subtotal = item.line_total

    if document.document_type == "other" and not document.line_items and document.total is not None:
        payment_purpose = _extract_payment_purpose(normalized_raw_text)
        document.line_items = [
            LineItem(
                description=payment_purpose or "Платеж",
                quantity=1.0,
                unit="шт",
                unit_price=document.total,
                line_total=document.total,
                tax_rate=document.tax_rate,
            )
        ]
        if document.subtotal is None:
            document.subtotal = document.total

    if "без налога" in normalized_raw_text.lower() or "ндс не облагается" in normalized_raw_text.lower():
        if document.total is not None and document.subtotal is None:
            document.subtotal = document.total
        if document.tax is None:
            document.tax = 0.0
        if document.tax_rate is None:
            document.tax_rate = 0.0

    if document.subtotal is None and document.line_items:
        known_totals = [item.line_total for item in document.line_items if item.line_total is not None]
        if known_totals and len(known_totals) == len(document.line_items):
            document.subtotal = float(sum(known_totals))

    if document.total is None and document.subtotal is not None and document.tax is not None:
        document.total = float(money(document.subtotal) + money(document.tax))


def _extract_first_group(text: str, patterns: list[str]) -> str | None:
    for pattern in patterns:
        match = re.search(pattern, text)
        if not match:
            continue
        value = " ".join(part.strip() for part in match.groups() if part and part.strip())
        if value:
            return value
    return None


def _extract_party_name(text: str, patterns: list[str]) -> str | None:
    value = _extract_first_group(text, patterns)
    if not value:
        return None
    cleaned = re.sub(r"\s+", " ", value).strip(" ,;.")
    if len(cleaned) > 300:
        cleaned = cleaned[:300].rsplit(" ", 1)[0]
    return cleaned


def _extract_amount(text: str, patterns: list[str]) -> float | None:
    value = _extract_first_group(text, patterns)
    if not value:
        return None
    return LLM._to_float_or_none(value)


def normalize_ocr_source_text(text: str) -> str:
    normalized = text
    normalized = re.sub(r"(?i)(?<!\w)(?:мй|йа|n[oо]?|no)\s*(?=[A-ZА-Я0-9])", "№ ", normalized)
    normalized = re.sub(
        r"(?<=\b)(\d)\s+(\d)(?=\s+[А-Яа-яЁё]+\s+\d{4})",
        lambda match: f"{match.group(1)}{match.group(2)}",
        normalized,
    )
    normalized = re.sub(r"[ \t\r\f\v]+", " ", normalized)
    normalized = re.sub(r" *\n+ *", "\n", normalized)
    return normalized


def _extract_party_pairs(text: str) -> list[dict[str, Any]]:
    text = LLM._repair_text(text)
    pairs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    pattern = re.compile(r"(?is)([A-ZА-ЯЁ0-9\"«][^,\n]{3,220}?),\s*инн\s*([0-9A-ZА-ЯЁ]{8,14})")
    for match in pattern.finditer(text):
        name = _extract_party_name(match.group(1), [r"(?is)(.+)"])
        inn = LLM._normalize_inn(match.group(2))
        if not name or not inn:
            continue
        key = (name, inn)
        if key in seen:
            continue
        seen.add(key)
        pairs.append({"name": name, "inn": inn, "span": match.span()})
        if len(pairs) >= 4:
            break
    return pairs


def _extract_payment_purpose(text: str) -> str | None:
    for pattern in [
        r"(?is)\n([^\n]{12,500})\n\s*Назначение платежа",
        r"(?is)Назначение платежа\s*[:\-]?\s*([^\n]{12,500})",
    ]:
        value = _extract_party_name(text, [pattern])
        if value:
            return value
    return None


def apply_math_checks(document: ExtractedDocument) -> None:
    checks: list[MathCheck] = []
    calculated_subtotal = Decimal("0.00")

    if _looks_like_contract_schedule(document):
        document.math_checks = []
        document.requires_review = False
        return

    for index, item in enumerate(document.line_items):
        if item.line_total is not None:
            calculated_subtotal += money(item.line_total)

        if item.quantity is None or item.unit_price is None or item.line_total is None:
            continue

        expected = money(item.quantity) * money(item.unit_price)
        actual = money(item.line_total)
        passed = abs(expected - actual) <= Decimal("0.01")
        if not passed:
            item.is_mismatch = True
            item.mismatch_reason = "quantity * unit_price does not match line_total"
        checks.append(
            MathCheck(
                field=f"line_items[{index}].line_total",
                expected=float(expected),
                actual=float(actual),
                passed=passed,
                message=None if passed else item.mismatch_reason,
            )
        )

    if document.subtotal is not None and any(item.line_total is not None for item in document.line_items):
        expected_subtotal = money(calculated_subtotal)
        actual_subtotal = money(document.subtotal)
        passed = abs(expected_subtotal - actual_subtotal) <= Decimal("0.01")
        checks.append(
            MathCheck(
                field="subtotal",
                expected=float(expected_subtotal),
                actual=float(actual_subtotal),
                passed=passed,
                message=None if passed else "sum(line_total) does not match subtotal",
            )
        )

    if document.total is not None and (
        document.subtotal is not None or document.tax is not None or any(item.line_total is not None for item in document.line_items)
    ):
        effective_subtotal = money(document.subtotal if document.subtotal is not None else calculated_subtotal)
        effective_tax = money(document.tax or 0)
        expected_total = money(effective_subtotal + effective_tax)
        actual_total = money(document.total)
        passed = abs(expected_total - actual_total) <= Decimal("0.01")
        checks.append(
            MathCheck(
                field="total",
                expected=float(expected_total),
                actual=float(actual_total),
                passed=passed,
                message=None if passed else "subtotal + tax does not match total",
            )
        )

    document.math_checks = checks
    document.requires_review = any(not check.passed for check in checks)


def _extract_best_identifier(text: str, patterns: list[str]) -> str | None:
    candidates: list[str] = []
    for pattern in patterns:
        for match in re.finditer(pattern, text):
            value = " ".join(part.strip() for part in match.groups() if part and part.strip())
            normalized = LLM._normalize_identifier(value)
            if normalized:
                candidates.append(normalized)

    if not candidates:
        return None

    unique_candidates: list[str] = []
    seen: set[str] = set()
    for candidate in candidates:
        if candidate in seen:
            continue
        seen.add(candidate)
        unique_candidates.append(candidate)

    return max(unique_candidates, key=_identifier_quality)


def _identifier_quality(value: Any) -> int:
    normalized = LLM._normalize_identifier(value)
    if not normalized:
        return -1000

    digits = len(re.findall(r"\d", normalized))
    letters = len(re.findall(r"[A-Za-zА-Яа-яЁё]", normalized))
    score = digits * 10 + len(normalized)
    if digits == 0:
        score -= 40
    if len(normalized) <= 1:
        score -= 40
    if digits == 0 and letters > 0:
        score -= 30
    if re.fullmatch(r"[A-Za-zА-Яа-яЁё]+", normalized):
        score -= 30
    return score


def _is_suspicious_identifier(value: Any) -> bool:
    return _identifier_quality(value) < 12


def _normalize_party_name_for_compare(value: str | None) -> str:
    if not value:
        return ""
    return re.sub(r"[^a-zа-яё0-9]+", "", value.lower())


def _is_valid_kpp(value: str | None) -> bool:
    return bool(value and re.fullmatch(r"\d{9}", value))


def _cleanup_party_name(value: str | None) -> str | None:
    if not value:
        return None
    cleaned = re.sub(r",\s*инн\b.*$", "", value, flags=re.IGNORECASE).strip(" ,;.")
    if not cleaned:
        return None
    if re.fullmatch(r"(?:ооо|ао|пао|ип|фку|фгбу|гбу|мбу|уфк)", cleaned, flags=re.IGNORECASE):
        return None
    return cleaned if len(cleaned) > 3 else None


def _is_state_party_name(value: str | None) -> bool:
    normalized = _normalize_party_name_for_compare(value)
    return any(
        token in normalized
        for token in (
            "уфк",
            "уфссп",
            "гуфссп",
            "управление",
            "федеральное",
            "службысудебныхприставов",
            "министерство",
            "департамент",
            "администрац",
            "фку",
            "фгбу",
            "гбу",
            "мбу",
            "моу",
            "мбоу",
        )
    )


def _is_supplier_party_name(value: str | None) -> bool:
    normalized = _normalize_party_name_for_compare(value)
    return any(
        token in normalized
        for token in (
            "ооо",
            "ао",
            "пао",
            "ано",
            "ип",
            "чоу",
            "дпо",
            "общество",
            "нко",
            "компания",
        )
    )


def _clear_few_shot_placeholders(document: ExtractedDocument, raw_text: str) -> None:
    normalized_text = normalize_ocr_source_text(raw_text).lower()
    for field, placeholder_values in FEW_SHOT_PLACEHOLDER_NAMES.items():
        current = getattr(document, field, None)
        if not current:
            continue
        normalized_current = _normalize_party_name_for_compare(current)
        if any(normalized_current == _normalize_party_name_for_compare(value) for value in placeholder_values):
            if not any(_normalize_party_name_for_compare(value) in normalized_text for value in placeholder_values):
                setattr(document, field, None)

    for field, placeholder_values in FEW_SHOT_PLACEHOLDER_IDENTIFIERS.items():
        current = getattr(document, field, None)
        if current in placeholder_values and current not in normalized_text:
            setattr(document, field, None)


def _looks_like_contract_schedule(document: ExtractedDocument) -> bool:
    if document.document_type != "contract":
        return False
    if not document.contract_number or not document.contract_date:
        return False
    if len(document.line_items) < 8:
        return False

    descriptions = [
        _normalize_party_name_for_compare(item.description or "")
        for item in document.line_items
        if item.description
    ]
    token_hits = sum(any(token in description for token in CONTRACT_SCHEDULE_TOKENS) for description in descriptions)
    zero_totals = sum(1 for item in document.line_items if (item.line_total or 0) == 0)
    return token_hits >= 4 or zero_totals >= max(3, len(document.line_items) // 3)


def _extract_party_pairs(text: str) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    patterns = [
        re.compile(r'(?is)([A-ZА-ЯЁ0-9"«][^,\n]{3,220}?),\s*ИНН/КПП\s*([0-9A-ZА-ЯЁ]{10,12})\s*/\s*([0-9A-ZА-ЯЁ]{9,12})'),
        re.compile(r'(?is)([A-ZА-ЯЁ0-9"«][^,\n]{3,220}?),\s*ИНН\s*([0-9A-ZА-ЯЁ]{8,14})(?:[^.\n]{0,40}?КПП\s*([0-9A-ZА-ЯЁ]{9,12}))?'),
    ]

    for pattern in patterns:
        for match in pattern.finditer(text):
            name = _extract_party_name(match.group(1), [r"(?is)(.+)"])
            inn = LLM._normalize_inn(match.group(2))
            kpp = None
            if len(match.groups()) >= 3:
                kpp = LLM._normalize_numeric_identifier(match.group(3), expected_lengths=(9,))
            if not name or not inn:
                continue
            key = (name, inn)
            if key in seen:
                continue
            seen.add(key)
            pairs.append({"name": name, "inn": inn, "kpp": kpp, "span": match.span()})
            if len(pairs) >= 4:
                return pairs

    return pairs


def deduplicate_line_items(
    line_items: list[LineItem],
    *,
    subtotal: float | None,
    total: float | None,
) -> list[LineItem]:
    if len(line_items) < 2:
        return line_items

    seen: set[tuple[Any, ...]] = set()
    unique: list[LineItem] = []
    removed_duplicates = False

    for item in line_items:
        key = (
            (item.description or "").strip().lower(),
            item.quantity,
            (item.unit or "").strip().lower() if item.unit else None,
            item.unit_price,
            item.line_total,
            item.tax_rate,
        )
        if key in seen:
            removed_duplicates = True
            continue
        seen.add(key)
        unique.append(item)

    if not removed_duplicates:
        return line_items

    targets = [value for value in (subtotal, total) if value is not None]
    if not targets:
        return line_items

    current_sum = sum(item.line_total or 0 for item in line_items)
    unique_sum = sum(item.line_total or 0 for item in unique)
    current_gap = min(abs(money(current_sum) - money(target)) for target in targets)
    unique_gap = min(abs(money(unique_sum) - money(target)) for target in targets)
    return unique if unique_gap < current_gap else line_items


def reconcile_party_fields_from_raw_text(document: ExtractedDocument, raw_text: str) -> None:
    party_pairs = _extract_party_pairs(raw_text)
    if not party_pairs:
        return

    supplier = party_pairs[0]
    if not document.supplier_name:
        document.supplier_name = supplier["name"]
    if not document.supplier_inn:
        document.supplier_inn = supplier["inn"]
    if not document.supplier_kpp and supplier.get("kpp"):
        document.supplier_kpp = supplier["kpp"]

    if len(party_pairs) > 1:
        buyer = party_pairs[1]
        if not document.buyer_name:
            document.buyer_name = buyer["name"]
        if not document.buyer_inn:
            document.buyer_inn = buyer["inn"]
        if not document.buyer_kpp and buyer.get("kpp"):
            document.buyer_kpp = buyer["kpp"]

    if (
        document.supplier_name
        and document.buyer_name
        and _normalize_party_name_for_compare(document.supplier_name) == _normalize_party_name_for_compare(document.buyer_name)
    ):
        distinct_pairs: list[dict[str, Any]] = []
        seen_names: set[str] = set()
        for pair in party_pairs:
            normalized_name = _normalize_party_name_for_compare(pair["name"])
            if normalized_name in seen_names:
                continue
            seen_names.add(normalized_name)
            distinct_pairs.append(pair)
            if len(distinct_pairs) >= 2:
                break

        if len(distinct_pairs) >= 2:
            supplier_pair, buyer_pair = distinct_pairs[:2]
            document.supplier_name = supplier_pair["name"]
            document.supplier_inn = supplier_pair["inn"]
            if supplier_pair.get("kpp"):
                document.supplier_kpp = supplier_pair["kpp"]
            document.buyer_name = buyer_pair["name"]
            document.buyer_inn = buyer_pair["inn"]
            if buyer_pair.get("kpp"):
                document.buyer_kpp = buyer_pair["kpp"]


def enrich_from_raw_text(document: dict[str, Any], raw_text: str) -> None:
    repaired_raw_text = LLM._repair_text(raw_text)
    if not is_meaningful_text(repaired_raw_text):
        return

    head = normalize_ocr_source_text(repaired_raw_text[:12000])
    title_region = head[:2000].lower()

    if "платежное поручение" in title_region or "платёжное поручение" in title_region:
        document["document_type"] = "other"
    elif document.get("document_type") in {None, "", "other"}:
        if "упд" in title_region or "универсальный передаточный документ" in title_region:
            document["document_type"] = "upd"
        elif "государственный контракт" in title_region or "договор" in title_region or "контракт" in title_region:
            document["document_type"] = "contract"
        elif "акт" in title_region:
            document["document_type"] = "act"
        elif "счет" in title_region or "счёт" in title_region:
            document["document_type"] = "invoice"

    party_pairs = _extract_party_pairs(head)
    if party_pairs:
        if not document.get("supplier_name"):
            document["supplier_name"] = party_pairs[0]["name"]
        if not document.get("supplier_inn"):
            document["supplier_inn"] = party_pairs[0]["inn"]
        if not document.get("supplier_kpp") and party_pairs[0].get("kpp"):
            document["supplier_kpp"] = party_pairs[0]["kpp"]
        if len(party_pairs) > 1:
            if not document.get("buyer_name"):
                document["buyer_name"] = party_pairs[1]["name"]
            if not document.get("buyer_inn"):
                document["buyer_inn"] = party_pairs[1]["inn"]
            if not document.get("buyer_kpp") and party_pairs[1].get("kpp"):
                document["buyer_kpp"] = party_pairs[1]["kpp"]

    if not document.get("contract_number"):
        contract_number = _extract_best_identifier(
            head,
            [
                r"(?is)(?:основание\s*:\s*)?(?:государственный\s+контракт|контракт|договор)[^\n]{0,120}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
                r"(?is)(?:основание\s*:\s*)?(?:госконтракт|гк)[^\n]{0,40}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            ],
        )
        if contract_number:
            document["contract_number"] = contract_number

    if not document.get("contract_date"):
        contract_date = _extract_first_group(
            head,
            [
                r"(?is)(?:государственный\s+контракт|контракт|договор)[^\n]{0,120}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                r"(?is)(?:государственный\s+контракт|контракт|договор)[^\n]{0,120}?от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
            ],
        )
        if contract_date:
            document["contract_date"] = LLM._normalize_date(contract_date)

    if not document.get("invoice_number"):
        invoice_number = _extract_best_identifier(
            head,
            [
                r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,80}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
                r"(?im)^№\s*([A-ZА-Я0-9\-/]+)",
            ],
        )
        if invoice_number:
            document["invoice_number"] = invoice_number

    if not document.get("invoice_date"):
        invoice_date = _extract_first_group(
            head,
            [
                r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
                r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
            ],
        )
        if invoice_date:
            document["invoice_date"] = LLM._normalize_date(invoice_date)

    if not document.get("supplier_name"):
        supplier_name = _extract_party_name(
            head,
            [
                r"(?im)^(?:исполнитель|поставщик)\s*[:\-]\s*(.+)$",
                r'(?is)([A-ZА-ЯЁ0-9"«][^,\n]{3,220}?),\s*инн\s*[0-9A-ZА-ЯЁ]+',
                r'(?is)(.+?),\s*именуем\w*\s+в\s+дальнейшем\s+[«"]Исполнитель[»"]',
            ],
        )
        if supplier_name:
            document["supplier_name"] = supplier_name

    if not document.get("buyer_name"):
        buyer_name = _extract_party_name(
            head,
            [
                r"(?im)^(?:заказчик|покупатель)\s*[:\-]\s*(.+)$",
                r'(?is)(?:заказчик[:\s]+)?([A-ZА-ЯЁ0-9"«][^,\n]{3,220}?),\s*инн\s*[0-9A-ZА-ЯЁ]+',
                r'(?is)(.+?),\s*именуем\w*\s+в\s+дальнейшем\s+[«"]Заказчик[»"]',
            ],
        )
        if buyer_name:
            document["buyer_name"] = buyer_name

    if not document.get("supplier_inn"):
        supplier_inn = _extract_first_group(head, [r"(?is)(?:исполнитель|поставщик)?[^.\n]{0,120}?инн\s*([0-9A-ZА-ЯЁ]{8,14})"])
        if supplier_inn:
            document["supplier_inn"] = LLM._normalize_inn(supplier_inn)
    if not document.get("supplier_kpp"):
        supplier_kpp = _extract_first_group(head, [r"(?is)(?:исполнитель|поставщик)?[^.\n]{0,180}?кпп\s*([0-9A-ZА-ЯЁ]{9,12})"])
        if supplier_kpp:
            document["supplier_kpp"] = LLM._normalize_numeric_identifier(supplier_kpp, expected_lengths=(9,))

    if not document.get("buyer_inn"):
        buyer_inn = _extract_first_group(head, [r"(?is)(?:заказчик|покупатель)?[^.\n]{0,160}?инн\s*([0-9A-ZА-ЯЁ]{8,14})"])
        if buyer_inn:
            document["buyer_inn"] = LLM._normalize_inn(buyer_inn)
    if not document.get("buyer_kpp"):
        buyer_kpp = _extract_first_group(head, [r"(?is)(?:заказчик|покупатель)?[^.\n]{0,220}?кпп\s*([0-9A-ZА-ЯЁ]{9,12})"])
        if buyer_kpp:
            document["buyer_kpp"] = LLM._normalize_numeric_identifier(buyer_kpp, expected_lengths=(9,))

    if document.get("total") is None:
        total = _extract_amount(
            head,
            [
                r"(?is)(?:итого|всего\s+оказано\s+услуг[^\n]{0,40}на\s+сумму|цена\s+контракта\s+составляет)[^\d]{0,24}(\d[\d\s.,]*)",
            ],
        )
        if total is not None:
            document["total"] = total


def repair_document_consistency(document: ExtractedDocument, raw_text: str) -> None:
    normalized_raw_text = normalize_ocr_source_text(raw_text)

    if document.currency:
        document.currency = document.currency.upper()

    if document.contract_number:
        document.contract_number = re.sub(r"(?<=-|/|№)3(?=[КK])", "З", document.contract_number)
        document.contract_number = LLM._normalize_identifier(document.contract_number)
    if document.invoice_number:
        document.invoice_number = LLM._normalize_identifier(document.invoice_number)
    if document.supplier_inn:
        document.supplier_inn = LLM._normalize_inn(document.supplier_inn)
    if document.buyer_inn:
        document.buyer_inn = LLM._normalize_inn(document.buyer_inn)
    if document.supplier_kpp:
        document.supplier_kpp = LLM._normalize_numeric_identifier(document.supplier_kpp, expected_lengths=(9,))
    if document.buyer_kpp:
        document.buyer_kpp = LLM._normalize_numeric_identifier(document.buyer_kpp, expected_lengths=(9,))

    document.line_items = deduplicate_line_items(document.line_items, subtotal=document.subtotal, total=document.total)
    reconcile_party_fields_from_raw_text(document, normalized_raw_text)

    best_contract_number = _extract_best_identifier(
        normalized_raw_text[:6000],
        [
            r"(?is)(?:основание\s*:\s*)?(?:государственный\s+контракт|контракт|договор)[^\n]{0,140}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            r"(?is)(?:основание\s*:\s*)?(?:госконтракт|гк)[^\n]{0,40}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
        ],
    )
    if best_contract_number and _identifier_quality(best_contract_number) > _identifier_quality(document.contract_number):
        document.contract_number = best_contract_number

    title_number = _extract_best_identifier(
        normalized_raw_text[:3000],
        [
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,80}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            r"(?im)^№\s*([A-ZА-Я0-9\-/]+)",
        ],
    )
    title_date = _extract_first_group(
        normalized_raw_text[:3000],
        [
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?\s+от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{4})",
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?\s+от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
        ],
    )
    if (
        title_number
        and document.document_type in {"act", "invoice", "upd", "other"}
        and _identifier_quality(title_number) > _identifier_quality(document.invoice_number)
    ):
        document.invoice_number = title_number
    if title_date and document.document_type in {"act", "invoice", "upd", "other"}:
        normalized_title_date = LLM._normalize_date(title_date)
        if normalized_title_date:
            document.invoice_date = date.fromisoformat(normalized_title_date)

    has_structured_line_totals = any(item.line_total is not None for item in document.line_items)
    if document.document_type == "act" and document.contract_number and not document.invoice_number and not has_structured_line_totals:
        document.document_type = "contract"

    if len(document.line_items) == 1:
        item = document.line_items[0]
        if item.quantity is None and item.unit_price is not None and item.line_total is not None:
            if abs(money(item.unit_price) - money(item.line_total)) <= Decimal("0.01"):
                item.quantity = 1.0

        if item.quantity is not None and item.unit_price is not None and item.line_total is not None:
            line_total = money(item.line_total)
            unit_price = money(item.unit_price)
            if (
                item.quantity > 1
                and abs(unit_price - line_total) <= Decimal("0.01")
                and document.total is not None
                and abs(money(document.total) - line_total) <= Decimal("0.01")
            ):
                item.quantity = 1.0
            if item.quantity > 1000 and abs(unit_price - line_total) <= Decimal("0.01"):
                count_hint = _extract_amount(normalized_raw_text, [r"(?is)всего\s+оказано\s+услуг\s+(\d+)"])
                if count_hint and count_hint <= 100:
                    item.quantity = count_hint
                elif item.unit in {None, "шт", "усл. ед.", "ед"}:
                    item.quantity = 1.0

        if document.subtotal is None and item.line_total is not None:
            document.subtotal = item.line_total

    if document.document_type == "other" and not document.line_items and document.total is not None:
        payment_purpose = _extract_payment_purpose(normalized_raw_text)
        document.line_items = [
            LineItem(
                description=payment_purpose or "Платеж",
                quantity=1.0,
                unit="шт",
                unit_price=document.total,
                line_total=document.total,
                tax_rate=document.tax_rate,
            )
        ]
        if document.subtotal is None:
            document.subtotal = document.total

    lowered_raw = normalized_raw_text.lower()
    if "без налога" in lowered_raw or "ндс не облагается" in lowered_raw or "без ндс" in lowered_raw:
        if document.total is not None and document.subtotal is None:
            document.subtotal = document.total
        if document.tax is None:
            document.tax = 0.0
        if document.tax_rate is None:
            document.tax_rate = 0.0

    if document.subtotal is None and document.line_items:
        known_totals = [item.line_total for item in document.line_items if item.line_total is not None]
        if known_totals and len(known_totals) == len(document.line_items):
            document.subtotal = float(sum(known_totals))

    if document.total is None and document.subtotal is not None and document.tax is not None:
        document.total = float(money(document.subtotal) + money(document.tax))


def normalize_ocr_source_text(text: str) -> str:
    normalized = LLM._repair_text(text)
    normalized = re.sub(
        r"(?i)(?<!\w)(?:мй|йа|йо|ио|n[oо0]?|no)\s*(?=[A-ZА-Я0-9])",
        "№ ",
        normalized,
    )
    normalized = re.sub(
        r"(?<=\b)(\d)\s+(\d)(?=\s+[А-Яа-яЁё]+\s+\d{4})",
        lambda match: f"{match.group(1)}{match.group(2)}",
        normalized,
    )
    normalized = re.sub(r"[ \t\r\f\v]+", " ", normalized)
    normalized = re.sub(r" *\n+ *", "\n", normalized)
    return normalized


def _extract_party_pairs(text: str) -> list[dict[str, Any]]:
    pairs: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    normalized_text = normalize_ocr_source_text(text)
    patterns = [
        re.compile(
            r'(?is)([A-ZА-ЯЁ0-9"«][^,\n]{3,220}(?:\n[^,\n]{2,220}){0,2}?),\s*ИНН/КПП\s*([0-9A-ZА-ЯЁ]{10,12})\s*/\s*([0-9A-ZА-ЯЁ]{9,12})'
        ),
        re.compile(
            r'(?is)([A-ZА-ЯЁ0-9"«][^,\n]{3,220}(?:\n[^,\n]{2,220}){0,2}?),\s*ИНН\s*([0-9A-ZА-ЯЁ]{8,14})(?:[^.\n]{0,80}?КПП\s*([0-9A-ZА-ЯЁ]{9,12}))?'
        ),
    ]

    for pattern in patterns:
        for match in pattern.finditer(normalized_text):
            name = _extract_party_name(re.sub(r"\s*\n\s*", " ", match.group(1)), [r"(?is)(.+)"])
            if not name:
                continue
            name = re.sub(
                r"^(?:Заказчик|Покупатель|Исполнитель|Поставщик)\s*:\s*",
                "",
                name,
                flags=re.IGNORECASE,
            ).strip(" ,;.")
            name = re.sub(
                r"^(?:Акт|Счет|Счёт|УПД|Платежное поручение|Платёжное поручение)[^\n]{0,120}?от\s+(?:\d{1,2}[./-]\d{1,2}[./-]\d{2,4}|\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4}\s*г?\.?)\s+",
                "",
                name,
                flags=re.IGNORECASE,
            ).strip(" ,;.")
            org_start = re.search(
                r"(Управление\b.*|ООО\b.*|АО\b.*|АНО\b.*|ИП\b.*|ПАО\b.*|ФКУ\b.*|ФГБУ\b.*|ГБУ\b.*|МБУ\b.*|УФК\b.*|Министерство\b.*)",
                name,
            )
            if org_start and org_start.start() > 0:
                name = org_start.group(1).strip(" ,;.")
            inn = LLM._normalize_inn(match.group(2))
            kpp = None
            if len(match.groups()) >= 3:
                kpp = LLM._normalize_numeric_identifier(match.group(3), expected_lengths=(9,))
            if not inn:
                continue
            key = (name, inn)
            if key in seen:
                continue
            seen.add(key)
            pairs.append({"name": name, "inn": inn, "kpp": kpp, "span": match.span()})
            if len(pairs) >= 4:
                return pairs

    return pairs


def _is_payment_order_document(text: str) -> bool:
    lowered = normalize_ocr_source_text(text).lower()
    return "платежное поручение" in lowered or "платёжное поручение" in lowered


def _infer_document_type_from_title(text: str) -> str | None:
    title_region = normalize_ocr_source_text(text)[:2000]
    title_lines = [line.strip().lower() for line in title_region.splitlines() if line.strip()]
    title_head = "\n".join(title_lines[:3])
    if "платежное поручение" in title_head or "платёжное поручение" in title_head:
        return "other"
    if "декларация" in title_region.lower():
        return "certificate"
    if re.search(r"(?im)\bупд\b", title_head) or "универсальный передаточный документ" in title_head:
        return "upd"
    if "акт" in title_head:
        return "act"
    if "счет" in title_head or "счёт" in title_head:
        return "invoice"
    if re.search(r"(?im)^(?:государственный контракт|договор|контракт)\b", title_head):
        return "contract"
    return None


def _is_payment_service_line(line: str) -> bool:
    lowered = line.lower()
    return any(
        token in lowered
        for token in ("л/с", "срок плат", "наз.пл", "очер.", "очер ", "рез. поле", "код ")
    ) or lowered in {"оп.", "плат.", "оп", "плат"}


def _extract_payment_order_party(text: str, label: str) -> dict[str, str | None]:
    lines = [line.strip() for line in normalize_ocr_source_text(text).splitlines() if line.strip()]
    target = label.lower()
    for index, line in enumerate(lines):
        if not line.lower().startswith(target):
            continue

        block: list[str] = []
        cursor = index - 1
        while cursor >= 0 and len(block) < 8:
            current = lines[cursor]
            block.insert(0, current)
            if "ИНН" in current and ("КПП" in current or "Сч." in current):
                break
            cursor -= 1

        if not block:
            continue

        joined = "\n".join(block)
        name_lines: list[str] = []
        for current in block:
            if "ИНН" in current or "Сч." in current:
                continue
            cleaned_line = re.sub(r"\s+л/с.*$", "", current, flags=re.IGNORECASE).strip()
            if not cleaned_line:
                continue
            if _is_payment_service_line(cleaned_line):
                continue
            name_lines.append(cleaned_line)
        name = " ".join(name_lines).strip(" ,;.")
        inn = _extract_first_group(joined, [r"ИНН\s*([0-9A-ZА-ЯЁ]{10,12})"])
        kpp = _extract_first_group(joined, [r"КПП\s*([0-9A-ZА-ЯЁ]{9,12})"])
        account = _extract_first_group(joined, [r"Сч\.\s*№\s*([0-9A-ZА-ЯЁ]{18,24})"])

        return {
            "name": name or None,
            "inn": LLM._normalize_inn(inn) if inn else None,
            "kpp": LLM._normalize_numeric_identifier(kpp, expected_lengths=(9,)) if kpp else None,
            "account": LLM._normalize_numeric_identifier(account, expected_lengths=(20,)) if account else None,
        }

    return {"name": None, "inn": None, "kpp": None, "account": None}


def _extract_payment_order_bank(text: str, label: str) -> dict[str, str | None]:
    lines = [line.strip() for line in normalize_ocr_source_text(text).splitlines() if line.strip()]
    target = label.lower()
    for index, line in enumerate(lines):
        if not line.lower().startswith(target):
            continue

        block = [lines[cursor] for cursor in range(max(0, index - 3), index)]
        joined = "\n".join(block)
        bik = _extract_first_group(joined, [r"БИК(?:\s+ТОФК)?\s*([0-9A-ZА-ЯЁ]{9,12})"])
        bank_name = " ".join(
            current
            for current in block
            if "Сч." not in current
            and current.lower() not in {"плательщик", "получатель", "банк плательщика", "банк получателя"}
        ).strip()
        bank_name = re.sub(r"\s*БИК(?:\s+ТОФК)?\s*[0-9A-ZА-ЯЁ]{9,12}", "", bank_name).strip(" ,;.")

        return {
            "bank": bank_name or None,
            "bik": LLM._normalize_numeric_identifier(bik, expected_lengths=(9,)) if bik else None,
        }

    return {"bank": None, "bik": None}


def _extract_payment_order_total(text: str) -> float | None:
    normalized = normalize_ocr_source_text(text)
    return _extract_amount(
        normalized,
        [
            r"(?im)^ИНН\s+[0-9A-ZА-ЯЁ]{10,12}\s+КПП\s+[0-9A-ZА-ЯЁ]{9,12}\s+Сумма\s*([0-9A-ZА-ЯЁ\s.,-]{4,32})$",
            r"(?im)\bСумма\s*[:\-]?\s*([0-9A-ZА-ЯЁ\s.,-]{4,32})$",
            r"(?im)\bСумма\s+([0-9A-ZА-ЯЁ\s.,-]{4,32})\b",
        ],
    )


def _extract_payment_order_fields(text: str) -> dict[str, Any]:
    if not _is_payment_order_document(text):
        return {}

    payer = _extract_payment_order_party(text, "Плательщик")
    recipient = _extract_payment_order_party(text, "Получатель")
    payer_bank = _extract_payment_order_bank(text, "Банк плательщика")
    recipient_bank = _extract_payment_order_bank(text, "Банк получателя")
    total = _extract_payment_order_total(text)

    fields: dict[str, Any] = {}
    payer_name = payer.get("name")
    recipient_name = recipient.get("name")

    if _is_supplier_party_name(recipient_name) and _is_state_party_name(payer_name):
        mapping = (("buyer", payer, payer_bank), ("supplier", recipient, recipient_bank))
    elif _is_supplier_party_name(payer_name) and _is_state_party_name(recipient_name):
        mapping = (("supplier", payer, payer_bank), ("buyer", recipient, recipient_bank))
    elif _is_supplier_party_name(recipient_name) and not _is_supplier_party_name(payer_name):
        mapping = (("buyer", payer, payer_bank), ("supplier", recipient, recipient_bank))
    else:
        mapping = (("supplier", payer, payer_bank), ("buyer", recipient, recipient_bank))

    for prefix, party, bank in mapping:
        if party.get("name"):
            fields[f"{prefix}_name"] = party["name"]
        if party.get("inn"):
            fields[f"{prefix}_inn"] = party["inn"]
        if party.get("kpp"):
            fields[f"{prefix}_kpp"] = party["kpp"]
        if party.get("account"):
            fields[f"{prefix}_account"] = party["account"]
        if bank.get("bank"):
            fields[f"{prefix}_bank"] = bank["bank"]
        if bank.get("bik"):
            fields[f"{prefix}_bik"] = bank["bik"]

    if total is not None:
        fields["total"] = total
        fields["subtotal"] = total
        fields.setdefault("tax", 0.0)
        fields.setdefault("tax_rate", 0.0)

    return fields


def _extract_declaration_supplier_name(text: str) -> str | None:
    for pattern in [
        r'(?is)(ООО\s+[«"][^"\n]+[»"])',
        r'(?is)(Общество\s+с\s+ограниченной\s+ответственностью\s+[«"][^"\n]+[»"])',
        r'(?is)Директор\s+(ООО\s+[«"][^"\n]+[»"])',
    ]:
        value = _extract_first_group(text, [pattern])
        if value:
            return _extract_party_name(value, [r"(?is)(.+)"])
    return None


def enrich_from_raw_text(document: dict[str, Any], raw_text: str) -> None:
    repaired_raw_text = normalize_ocr_source_text(raw_text)
    if not is_meaningful_text(repaired_raw_text):
        return

    head = repaired_raw_text[:12000]
    inferred_type = _infer_document_type_from_title(head)
    if inferred_type and (document.get("document_type") in {None, "", "other"} or inferred_type == "other"):
        document["document_type"] = inferred_type
    if inferred_type == "certificate":
        document["document_type"] = inferred_type

    payment_fields = _extract_payment_order_fields(head)
    for field, value in payment_fields.items():
        if field in PAYMENT_ROLE_FIELDS or document.get(field) in (None, "", 0, 0.0):
            document[field] = value

    if document.get("document_type") == "certificate":
        declaration_supplier_name = _extract_declaration_supplier_name(head)
        if declaration_supplier_name:
            document["supplier_name"] = declaration_supplier_name

    party_pairs = _extract_party_pairs(head)
    if party_pairs:
        if not document.get("supplier_name"):
            document["supplier_name"] = party_pairs[0]["name"]
        if not document.get("supplier_inn"):
            document["supplier_inn"] = party_pairs[0]["inn"]
        if not document.get("supplier_kpp") and party_pairs[0].get("kpp"):
            document["supplier_kpp"] = party_pairs[0]["kpp"]
        if len(party_pairs) > 1:
            if not document.get("buyer_name"):
                document["buyer_name"] = party_pairs[1]["name"]
            if not document.get("buyer_inn"):
                document["buyer_inn"] = party_pairs[1]["inn"]
            if not document.get("buyer_kpp") and party_pairs[1].get("kpp"):
                document["buyer_kpp"] = party_pairs[1]["kpp"]

    if not document.get("contract_number"):
        contract_number = _extract_best_identifier(
            head,
            [
                r"(?is)(?:основание\s*:\s*)?(?:государственный\s+контракт|контракт|договор)[^\n]{0,140}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
                r"(?is)(?:основание\s*:\s*)?(?:госконтракт|гк)[^\n]{0,60}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            ],
        )
        if contract_number:
            document["contract_number"] = contract_number

    if not document.get("contract_date"):
        contract_date = _extract_first_group(
            head,
            [
                r"(?is)(?:государственный\s+контракт|контракт|договор)[^\n]{0,140}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
                r"(?is)(?:госконтракт|гк)[^\n]{0,80}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
                r"(?is)(?:государственный\s+контракт|контракт|договор)[^\n]{0,140}?от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
            ],
        )
        if contract_date:
            document["contract_date"] = LLM._normalize_date(contract_date)

    if not document.get("invoice_number"):
        invoice_number = _extract_best_identifier(
            head,
            [
                r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,80}?(?:№\s*)?([A-ZА-Я0-9][A-ZА-Я0-9\-/]*\d[A-ZА-Я0-9\-/]*)",
                r"(?im)^№\s*([A-ZА-Я0-9][A-ZА-Я0-9\-/]*\d[A-ZА-Я0-9\-/]*)",
            ],
        )
        if invoice_number:
            document["invoice_number"] = invoice_number

    if not document.get("invoice_date"):
        invoice_date = _extract_first_group(
            head,
            [
                r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
                r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
            ],
        )
        if invoice_date:
            document["invoice_date"] = LLM._normalize_date(invoice_date)

    if not document.get("total"):
        total = _extract_amount(
            head,
            [
                r"(?is)(?:итого|всего\s+оказано\s+услуг[^\n]{0,40}на\s+сумму|цена\s+контракта\s+составляет)[^\d]{0,24}(\d[\d\s.,-]*)",
            ],
        )
        if total is not None:
            document["total"] = total
            if document.get("subtotal") is None:
                document["subtotal"] = total


def repair_document_consistency(document: ExtractedDocument, raw_text: str) -> None:
    normalized_raw_text = normalize_ocr_source_text(raw_text)

    inferred_type = _infer_document_type_from_title(normalized_raw_text)
    if inferred_type and (document.document_type in {"other", "invoice"} or inferred_type in {"contract", "act", "upd", "other"}):
        document.document_type = inferred_type
    if inferred_type == "certificate":
        document.document_type = inferred_type

    if document.currency:
        document.currency = document.currency.upper()

    if document.contract_number:
        document.contract_number = re.sub(r"(?<=-|/|№)3(?=[КK])", "З", document.contract_number)
        document.contract_number = LLM._normalize_identifier(document.contract_number)
    if document.invoice_number:
        document.invoice_number = LLM._normalize_identifier(document.invoice_number)
    if document.supplier_inn:
        document.supplier_inn = LLM._normalize_inn(document.supplier_inn)
    if document.buyer_inn:
        document.buyer_inn = LLM._normalize_inn(document.buyer_inn)
    if document.supplier_kpp:
        document.supplier_kpp = LLM._normalize_numeric_identifier(document.supplier_kpp, expected_lengths=(9,))
    if document.buyer_kpp:
        document.buyer_kpp = LLM._normalize_numeric_identifier(document.buyer_kpp, expected_lengths=(9,))
    if document.supplier_account:
        document.supplier_account = LLM._normalize_numeric_identifier(document.supplier_account, expected_lengths=(20,))
    if document.buyer_account:
        document.buyer_account = LLM._normalize_numeric_identifier(document.buyer_account, expected_lengths=(20,))
    if document.supplier_bik:
        document.supplier_bik = LLM._normalize_numeric_identifier(document.supplier_bik, expected_lengths=(9,))
    if document.buyer_bik:
        document.buyer_bik = LLM._normalize_numeric_identifier(document.buyer_bik, expected_lengths=(9,))
    document.supplier_name = _cleanup_party_name(document.supplier_name)
    document.buyer_name = _cleanup_party_name(document.buyer_name)

    payment_fields = _extract_payment_order_fields(normalized_raw_text)
    for field, value in payment_fields.items():
        current = getattr(document, field, None)
        if field in PAYMENT_ROLE_FIELDS or current in (None, "", 0, 0.0):
            setattr(document, field, value)

    document.line_items = deduplicate_line_items(document.line_items, subtotal=document.subtotal, total=document.total)
    reconcile_party_fields_from_raw_text(document, normalized_raw_text)
    document.supplier_name = _cleanup_party_name(document.supplier_name)
    document.buyer_name = _cleanup_party_name(document.buyer_name)
    _clear_few_shot_placeholders(document, normalized_raw_text)

    best_contract_number = _extract_best_identifier(
        normalized_raw_text[:6000],
        [
            r"(?is)(?:основание\s*:\s*)?(?:государственный\s+контракт|контракт|договор)[^\n]{0,140}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
            r"(?is)(?:основание\s*:\s*)?(?:госконтракт|гк)[^\n]{0,60}?(?:№\s*)?([A-ZА-Я0-9\-/]+)",
        ],
    )
    if best_contract_number and _identifier_quality(best_contract_number) > _identifier_quality(document.contract_number):
        document.contract_number = best_contract_number

    title_number = _extract_best_identifier(
        normalized_raw_text[:3000],
        [
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,80}?(?:№\s*)?([A-ZА-Я0-9][A-ZА-Я0-9\-/]*\d[A-ZА-Я0-9\-/]*)",
            r"(?im)^№\s*([A-ZА-Я0-9][A-ZА-Я0-9\-/]*\d[A-ZА-Я0-9\-/]*)",
        ],
    )
    title_date = _extract_first_group(
        normalized_raw_text[:3000],
        [
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?\s+от\s+(\d{1,2}[./-]\d{1,2}[./-]\d{2,4})",
            r"(?im)^(?:акт|счет|счёт|упд|платежное поручение|платёжное поручение)[^\n]{0,120}?\s+от\s+(\d{1,2}\s+[А-Яа-яЁё]+\s+\d{4})",
        ],
    )
    if (
        title_number
        and document.document_type in {"act", "invoice", "upd", "other"}
        and _identifier_quality(title_number) > _identifier_quality(document.invoice_number)
    ):
        document.invoice_number = title_number
    if title_date and document.document_type in {"act", "invoice", "upd", "other"}:
        normalized_title_date = LLM._normalize_date(title_date)
        if normalized_title_date:
            document.invoice_date = date.fromisoformat(normalized_title_date)

    has_structured_line_totals = any(item.line_total is not None for item in document.line_items)
    if document.document_type == "act" and document.contract_number and not document.invoice_number and not has_structured_line_totals:
        document.document_type = "contract"

    if _is_payment_order_document(normalized_raw_text):
        payment_total = _extract_payment_order_total(normalized_raw_text)
        if payment_total is not None and (document.total is None or abs(document.total) < 0.01):
            document.total = payment_total
        if payment_total is not None and (document.subtotal is None or abs(document.subtotal) < 0.01):
            document.subtotal = payment_total
        if payment_total is not None:
            if document.tax is None:
                document.tax = 0.0
            if document.tax_rate is None:
                document.tax_rate = 0.0

        payment_purpose = _extract_payment_purpose(normalized_raw_text)
        if not document.line_items:
            document.line_items = [
                LineItem(
                    description=payment_purpose or "Платеж",
                    quantity=1.0,
                    unit="шт",
                    unit_price=document.total,
                    line_total=document.total,
                    tax_rate=document.tax_rate,
                )
            ]
        elif len(document.line_items) == 1 and document.total is not None:
            item = document.line_items[0]
            if not item.description or item.description == "Распознанная позиция":
                item.description = payment_purpose or item.description or "Платеж"
            if item.quantity in (None, 0):
                item.quantity = 1.0
            if not item.unit:
                item.unit = "шт"
            if item.unit_price in (None, 0):
                item.unit_price = document.total
            if item.line_total in (None, 0):
                item.line_total = document.total

    known_totals = [item.line_total for item in document.line_items if item.line_total is not None]
    if (
        known_totals
        and document.total is not None
        and abs(money(sum(known_totals)) - money(document.total)) <= Decimal("0.01")
        and (document.tax is None or abs(document.tax) < 0.01)
    ):
        document.subtotal = document.total

    if _looks_like_contract_schedule(document):
        document.line_items = []

    if len(document.line_items) == 1:
        item = document.line_items[0]
        if item.quantity is None and item.unit_price is not None and item.line_total is not None:
            if abs(money(item.unit_price) - money(item.line_total)) <= Decimal("0.01"):
                item.quantity = 1.0

        if item.quantity is not None and item.unit_price is not None and item.line_total is not None:
            line_total = money(item.line_total)
            unit_price = money(item.unit_price)
            if (
                item.quantity > 1
                and abs(unit_price - line_total) <= Decimal("0.01")
                and document.total is not None
                and abs(money(document.total) - line_total) <= Decimal("0.01")
            ):
                item.quantity = 1.0
            if item.quantity > 1000 and abs(unit_price - line_total) <= Decimal("0.01"):
                count_hint = _extract_amount(normalized_raw_text, [r"(?is)всего\s+оказано\s+услуг\s+(\d+)"])
                if count_hint and count_hint <= 100:
                    item.quantity = count_hint
                elif item.unit in {None, "шт", "усл. ед.", "ед"}:
                    item.quantity = 1.0

        if document.subtotal is None and item.line_total is not None:
            document.subtotal = item.line_total

    lowered_raw = normalized_raw_text.lower()
    if "без налога" in lowered_raw or "ндс не облагается" in lowered_raw or "без ндс" in lowered_raw:
        if document.total is not None and document.subtotal is None:
            document.subtotal = document.total
        if document.tax is None:
            document.tax = 0.0
        if document.tax_rate is None:
            document.tax_rate = 0.0

    if document.subtotal is None and document.line_items:
        known_totals = [item.line_total for item in document.line_items if item.line_total is not None]
        if known_totals and len(known_totals) == len(document.line_items):
            document.subtotal = float(sum(known_totals))

    if document.total is None and document.subtotal is not None and document.tax is not None:
        document.total = float(money(document.subtotal) + money(document.tax))

    if document.document_type == "certificate":
        document.invoice_number = None
        document.invoice_date = None
        document.contract_number = None
        document.contract_date = None
        document.line_items = []
        document.subtotal = None
        document.tax = None
        document.tax_rate = None
        document.total = None
        declaration_supplier_name = _extract_declaration_supplier_name(normalized_raw_text)
        if declaration_supplier_name:
            document.supplier_name = declaration_supplier_name


def _format_required_value(value: Any) -> str:
    if value is None:
        return FIELD_NOT_FOUND
    if isinstance(value, str):
        cleaned = value.strip()
        return cleaned if cleaned else FIELD_NOT_FOUND
    if isinstance(value, date):
        return value.isoformat()
    if isinstance(value, (int, float, Decimal)):
        return f"{money(value):.2f}"
    return str(value)


def _required_value_map(document: ExtractedDocument) -> dict[str, Any]:
    document_number = document.contract_number if document.document_type == "contract" and document.contract_number else document.invoice_number or document.contract_number
    document_date = document.contract_date if document.document_type == "contract" and document.contract_date else document.invoice_date or document.contract_date
    return {
        "document.type": document.document_type,
        "document.number": document_number,
        "document.date": document_date,
        "supplier.name": document.supplier_name,
        "supplier.inn": document.supplier_inn,
        "supplier.kpp": document.supplier_kpp,
        "buyer.name": document.buyer_name,
        "buyer.inn": document.buyer_inn,
        "buyer.kpp": document.buyer_kpp,
        "finance.subtotal": document.subtotal,
        "finance.tax": document.tax,
        "finance.total": document.total,
    }


def _missing_required_fields(document: ExtractedDocument) -> list[str]:
    missing: list[str] = []
    for field, value in _required_value_map(document).items():
        if field.endswith(".kpp"):
            if not _is_valid_kpp(value):
                missing.append(field)
            continue
        if value is None:
            missing.append(field)
            continue
        if isinstance(value, str) and not value.strip():
            missing.append(field)
    return missing


def _collect_error_messages(validation_payload: dict[str, Any]) -> list[str]:
    messages: list[str] = []
    for check in validation_payload.get("math_conflicts", []):
        if not isinstance(check, dict):
            continue
        field = str(check.get("field") or "unknown")
        message = str(check.get("message") or f"expected {check.get('expected')}, got {check.get('actual')}")
        messages.append(f"{field}: {message}")

    runtime_error = validation_payload.get("runtime_error")
    if runtime_error:
        messages.append(str(runtime_error))
    return messages


def _collect_suspicion_reasons(
    document: ExtractedDocument,
    *,
    raw_text: str,
    missing_fields: list[str],
) -> list[str]:
    reasons: list[str] = []
    if not is_meaningful_text(raw_text):
        reasons.append("OCR не извлек достаточно текста")
    if document.requires_review:
        reasons.append("Найдены математические расхождения")
    if len(missing_fields) >= 4:
        reasons.append("Заполнено мало обязательных полей")
    if document.invoice_number and _is_suspicious_identifier(document.invoice_number):
        reasons.append("Номер документа выглядит сомнительно")
    if document.contract_number and _is_suspicious_identifier(document.contract_number):
        reasons.append("Номер контракта выглядит сомнительно")
    if (
        document.supplier_name
        and document.buyer_name
        and _normalize_party_name_for_compare(document.supplier_name) == _normalize_party_name_for_compare(document.buyer_name)
    ):
        reasons.append("Поставщик и покупатель совпали")
    if document.supplier_inn and not LLM._is_valid_inn(document.supplier_inn):
        reasons.append("ИНН поставщика не проходит контроль")
    if document.buyer_inn and not LLM._is_valid_inn(document.buyer_inn):
        reasons.append("ИНН покупателя не проходит контроль")
    return reasons


def _calculate_confidence_score(
    document: ExtractedDocument,
    *,
    raw_text: str,
    missing_fields: list[str],
    suspicious_reasons: list[str],
) -> float:
    total_required = len(_required_value_map(document))
    present_ratio = (total_required - len(missing_fields)) / max(total_required, 1)
    score = present_ratio
    if document.line_items:
        score += 0.05
    if is_meaningful_text(raw_text):
        score += 0.05
    score -= 0.07 * len(suspicious_reasons)
    return round(max(0.05, min(score, 0.99)), 2)


def annotate_output_metadata(
    document: ExtractedDocument,
    *,
    raw_text: str,
    status: str,
    validation_payload: dict[str, Any],
) -> None:
    missing_fields = _missing_required_fields(document)
    suspicious_reasons = _collect_suspicion_reasons(
        document,
        raw_text=raw_text,
        missing_fields=missing_fields,
    )
    confidence_score = _calculate_confidence_score(
        document,
        raw_text=raw_text,
        missing_fields=missing_fields,
        suspicious_reasons=suspicious_reasons,
    )
    document_number = document.contract_number if document.document_type == "contract" and document.contract_number else document.invoice_number or document.contract_number
    document_date = document.contract_date if document.document_type == "contract" and document.contract_date else document.invoice_date or document.contract_date
    document.minimum_required_fields = MinimumRequiredFields(
        document=MinimumDocumentFields(
            document_type=_format_required_value(document.document_type),
            document_number=_format_required_value(document_number),
            document_date=_format_required_value(document_date),
        ),
        supplier=MinimumPartyFields(
            name=_format_required_value(document.supplier_name),
            inn=_format_required_value(document.supplier_inn),
            kpp=_format_required_value(document.supplier_kpp if _is_valid_kpp(document.supplier_kpp) else None),
        ),
        buyer=MinimumPartyFields(
            name=_format_required_value(document.buyer_name),
            inn=_format_required_value(document.buyer_inn),
            kpp=_format_required_value(document.buyer_kpp if _is_valid_kpp(document.buyer_kpp) else None),
        ),
        finance=MinimumFinanceFields(
            subtotal=_format_required_value(document.subtotal),
            tax=_format_required_value(document.tax),
            total=_format_required_value(document.total),
        ),
    )
    document.service_metadata = ServiceMetadata(
        status=status,
        errors=_collect_error_messages(validation_payload),
        confidence_score=confidence_score,
        suspicious=bool(suspicious_reasons) or confidence_score < 0.75,
        suspicious_reasons=suspicious_reasons,
        missing_required_fields=missing_fields,
    )


def money(value: float | Decimal) -> Decimal:
    return Decimal(str(value)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)


def _json_dump(payload: dict[str, Any] | None) -> str | None:
    if payload is None:
        return None
    import json

    return json.dumps(payload, ensure_ascii=False)
