import { api } from "./app.js";

const AUDIT_API = "/api/v1/audit";
const PRIVACY_API = "/api/v1/privacy/requests";
const RESULT_LABELS = {
  success: "成功",
  failure: "失败",
  failed: "失败",
  denied: "已拒绝",
};
const PRIVACY_STATUS_LABELS = {
  pending: "待处理",
  processing: "处理中",
  completed: "已完成",
  failed: "失败",
};
const PRIVACY_TYPE_LABELS = {
  deletion: "删除",
  export: "数据副本",
};
const ORIGINAL_IMAGE_LABEL = "原图";

const timeFormatter = new Intl.DateTimeFormat("zh-CN", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  second: "2-digit",
  hour12: false,
});

const form = document.querySelector("#audit-filter-form");
const queryInput = document.querySelector("#audit-query");
const eventSelect = document.querySelector("#audit-event-type");
const startInput = document.querySelector("#audit-start-at");
const endInput = document.querySelector("#audit-end-at");
const actorInput = document.querySelector("#audit-actor-id");
const refreshButton = document.querySelector("#audit-refresh");
const filterReset = document.querySelector("#audit-filter-reset");
const auditBody = document.querySelector("#audit-table-body");
const privacyBody = document.querySelector("#privacy-table-body");
const auditLoading = document.querySelector("#audit-loading");
const auditEmpty = document.querySelector("#audit-empty");
const auditError = document.querySelector("#audit-error");
const privacyLoading = document.querySelector("#privacy-loading");
const privacyEmpty = document.querySelector("#privacy-empty");
const privacyError = document.querySelector("#privacy-error");
const auditCount = document.querySelector("#audit-row-count");
const privacyCount = document.querySelector("#privacy-row-count");
const knownEventTypes = new Set();
const globalErrors = new Map();
let auditRequestSequence = 0;
let privacyRequestSequence = 0;

function renderGlobalError() {
  const region = document.querySelector("#error-region");
  const label = region?.querySelector("[data-error-message]");
  const requestLabel = region?.querySelector("#error-request-id");
  if (!region || !label) {
    return;
  }
  const current = [...globalErrors.values()].at(-1);
  if (!current) {
    region.hidden = true;
    return;
  }
  label.textContent = current.message;
  if (requestLabel) {
    requestLabel.textContent = current.requestId
      ? `请求编号：${current.requestId}`
      : "";
    requestLabel.hidden = !current.requestId;
  }
  region.hidden = false;
}

function showGlobalError(message, requestId = "", source = "page") {
  globalErrors.set(source, {
    message: message || "请求未完成，请稍后重试。",
    requestId,
  });
  renderGlobalError();
}

function clearGlobalError(source = "page") {
  globalErrors.delete(source);
  renderGlobalError();
}

async function requestData(path) {
  const { response, body } = await api(path);
  if (!response.ok || body.code !== 0) {
    const error = new Error(body.message || "请求未完成，请稍后重试。");
    error.requestId = body.request_id || "";
    throw error;
  }
  return body.data;
}

function formatTime(value) {
  if (!value) {
    return "--";
  }
  const date = new Date(value);
  return Number.isNaN(date.getTime()) ? "--" : timeFormatter.format(date);
}

function textCell(value, className = "") {
  const cell = document.createElement("td");
  cell.textContent = value ?? "--";
  if (className) {
    cell.className = className;
  }
  return cell;
}

function resultLabel(value) {
  return RESULT_LABELS[value] || value || "未知";
}

function privacyStatusLabel(value) {
  return PRIVACY_STATUS_LABELS[value] || value || "未知";
}

function privacyTypeLabel(value) {
  return PRIVACY_TYPE_LABELS[value] || value || "未知";
}

function detailText(detail) {
  if (detail === null || detail === undefined || detail === "") {
    return "--";
  }
  const serialized =
    typeof detail === "string" ? detail : JSON.stringify(detail);
  return serialized.length > 220
    ? `${serialized.slice(0, 217)}...`
    : serialized;
}

