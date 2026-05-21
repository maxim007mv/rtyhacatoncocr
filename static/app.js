const state = {
  documents: [],
  selectedId: null,
  selectedDocument: null,
  selectedDetail: null,
  poller: null,
};

const els = {
  documentsList: document.getElementById("documentsList"),
  documentCount: document.getElementById("documentCount"),
  viewerTitle: document.getElementById("viewerTitle"),
  pdfFrame: document.getElementById("pdfFrame"),
  processBtn: document.getElementById("processBtn"),
  jobBadge: document.getElementById("jobBadge"),
  progressLabel: document.getElementById("progressLabel"),
  progressPages: document.getElementById("progressPages"),
  progressFill: document.getElementById("progressFill"),
  fieldsGrid: document.getElementById("fieldsGrid"),
  summaryText: document.getElementById("summaryText"),
  warningsBox: document.getElementById("warningsBox"),
  rawText: document.getElementById("rawText"),
  rawStats: document.getElementById("rawStats"),
  copyRawBtn: document.getElementById("copyRawBtn"),
  chatMessages: document.getElementById("chatMessages"),
  chatForm: document.getElementById("chatForm"),
  chatInput: document.getElementById("chatInput"),
  chatSendBtn: document.getElementById("chatSendBtn"),
  uploadInput: document.getElementById("uploadInput"),
  refreshBtn: document.getElementById("refreshBtn"),
  ollamaStatus: document.getElementById("ollamaStatus"),
  healthText: document.getElementById("healthText"),
  searchInput: document.getElementById("searchInput"),
};

const documentTemplate = document.getElementById("documentItemTemplate");

init().catch(showFatalError);

async function init() {
  bindEvents();
  await Promise.all([loadHealth(), loadDocuments()]);
}

function bindEvents() {
  els.refreshBtn.addEventListener("click", async () => {
    await loadHealth();
    await loadDocuments();
  });

  els.uploadInput.addEventListener("change", async (event) => {
    const [file] = event.target.files || [];
    if (!file) return;
    await uploadDocument(file);
    event.target.value = "";
  });

  els.processBtn.addEventListener("click", async () => {
    if (!state.selectedId) return;
    els.processBtn.classList.add("is-busy");
    await fetchJson(`/api/documents/${state.selectedId}/process`, { method: "POST" });
    await refreshSelectedDocument();
    startPolling();
  });

  els.copyRawBtn.addEventListener("click", async () => {
    if (!els.rawText.value) return;
    await navigator.clipboard.writeText(els.rawText.value);
    const original = els.copyRawBtn.textContent;
    els.copyRawBtn.textContent = "Copied";
    window.setTimeout(() => {
      els.copyRawBtn.textContent = original;
    }, 1200);
  });

  els.chatForm.addEventListener("submit", async (event) => {
    event.preventDefault();
    if (!state.selectedId || !els.chatInput.value.trim()) return;

    const question = els.chatInput.value.trim();
    pushChatMessage("user", question);
    els.chatInput.value = "";
    els.chatSendBtn.disabled = true;

    try {
      const localAnswer = buildLocalStructuredAnswer(question, state.selectedDetail?.extraction);
      if (localAnswer) {
        pushChatMessage(
          "assistant",
          `${localAnswer.answer}${formatEvidence(localAnswer.evidence_pages)}`
        );
        return;
      }

      const answer = await fetchJson(`/api/documents/${state.selectedId}/chat`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ question }),
      });

      pushChatMessage(
        "assistant",
        `${answer.answer || "Ответ пуст."}${formatEvidence(answer.evidence_pages)}`
      );
    } catch (error) {
      pushChatMessage("assistant", `Ошибка чата: ${error.message}`);
    } finally {
      els.chatSendBtn.disabled = false;
    }
  });

  els.searchInput.addEventListener("input", renderDocuments);
}

