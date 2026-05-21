from __future__ import annotations

import argparse
import asyncio
import json
import sys
from datetime import UTC, datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from app.config import load_settings
from app.prompts import PromptLibrary
from app.services.catalog import DocumentCatalog
from app.services.ollama_client import OllamaClient
from app.services.processor import DocumentProcessor, build_batch_entry
from app.services.storage import StorageManager


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run batch OCR/analysis over local PDF dataset.")
    parser.add_argument("--limit", type=int, default=0, help="Process only first N matching documents.")
    parser.add_argument("--force", action="store_true", help="Ignore cached page/extraction results.")
    parser.add_argument("--ids", nargs="*", default=[], help="Explicit document ids to process.")
    parser.add_argument("--smoke", action="store_true", help="Run curated smoke set from scripts/smoke_cases.json.")
    return parser.parse_args()


async def main() -> None:
    args = parse_args()
    settings = load_settings()
    storage = StorageManager(settings)
    prompts = PromptLibrary(settings.prompts_dir)
    catalog = DocumentCatalog(settings, storage)
    ollama = OllamaClient(settings)
    processor = DocumentProcessor(settings, storage, catalog, ollama, prompts)

    try:
        health = await ollama.health()
        if not health.ollama_reachable:
            raise RuntimeError("Ollama is not reachable. Start it before running batch.")

        documents = catalog.list_documents()
        if args.ids:
            documents = [document for document in documents if document.id in set(args.ids)]
        elif args.smoke:
            documents = resolve_smoke_documents(documents, settings.base_dir / "scripts" / "smoke_cases.json")

        if args.limit:
            documents = documents[: args.limit]

        timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
        report_name = f"{settings.batch_report_prefix}-{timestamp}.jsonl"
        report_path = storage.report_path(report_name)
        print(f"Writing batch report to {report_path}")

        entries = []
        for index, document in enumerate(documents, start=1):
            print(f"[{index}/{len(documents)}] {document.name}")
            try:
                extraction = await processor.process_document(document, force=args.force)
                entry = build_batch_entry(document, extraction)
            except Exception as exc:
                entry = build_batch_entry(document, None, error=str(exc))
            entries.append(entry.model_dump())
            with report_path.open("a", encoding="utf-8") as handle:
                handle.write(json.dumps(entry.model_dump(), ensure_ascii=False) + "\n")

        summary_path = report_path.with_suffix(".summary.json")
        summary = {
            "total": len(entries),
            "success": sum(1 for entry in entries if entry["status"] == "success"),
            "error": sum(1 for entry in entries if entry["status"] == "error"),
            "report": str(report_path),
        }
        summary_path.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
        print(json.dumps(summary, ensure_ascii=False, indent=2))
    finally:
        await ollama.aclose()


def resolve_smoke_documents(documents, smoke_file: Path):
    if not smoke_file.exists():
        return documents[:6]
    cases = json.loads(smoke_file.read_text(encoding="utf-8"))
    resolved = []
    names = {document.name: document for document in documents}
    for case in cases:
        document = names.get(case["filename"])
        if document:
            resolved.append(document)
    return resolved


if __name__ == "__main__":
    asyncio.run(main())
