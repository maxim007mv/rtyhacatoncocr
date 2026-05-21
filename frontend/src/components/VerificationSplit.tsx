import { useEffect, useState } from "react";
import { Document, Page } from "react-pdf";
import { useTasksStore } from "../store/useTasksStore";
import type { DocumentResult, DocumentTask, LineItem, MathCheck } from "../types";

function emptyResult(): DocumentResult {
  return {
    document_type: "other", invoice_number: "", invoice_date: "",
    contract_number: "", contract_date: "", supplier_name: "", supplier_inn: "", supplier_kpp: "",
    supplier_account: "", supplier_address: "", supplier_bank: "", supplier_bik: "",
    buyer_name: "", buyer_inn: "", buyer_kpp: "", buyer_account: "", buyer_address: "", buyer_bank: "", buyer_bik: "",
    signer_name: "", signer_position: "", signer_basis: "",
    currency: "RUB", subtotal: null, tax: null, tax_rate: null, total: null,
    line_items: [], math_checks: [], requires_review: false, raw_text: ""
  };
}

function toNum(v: string): number | null {
  if (!v.trim()) return null;
  const n = Number(v.replace(",", "."));
  return isFinite(n) ? n : null;
}

function round(v: number): number { return Math.round(v * 100) / 100; }

function mathConflicts(result: DocumentResult): MathCheck[] {
  const checks: MathCheck[] = [];
  let sum = 0;
  result.line_items.forEach((item, i) => {
    if (item.quantity == null || item.unit_price == null || item.line_total == null) return;
    const exp = round(item.quantity * item.unit_price);
    const act = round(item.line_total);
    const ok = Math.abs(exp - act) <= 0.01;
    checks.push({ field: `line_items[${i}].line_total`, expected: exp, actual: act, passed: ok, message: ok ? null : "×" });
    if (ok) sum += act;
  });
  if (result.subtotal != null) {
    const ok = Math.abs(round(sum) - round(result.subtotal)) <= 0.01;
    checks.push({ field: "subtotal", expected: round(sum), actual: round(result.subtotal), passed: ok });
  }
  if (result.total != null) {
    const sub = result.subtotal != null ? round(result.subtotal) : sum;
    const ok = Math.abs(round(sub + round(result.tax ?? 0)) - round(result.total)) <= 0.01;
    checks.push({ field: "total", expected: round(sub + round(result.tax ?? 0)), actual: round(result.total), passed: ok });
  }
  return checks.filter((c) => !c.passed);
}

