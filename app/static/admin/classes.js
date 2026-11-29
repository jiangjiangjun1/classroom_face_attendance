import { api, formatShanghaiTime } from "./app.js";

const csrf =
  document.querySelector('meta[name="csrf-token"]')?.content || "";

const classesPage = document.querySelector("#classes-page");
const importPage = document.querySelector("#roster-import-page");

const state = {
  classes: [],
  classId: null,
  roster: [],
  detail: null,
  detailStudentId: null,
  detailClassId: null,
  detailRequest: 0,
  detailAbortController: null,
  detailActionPending: false,
  rosterRequest: 0,
};

const classSelector = document.querySelector("#class-selector");
const rosterBody = document.querySelector("#roster-body");
const rosterTable = document.querySelector("#roster-table");
const rosterLoading = document.querySelector("#roster-loading");
const rosterEmpty = document.querySelector("#roster-empty");
const rosterEmptyTitle = document.querySelector("#roster-empty-title");
const rosterEmptyCopy = document.querySelector("#roster-empty-copy");
const rosterError = document.querySelector("#roster-error");
const rosterCount = document.querySelector("#roster-count");
const classesLoading = document.querySelector("#class-loading");
const classesEmpty = document.querySelector("#classes-empty");
const classesError = document.querySelector("#classes-error");
const importLink = document.querySelector("#classes-import-link");

const drawer = document.querySelector("#student-detail-drawer");
const drawerLoading = document.querySelector("#t04-loading");
const drawerContent = document.querySelector("#t04-content");
const drawerError = document.querySelector("#t04-error");
const drawerSubtitle = document.querySelector("#student-detail-subtitle");
const drawerSummary = document.querySelector("#t04-summary");
const drawerTemplates = document.querySelector("#t04-templates");
const drawerTimeline = document.querySelector("#t04-timeline");
const drawerReason = document.querySelector("#t04-reason");
const drawerActionMessage = document.querySelector("#t04-action-message");

function valueFrom(form, name) {
  return String(new FormData(form).get(name) || "").trim();
}

function setPending(button, pending, label = "处理中…") {
  if (!button) {
    return;
  }
  if (!button.dataset.originalLabel) {
    button.dataset.originalLabel = button.textContent.trim();
  }
  button.disabled = pending;
  button.textContent = pending ? label : button.dataset.originalLabel;
}