function setAuditState({ loading = false, empty = false, error = "" } = {}) {
  if (auditLoading) {
    auditLoading.hidden = !loading;
  }
  if (auditEmpty) {
    auditEmpty.hidden = !empty;
  }
  if (auditError) {
    auditError.textContent = error;
    auditError.hidden = !error;
  }
}

function setPrivacyState({ loading = false, empty = false, error = "" } = {}) {
  if (privacyLoading) {
    privacyLoading.hidden = !loading;
  }
  if (privacyEmpty) {
    privacyEmpty.hidden = !empty;
  }
  if (privacyError) {
    privacyError.textContent = error;
    privacyError.hidden = !error;
  }
}

function appendCell(row, value, className = "") {
  row.append(textCell(value, className));
}

function appendResultCell(row, value) {
  const cell = document.createElement("td");
  const badge = document.createElement("span");
  badge.className = "audit-result";
  badge.dataset.result = value || "unknown";
  badge.textContent = resultLabel(value);
  cell.append(badge);
  row.append(cell);
}

function appendPrivacyStatusCell(row, value) {
  const cell = document.createElement("td");
  const badge = document.createElement("span");
  badge.className = "audit-privacy-status";
  badge.dataset.status = value || "unknown";
  badge.textContent = privacyStatusLabel(value);
  cell.append(badge);
  row.append(cell);
}

function appendAuditDetailCell(row, detail) {
  const cell = document.createElement("td");
  const value = document.createElement("span");
  value.className = "audit-detail";
  value.textContent = detailText(detail);
  value.title = detailText(detail);
  const badge = document.createElement("span");
  badge.className = "audit-redaction";
  badge.textContent = "已脱敏";
  cell.append(value, badge);
  row.append(cell);
}

function renderAuditRows(rows) {
  const fragment = document.createDocumentFragment();
  rows.forEach((item) => {
    const row = document.createElement("tr");
    appendCell(row, formatTime(item.created_at));
    appendCell(row, item.event_type || "--", "audit-code");
    appendCell(
      row,
      item.actor_type
        ? `${item.actor_type} #${item.actor_id ?? "--"}`
        : item.actor_id ?? "--"
    );
    appendCell(
      row,
      item.resource_type
        ? `${item.resource_type} #${item.resource_id ?? "--"}`
        : item.resource_id ?? "--",
      "audit-code"
    );
    appendResultCell(row, item.result);
    appendCell(row, item.request_id || "--", "audit-code");
    appendAuditDetailCell(row, item.detail);
    const originalCell = textCell(ORIGINAL_IMAGE_LABEL);
    originalCell.title = `${ORIGINAL_IMAGE_LABEL}不展示`;
    originalCell.textContent = "不展示";
    row.append(originalCell);
    fragment.append(row);
  });
  auditBody.replaceChildren(fragment);
  if (auditCount) {
    auditCount.textContent = String(rows.length);
  }
}

function renderPrivacyRows(rows) {
  const fragment = document.createDocumentFragment();
  rows.forEach((item) => {
    const row = document.createElement("tr");
    appendCell(row, `#${item.id}`, "audit-code");
    appendCell(row, `学生 #${item.student_id}`);
    appendCell(row, privacyTypeLabel(item.request_type));
    appendPrivacyStatusCell(row, item.status);
    appendCell(row, item.templates_deleted ?? 0);
    appendCell(row, item.consent_revoked ?? 0);
    appendCell(row, item.identities_deleted ?? 0);
    appendCell(row, item.enrollment_tokens_deleted ?? 0);
    appendCell(row, formatTime(item.requested_at));
    appendCell(row, formatTime(item.completed_at));
    fragment.append(row);
  });
  privacyBody.replaceChildren(fragment);
  if (privacyCount) {
    privacyCount.textContent = String(rows.length);
  }
}