export function VerificationSplit({ task }: { task?: DocumentTask }) {
  const saveTask = useTasksStore((s) => s.saveTask);
  const [draft, setDraft] = useState<DocumentResult>(emptyResult());
  const [pages, setPages] = useState(0);

  useEffect(() => { setDraft(task?.result_data ?? emptyResult()); }, [task]);
  const conflicts = mathConflicts(draft).length > 0 ? mathConflicts(draft) : task?.validation_errors?.math_conflicts ?? [];
  const badFields = new Set(conflicts.map((c) => c.field));

  const set = (field: keyof DocumentResult, value: string) =>
    setDraft((p) => ({ ...p, [field]: ["subtotal","tax","tax_rate","total"].includes(field) ? toNum(value) : value }));

  const setLine = (i: number, f: keyof LineItem, v: string) =>
    setDraft((p) => {
      const items = [...(p.line_items ?? [])];
      items[i] = { ...items[i], [f]: ["description","unit","canonical_name","mismatch_reason"].includes(f as string) ? v : toNum(v) };
      return { ...p, line_items: items };
    });

  const addLine = () =>
    setDraft((p) => ({ ...p, line_items: [...(p.line_items ?? []), { description: "", quantity: null, unit: "", unit_price: null, line_total: null, tax_rate: null, semantic_matches: [] }] }));

  const save = async () => {
    if (!task) return;
    await saveTask(task.id, draft, { ...task.validation_errors, math_conflicts: mathConflicts(draft) });
  };

  if (!task) {
    return (
      <div className="card">
        <div className="empty-state">
          <svg className="empty-state-icon" width="48" height="48" fill="none" viewBox="0 0 24 24" stroke="currentColor">
            <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={1} d="M9 12h6m-6 4h6m2 5H7a2 2 0 01-2-2V5a2 2 0 012-2h5.586a1 1 0 01.707.293l5.414 5.414a1 1 0 01.293.707V19a2 2 0 01-2 2z" />
          </svg>
          <p className="empty-state-text">Выберите документ из списка слева</p>
        </div>
      </div>
    );
  }

  return (
    <div className="grid gap-5 lg:grid-cols-[1fr,480px]">
      {/* PDF Viewer */}
      <div className="card">
        <div className="card-header">
          <p className="card-title truncate">{task.original_filename}</p>
          <span className="text-xs text-[#555]">{pages} стр.</span>
        </div>
        <div className="bg-[#1a1a1a] p-4">
          <Document
            file={`/api/v1/tasks/${task.id}/file`}
            loading={<div className="flex items-center justify-center py-12"><div className="spinner" /></div>}
            onLoadSuccess={({ numPages }) => setPages(numPages)}
          >
            {Array.from({ length: pages || 1 }).map((_, i) => (
              <div key={i} className="mb-3 rounded-lg bg-white p-2 shadow">
                <Page pageNumber={i + 1} renderTextLayer renderAnnotationLayer width={700} />
              </div>
            ))}
          </Document>
        </div>
      </div>

      {/* Form */}
      <div className="card">
        <div className="card-header">
          <p className="card-title">Данные документа</p>
          <button className="btn btn-primary btn-sm" onClick={() => void save()}>
            <svg className="h-3.5 w-3.5" fill="none" viewBox="0 0 24 24" stroke="currentColor">
              <path strokeLinecap="round" strokeLinejoin="round" strokeWidth={2} d="M5 13l4 4L19 7" />
            </svg>
            Сохранить
          </button>
        </div>
        <div className="card-body space-y-5 overflow-y-auto" style={{ maxHeight: "calc(100vh - 160px)" }}>

          {/* Document info */}
          <div className="space-y-3">
            <p className="section-title">Реквизиты</p>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Тип" value={draft.document_type ?? ""} onChange={(v) => set("document_type", v)} />
              <Field label="Валюта" value={draft.currency ?? "RUB"} onChange={(v) => set("currency", v)} />
              <Field label="Номер" value={draft.invoice_number ?? ""} onChange={(v) => set("invoice_number", v)} />
              <Field label="Дата" value={draft.invoice_date ?? ""} onChange={(v) => set("invoice_date", v)} />
              <Field label="Контракт №" value={draft.contract_number ?? ""} onChange={(v) => set("contract_number", v)} />
              <Field label="Дата контракта" value={draft.contract_date ?? ""} onChange={(v) => set("contract_date", v)} />
            </div>
          </div>

          {/* Parties */}
          <div className="space-y-3">
            <p className="section-title">Стороны</p>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Поставщик" value={draft.supplier_name ?? ""} onChange={(v) => set("supplier_name", v)} />
              <Field label="Покупатель" value={draft.buyer_name ?? ""} onChange={(v) => set("buyer_name", v)} />
              <Field label="ИНН поставщика" value={draft.supplier_inn ?? ""} onChange={(v) => set("supplier_inn", v)} />
              <Field label="КПП поставщика" value={draft.supplier_kpp ?? ""} onChange={(v) => set("supplier_kpp", v)} />
              <Field label="ИНН покупателя" value={draft.buyer_inn ?? ""} onChange={(v) => set("buyer_inn", v)} />
              <Field label="КПП покупателя" value={draft.buyer_kpp ?? ""} onChange={(v) => set("buyer_kpp", v)} />
            </div>
          </div>

          {/* Finance */}
          <div className="space-y-3">
            <p className="section-title">Финансы</p>
            <div className="grid grid-cols-2 gap-3">
              <Field label="Без НДС" danger={badFields.has("subtotal")} value={String(draft.subtotal ?? "")} onChange={(v) => set("subtotal", v)} />
              <Field label="НДС" value={String(draft.tax ?? "")} onChange={(v) => set("tax", v)} />
              <Field label="Ставка %" value={String(draft.tax_rate ?? "")} onChange={(v) => set("tax_rate", v)} />
              <Field label="Итого" danger={badFields.has("total")} value={String(draft.total ?? "")} onChange={(v) => set("total", v)} />
            </div>
          </div>

          {/* Details */}
          <details className="border border-[#222] rounded-lg">
            <summary className="cursor-pointer px-4 py-3 text-sm text-[#666] hover:text-[#aaa]">Дополнительно</summary>
            <div className="divider" />
            <div className="p-4 space-y-3">
              <div className="grid grid-cols-2 gap-3">
                <Field label="Подписант" value={draft.signer_name ?? ""} onChange={(v) => set("signer_name", v)} />
                <Field label="Должность" value={draft.signer_position ?? ""} onChange={(v) => set("signer_position", v)} />
              </div>
              <Field label="Основание" value={draft.signer_basis ?? ""} onChange={(v) => set("signer_basis", v)} />
            </div>
          </details>

          {/* Line items */}
          <div className="border border-[#222] rounded-lg">
            <div className="flex items-center justify-between px-4 py-3">
              <p className="text-sm font-medium text-[#e5e5e5]">Позиции ({draft.line_items?.length ?? 0})</p>
              <button className="btn btn-secondary btn-sm" onClick={addLine}>+ Добавить</button>
            </div>
            <div className="divider" />
            <div className="p-4 space-y-3">
              {(draft.line_items ?? []).map((item, i) => {
                const hasConflict = badFields.has(`line_items[${i}].line_total`);
                return (
                  <div key={i} className={`rounded-lg border p-3 ${hasConflict ? "border-[#eab308] bg-[#eab308]/5" : "border-[#222] bg-[#161616]"}`}>
                    <div className="mb-2 text-xs text-[#555]">Позиция {i + 1}</div>
                    <Field label="Описание" value={item.description ?? ""} onChange={(v) => setLine(i, "description", v)} />
                    <div className="mt-2 grid grid-cols-4 gap-2">
                      <Field label="Кол-во" value={String(item.quantity ?? "")} onChange={(v) => setLine(i, "quantity", v)} />
                      <Field label="Ед." value={item.unit ?? ""} onChange={(v) => setLine(i, "unit", v)} />
                      <Field label="Цена" value={String(item.unit_price ?? "")} onChange={(v) => setLine(i, "unit_price", v)} />
                      <Field label="Сумма" danger={hasConflict} value={String(item.line_total ?? "")} onChange={(v) => setLine(i, "line_total", v)} />
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Math errors */}
          {conflicts.length > 0 && (
            <div className="rounded-lg border border-[#eab308]/30 bg-[#eab308]/5 p-4 space-y-2">
              <p className="text-sm font-medium text-[#eab308]">Ошибки валидации</p>
              {conflicts.map((c, i) => (
                <p key={i} className="text-xs text-[#eab308]/80">
                  <code className="rounded bg-[#222] px-1 py-0.5">{c.field}</code> — {c.message ?? `expected ${c.expected}, got ${c.actual}`}
                </p>
              ))}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}

function Field({ label, value, onChange, danger, multiline }: {
  label: string; value: string; onChange: (v: string) => void;
  danger?: boolean; multiline?: boolean;
}) {
  const cls = danger ? "border-[#eab308]" : "";
  if (multiline) {
    return (
      <div className="field">
        <label className="field-label">{label}</label>
        <textarea className={`input ${cls}`} rows={2} value={value} onChange={(e) => onChange(e.target.value)} />
      </div>
    );
  }
  return (
    <div className="field">
      <label className="field-label">{label}</label>
      <input className={`input ${cls}`} value={value} onChange={(e) => onChange(e.target.value)} />
    </div>
  );
}