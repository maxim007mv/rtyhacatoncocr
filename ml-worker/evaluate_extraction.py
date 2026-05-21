from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
from typing import Any

from models import ExtractedDocument
from worker import (
    SETTINGS,
    annotate_output_metadata,
    apply_math_checks,
    build_structured_document,
    build_llm_hint_text,
    extract_pdf_text,
    render_pdf_pages,
    repair_document_consistency,
)


REPO_ROOT = Path(__file__).resolve().parents[1]
SAMPLE_PATTERNS = [
    "dataset/raw/121290560352400_*487*.pdf",
    "dataset/raw/107210096731700_*52-ЗК*.pdf",
    "dataset/raw/105600286722600_*Счет Приставы*.pdf",
    "dataset/raw/105600286722600_*акт обуч ОУПДС*.pdf",
    "dataset/raw/154062992602400_*3-24*.pdf",
    "dataset/raw/157520356402400_*НФ-679*.pdf",
    "dataset/raw/136640623772400_*59*.pdf",
    "dataset/raw/114351550722400_*781*.pdf",
]


def resolve_samples(limit: int | None = None) -> list[Path]:
    paths: list[Path] = []
    for pattern in SAMPLE_PATTERNS:
        matches = sorted(REPO_ROOT.glob(pattern))
        if matches:
            paths.append(matches[0])
    if limit is None or len(paths) >= limit:
        return paths[:limit] if limit is not None else paths

    for candidate in sorted((REPO_ROOT / "dataset" / "raw").glob("*.pdf")):
        if candidate in paths:
            continue
        paths.append(candidate)
        if len(paths) >= limit:
            break
    return paths


def run_sample(path: Path) -> dict[str, Any]:
    pdf_bytes = path.read_bytes()
    raw_text = extract_pdf_text(pdf_bytes)
    llm_hint_text = build_llm_hint_text(pdf_bytes, raw_text)
    images = render_pdf_pages(pdf_bytes, scale=SETTINGS.vision_render_scale, max_pages=SETTINGS.vision_max_pages)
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
        raw_text=raw_text,
        llm_hint_text=llm_hint_text,
        images=images,
        header_images=header_images,
        table_images=table_images,
    )
    document = ExtractedDocument.model_validate(structured)
    document.raw_text = raw_text
    repair_document_consistency(document, raw_text)
    apply_math_checks(document)
    status = "REQUIRES_REVIEW" if document.requires_review else "DONE"
    validation_payload = {
        "math_conflicts": [check.model_dump(mode="json") for check in document.math_checks if not check.passed]
    }
    annotate_output_metadata(document, raw_text=raw_text, status=status, validation_payload=validation_payload)

    return {
        "file": str(path.relative_to(REPO_ROOT)),
        "document_type": document.document_type,
        "invoice_number": document.invoice_number,
        "invoice_date": document.invoice_date.isoformat() if document.invoice_date else None,
        "contract_number": document.contract_number,
        "contract_date": document.contract_date.isoformat() if document.contract_date else None,
        "supplier_name": document.supplier_name,
        "buyer_name": document.buyer_name,
        "currency": document.currency,
        "subtotal": document.subtotal,
        "tax": document.tax,
        "total": document.total,
        "line_items_count": len(document.line_items),
        "line_items_preview": [
            {
                "description": item.description,
                "quantity": item.quantity,
                "unit": item.unit,
                "unit_price": item.unit_price,
                "line_total": item.line_total,
            }
            for item in document.line_items[:3]
        ],
        "math_conflicts": validation_payload["math_conflicts"],
        "requires_review": document.requires_review,
        "coverage_score": coverage_score(document),
        "core_fields_complete": has_core_fields(document),
        "minimum_required_complete": minimum_required_complete(document),
        "minimum_field_ratio": minimum_field_ratio(document),
        "service_metadata": document.service_metadata.model_dump(mode="json") if document.service_metadata else None,
        "minimum_required_fields": document.minimum_required_fields.model_dump(mode="json")
        if document.minimum_required_fields
        else None,
    }