function updateEventOptions(rows) {
  rows.forEach((item) => {
    if (item.event_type) {
      knownEventTypes.add(item.event_type);
    }
  });
  const selected = eventSelect?.value || "";
  const options = [new Option("全部事件", "")];
  [...knownEventTypes]
    .sort((left, right) => left.localeCompare(right))
    .forEach((eventType) => {
      options.push(new Option(eventType, eventType));
    });
  eventSelect?.replaceChildren(...options);
  if (eventSelect && knownEventTypes.has(selected)) {
    eventSelect.value = selected;
  }
}

function formatFilterTime(value, label) {
  if (!value) {
    return "";
  }
  const date = new Date(value);
  if (Number.isNaN(date.getTime())) {
    throw new Error(`请填写有效的${label}。`);
  }
  return date.toISOString();
}

function auditPath() {
  const params = new URLSearchParams();
  const query = String(queryInput?.value || "").trim();
  const eventType = String(eventSelect?.value || "").trim();
  const actorId = String(actorInput?.value || "").trim();
  const startAt = formatFilterTime(startInput?.value, "开始时间");
  const endAt = formatFilterTime(endInput?.value, "结束时间");
  if (query) {
    params.set("q", query);
  }
  if (eventType) {
    params.set("event_type", eventType);
  }
  if (actorId) {
    params.set("actor_id", actorId);
  }
  if (startAt) {
    params.set("start_at", startAt);
  }
  if (endAt) {
    params.set("end_at", endAt);
  }
  const suffix = params.toString();
  return suffix ? `${AUDIT_API}?${suffix}` : AUDIT_API;
}

async function loadAudit() {
  auditRequestSequence += 1;
  const requestSequence = auditRequestSequence;
  setAuditState({ loading: true });
  try {
    const rows = await requestData(auditPath());
    if (requestSequence !== auditRequestSequence) {
      return false;
    }
    updateEventOptions(rows);
    renderAuditRows(rows);
    setAuditState({ empty: rows.length === 0 });
    clearGlobalError("audit");
    return true;
  } catch (error) {
    if (requestSequence !== auditRequestSequence) {
      return false;
    }
    renderAuditRows([]);
    setAuditState({
      error: error.message || "审计日志加载失败，请稍后重试。",
    });
    showGlobalError(error.message, error.requestId, "audit");
    return false;
  }
}

async function loadPrivacy() {
  privacyRequestSequence += 1;
  const requestSequence = privacyRequestSequence;
  setPrivacyState({ loading: true });
  try {
    const rows = await requestData(PRIVACY_API);
    if (requestSequence !== privacyRequestSequence) {
      return false;
    }
    renderPrivacyRows(rows);
    setPrivacyState({ empty: rows.length === 0 });
    clearGlobalError("privacy");
    return true;
  } catch (error) {
    if (requestSequence !== privacyRequestSequence) {
      return false;
    }
    renderPrivacyRows([]);
    setPrivacyState({
      error: error.message || "隐私请求加载失败，请稍后重试。",
    });
    showGlobalError(error.message, error.requestId, "privacy");
    return false;
  }
}

async function refreshAll() {
  if (refreshButton) {
    refreshButton.disabled = true;
  }
  try {
    await Promise.all([loadAudit(), loadPrivacy()]);
  } finally {
    if (refreshButton) {
      refreshButton.disabled = false;
    }
  }
}

form?.addEventListener("submit", async (event) => {
  event.preventDefault();
  const start = startInput?.value ? new Date(startInput.value) : null;
  const end = endInput?.value ? new Date(endInput.value) : null;
  if (start && end && start > end) {
    setAuditState({ error: "结束时间必须晚于开始时间。" });
    return;
  }
  await loadAudit();
});

filterReset?.addEventListener("click", () => {
  window.setTimeout(() => loadAudit(), 0);
});

refreshButton?.addEventListener("click", refreshAll);

refreshAll();