async function loadHealth() {
  try {
    const health = await fetchJson("/api/health/models");
    const ready = health.ollama_reachable && Object.values(health.required_models).every(Boolean);
    const available = Object.keys(health.required_models);
    els.ollamaStatus.textContent = ready ? "ready" : "attention";
    els.ollamaStatus.className = `status-pill ${ready ? "status-ready" : "status-error"}`;

    const diagnostics = [
      `URL: ${health.base_url}`,
      `Vision ${available[0]}: ${health.required_models[available[0]] ? "ok" : "missing"}`,
      `Text ${available[1]}: ${health.required_models[available[1]] ? "ok" : "missing"}`,
    ];
    if (health.diagnostics.length) diagnostics.push(...health.diagnostics);
    els.healthText.textContent = diagnostics.join(" | ");
  } catch (error) {
    els.ollamaStatus.textContent = "offline";
    els.ollamaStatus.className = "status-pill status-error";
    els.healthText.textContent = error.message;
  }
}

async function loadDocuments() {
  state.documents = await fetchJson("/api/documents");
  els.documentCount.textContent = `${state.documents.length} docs`;
  renderDocuments();

  if (!state.selectedId && state.documents.length) {
    await selectDocument(state.documents[0].id);
  } else if (state.selectedId) {
    await refreshSelectedDocument();
  }
}

function renderDocuments() {
  const query = els.searchInput.value.trim().toLowerCase();
  const items = state.documents.filter((document) => document.name.toLowerCase().includes(query));
  els.documentsList.innerHTML = "";

  for (const document of items) {
    const fragment = documentTemplate.content.cloneNode(true);
    const button = fragment.querySelector(".document-item");
    const name = fragment.querySelector(".document-name");
    const meta = fragment.querySelector(".document-meta");
    const status = fragment.querySelector(".document-status");

    button.dataset.id = document.id;
    if (document.id === state.selectedId) button.classList.add("active");
    button.addEventListener("click", () => selectDocument(document.id));

    name.textContent = document.name;
    meta.textContent = `${document.source} · ${formatBytes(document.size_bytes)}`;
    status.textContent = document.status;
    status.className = `document-status status-${document.status}`;
    els.documentsList.appendChild(fragment);
  }
}

async function selectDocument(documentId) {
  state.selectedId = documentId;
  renderDocuments();
  await refreshSelectedDocument();
  resetChatIfNeeded();
  startPolling();
}

function resetChatIfNeeded() {
  if (!state.selectedDocument) return;
  if (els.chatMessages.dataset.documentId === state.selectedDocument.id) return;
  els.chatMessages.innerHTML = "";
  els.chatMessages.dataset.documentId = state.selectedDocument.id;
  pushChatMessage("assistant", "Откройте документ, запустите анализ и задайте вопрос по его содержимому.");
}

async function refreshSelectedDocument() {
  if (!state.selectedId) return;
  const detail = await fetchJson(`/api/documents/${state.selectedId}`);
  state.selectedDetail = detail;
  state.selectedDocument = detail.document;
  hydrateViewer(detail);
}

function hydrateViewer(detail) {
  const { document, extraction, job } = detail;
  els.viewerTitle.textContent = document.name;
  els.pdfFrame.src = `/api/documents/${document.id}/file#view=FitH`;
  els.processBtn.disabled = false;
  hydrateJob(job, extraction);
  hydrateExtraction(extraction);
}

function hydrateJob(job, extraction) {
  const status = job?.status || (extraction ? "ready" : "idle");
  const totalPages = job?.total_pages || extraction?.processing_stats?.page_count || 0;
  const currentPage = job?.current_page || (status === "ready" ? totalPages : 0);
  const progress = totalPages ? Math.min(100, Math.round((currentPage / totalPages) * 100)) : 0;
  const isBusy = ["queued", "preprocessing", "ocr", "structuring"].includes(status);

  els.jobBadge.textContent = status;
  els.jobBadge.className = `job-badge job-${status}`;
  els.progressLabel.textContent = job?.note
    ? `${job.status}: ${job.note}`
    : extraction
      ? "Результат готов."
      : "Обработка еще не запускалась.";
  els.progressPages.textContent = totalPages ? `${currentPage}/${totalPages} pages` : "";
  els.progressFill.style.width = `${progress}%`;
  els.processBtn.classList.toggle("is-busy", isBusy);
  if (!isBusy) {
    els.processBtn.classList.remove("is-busy");
  }
}

