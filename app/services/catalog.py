from __future__ import annotations

import hashlib
import re
import shutil
from pathlib import Path

from app.config import Settings
from app.schemas import DocumentRecord
from app.services.storage import StorageManager


class DocumentCatalog:
    def __init__(self, settings: Settings, storage: StorageManager) -> None:
        self.settings = settings
        self.storage = storage

    def list_documents(self) -> list[DocumentRecord]:
        documents = [*self._scan_root(self.settings.dataset_dir, "dataset"), *self._scan_root(self.settings.uploads_dir, "upload")]
        documents.sort(key=lambda doc: (doc.source, doc.name.lower()))
        return documents

    def get_document(self, document_id: str) -> DocumentRecord | None:
        for document in self.list_documents():
            if document.id == document_id:
                return document
        return None

    def import_upload(self, source_path: Path, original_name: str) -> DocumentRecord:
        safe_name = re.sub(r"[^0-9A-Za-zА-Яа-я._ -]+", "_", original_name).strip() or "upload.pdf"
        if not safe_name.lower().endswith(".pdf"):
            safe_name = f"{safe_name}.pdf"

        token = hashlib.sha1(f"{safe_name}:{source_path.stat().st_size}".encode("utf-8")).hexdigest()[:12]
        target = self.settings.uploads_dir / f"{token}_{safe_name}"
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source_path, target)
        document = self._record_from_path(target, "upload")
        return document

    def _scan_root(self, root: Path, source: str) -> list[DocumentRecord]:
        if not root.exists():
            return []

        documents: list[DocumentRecord] = []
        for path in root.rglob("*"):
            if not path.is_file() or path.suffix.lower() != ".pdf":
                continue
            documents.append(self._record_from_path(path, source))
        return documents

    def _record_from_path(self, path: Path, source: str) -> DocumentRecord:
        relative_path = path.resolve().relative_to(self.settings.base_dir.resolve()).as_posix()
        digest = hashlib.sha1(f"{source}:{relative_path}".encode("utf-8")).hexdigest()[:16]
        document_id = f"{source}-{digest}"
        extraction = self.storage.read_json(self.storage.extraction_path(document_id))
        job = self.storage.read_json(self.storage.job_path(document_id))

        status = "idle"
        last_processed_at = None
        current_job_id = None

        if extraction:
            status = "ready"
            last_processed_at = extraction.get("processed_at") or extraction.get("updated_at")
        elif job:
            status = job.get("status", "idle")
            current_job_id = job.get("id")
            last_processed_at = job.get("updated_at")

        return DocumentRecord(
            id=document_id,
            name=path.name,
            path=str(path.resolve()),
            source=source,  # type: ignore[arg-type]
            size_bytes=path.stat().st_size,
            status=status,  # type: ignore[arg-type]
            last_processed_at=last_processed_at,
            current_job_id=current_job_id,
        )