function showGlobalError(message, requestId = "") {
  const region = document.querySelector("#error-region");
  const target = region?.querySelector("[data-error-message]");
  const requestTarget = region?.querySelector("#error-request-id");
  if (!region || !target) {
    return;
  }
  target.textContent = message || "请求未完成，请稍后重试。";
  if (requestTarget) {
    requestTarget.textContent = requestId ? `请求编号：${requestId}` : "";
    requestTarget.hidden = !requestId;
  }
  region.hidden = false;
  region.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function clearGlobalError() {
  const region = document.querySelector("#error-region");
  if (region) {
    region.hidden = true;
  }
}

function setRosterError(message = "") {
  if (!rosterError) {
    return;
  }
  const label = rosterError.querySelector("[data-roster-error-message]");
  if (label) {
    label.textContent = message || "请稍后重试。";
  }
  rosterError.hidden = !message;
}

function setRosterEmptyState(hasClass) {
  if (rosterEmptyTitle) {
    rosterEmptyTitle.textContent = hasClass
      ? "当前班级还没有学生"
      : "请选择班级";
  }
  if (rosterEmptyCopy) {
    rosterEmptyCopy.textContent = hasClass
      ? "可以逐位添加，或通过 Excel 一次导入。"
      : "选择班级后查看学生名单和身份状态。";
  }
}

function updateImportLink() {
  if (!importLink) {
    return;
  }
  importLink.href = state.classId
    ? `/admin/classes/import?class_id=${encodeURIComponent(state.classId)}`
    : "/admin/classes/import";
}

function drawerFeedback(message, requestId = "") {
  return requestId ? `${message}\n请求编号：${requestId}` : message;
}

function setDrawerMessage(message = "", success = false, requestId = "") {
  if (!drawerActionMessage) {
    return;
  }
  drawerActionMessage.textContent = drawerFeedback(message, requestId);
  drawerActionMessage.hidden = !message;
  drawerActionMessage.classList.toggle("is-success", success);
}

function setDrawerError(message = "", requestId = "") {
  if (!drawerError) {
    return;
  }
  drawerError.textContent = drawerFeedback(message, requestId);
  drawerError.hidden = !message;
}

function setDetailActionsPending(pending) {
  const controls = drawer?.querySelectorAll("[data-t04-action]") || [];
  controls.forEach((control) => {
    if (pending) {
      control.dataset.t04PreviouslyDisabled = control.disabled ? "true" : "false";
      control.disabled = true;
    } else {
      control.disabled = control.dataset.t04PreviouslyDisabled === "true";
      delete control.dataset.t04PreviouslyDisabled;
    }
  });
}

function openDialog(id) {
  const dialog = document.getElementById(id);
  if (!dialog) {
    return;
  }
  if (typeof dialog.showModal === "function") {
    dialog.showModal();
  } else {
    dialog.setAttribute("open", "");
  }
}

function closeDialog(id) {
  const dialog = document.getElementById(id);
  if (!dialog) {
    return;
  }
  if (typeof dialog.close === "function") {
    dialog.close();
  } else {
    dialog.removeAttribute("open");
  }
}

async function requestData(path, options = {}) {
  const { response, body } = await api(path, options);
  if (!response.ok || body.code !== 0) {
    const error = new Error(body.message || "请求未完成，请稍后重试。");
    error.requestId = body.request_id || "";
    throw error;
  }
  return body.data;
}

function chip(text, tone) {
  const item = document.createElement("span");
  item.className = `state-chip state-chip--${tone}`;
  item.textContent = text;
  return item;
}

function button(label, action, dataset = {}) {
  const item = document.createElement("button");
  item.type = "button";
  item.className = "button button--secondary button--small";
  item.textContent = label;
  item.dataset.rosterAction = action;
  Object.assign(item.dataset, dataset);
  return item;
}

function renderClasses() {
  if (!classSelector) {
    return;
  }
  const requested = Number(
    classesPage?.dataset.selectedClassId || state.classId || 0,
  );
  classSelector.replaceChildren();
  const placeholder = document.createElement("option");
  placeholder.value = "";
  placeholder.textContent = "请选择班级";
  classSelector.append(placeholder);

  state.classes.forEach((classGroup) => {
    const option = document.createElement("option");
    option.value = String(classGroup.id);
    option.textContent = `${classGroup.name} · ${classGroup.class_code}`;
    classSelector.append(option);
  });

  const availableIds = new Set(state.classes.map((item) => item.id));
  state.classId = availableIds.has(requested)
    ? requested
    : state.classes[0]?.id || null;
  classSelector.value = state.classId ? String(state.classId) : "";

  if (classesEmpty) {
    classesEmpty.hidden = state.classes.length > 0;
  }
  if (rosterTable) {
    rosterTable.hidden = state.classes.length === 0;
  }
}

async function loadClasses(requestedClassId = state.classId) {
  clearGlobalError();
  if (classesLoading) {
    classesLoading.hidden = false;
  }
  if (classesError) {
    classesError.hidden = true;
  }
  try {
    const classes = await requestData("/api/v1/classes");
    state.classes = (classes || []).filter((item) => item.is_active);
    state.classId = requestedClassId || null;
    renderClasses();
    await loadRoster(state.classId);
  } catch (error) {
    if (classesError) {
      const target = classesError.querySelector("[data-classes-error-message]");
      if (target) {
        target.textContent = error.message;
      }
      classesError.hidden = false;
    }
    showGlobalError(error.message, error.requestId);
  } finally {
    if (classesLoading) {
      classesLoading.hidden = true;
    }
  }
}

export function renderRoster(rows) {
  state.roster = rows;
  if (!rosterBody) {
    return;
  }
  rosterBody.replaceChildren();

  if (rosterCount) {
    rosterCount.textContent = `${rows.length} 名学生`;
  }
  if (rosterEmpty) {
    if (rows.length === 0 && state.classId) {
      setRosterEmptyState(true);
    }
    rosterEmpty.hidden = rows.length > 0 || !state.classId;
  }

  rows.forEach((student) => {
    const row = document.createElement("tr");
    row.className = "roster-row";

    const identity = document.createElement("td");
    identity.className = "student-cell";
    const name = document.createElement("strong");
    name.textContent = student.name;
    const studentNo = document.createElement("small");
    studentNo.textContent = `学号 ${student.student_no}`;
    identity.append(name, studentNo);

    const binding = document.createElement("td");
    binding.append(chip(student.bound ? "已绑定" : "未绑定", student.bound ? "ok" : "off"));

    const consent = document.createElement("td");
    consent.append(
      chip(
        student.consent_granted ? "已授权" : "未授权",
        student.consent_granted ? "ok" : "warn",
      ),
    );

    const template = document.createElement("td");
    const templateActive = student.active_template_count > 0;
    template.append(
      chip(
        templateActive
          ? `可用 · ${student.active_template_count}`
          : student.template_status || "未采集",
        templateActive ? "ok" : "warn",
      ),
    );

    const actions = document.createElement("td");
    const actionGroup = document.createElement("div");
    actionGroup.className = "row-actions";
    actionGroup.append(
      button("详情", "detail", { studentId: String(student.student_id) }),
      button("令牌", "token", { studentId: String(student.student_id) }),
      button("编辑", "edit", { studentId: String(student.student_id) }),
    );
    actions.append(actionGroup);

    row.append(identity, binding, consent, template, actions);
    rosterBody.append(row);
  });
}

export async function loadRoster(classId = state.classId) {
  state.classId = classId ? Number(classId) : null;
  updateImportLink();
  state.rosterRequest += 1;
  const requestId = state.rosterRequest;
  setRosterError();
  if (rosterBody) {
    rosterBody.replaceChildren();
  }
  if (rosterCount) {
    rosterCount.textContent = "正在同步";
  }
  if (rosterEmpty) {
    rosterEmpty.hidden = true;
  }

  if (!state.classId) {
    if (rosterLoading) {
      rosterLoading.hidden = true;
    }
    if (rosterEmpty) {
      setRosterEmptyState(false);
      rosterEmpty.hidden = false;
    }
    if (rosterCount) {
      rosterCount.textContent = "0 名学生";
    }
    return;
  }

  if (rosterLoading) {
    rosterLoading.hidden = false;
  }
  try {
    const rows = await requestData(
      `/api/v1/classes/${state.classId}/roster`,
    );
    if (requestId !== state.rosterRequest) {
      return;
    }
    renderRoster(rows || []);
    const url = new URL(window.location.href);
    url.searchParams.set("class_id", String(state.classId));
    window.history.replaceState({}, "", `${url.pathname}${url.search}`);
  } catch (error) {
    if (requestId !== state.rosterRequest) {
      return;
    }
    setRosterError(error.message);
  } finally {
    if (requestId === state.rosterRequest && rosterLoading) {
      rosterLoading.hidden = true;
    }
  }
}

export function renderDrawer(detail, context = null) {
  state.detail = detail;
  if (context) {
    state.detailStudentId = Number(context.studentId);
    state.detailClassId = Number(context.classId);
  }
  if (drawerSubtitle) {
    drawerSubtitle.textContent = `${detail.name} · ${detail.student_no}`;
  }
  if (drawerSummary) {
    drawerSummary.replaceChildren();
    [
      ["绑定状态", detail.binding.bound ? "已绑定" : "未绑定"],
      ["人脸授权", detail.consent.granted ? "已授权" : "未授权"],
      ["模板数量", `${detail.templates.length} 个`],
      [
        "所属班级",
        detail.classes.length > 0
          ? detail.classes.map((item) => item.name).join("、")
          : "暂无",
      ],
    ].forEach(([label, value]) => {
      const wrapper = document.createElement("div");
      const term = document.createElement("dt");
      const description = document.createElement("dd");
      term.textContent = label;
      description.textContent = value;
      wrapper.append(term, description);
      drawerSummary.append(wrapper);
    });
  }

  if (drawerTemplates) {
    drawerTemplates.replaceChildren();
    if (detail.templates.length === 0) {
      const empty = document.createElement("li");
      empty.className = "muted-note";
      empty.textContent = "尚未采集人脸模板。";
      drawerTemplates.append(empty);
    }
    detail.templates.forEach((template) => {
      const item = document.createElement("li");
      item.className = "template-item";
      const copy = document.createElement("span");
      const title = document.createElement("strong");
      title.textContent = `模板 #${template.id}`;
      const meta = document.createElement("small");
      meta.textContent = `${template.status} · ${template.model_version}`;
      copy.append(title, document.createElement("br"), meta);

      const action = document.createElement("button");
      action.type = "button";
      action.className = "button button--small button--secondary";
      const isActive = template.status === "active";
      action.dataset.t04Action = isActive ? "deactivate" : "activate";
      action.dataset.templateId = String(template.id);
      action.textContent = isActive ? "停用" : "启用";
      item.append(copy, action);
      drawerTemplates.append(item);
    });
  }

  if (drawerTimeline) {
    drawerTimeline.replaceChildren();
    if (detail.timeline.length === 0) {
      const empty = document.createElement("li");
      empty.className = "muted-note";
      empty.textContent = "暂无相关操作记录。";
      drawerTimeline.append(empty);
    }
    detail.timeline.slice(0, 8).forEach((event) => {
      const item = document.createElement("li");
      item.className = "timeline-item";
      const copy = document.createElement("span");
      const title = document.createElement("strong");
      title.textContent = event.event_type;
      const meta = document.createElement("small");
      const displayedTime = formatShanghaiTime(
        event.created_at,
        event.created_at || "",
      );
      meta.textContent = `${displayedTime} · ${event.result}`;
      copy.append(title, meta);
      item.append(copy);
      drawerTimeline.append(item);
    });
  }
}

async function openStudentDetail(studentId) {
  state.detailRequest += 1;
  const requestId = state.detailRequest;
  state.detailAbortController?.abort();
  const controller = new AbortController();
  state.detailAbortController = controller;
  state.detail = null;
  openDialog("student-detail-drawer");
  setDrawerError();
  setDrawerMessage();
  if (drawerReason) {
    drawerReason.value = "";
  }
  if (drawerLoading) {
    drawerLoading.hidden = false;
  }
  if (drawerContent) {
    drawerContent.hidden = true;
  }
  if (drawerSubtitle) {
    drawerSubtitle.textContent = "正在读取身份与模板信息…";
  }

  try {
    const classId = state.classId;
    const student = state.roster.find(
      (item) => item.student_id === Number(studentId),
    );
    if (!student || !classId) {
      throw new Error("学生不在当前班级名单中。");
    }
    const detailPath = `/api/v1/classes/${classId}/students/${student.student_id}`;
    const detail = await requestData(detailPath, {
      signal: controller.signal,
    });
    if (requestId !== state.detailRequest) {
      return;
    }
    renderDrawer(detail, {
      studentId: student.student_id,
      classId,
    });
    if (drawerContent) {
      drawerContent.hidden = false;
    }
  } catch (error) {
    if (requestId !== state.detailRequest || error.name === "AbortError") {
      return;
    }
    setDrawerError(error.message, error.requestId);
  } finally {
    if (requestId === state.detailRequest && drawerLoading) {
      drawerLoading.hidden = true;
    }
  }
}

async function issueToken(studentId) {
  clearGlobalError();
  try {
    const data = await requestData("/api/v1/enrollment-tokens", {
      method: "POST",
      body: JSON.stringify({ student_id: Number(studentId) }),
    });
    showToken(data.token, data.expires_at);
  } catch (error) {
    showGlobalError(error.message, error.requestId);
  }
}

function showToken(token, expiresAt = "") {
  const tokenValue = document.querySelector("#token-value");
  const expiry = document.querySelector("#token-expiry");
  if (tokenValue) {
    tokenValue.textContent = token;
  }
  if (expiry) {
    const displayedExpiry = formatShanghaiTime(expiresAt, expiresAt);
    expiry.textContent = expiresAt
      ? `有效期至 ${displayedExpiry}。关闭后需要重新签发。`
      : "一次性令牌，请及时交付学生。";
  }
  openDialog("token-dialog");
}

function studentLifecyclePath(action, studentId, classId = state.classId) {
  const suffixByAction = {
    unbind: "/unbind",
    activate: "/templates/activate",
    deactivate: "/templates/deactivate",
    "re-enrollment": "/re-enrollment",
  };
  const base = `/api/v1/classes/${classId}/students/${studentId}`;
  return `${base}${suffixByAction[action]}`;
}

async function performDetailAction(trigger) {
  const action = trigger.dataset.t04Action;
  if (state.detailActionPending) {
    return;
  }
  const detail = state.detail;
  if (!detail || !state.detailClassId || !action) {
    return;
  }
  const student = {
    student_id: detail.student_id,
    name: detail.name,
  };
  const classId = state.detailClassId;
  const reason = drawerReason?.value.trim() || "";
  if (!reason) {
    setDrawerMessage("请先填写操作原因。");
    drawerReason?.focus();
    return;
  }

  if (
    ["unbind", "deactivate", "re-enrollment"].includes(action) &&
    !window.confirm(
      action === "unbind"
        ? `确认解除 ${student.name} 的微信绑定？`
        : action === "deactivate"
          ? `确认停用 ${student.name} 的这个人脸模板？`
          : `确认让 ${student.name} 重新采集人脸？`,
    )
  ) {
    return;
  }

  setDrawerError();
  setDrawerMessage();
  state.detailActionPending = true;
  setDetailActionsPending(true);
  setPending(trigger, true);
  try {
    const templateId = trigger.dataset.templateId
      ? Number(trigger.dataset.templateId)
      : null;
    const payload = { reason };
    if (templateId) {
      payload.template_id = templateId;
    }
    const data = await requestData(
      studentLifecyclePath(action, student.student_id, classId),
      {
        method: "POST",
        body: JSON.stringify(payload),
      },
    );
    await loadRoster(state.classId);
    if (action === "re-enrollment") {
      closeDialog("student-detail-drawer");
      showToken(data.enrollment_token);
    } else {
      setDrawerMessage("操作已保存，状态已同步。", true);
      await refreshStudentDetail(student.student_id);
    }
  } catch (error) {
    setDrawerMessage(error.message, false, error.requestId);
  } finally {
    setPending(trigger, false);
    state.detailActionPending = false;
    setDetailActionsPending(false);
  }
}

async function refreshStudentDetail(studentId) {
  const classId = state.detailClassId;
  if (!classId) {
    return;
  }
  state.detailRequest += 1;
  const requestId = state.detailRequest;
  try {
    const detail = await requestData(
      `/api/v1/classes/${classId}/students/${Number(studentId)}`,
    );
    if (requestId !== state.detailRequest) {
      return;
    }
    renderDrawer(detail, { studentId, classId });
    if (drawerContent) {
      drawerContent.hidden = false;
    }
  } catch (error) {
    if (requestId !== state.detailRequest) {
      return;
    }
    setDrawerError(error.message, error.requestId);
  }
}

async function submitClassCreate(event) {
  event.preventDefault();
  clearGlobalError();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  const classCode = valueFrom(form, "class_code");
  const name = valueFrom(form, "name");
  if (!classCode || !name) {
    showGlobalError("请填写班级编号和名称。");
    return;
  }
  setPending(submit, true, "创建中…");
  try {
    const data = await requestData("/api/v1/classes", {
      method: "POST",
      body: JSON.stringify({ class_code: classCode, name }),
    });
    form.reset();
    closeDialog("class-create-dialog");
    await loadClasses(data.id);
  } catch (error) {
    showGlobalError(error.message, error.requestId);
  } finally {
    setPending(submit, false);
  }
}

async function submitRosterAdd(event) {
  event.preventDefault();
  clearGlobalError();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  if (!state.classId) {
    showGlobalError("请先选择班级。");
    return;
  }
  const studentNo = valueFrom(form, "student_no");
  const name = valueFrom(form, "name");
  if (!studentNo || !name) {
    showGlobalError("请填写学生学号和姓名。");
    return;
  }
  setPending(submit, true, "添加中…");
  try {
    await requestData(`/api/v1/classes/${state.classId}/roster/students`, {
      method: "POST",
      body: JSON.stringify({ student_no: studentNo, name }),
    });
    form.reset();
    await loadRoster(state.classId);
  } catch (error) {
    showGlobalError(error.message, error.requestId);
  } finally {
    setPending(submit, false);
  }
}

function openStudentEdit(studentId) {
  const student = state.roster.find(
    (item) => item.student_id === Number(studentId),
  );
  const form = document.querySelector("#student-edit-form");
  if (!student || !form) {
    return;
  }
  form.elements.student_id.value = String(student.student_id);
  form.elements.student_no.value = student.student_no;
  form.elements.name.value = student.name;
  openDialog("student-edit-dialog");
  form.elements.name.focus();
}

async function submitStudentEdit(event) {
  event.preventDefault();
  clearGlobalError();
  const form = event.currentTarget;
  const submit = form.querySelector('button[type="submit"]');
  const studentId = Number(form.elements.student_id.value);
  const name = valueFrom(form, "name");
  if (!studentId || !name) {
    showGlobalError("请填写学生姓名。");
    return;
  }
  setPending(submit, true, "保存中…");
  try {
    await requestData(
      `/api/v1/classes/${state.classId}/roster/students/${studentId}`,
      {
        method: "PATCH",
        body: JSON.stringify({ name }),
      },
    );
    closeDialog("student-edit-dialog");
    await loadRoster(state.classId);
    if (drawer?.open && state.detailStudentId === studentId) {
      await refreshStudentDetail(studentId);
    }
  } catch (error) {
    showGlobalError(error.message, error.requestId);
  } finally {
    setPending(submit, false);
  }
}

function showImportResult(message, { success = false, classId = null } = {}) {
  const result = document.querySelector("#import-result");
  if (!result) {
    return;
  }
  result.replaceChildren();
  result.classList.toggle("is-error", !success);
  const headline = document.createElement("strong");
  headline.textContent = success ? "导入完成" : "导入未完成";
  const detail = document.createElement("p");
  detail.textContent = message;
  result.append(headline, detail);
  if (success && classId) {
    const link = document.createElement("a");
    link.href = `/admin/classes?class_id=${classId}`;
    link.textContent = "返回当前班级并查看名单";
    result.append(link);
  }
  result.hidden = false;
}

async function submitRosterImport(event) {
  event.preventDefault();
  const form = event.currentTarget;
  const classId = Number(form.elements.class_id.value);
  const file = form.elements.file.files[0];
  const submit = form.querySelector('button[type="submit"]');
  const loading = document.querySelector("#import-loading");
  if (!classId || !file) {
    showImportResult("请选择目标班级和 Excel 文件。");
    return;
  }

  const formData = new FormData(form);
  formData.delete("class_id");
  if (loading) {
    loading.hidden = false;
  }
  setPending(submit, true, "导入中…");
  try {
    const response = await fetch(
      `/api/v1/classes/${classId}/roster/import`,
      {
        method: "POST",
        credentials: "same-origin",
        headers: {
          "X-CSRF-Token": csrf,
        },
        body: formData,
      },
    );
    const body = await response.json();
    if (body.code === 10002) {
      window.location.assign("/admin/login");
      return;
    }
    if (!response.ok || body.code !== 0) {
      showImportResult(body.message || "导入未完成，请检查文件后重试。");
      return;
    }
    const data = body.data;
    showImportResult(
      `新增 ${data.imported} 名学生，跳过 ${data.skipped} 名已在班级中的学生。`,
      { success: true, classId: data.class_id },
    );
  } catch {
    showImportResult("网络连接失败，请检查网络后重试。");
  } finally {
    if (loading) {
      loading.hidden = true;
    }
    setPending(submit, false);
  }
}

function initializeClassesPage() {
  if (!classesPage) {
    return;
  }
  document.querySelectorAll("[data-open-dialog]").forEach((button) => {
    button.addEventListener("click", () =>
      openDialog(button.dataset.openDialog),
    );
  });
  document.querySelectorAll("[data-close-dialog]").forEach((button) => {
    button.addEventListener("click", () =>
      closeDialog(button.dataset.closeDialog),
    );
  });
  document.querySelectorAll("dialog").forEach((dialog) => {
    dialog.addEventListener("click", (event) => {
      if (event.target === dialog) {
        dialog.close();
      }
    });
  });

  classSelector?.addEventListener("change", () => {
    loadRoster(classSelector.value);
  });
  document
    .querySelector("#class-create-form")
    ?.addEventListener("submit", submitClassCreate);
  document
    .querySelector("#roster-add-form")
    ?.addEventListener("submit", submitRosterAdd);
  document
    .querySelector("#student-edit-form")
    ?.addEventListener("submit", submitStudentEdit);

  rosterBody?.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-roster-action]");
    if (!trigger) {
      return;
    }
    const studentId = trigger.dataset.studentId;
    if (trigger.dataset.rosterAction === "detail") {
      openStudentDetail(studentId);
    } else if (trigger.dataset.rosterAction === "token") {
      issueToken(studentId);
    } else if (trigger.dataset.rosterAction === "edit") {
      openStudentEdit(studentId);
    }
  });

  drawer?.addEventListener("click", (event) => {
    const trigger = event.target.closest("[data-t04-action]");
    if (trigger) {
      performDetailAction(trigger);
    }
  });
  document.querySelector("#copy-token")?.addEventListener("click", async () => {
    const token = document.querySelector("#token-value")?.textContent || "";
    try {
      await navigator.clipboard.writeText(token);
      const buttonTarget = document.querySelector("#copy-token");
      buttonTarget.textContent = "已复制";
      window.setTimeout(() => {
        buttonTarget.textContent = "复制令牌";
      }, 1600);
    } catch {
      showGlobalError("无法自动复制，请手动选择令牌文本。");
    }
  });

  const initialClassId = Number(classesPage.dataset.selectedClassId || 0);
  loadClasses(initialClassId || null);
}

function initializeImportPage() {
  if (!importPage) {
    return;
  }
  const form = document.querySelector("#roster-import-form");
  form?.addEventListener("submit", submitRosterImport);
}

initializeClassesPage();
initializeImportPage();
