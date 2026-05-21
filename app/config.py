from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path


def _resolve_path(value: str | Path, base_dir: Path) -> Path:
    path = Path(value)
    if not path.is_absolute():
        path = (base_dir / path).resolve()
    return path


@dataclass(slots=True)
class Settings:
    base_dir: Path
    dataset_dir: Path
    storage_dir: Path
    uploads_dir: Path
    documents_dir: Path
    reports_dir: Path
    static_dir: Path
    prompts_dir: Path
    ollama_dir: Path
    index_file: Path
    ollama_base_url: str
    vision_model: str
    text_model: str
    num_ctx: int
    max_image_side: int
    max_image_pixels: int
    text_layer_min_chars: int
    chunk_max_chars: int
    chat_retrieval_pages: int
    chat_visual_fallback_pages: int
    ollama_keep_alive_busy: str
    ollama_keep_alive_idle: str
    ocr_timeout_sec: int
    text_timeout_sec: int
    batch_report_prefix: str
    max_upload_mb: int
    ocr_num_predict: int
    text_num_predict: int
    app_host: str
    app_port: int


def load_settings() -> Settings:
    base_dir = Path(__file__).resolve().parent.parent
    storage_dir = _resolve_path(os.getenv("STORAGE_DIR", base_dir / "storage"), base_dir)
    dataset_dir = _resolve_path(os.getenv("DATASET_DIR", base_dir / "dataset" / "raw"), base_dir)

    return Settings(
        base_dir=base_dir,
        dataset_dir=dataset_dir,
        storage_dir=storage_dir,
        uploads_dir=storage_dir / "uploads",
        documents_dir=storage_dir / "documents",
        reports_dir=storage_dir / "reports",
        static_dir=base_dir / "static",
        prompts_dir=base_dir / "prompts",
        ollama_dir=base_dir / "ollama",
        index_file=base_dir / "index.html",
        ollama_base_url=os.getenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434"),
        vision_model=os.getenv("VISION_MODEL", "qwen2-doc"),
        text_model=os.getenv("TEXT_MODEL", "qwen2-doc-text"),
        num_ctx=int(os.getenv("NUM_CTX", "16384")),
        max_image_side=int(os.getenv("MAX_IMAGE_SIDE", "1920")),
        max_image_pixels=int(os.getenv("MAX_IMAGE_PIXELS", str(1024 * 1024))),
        text_layer_min_chars=int(os.getenv("TEXT_LAYER_MIN_CHARS", "120")),
        chunk_max_chars=int(os.getenv("CHUNK_MAX_CHARS", "9000")),
        chat_retrieval_pages=int(os.getenv("CHAT_RETRIEVAL_PAGES", "4")),
        chat_visual_fallback_pages=int(os.getenv("CHAT_VISUAL_FALLBACK_PAGES", "2")),
        ollama_keep_alive_busy=os.getenv("OLLAMA_KEEP_ALIVE_BUSY", "10m"),
        ollama_keep_alive_idle=os.getenv("OLLAMA_KEEP_ALIVE_IDLE", "0"),
        ocr_timeout_sec=int(os.getenv("OCR_TIMEOUT_SEC", "180")),
        text_timeout_sec=int(os.getenv("TEXT_TIMEOUT_SEC", "120")),
        batch_report_prefix=os.getenv("BATCH_REPORT_PREFIX", "batch-report"),
        max_upload_mb=int(os.getenv("MAX_UPLOAD_MB", "50")),
        ocr_num_predict=int(os.getenv("OCR_NUM_PREDICT", "4096")),
        text_num_predict=int(os.getenv("TEXT_NUM_PREDICT", "2048")),
        app_host=os.getenv("APP_HOST", "127.0.0.1"),
        app_port=int(os.getenv("APP_PORT", "8000")),
    )
