from __future__ import annotations

from datetime import date
from typing import Optional

from pydantic import BaseModel, Field


class SemanticMatch(BaseModel):
    title: str
    external_code: Optional[str] = None
    score: float


class MathCheck(BaseModel):
    field: str
    expected: Optional[float] = None
    actual: Optional[float] = None
    passed: bool = True
    message: Optional[str] = None


class MinimumDocumentFields(BaseModel):
    document_type: str
    document_number: str
    document_date: str


class MinimumPartyFields(BaseModel):
    name: str
    inn: str
    kpp: str


class MinimumFinanceFields(BaseModel):
    subtotal: str
    tax: str
    total: str


class MinimumRequiredFields(BaseModel):
    document: MinimumDocumentFields
    supplier: MinimumPartyFields
    buyer: MinimumPartyFields
    finance: MinimumFinanceFields


class ServiceMetadata(BaseModel):
    status: str
    errors: list[str] = Field(default_factory=list)
    confidence_score: float = 0.0
    suspicious: bool = False
    suspicious_reasons: list[str] = Field(default_factory=list)
    missing_required_fields: list[str] = Field(default_factory=list)


class LineItem(BaseModel):
    description: str
    quantity: Optional[float] = None
    unit: Optional[str] = None
    unit_price: Optional[float] = None
    line_total: Optional[float] = None
    tax_rate: Optional[float] = None
    canonical_name: Optional[str] = None
    semantic_matches: list[SemanticMatch] = Field(default_factory=list)
    is_mismatch: bool = False
    mismatch_reason: Optional[str] = None


class ExtractedDocument(BaseModel):
    document_type: str = "invoice"
    invoice_number: Optional[str] = None
    invoice_date: Optional[date] = None
    contract_number: Optional[str] = None
    contract_date: Optional[date] = None

    supplier_name: Optional[str] = None
    supplier_inn: Optional[str] = None
    supplier_kpp: Optional[str] = None
    supplier_account: Optional[str] = None
    supplier_address: Optional[str] = None
    supplier_bank: Optional[str] = None
    supplier_bik: Optional[str] = None

    buyer_name: Optional[str] = None
    buyer_inn: Optional[str] = None
    buyer_kpp: Optional[str] = None
    buyer_account: Optional[str] = None
    buyer_address: Optional[str] = None
    buyer_bank: Optional[str] = None
    buyer_bik: Optional[str] = None

    signer_name: Optional[str] = None
    signer_position: Optional[str] = None
    signer_basis: Optional[str] = None

    currency: str = "RUB"
    subtotal: Optional[float] = None
    tax: Optional[float] = None
    tax_rate: Optional[float] = None
    total: Optional[float] = None

    line_items: list[LineItem] = Field(default_factory=list)
    math_checks: list[MathCheck] = Field(default_factory=list)
    requires_review: bool = False
    minimum_required_fields: Optional[MinimumRequiredFields] = None
    service_metadata: Optional[ServiceMetadata] = None
    raw_text: Optional[str] = None
