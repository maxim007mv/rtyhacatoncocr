import { useEffect, useState } from "react";
import { Document, Page } from "react-pdf";

import { useTasksStore } from "../store/useTasksStore";
import type { DocumentResult, DocumentTask, LineItem, MathCheck } from "../types";

function createEmptyResult(): DocumentResult {
  return {
    document_type: "other",
    invoice_number: "",
    invoice_date: "",
    contract_number: "",
    contract_date: "",
    supplier_name: "",
    supplier_inn: "",
    supplier_kpp: "",
    supplier_account: "",
    supplier_address: "",
    supplier_bank: "",
    supplier_bik: "",
    buyer_name: "",
    buyer_inn: "",
    buyer_kpp: "",
    buyer_account: "",
    buyer_address: "",
    buyer_bank: "",
    buyer_bik: "",
    signer_name: "",
    signer_position: "",
    signer_basis: "",
    currency: "RUB",
    subtotal: null,
    tax: null,
    tax_rate: null,
    total: null,
    line_items: [],
    math_checks: [],
    requires_review: false,
    raw_text: ""
  };
}

function toNumber(value: string): number | null {
  if (value.trim() === "") return null;
  const parsed = Number(value.replace(",", "."));
  return Number.isFinite(parsed) ? parsed : null;
}

function roundMoney(value: number): number {
  return Math.round(value * 100) / 100;
}

function computeMathConflicts(result: DocumentResult): MathCheck[] {
  const checks: MathCheck[] = [];
  let calculatedSubtotal = 0;

  result.line_items.forEach((item, index) => {
    if (item.quantity == null || item.unit_price == null || item.line_total == null) return;

    const expected = roundMoney(item.quantity * item.unit_price);
    const actual = roundMoney(item.line_total);
    const passed = Math.abs(expected - actual) <= 0.01;

    checks.push({
      field: `line_items[${index}].line_total`,
      expected,
      actual,
      passed,
      message: passed ? null : "quantity * unit_price does not match line_total"
    });

    if (passed) calculatedSubtotal += actual;
  });

  if (result.subtotal != null) {
    const expected = roundMoney(calculatedSubtotal);
    const actual = roundMoney(result.subtotal);
    const passed = Math.abs(expected - actual) <= 0.01;
    checks.push({
      field: "subtotal",
      expected,
      actual,
      passed,
      message: passed ? null : "sum(line_total) does not match subtotal"
    });
    if (passed) calculatedSubtotal = actual;
  }

  if (result.total != null) {
    const effectiveSubtotal = result.subtotal != null ? roundMoney(result.subtotal) : calculatedSubtotal;
    const effectiveTax = roundMoney(result.tax ?? 0);
    const expected = roundMoney(effectiveSubtotal + effectiveTax);
    const actual = roundMoney(result.total);
    const passed = Math.abs(expected - actual) <= 0.01;
    checks.push({
      field: "total",
      expected,
      actual,
      passed,
      message: passed ? null : "subtotal + tax does not match total"
    });
  }

  return checks.filter((item) => !item.passed);
}