def coverage_score(document: ExtractedDocument) -> int:
    fields = [
        document.document_type,
        document.invoice_number or document.contract_number,
        document.invoice_date or document.contract_date,
        document.supplier_name,
        document.buyer_name,
        document.total,
    ]
    return sum(1 for field in fields if field not in (None, "", [])) + min(len(document.line_items), 3)


def has_core_fields(document: ExtractedDocument) -> bool:
    number_present = document.invoice_number or document.contract_number
    date_present = document.invoice_date or document.contract_date
    return all(
        [
            document.document_type not in (None, "", "other"),
            number_present not in (None, ""),
            date_present is not None,
            document.total is not None,
            len(document.line_items) > 0,
        ]
    )


def minimum_required_complete(document: ExtractedDocument) -> bool:
    return bool(document.service_metadata and not document.service_metadata.missing_required_fields)


def minimum_field_ratio(document: ExtractedDocument) -> float:
    if not document.service_metadata:
        return 0.0
    total_fields = 12
    present_fields = total_fields - len(document.service_metadata.missing_required_fields)
    return round(present_fields / total_fields, 2)


def field_presence_summary(sample_results: list[dict[str, Any]]) -> dict[str, int]:
    presence: dict[str, int] = {}
    for sample in sample_results:
        service_metadata = sample.get("service_metadata") or {}
        missing = set(service_metadata.get("missing_required_fields") or [])
        for field in (
            "document.type",
            "document.number",
            "document.date",
            "supplier.name",
            "supplier.inn",
            "supplier.kpp",
            "buyer.name",
            "buyer.inn",
            "buyer.kpp",
            "finance.subtotal",
            "finance.tax",
            "finance.total",
        ):
            if field not in missing:
                presence[field] = presence.get(field, 0) + 1
    return presence


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser()
    parser.add_argument("--output", type=Path, default=None, help="Optional path to save the JSON report.")
    parser.add_argument("--limit", type=int, default=30, help="How many PDFs to evaluate.")
    return parser.parse_args()


def main() -> None:
    args = parse_args()
    os.environ.setdefault("LLM_MOCK", "false")
    samples = resolve_samples(limit=args.limit)
    sample_results = [run_sample(path) for path in samples]
    report = {
        "settings": {
            "vision_render_scale": SETTINGS.vision_render_scale,
            "vision_max_pages": SETTINGS.vision_max_pages,
            "vision_header_pages": SETTINGS.vision_header_pages,
            "ocr_disable_real_model": SETTINGS.ocr_disable_real_model,
            "vision_model": SETTINGS.ollama_vision_model,
        },
        "summary": {
            "documents": len(sample_results),
            "requires_review": sum(1 for sample in sample_results if sample["requires_review"]),
            "core_fields_complete": sum(1 for sample in sample_results if sample["core_fields_complete"]),
            "minimum_required_complete": sum(1 for sample in sample_results if sample["minimum_required_complete"]),
            "suspicious_documents": sum(
                1 for sample in sample_results if (sample.get("service_metadata") or {}).get("suspicious")
            ),
            "average_coverage_score": round(
                sum(sample["coverage_score"] for sample in sample_results) / max(len(sample_results), 1),
                2,
            ),
            "average_minimum_field_ratio": round(
                sum(sample["minimum_field_ratio"] for sample in sample_results) / max(len(sample_results), 1),
                2,
            ),
            "average_confidence_score": round(
                sum((sample.get("service_metadata") or {}).get("confidence_score", 0) for sample in sample_results)
                / max(len(sample_results), 1),
                2,
            ),
            "field_presence": field_presence_summary(sample_results),
        },
        "samples": sample_results,
    }
    payload = json.dumps(report, ensure_ascii=False, indent=2)
    if args.output is not None:
        args.output.write_text(payload, encoding="utf-8")
    else:
        print(payload)


if __name__ == "__main__":
    main()