function hydrateExtraction(extraction) {
  els.fieldsGrid.innerHTML = "";

  if (!extraction) {
    renderField("Тип", "—");
    renderField("Заголовок", "—");
    renderField("Поставщик", "—");
    renderField("Покупатель", "—");
    renderField("ИНН", "—");
    renderField("Даты", "—");
    els.summaryText.textContent = "Пока нет данных.";
    els.warningsBox.classList.add("hidden");
    els.rawText.value = "";
    els.rawStats.textContent = "";
    els.copyRawBtn.disabled = true;
    els.chatInput.disabled = true;
    els.chatSendBtn.disabled = true;
    return;
  }

  renderField("Тип", extraction.document_type || "—", extraction.field_evidence?.document_type);
  renderField("Заголовок", extraction.title || "—", extraction.field_evidence?.title);
  renderField("Поставщик", extraction.supplier || "—", extraction.field_evidence?.supplier);
  renderField("Покупатель", extraction.buyer || "—", extraction.field_evidence?.buyer);
  renderField("ИНН", (extraction.tax_ids?.inn || []).join(", ") || "—", extraction.field_evidence?.inn);
  renderField("КПП", (extraction.tax_ids?.kpp || []).join(", ") || "—", extraction.field_evidence?.kpp);
  renderField("ОГРН", (extraction.tax_ids?.ogrn || []).join(", ") || "—", extraction.field_evidence?.ogrn);
  renderField("Номера", (extraction.numbers || []).slice(0, 6).join(", ") || "—");
  renderField("Даты", (extraction.dates || []).slice(0, 6).join(", ") || "—");
  renderField("Суммы", (extraction.amounts || []).slice(0, 6).join(", ") || "—");

  els.summaryText.textContent = extraction.summary || "Summary пустой.";
  if (extraction.warnings?.length) {
    els.warningsBox.classList.remove("hidden");
    els.warningsBox.textContent = extraction.warnings.join(" | ");
  } else {
    els.warningsBox.classList.add("hidden");
    els.warningsBox.textContent = "";
  }

  els.rawText.value = extraction.raw_text || "";
  const stats = extraction.processing_stats || {};
  els.rawStats.textContent = [
    stats.page_count ? `${stats.page_count} pages` : "",
    stats.text_layer_pages ? `text-layer ${stats.text_layer_pages}` : "",
    stats.ocr_pages ? `vision ${stats.ocr_pages}` : "",
    stats.total_seconds ? `${stats.total_seconds.toFixed(1)}s` : "",
  ].filter(Boolean).join(" · ");

  els.copyRawBtn.disabled = !extraction.raw_text;
  els.chatInput.disabled = false;
  els.chatSendBtn.disabled = false;
}

function renderField(label, value, pages = []) {
  const wrapper = document.createElement("div");
  const dt = document.createElement("dt");
  const dd = document.createElement("dd");
  dt.textContent = label;
  dd.textContent = pages?.length ? `${value} (стр. ${pages.join(", ")})` : value;
  wrapper.append(dt, dd);
  els.fieldsGrid.appendChild(wrapper);
}

function pushChatMessage(role, text) {
  const node = document.createElement("article");
  node.className = `chat-message ${role}`;
  const title = document.createElement("small");
  const body = document.createElement("p");
  title.textContent = role === "user" ? "You" : "Assistant";
  body.textContent = text;
  node.append(title, body);
  els.chatMessages.appendChild(node);
  els.chatMessages.scrollTop = els.chatMessages.scrollHeight;
}

