from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from app.config import Settings


class StorageManager:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings
        self.ensure_dirs()

    def ensure_dirs(self) -> None:
        for path in (
            self.settings.storage_dir,
            self.settings.uploads_dir,
            self.settings.documents_dir,
            self.settings.reports_dir,
        ):
            path.mkdir(parents=True, exist_ok=True)

    def document_dir(self, document_id: str) -> Path:
        path = self.settings.documents_dir / document_id
        path.mkdir(parents=True, exist_ok=True)
        return path

    def pages_dir(self, document_id: str) -> Path:
        path = self.document_dir(document_id) / "pages"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def page_result_path(self, document_id: str, page_number: int) -> Path:
        return self.pages_dir(document_id) / f"page-{page_number:04d}.json"

    def page_image_path(self, document_id: str, page_number: int) -> Path:
        return self.pages_dir(document_id) / f"page-{page_number:04d}.png"

    def extraction_path(self, document_id: str) -> Path:
        return self.document_dir(document_id) / "extraction.json"

    def job_path(self, document_id: str) -> Path:
        return self.document_dir(document_id) / "job.json"

    def report_path(self, report_name: str) -> Path:
        return self.settings.reports_dir / report_name

    def read_json(self, path: Path) -> Any | None:
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    def write_json(self, path: Path, payload: Any) -> None:
        if isinstance(payload, BaseModel):
            data = payload.model_dump()
        else:
            data = payload
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(data, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )

    def delete_file(self, path: Path) -> None:
        if path.exists():
            path.unlink()

    def relative_to_base(self, path: Path) -> str:
        try:
            return path.resolve().relative_to(self.settings.base_dir.resolve()).as_posix()
        except ValueError:
            return path.resolve().as_posix()