export function VerificationSplit({ task }: { task?: DocumentTask }) {
  const saveTask = useTasksStore((state) => state.saveTask);
  const [draft, setDraft] = useState<DocumentResult>(createEmptyResult());
  const [pageCount, setPageCount] = useState(0);

  useEffect(() => {
    setDraft(task?.result_data ?? createEmptyResult());
  }, [task]);

  const draftMathConflicts = computeMathConflicts(draft);
  const mathConflicts = draftMathConflicts.length > 0
    ? draftMathConflicts
    : task?.validation_errors?.math_conflicts ?? [];
  const conflictFields = new Set(mathConflicts.map((item) => item.field));
  const serviceMetadata = draft.service_metadata ?? task?.result_data?.service_metadata ?? null;

  const setField = (field: keyof DocumentResult, value: string) => {
    setDraft((current) => ({
      ...current,
      [field]:
        ["subtotal", "tax", "tax_rate", "total"].includes(field)
          ? toNumber(value)
          : value
    }));
  };

  const setLineItem = (index: number, field: keyof LineItem, value: string) => {
    setDraft((current) => {
      const nextItems = [...(current.line_items ?? [])];
      nextItems[index] = {
        ...nextItems[index],
        [field]:
          ["description", "unit", "canonical_name", "mismatch_reason"].includes(field as string)
            ? value
            : toNumber(value)
      };
      return { ...current, line_items: nextItems };
    });
  };

  const addLine = () => {
    setDraft((current) => ({
      ...current,
      line_items: [
        ...(current.line_items ?? []),
        { description: "", quantity: null, unit: "", unit_price: null, line_total: null, tax_rate: null, semantic_matches: [] }
      ]
    }));
  };

  const save = async () => {
    if (!task) return;
    await saveTask(task.id, draft, {
      ...task.validation_errors,
      math_conflicts: computeMathConflicts(draft)
    });
  };

  return (
    <section className="panel">
      <div className="flex items-center justify-between">
        <div>
          <p className="label">Верификация</p>
          <h2 className="title">Проверка данных</h2>
        </div>
        {task ? (
          <button className="btn btn-primary" onClick={() => void save()} type="button">
            <svg className="h-4 w-4" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
            </svg>
            Сохранить
          </button>
        ) : null}
      </div>

      {!task ? (
        <div className="mt-6 flex flex-col items-center justify-center rounded-2xl border border-[#3a3a3a] bg-[#242424] px-6 py-16 text-center">
          <svg className="h-12 w-12 text-[#3a3a3a]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1.5} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
          </svg>
          <p className="mt-4 text-[#666666]">Выберите задачу из таблицы выше</p>
          <p className="mt-1 text-sm text-[#4a4a4a]">PDF документ + редактируемые поля</p>
        </div>
      ) : (
        <div className="mt-5 grid gap-5 lg:grid-cols-[1fr,480px]">
          {/* PDF Viewer */}
          <div className="overflow-hidden rounded-2xl border border-[#3a3a3a] bg-[#1a1a1a] shadow-card">
            <div className="flex items-center justify-between border-b border-[#3a3a3a] px-4 py-3">
              <div className="flex items-center gap-2">
                <svg className="h-4 w-4 text-[#f97316]" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                  <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
                </svg>
                <span className="truncate text-sm font-medium text-[#f5f5f5]">{task.original_filename}</span>
              </div>
              <span className="text-xs text-[#666666]">{pageCount > 0 ? `${pageCount} стр.` : "PDF"}</span>
            </div>
            <div className="h-[700px] overflow-auto bg-[#2e2e2e] p-4">
              <Document
                file={`/api/v1/tasks/${task.id}/file`}
                loading={
                  <div className="flex h-full items-center justify-center">
                    <div className="spinner" />
                    <span className="ml-3 text-[#666666]">Загрузка PDF...</span>
                  </div>
                }
                onLoadSuccess={({ numPages }) => setPageCount(numPages)}
              >
                {Array.from({ length: pageCount || 1 }).map((_, index) => (
                  <div key={index} className="mb-4 rounded-xl bg-white p-2 shadow-card">
                    <Page pageNumber={index + 1} renderTextLayer renderAnnotationLayer width={700} />
                  </div>
                ))}
              </Document>
            </div>
          </div>

          {/* Form */}
          <div className="overflow-hidden rounded-2xl border border-[#3a3a3a] bg-[#1a1a1a] p-5 shadow-card">
            <div className="h-[700px] space-y-5 overflow-y-auto pr-2">

              {/* Service metadata */}
              {serviceMetadata ? (
                <div className={`rounded-xl border p-4 ${serviceMetadata.suspicious
                    ? "border-[#eab308]/30 bg-[#eab308]/5"
                    : "border-[#22c55e]/30 bg-[#22c55e]/5"
                  }`}>
                  <div className="grid grid-cols-2 gap-3">
                    <div>
                      <p className="label">Статус</p>
                      <p className="mt-1 text-sm font-medium text-[#f5f5f5]">{serviceMetadata.status}</p>
                    </div>
                    <div>
                      <p className="label">Confidence</p>
                      <p className="mt-1 text-sm font-medium text-[#f5f5f5]">
                        {(serviceMetadata.confidence_score * 100).toFixed(1)}%
                      </p>
                    </div>
                  </div>
                  {serviceMetadata.suspicious_reasons.length > 0 && (
                    <div className="mt-3">
                      <p className="label">Причины</p>
                      <ul className="mt-1 space-y-1">
                        {serviceMetadata.suspicious_reasons.map((r, i) => (
                          <li key={i} className="text-xs text-[#eab308]">› {r}</li>
                        ))}
                      </ul>
                    </div>
                  )}
                </div>
              ) : null}

              {/* Document fields */}
              <div className="space-y-3">
                <h3 className="text-sm font-medium text-[#f5f5f5]">Реквизиты</h3>
                <div className="grid grid-cols-2 gap-3">
                  <FieldInput label="Тип" value={draft.document_type ?? ""} onChange={(v) => setField("document_type", v)} />
                  <FieldInput label="Валюта" value={draft.currency ?? "RUB"} onChange={(v) => setField("currency", v)} />
                  <FieldInput label="Номер" value={draft.invoice_number ?? ""} onChange={(v) => setField("invoice_number", v)} />
                  <FieldInput label="Дата" value={draft.invoice_date ?? ""} onChange={(v) => setField("invoice_date", v)} />
                  <FieldInput label="Контракт №" value={draft.contract_number ?? ""} onChange={(v) => setField("contract_number", v)} />
                  <FieldInput label="Дата контракта" value={draft.contract_date ?? ""} onChange={(v) => setField("contract_date", v)} />
                </div>
              </div>

              {/* Parties */}
              <div className="space-y-3">
                <h3 className="text-sm font-medium text-[#f5f5f5]">Стороны</h3>
                <div className="grid grid-cols-2 gap-3">
                  <FieldInput label="Поставщик" value={draft.supplier_name ?? ""} onChange={(v) => setField("supplier_name", v)} />
                  <FieldInput label="Покупатель" value={draft.buyer_name ?? ""} onChange={(v) => setField("buyer_name", v)} />
                  <FieldInput label="ИНН поставщика" value={draft.supplier_inn ?? ""} onChange={(v) => setField("supplier_inn", v)} />
                  <FieldInput label="КПП поставщика" value={draft.supplier_kpp ?? ""} onChange={(v) => setField("supplier_kpp", v)} />
                  <FieldInput label="ИНН покупателя" value={draft.buyer_inn ?? ""} onChange={(v) => setField("buyer_inn", v)} />
                  <FieldInput label="КПП покупателя" value={draft.buyer_kpp ?? ""} onChange={(v) => setField("buyer_kpp", v)} />
                </div>
              </div>

              {/* Finance */}
              <div className="space-y-3">
                <h3 className="text-sm font-medium text-[#f5f5f5]">Финансы</h3>
                <div className="grid grid-cols-2 gap-3">
                  <FieldInput
                    label="Без НДС"
                    danger={conflictFields.has("subtotal")}
                    value={String(draft.subtotal ?? "")}
                    onChange={(v) => setField("subtotal", v)}
                  />
                  <FieldInput label="НДС" value={String(draft.tax ?? "")} onChange={(v) => setField("tax", v)} />
                  <FieldInput label="Ставка %" value={String(draft.tax_rate ?? "")} onChange={(v) => setField("tax_rate", v)} />
                  <FieldInput
                    label="Итого"
                    danger={conflictFields.has("total")}
                    value={String(draft.total ?? "")}
                    onChange={(v) => setField("total", v)}
                  />
                </div>
              </div>

              {/* Details collapsible */}
              <details className="rounded-xl border border-[#3a3a3a] bg-[#242424]">
                <summary className="cursor-pointer px-4 py-3 text-sm font-medium text-[#a0a0a0] hover:text-[#f5f5f5]">
                  Дополнительные реквизиты
                </summary>
                <div className="space-y-3 border-t border-[#3a3a3a] p-4">
                  <div className="grid grid-cols-2 gap-3">
                    <FieldInput label="Подписант" value={draft.signer_name ?? ""} onChange={(v) => setField("signer_name", v)} />
                    <FieldInput label="Должность" value={draft.signer_position ?? ""} onChange={(v) => setField("signer_position", v)} />
                  </div>
                  <FieldTextarea label="Основание" value={draft.signer_basis ?? ""} onChange={(v) => setField("signer_basis", v)} />
                  <FieldTextarea label="Адрес поставщика" value={draft.supplier_address ?? ""} onChange={(v) => setField("supplier_address", v)} />
                  <FieldTextarea label="Банк поставщика" value={draft.supplier_bank ?? ""} onChange={(v) => setField("supplier_bank", v)} />
                  <div className="grid grid-cols-2 gap-3">
                    <FieldInput label="Счёт поставщика" value={draft.supplier_account ?? ""} onChange={(v) => setField("supplier_account", v)} />
                    <FieldInput label="БИК поставщика" value={draft.supplier_bik ?? ""} onChange={(v) => setField("supplier_bik", v)} />
                  </div>
                  <FieldTextarea label="Адрес покупателя" value={draft.buyer_address ?? ""} onChange={(v) => setField("buyer_address", v)} />
                  <FieldTextarea label="Банк покупателя" value={draft.buyer_bank ?? ""} onChange={(v) => setField("buyer_bank", v)} />
                  <div className="grid grid-cols-2 gap-3">
                    <FieldInput label="Счёт покупателя" value={draft.buyer_account ?? ""} onChange={(v) => setField("buyer_account", v)} />
                    <FieldInput label="БИК покупателя" value={draft.buyer_bik ?? ""} onChange={(v) => setField("buyer_bik", v)} />
                  </div>
                </div>
              </details>

              {/* Line items */}
              <div className="rounded-xl border border-[#3a3a3a] bg-[#242424] p-4">
                <div className="mb-3 flex items-center justify-between">
                  <h3 className="text-sm font-medium text-[#f5f5f5]">Позиции</h3>
                  <button className="btn btn-secondary text-xs" onClick={addLine} type="button">+ Добавить</button>
                </div>
                <div className="space-y-3">
                  {(draft.line_items ?? []).map((item, index) => (
                    <LineItemCard
                      key={`${index}-${item.description}`}
                      index={index}
                      item={item}
                      mathChecks={mathConflicts}
                      onChange={setLineItem}
                    />
                  ))}
                </div>
              </div>

              {/* Math conflicts */}
              {mathConflicts.length > 0 && (
                <div className="rounded-xl border border-[#eab308]/30 bg-[#eab308]/5 p-4">
                  <div className="flex items-center gap-2 text-[#eab308]">
                    <svg className="h-5 w-5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
                      <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M12 9v2m0 4h.01m-6.938 4h13.856c1.54 0 2.502-1.667 1.732-3L13.732 4c-.77-1.333-2.694-1.333-3.464 0L3.34 16c-.77 1.333.192 3 1.732 3z" />
                    </svg>
                    <h3 className="font-medium">Ошибки валидации</h3>
                  </div>
                  <ul className="mt-3 space-y-1.5 text-sm text-[#eab308]/80">
                    {mathConflicts.map((issue, i) => (
                      <li key={`${issue.field}-${i}`} className="flex items-start gap-2">
                        <span className="font-mono text-xs">›</span>
                        <span>
                          <code className="rounded bg-[#3a3a3a] px-1.5 py-0.5 font-mono text-xs">{issue.field}</code>
                          {" — "}
                          {issue.message ?? `expected ${issue.expected}, got ${issue.actual}`}
                        </span>
                      </li>
                    ))}
                  </ul>
                </div>
              )}
            </div>
          </div>
        </div>
      )}
    </section>
  );
}

