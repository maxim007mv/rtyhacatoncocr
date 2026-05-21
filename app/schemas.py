from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field


DocumentStatus = Literal[
    "idle",
    "queued",
    "preprocessing",
    "ocr",
    "structuring",
    "ready",
    "error",
]


class PageText(BaseModel):
    page_number: int
    text: str
    source: Literal["text-layer", "vision-ocr"]
    chars: int = 0
    image_path: str | None = None


class ProcessingStats(BaseModel):
    page_count: int = 0
    text_layer_pages: int = 0
    ocr_pages: int = 0
    total_seconds: float = 0.0
    ocr_seconds: float = 0.0
    structuring_seconds: float = 0.0
    resumed_from_cache: bool = False


class StructuredExtraction(BaseModel):
    document_type: str = ""
    title: str = ""
    supplier: str = ""
    buyer: str = ""
    people: list[str] = Field(default_factory=list)
    tax_ids: dict[str, list[str]] = Field(default_factory=dict)
    numbers: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    amounts: list[str] = Field(default_factory=list)
    summary: str = ""
    warnings: list[str] = Field(default_factory=list)
    raw_text: str = ""
    page_texts: list[PageText] = Field(default_factory=list)
    evidence_pages: list[int] = Field(default_factory=list)
    field_evidence: dict[str, list[int]] = Field(default_factory=dict)
    processing_stats: ProcessingStats = Field(default_factory=ProcessingStats)


class ProcessingJob(BaseModel):
    id: str
    document_id: str
    status: DocumentStatus
    current_page: int = 0
    total_pages: int = 0
    note: str = ""
    error: str | None = None
    started_at: str | None = None
    updated_at: str | None = None


class DocumentRecord(BaseModel):
    id: str
    name: str
    path: str
    source: Literal["dataset", "upload"]
    size_bytes: int
    page_count: int | None = None
    status: DocumentStatus = "idle"
    last_processed_at: str | None = None
    current_job_id: str | None = None


class DocumentDetail(BaseModel):
    document: DocumentRecord
    extraction: StructuredExtraction | None = None
    job: ProcessingJob | None = None


class ModelHealth(BaseModel):
    ollama_reachable: bool
    base_url: str
    available_models: list[str] = Field(default_factory=list)
    required_models: dict[str, bool] = Field(default_factory=dict)
    diagnostics: list[str] = Field(default_factory=list)


class ChatRequest(BaseModel):
    question: str


class ChatAnswer(BaseModel):
    answer: str
    evidence_pages: list[int] = Field(default_factory=list)
    confidence: float = 0.0
    used_visual_fallback: bool = False
    diagnostics: list[str] = Field(default_factory=list)


class ChunkExtraction(BaseModel):
    document_type: str = ""
    title: str = ""
    supplier: str = ""
    buyer: str = ""
    people: list[str] = Field(default_factory=list)
    tax_ids: dict[str, list[str]] = Field(default_factory=dict)
    numbers: list[str] = Field(default_factory=list)
    dates: list[str] = Field(default_factory=list)
    amounts: list[str] = Field(default_factory=list)
    summary: str = ""
    warnings: list[str] = Field(default_factory=list)
    evidence_pages: list[int] = Field(default_factory=list)
    field_evidence: dict[str, list[int]] = Field(default_factory=dict)


class ChatModelAnswer(BaseModel):
    answer: str = ""
    evidence_pages: list[int] = Field(default_factory=list)
    confidence: float = 0.0
    needs_visual_fallback: bool = False
    diagnostics: list[str] = Field(default_factory=list)


class BatchReportEntry(BaseModel):
    document_id: str
    name: str
    status: Literal["success", "error"]
    page_count: int = 0
    text_layer_pages: int = 0
    ocr_pages: int = 0
    total_seconds: float = 0.0
    error: str | None = None
    used_visual_chat_fallback: bool = False
    metadata: dict[str, Any] = Field(default_factory=dict)
