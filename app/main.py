from __future__ import annotations

import tempfile
from contextlib import asynccontextmanager
import inspect
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from starlette.routing import Router

from app.config import Settings, load_settings
from app.prompts import PromptLibrary
from app.schemas import ChatRequest, DocumentDetail, ProcessingJob
from app.services.catalog import DocumentCatalog
from app.services.ollama_client import OllamaClient
from app.services.processor import DocumentProcessor, JobManager
from app.services.storage import StorageManager


def _patch_starlette_router() -> None:
    signature = inspect.signature(Router.__init__)
    if "on_startup" in signature.parameters:
        return

    original_init = Router.__init__

    def compat_init(
        self,
        routes=None,
        redirect_slashes: bool = True,
        default=None,
        on_startup=None,
        on_shutdown=None,
        lifespan=None,
        *,
        middleware=None,
    ):
        return original_init(
            self,
            routes=routes,
            redirect_slashes=redirect_slashes,
            default=default,
            lifespan=lifespan,
            middleware=middleware,
        )

    Router.__init__ = compat_init  # type: ignore[assignment]


def create_app() -> FastAPI:
    _patch_starlette_router()
    settings = load_settings()
    storage = StorageManager(settings)
    prompts = PromptLibrary(settings.prompts_dir)
    catalog = DocumentCatalog(settings, storage)
    ollama = OllamaClient(settings)
    processor = DocumentProcessor(settings, storage, catalog, ollama, prompts)
    jobs = JobManager(storage, catalog, processor)

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        jobs.start()
        try:
            yield
        finally:
            await jobs.stop()
            await ollama.aclose()

    app = FastAPI(title="Local PDF Analyzer", lifespan=lifespan)
    app.state.settings = settings
    app.state.storage = storage
    app.state.prompts = prompts
    app.state.catalog = catalog
    app.state.ollama = ollama
    app.state.processor = processor
    app.state.jobs = jobs

    app.mount("/static", StaticFiles(directory=str(settings.static_dir)), name="static")

    @app.get("/")
    async def index() -> FileResponse:
        return FileResponse(settings.index_file)

    @app.get("/api/health/models")
    async def health_models():
        return await ollama.health()

    @app.get("/api/documents")
    async def list_documents():
        return catalog.list_documents()

    @app.get("/api/documents/{document_id}")
    async def get_document(document_id: str):
        document = catalog.get_document(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found")

        extraction = processor.load_extraction(document_id)
        job = jobs.get_document_job(document_id)
        return DocumentDetail(document=document, extraction=extraction, job=job)

    @app.get("/api/documents/{document_id}/file")
    async def get_document_file(document_id: str):
        document = catalog.get_document(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found")
        return FileResponse(document.path, filename=document.name, media_type="application/pdf")

    @app.post("/api/documents/upload")
    async def upload_document(file: UploadFile = File(...)):
        if not file.filename:
            raise HTTPException(status_code=400, detail="Filename is required")
        if not file.filename.lower().endswith(".pdf"):
            raise HTTPException(status_code=400, detail="Only PDF files are supported")

        suffix = Path(file.filename).suffix or ".pdf"
        temp_path: Path | None = None
        with tempfile.NamedTemporaryFile(delete=False, suffix=suffix) as temp_file:
            data = await file.read()
            if len(data) > settings.max_upload_mb * 1024 * 1024:
                Path(temp_file.name).unlink(missing_ok=True)
                raise HTTPException(status_code=413, detail="Upload exceeds configured limit")
            temp_file.write(data)
            temp_path = Path(temp_file.name)

        try:
            document = catalog.import_upload(temp_path, file.filename)
        finally:
            if temp_path is not None:
                temp_path.unlink(missing_ok=True)
        return document

    @app.post("/api/documents/{document_id}/process")
    async def process_document(document_id: str):
        document = catalog.get_document(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found")
        job = await jobs.enqueue(document_id)
        return job

    @app.get("/api/jobs/{job_id}")
    async def get_job(job_id: str):
        job = jobs.get_job(job_id)
        if job is None:
            raise HTTPException(status_code=404, detail="Job not found")
        return job

    @app.post("/api/documents/{document_id}/chat")
    async def document_chat(document_id: str, payload: ChatRequest):
        document = catalog.get_document(document_id)
        if document is None:
            raise HTTPException(status_code=404, detail="Document not found")
        try:
            return await processor.answer_question(document, payload.question)
        except RuntimeError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc

    @app.get("/api/config")
    async def get_config():
        return {
            "vision_model": settings.vision_model,
            "text_model": settings.text_model,
            "num_ctx": settings.num_ctx,
            "max_image_side": settings.max_image_side,
            "max_image_pixels": settings.max_image_pixels,
            "dataset_dir": str(settings.dataset_dir),
        }

    return app


app = create_app()