function FieldInput({ label, value, onChange, danger }: {
  label: string; value: string; onChange: (v: string) => void; danger?: boolean;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs text-[#666666]">{label}</span>
      <input
        className={`input ${danger ? "border-[#eab308]" : ""}`}
        value={value}
        onChange={(e) => onChange(e.target.value)}
      />
    </label>
  );
}

function FieldTextarea({ label, value, onChange }: {
  label: string; value: string; onChange: (v: string) => void;
}) {
  return (
    <label className="block">
      <span className="mb-1.5 block text-xs text-[#666666]">{label}</span>
      <textarea
        className="textarea"
        value={value}
        onChange={(e) => onChange(e.target.value)}
        rows={2}
      />
    </label>
  );
}

function LineItemCard({ index, item, mathChecks, onChange }: {
  index: number; item: LineItem; mathChecks: MathCheck[];
  onChange: (index: number, field: keyof LineItem, value: string) => void;
}) {
  const hasConflict = mathChecks.some((check) => check.field === `line_items[${index}].line_total`);

  return (
    <div className={`rounded-xl border p-4 ${hasConflict ? "border-[#eab308] bg-[#eab308]/5" : "border-[#3a3a3a] bg-[#1a1a1a]"}`}>
      <div className="mb-3 text-xs text-[#666666]">Позиция {index + 1}</div>
      <div className="space-y-3">
        <FieldInput label="Описание" value={item.description ?? ""} onChange={(v) => onChange(index, "description", v)} />
        <div className="grid grid-cols-4 gap-2">
          <FieldInput label="Кол-во" value={String(item.quantity ?? "")} onChange={(v) => onChange(index, "quantity", v)} />
          <FieldInput label="Ед." value={item.unit ?? ""} onChange={(v) => onChange(index, "unit", v)} />
          <FieldInput label="Цена" value={String(item.unit_price ?? "")} onChange={(v) => onChange(index, "unit_price", v)} />
          <FieldInput label="Сумма" danger={hasConflict} value={String(item.line_total ?? "")} onChange={(v) => onChange(index, "line_total", v)} />
        </div>
        {item.canonical_name ? (
          <div className="rounded-lg bg-[#f97316]/10 px-3 py-2 text-xs text-[#f97316]">
            Номенклатура: {item.canonical_name}
          </div>
        ) : null}
      </div>
    </div>
  );
}