function startPolling() {
  window.clearInterval(state.poller);
  state.poller = window.setInterval(async () => {
    if (!state.selectedId) return;
    await refreshSelectedDocument();
    const status = state.selectedDetail?.job?.status;
    if (!status || status === "ready" || status === "error") {
      window.clearInterval(state.poller);
      await loadDocuments();
    }
  }, 2500);
}

async function uploadDocument(file) {
  const formData = new FormData();
  formData.append("file", file);
  await fetchJson("/api/documents/upload", { method: "POST", body: formData });
  await loadDocuments();
}

async function fetchJson(url, options = {}) {
  const response = await fetch(url, options);
  if (!response.ok) {
    const detail = await safeJson(response);
    const message = detail?.detail || detail?.message || `${response.status} ${response.statusText}`;
    throw new Error(message);
  }
  return response.json();
}

async function safeJson(response) {
  try {
    return await response.json();
  } catch {
    return null;
  }
}

function formatBytes(bytes) {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let value = bytes;
  let unitIndex = 0;
  while (value >= 1024 && unitIndex < units.length - 1) {
    value /= 1024;
    unitIndex += 1;
  }
  return `${value.toFixed(unitIndex === 0 ? 0 : 1)} ${units[unitIndex]}`;
}

function formatEvidence(pages) {
  if (!pages?.length) return "";
  return `\n\nСтраницы: ${pages.join(", ")}`;
}

function showFatalError(error) {
  console.error(error);
  els.ollamaStatus.textContent = "error";
  els.ollamaStatus.className = "status-pill status-error";
  els.healthText.textContent = error.message;
}

function buildLocalStructuredAnswer(question, extraction) {
  if (!extraction) return null;
  const lowered = question.toLowerCase();
  const genericPages = extraction.evidence_pages?.length
    ? extraction.evidence_pages
    : extraction.page_texts?.slice(0, 2).map((page) => page.page_number) || [];

  if (lowered.includes("инн")) {
    if ((lowered.includes("постав") || lowered.includes("исполн")) && extraction.tax_ids?.supplier?.length) {
      return {
        answer: `ИНН поставщика: ${extraction.tax_ids.supplier.join(", ")}`,
        evidence_pages: extraction.field_evidence?.supplier || extraction.field_evidence?.inn || genericPages,
      };
    }
    if ((lowered.includes("покуп") || lowered.includes("заказч")) && extraction.tax_ids?.buyer?.length) {
      return {
        answer: `ИНН покупателя: ${extraction.tax_ids.buyer.join(", ")}`,
        evidence_pages: extraction.field_evidence?.buyer || extraction.field_evidence?.inn || genericPages,
      };
    }
    if (extraction.tax_ids?.inn?.length) {
      return {
        answer: `Найденные ИНН: ${extraction.tax_ids.inn.join(", ")}`,
        evidence_pages: extraction.field_evidence?.inn || genericPages,
      };
    }
  }

  if ((lowered.includes("постав") || lowered.includes("исполн")) && extraction.supplier) {
    return {
      answer: `Поставщик: ${extraction.supplier}`,
      evidence_pages: extraction.field_evidence?.supplier || genericPages,
    };
  }

  if ((lowered.includes("покуп") || lowered.includes("заказч")) && extraction.buyer) {
    return {
      answer: `Покупатель: ${extraction.buyer}`,
      evidence_pages: extraction.field_evidence?.buyer || genericPages,
    };
  }

  if (
    lowered.includes("что за документ")
    || lowered.includes("тип документа")
    || lowered.includes("что это")
    || lowered.includes("о чем документ")
  ) {
    return {
      answer: extraction.summary || extraction.document_type || extraction.title || "Нет данных.",
      evidence_pages: genericPages,
    };
  }

  return null;
}
