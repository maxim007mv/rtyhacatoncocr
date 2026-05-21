export type TaskStatus =
  | "PENDING"
  | "PROCESSING"
  | "REQUIRES_REVIEW"
  | "DONE"
  | "FAILED";

export interface SemanticMatch {
  title: string;
  external_code?: string | null;
  score: number;
}

export interface LineItem {
  description: string;
  quantity?: number | null;
  unit?: string | null;
  unit_price?: number | null;
  line_total?: number | null;
  tax_rate?: number | null;
  canonical_name?: string | null;
  semantic_matches?: SemanticMatch[];
  is_mismatch?: boolean;
  mismatch_reason?: string | null;
}

export interface MathCheck {
  field: string;
  expected?: number | null;
  actual?: number | null;
  passed: boolean;
  message?: string | null;
}

export interface MinimumDocumentFields {
  document_type: string;
  document_number: string;
  document_date: string;
}

export interface MinimumPartyFields {
  name: string;
  inn: string;
  kpp: string;
}

export interface MinimumFinanceFields {
  subtotal: string;
  tax: string;
  total: string;
}

export interface MinimumRequiredFields {
  document: MinimumDocumentFields;
  supplier: MinimumPartyFields;
  buyer: MinimumPartyFields;
  finance: MinimumFinanceFields;
}

export interface ServiceMetadata {
  status: string;
  errors: string[];
  confidence_score: number;
  suspicious: boolean;
  suspicious_reasons: string[];
  missing_required_fields: string[];
}

export interface DocumentResult {
  document_type?: string;
  invoice_number?: string | null;
  invoice_date?: string | null;
  contract_number?: string | null;
  contract_date?: string | null;
  supplier_name?: string | null;
  supplier_inn?: string | null;
  supplier_kpp?: string | null;
  supplier_account?: string | null;
  supplier_address?: string | null;
  supplier_bank?: string | null;
  supplier_bik?: string | null;
  buyer_name?: string | null;
  buyer_inn?: string | null;
  buyer_kpp?: string | null;
  buyer_account?: string | null;
  buyer_address?: string | null;
  buyer_bank?: string | null;
  buyer_bik?: string | null;
  signer_name?: string | null;
  signer_position?: string | null;
  signer_basis?: string | null;
  currency?: string | null;
  subtotal?: number | null;
  tax?: number | null;
  tax_rate?: number | null;
  total?: number | null;
  line_items: LineItem[];
  math_checks?: MathCheck[];
  requires_review?: boolean;
  minimum_required_fields?: MinimumRequiredFields | null;
  service_metadata?: ServiceMetadata | null;
  raw_text?: string | null;
}

export interface ValidationErrors {
  math_conflicts?: MathCheck[];
  llm_validation_errors?: unknown[];
  runtime_error?: string;
}

export interface DocumentTask {
  id: string;
  original_filename: string;
  object_key: string;
  content_type: string;
  status: TaskStatus;
  result_data: DocumentResult;
  validation_errors: ValidationErrors;
  error_message: string;
  created_at: string;
  updated_at: string;
}

export interface TasksResponse {
  items: DocumentTask[];
}
