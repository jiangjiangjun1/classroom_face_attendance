import { api, formatShanghaiTime } from "./app.js";

const TASKS_API = "/api/v1/tasks";
const LIFECYCLE_PATHS = {
  end: "/end",
  cancel: "/cancel",
};
const STATUS_LABELS = {
  present: "已签到",
  absent: "未签到",
  unregistered: "未注册",
  consent_missing: "未授权",
  template_unavailable: "模板不可用",
  recognition_failed: "识别失败",
  excused: "免考勤",
  revoked: "已撤销",
};
const TASK_STATE_LABELS = {
  scheduled: "待开始",
  open: "进行中",
  closed: "已结束",
  cancelled: "已取消",
};
const CORRECTION_STATUSES = new Set([
  "present",
  "absent",
  "excused",
  "revoked",
]);

function showGlobalError(message, requestId = "") {
  const region = document.querySelector("#error-region");
  const label = region?.querySelector("[data-error-message]");
  const requestLabel = region?.querySelector("#error-request-id");
  if (!region || !label) {
    return;
  }
  label.textContent = message || "请求未完成，请稍后重试。";
  if (requestLabel) {
    requestLabel.textContent = requestId ? `请求编号：${requestId}` : "";
    requestLabel.hidden = !requestId;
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

async function requestData(path, options = {}) {
  const { response, body } = await api(path, options);
  if (!response.ok || body.code !== 0) {
    const error = new Error(body.message || "请求未完成，请稍后重试。");
    error.requestId = body.request_id || "";
    throw error;
  }
  return body.data;
}

function setInlineMessage(element, message = "") {
  if (!element) {
    return;
  }
  element.textContent = message;
  element.hidden = !message;
}

function setButtonPending(button, pending, pendingLabel = "处理中…") {
  if (!button) {
    return;
  }
  if (!button.dataset.originalLabel) {
    button.dataset.originalLabel = button.textContent.trim();
  }
  button.disabled = pending;
  button.textContent = pending
    ? pendingLabel
    : button.dataset.originalLabel;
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

function displayTime(value) {
  return formatShanghaiTime(value, "--");
}

function inputTimeToIso(value, label) {
  const date = new Date(value);
  if (!value || Number.isNaN(date.getTime())) {
    throw new Error(`请填写有效的${label}。`);
  }
  return date.toISOString();
}

function inputDateValue(date) {
  const pad = (value) => String(value).padStart(2, "0");
  return [
    `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`,
    `T${pad(date.getHours())}:${pad(date.getMinutes())}`,
  ].join("");
}

function taskStateLabel(state) {
  return TASK_STATE_LABELS[state] || state || "未知";
}

function statusChip(status) {
  const item = document.createElement("span");
  item.className = "task-status";
  item.dataset.status = status;
  item.textContent = STATUS_LABELS[status] || status || "未知";
  return item;
}

function initializeNewTaskPage() {
  const form = document.querySelector("#task-create-form");
  if (!form) {
    return;
  }
  const classSelect = document.querySelector("#class_id");
  const courseInput = document.querySelector("#course_name");
  const startInput = document.querySelector("#start_at");
  const endInput = document.querySelector("#end_at");
  const submitButton = document.querySelector("#task-create-submit");
  const loading = document.querySelector("#task-create-loading");
  const errorRegion = document.querySelector("#task-create-error");
  const classEmpty = document.querySelector("#task-class-empty");
  const created = document.querySelector("#task-created");
  const createdQr = document.querySelector("#created-qr");
  const createdPublicId = document.querySelector("#created-public-id");
  const createdLink = document.querySelector("#created-task-link");
  const previewCourse = document.querySelector("#preview-course");
  const previewClass = document.querySelector("#preview-class");
  const previewStart = document.querySelector("#preview-start");
  const previewEnd = document.querySelector("#preview-end");
  const previewState = document.querySelector("#preview-state");
  const previewError = document.querySelector("#task-preview-error");

  const classesAvailable = Boolean(classSelect && classSelect.options.length > 1);
  if (classEmpty) {
    classEmpty.hidden = classesAvailable;
  }
  if (classesAvailable && startInput && endInput) {
    const start = new Date(Date.now() + 5 * 60 * 1000);
    const end = new Date(start.getTime() + 90 * 60 * 1000);
    startInput.value = inputDateValue(start);
    endInput.value = inputDateValue(end);
  }

  function updatePreview() {
    const selectedClass = classSelect?.selectedOptions[0];
    const course = String(courseInput?.value || "").trim();
    const start = startInput?.value ? new Date(startInput.value) : null;
    const end = endInput?.value ? new Date(endInput.value) : null;
    if (previewCourse) {
      previewCourse.textContent = course || "未命名课程";
    }
    if (previewClass) {
      previewClass.textContent =
        selectedClass && selectedClass.value
          ? selectedClass.textContent.trim()
          : "尚未选择";
    }
    if (previewStart) {
      previewStart.textContent = start
        ? displayTime(start.toISOString())
        : "尚未设置";
    }
    if (previewEnd) {
      previewEnd.textContent = end
        ? displayTime(end.toISOString())
        : "尚未设置";
    }
    const validRange = start && end && end > start;
    if (previewState) {
      previewState.textContent = validRange ? "可以发布" : "待完善";
    }
    setInlineMessage(
      previewError,
      start && end && end <= start ? "结束时间必须晚于开始时间。" : "",
    );
  }

  [classSelect, courseInput, startInput, endInput].forEach((control) => {
    control?.addEventListener("input", updatePreview);
    control?.addEventListener("change", updatePreview);
  });
  updatePreview();

  form.addEventListener("submit", async (event) => {
    event.preventDefault();
    clearGlobalError();
    setInlineMessage(errorRegion);
    if (created) {
      created.hidden = true;
    }

    const classId = String(classSelect?.value || "").trim();
    const courseName = String(courseInput?.value || "").trim();
    if (!classId) {
      setInlineMessage(errorRegion, "请选择班级。");
      return;
    }
    if (!courseName || courseName.length > 120) {
      setInlineMessage(errorRegion, "课程名称不能为空且不能超过 120 个字符。");
      return;
    }

    let startAt;
    let endAt;
    try {
      startAt = inputTimeToIso(startInput?.value, "开始时间");
      endAt = inputTimeToIso(endInput?.value, "结束时间");
    } catch (error) {
      setInlineMessage(errorRegion, error.message);
      return;
    }
    if (new Date(startAt) >= new Date(endAt)) {
      setInlineMessage(errorRegion, "结束时间必须晚于开始时间。");
      return;
    }

    if (loading) {
      loading.hidden = false;
    }
    setButtonPending(submitButton, true, "正在发布…");
    try {
      const task = await requestData(TASKS_API, {
        method: "POST",
        body: JSON.stringify({
          class_id: Number(classId),
          course_name: courseName,
          start_at: startAt,
          end_at: endAt,
        }),
      });
      if (previewState) {
        previewState.textContent = `已发布 · ${taskStateLabel(task.state)}`;
      }
      if (createdQr) {
        createdQr.src = `/admin/tasks/${task.id}/qrcode`;
      }
      if (createdPublicId) {
        createdPublicId.textContent = task.public_id;
      }
      if (createdLink) {
        createdLink.href = `/admin/tasks/${task.id}`;
      }
      if (created) {
        created.hidden = false;
        created.scrollIntoView({ block: "nearest", behavior: "smooth" });
      }
    } catch (error) {
      setInlineMessage(errorRegion, error.message);
      showGlobalError(error.message, error.requestId);
    } finally {
      if (loading) {
        loading.hidden = true;
      }
      setButtonPending(submitButton, false);
    }
  });
}

function initializeTaskDetailPage() {
  const page = document.querySelector("#task-detail-page");
  if (!page) {
    return;
  }
  const taskId = Number(page.dataset.taskId);
  const table = document.querySelector("#attendance-results-table");
  const body = document.querySelector("#attendance-results-body");
  const loading = document.querySelector("#task-loading");
  const empty = document.querySelector("#task-empty");
  const emptyTitle = document.querySelector("#task-empty-title");
  const emptyMessage = document.querySelector("#task-empty-message");
  const errorRegion = document.querySelector("#task-error");
  const errorMessage = document.querySelector("#task-error-message");
  const total = document.querySelector("#result-total");
  const stateChip = document.querySelector("#task-state");
  const statusFilter = document.querySelector("#status-filter");
  const actionMessage = document.querySelector("#task-action-message");
  const exportLink = document.querySelector("#export-results");

  const correctionDialog = document.querySelector("#correction-dialog");
  const correctionForm = document.querySelector("#correction-form");
  const correctionStudent = document.querySelector("#correction-student");
  const correctionStudentId = document.querySelector("#correction-student-id");
  const correctionStatus = document.querySelector("#target_status");
  const correctionReason = document.querySelector("#correction-reason");
  const correctionError = document.querySelector("#correction-error");

  const lifecycleDialog = document.querySelector("#lifecycle-dialog");
  const lifecycleForm = document.querySelector("#lifecycle-form");
  const lifecycleTitle = document.querySelector("#lifecycle-title");
  const lifecycleDescription = document.querySelector(
    "#lifecycle-description",
  );
  const lifecycleAction = document.querySelector("#lifecycle-action");
  const lifecycleReason = document.querySelector("#lifecycle-reason");
  const lifecycleError = document.querySelector("#lifecycle-error");

  const state = {
    rows: [],
    summary: {},
    taskState: stateChip?.dataset.state || "",
    request: 0,
    selectedStudent: null,
    lifecycleMode: "",
  };

  function setActionMessage(message = "", success = false) {
    if (!actionMessage) {
      return;
    }
    actionMessage.textContent = message;
    actionMessage.hidden = !message;
    actionMessage.classList.toggle("is-success", success);
  }

  function setResultError(message = "") {
    if (errorMessage) {
      errorMessage.textContent = message || "请稍后重试。";
    }
    if (errorRegion) {
      errorRegion.hidden = !message;
    }
  }

  function renderSummary() {
    if (total) {
      total.textContent = String(state.rows.length);
    }
    document.querySelectorAll("[data-summary-status]").forEach((item) => {
      item.textContent = String(state.summary[item.dataset.summaryStatus] || 0);
    });
  }

  function renderRow(row) {
    const tr = document.createElement("tr");

    const studentCell = document.createElement("td");
    studentCell.className = "task-student";
    const name = document.createElement("strong");
    name.textContent = row.name;
    const studentNo = document.createElement("small");
    studentNo.textContent = `学号 ${row.student_no}`;
    studentCell.append(name, studentNo);

    const statusCell = document.createElement("td");
    statusCell.append(statusChip(row.status));

    const sourceCell = document.createElement("td");
    sourceCell.textContent =
      row.source === "manual"
        ? "教师更正"
        : row.source
          ? "人脸签到"
          : "--";

    const timeCell = document.createElement("td");
    timeCell.className = "task-time";
    if (row.checked_at) {
      const time = document.createElement("span");
      time.textContent = displayTime(row.checked_at);
      timeCell.append(time);
    }
    if (row.last_attempt_at) {
      const attempt = document.createElement("small");
      attempt.textContent = `最近尝试 ${displayTime(row.last_attempt_at)}`;
      if (timeCell.children.length) {
        timeCell.append(document.createElement("br"));
      }
      timeCell.append(attempt);
    }
    if (timeCell.children.length === 0) {
      timeCell.textContent = "--";
    }

    const similarityCell = document.createElement("td");
    const similarity = Number(row.similarity);
    similarityCell.textContent =
      row.similarity !== null &&
      row.similarity !== undefined &&
      Number.isFinite(similarity)
        ? `${(similarity * 100).toFixed(1)}%`
        : "--";

    const evidenceCell = document.createElement("td");
    evidenceCell.className = "task-evidence";
    const evidence = [];
    if (row.last_error_code !== null && row.last_error_code !== undefined) {
      evidence.push(`错误码 ${row.last_error_code}`);
    }
    if (row.last_request_id) {
      evidence.push(`请求 ID ${row.last_request_id}`);
    }
    evidenceCell.textContent = evidence.length ? evidence.join(" · ") : "--";

    const adjustmentCell = document.createElement("td");
    if (row.adjustment?.reason) {
      const note = document.createElement("span");
      note.className = "task-row-note";
      note.textContent = row.adjustment.reason;
      adjustmentCell.append(note);
    } else {
      adjustmentCell.textContent = "--";
    }

    const actionCell = document.createElement("td");
    const action = document.createElement("button");
    action.type = "button";
    action.className = "button task-secondary task-row-button";
    action.textContent = "更正";
    action.dataset.correctStudent = String(row.student_id);
    actionCell.append(action);

    tr.append(
      studentCell,
      statusCell,
      sourceCell,
      timeCell,
      similarityCell,
      evidenceCell,
      adjustmentCell,
      actionCell,
    );
    return tr;
  }

  function renderRows() {
    if (!body) {
      return;
    }
    const filter = statusFilter?.value || "all";
    const visibleRows =
      filter === "all"
        ? state.rows
        : state.rows.filter((row) => row.status === filter);
    body.replaceChildren(...visibleRows.map(renderRow));
    if (table) {
      table.hidden = visibleRows.length === 0;
    }
    if (empty) {
      empty.hidden = visibleRows.length > 0;
    }
    if (visibleRows.length === 0) {
      if (state.rows.length === 0) {
        if (emptyTitle) {
          emptyTitle.textContent = "当前任务还没有应到学生";
        }
        if (emptyMessage) {
          emptyMessage.textContent = "请先维护班级名单。";
        }
      } else {
        if (emptyTitle) {
          emptyTitle.textContent = "当前筛选下没有学生";
        }
        if (emptyMessage) {
          emptyMessage.textContent = "切换状态筛选以查看其他考勤结果。";
        }
      }
    }
  }

  async function loadResults() {
    state.request += 1;
    const requestId = state.request;
    setResultError();
    setActionMessage();
    if (loading) {
      loading.hidden = false;
    }
    if (empty) {
      empty.hidden = true;
    }
    if (table) {
      table.hidden = true;
    }
    try {
      const data = await requestData(
        `${TASKS_API}/${taskId}/attendance`,
      );
      if (requestId !== state.request) {
        return false;
      }
      state.rows = data.rows || [];
      state.summary = data.summary || {};
      state.taskState = data.task?.state || state.taskState;
      if (stateChip) {
        stateChip.dataset.state = state.taskState;
        stateChip.textContent = taskStateLabel(state.taskState);
      }
      renderSummary();
      renderRows();
      return true;
    } catch (error) {
      if (requestId !== state.request) {
        return false;
      }
      state.rows = [];
      state.summary = {};
      renderSummary();
      setResultError(error.message);
      showGlobalError(error.message, error.requestId);
      return false;
    } finally {
      if (requestId === state.request && loading) {
        loading.hidden = true;
      }
    }
  }

  statusFilter?.addEventListener("change", renderRows);

  body?.addEventListener("click", (event) => {
    const button = event.target.closest("[data-correct-student]");
    if (!button) {
      return;
    }
    const studentId = Number(button.dataset.correctStudent);
    const row = state.rows.find((item) => item.student_id === studentId);
    if (!row) {
      return;
    }
    state.selectedStudent = row;
    if (correctionStudent) {
      correctionStudent.textContent =
        `${row.name} · ${row.student_no} · 当前${STATUS_LABELS[row.status] || row.status}`;
    }
    if (correctionStudentId) {
      correctionStudentId.value = String(row.student_id);
    }
    if (correctionStatus) {
      correctionStatus.value = CORRECTION_STATUSES.has(row.status)
        ? row.status
        : "absent";
    }
    if (correctionReason) {
      correctionReason.value = "";
    }
    setInlineMessage(correctionError);
    openDialog("correction-dialog");
    correctionReason?.focus();
  });

  correctionForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    setInlineMessage(correctionError);
    const row = state.selectedStudent;
    const targetStatus = String(correctionStatus?.value || "");
    const reason = String(correctionReason?.value || "").trim();
    if (!row || !CORRECTION_STATUSES.has(targetStatus)) {
      setInlineMessage(correctionError, "请选择有效的目标状态。");
      return;
    }
    if (!reason || reason.length > 120) {
      setInlineMessage(correctionError, "更正原因不能为空且不能超过 120 个字符。");
      return;
    }
    const confirmed = window.confirm(
      `确认将 ${row.name} 的状态更正为“${STATUS_LABELS[targetStatus]}”？`,
    );
    if (!confirmed) {
      return;
    }
    const studentId = row.student_id;
    const submitButton = correctionForm.querySelector('button[type="submit"]');
    setButtonPending(submitButton, true, "保存中…");
    try {
      await requestData(
        `${TASKS_API}/${taskId}/students/${studentId}/adjust`,
        {
          method: "POST",
          body: JSON.stringify({
            target_status: targetStatus,
            reason,
          }),
        },
      );
      closeDialog("correction-dialog");
      const reloaded = await loadResults();
      if (reloaded) {
        setActionMessage(`${row.name} 的考勤状态已更正。`, true);
      }
    } catch (error) {
      setInlineMessage(correctionError, error.message);
      showGlobalError(error.message, error.requestId);
    } finally {
      setButtonPending(submitButton, false);
    }
  });

  function openLifecycleDialog(action) {
    state.lifecycleMode = action;
    const isCancel = action === "cancel";
    if (lifecycleTitle) {
      lifecycleTitle.textContent = isCancel ? "取消任务" : "结束任务";
    }
    if (lifecycleDescription) {
      lifecycleDescription.textContent = isCancel
        ? "取消后任务不可恢复，也不会再接受新的签到。"
        : "结束后任务不可恢复，也不会再接受新的签到。";
    }
    if (lifecycleAction) {
      lifecycleAction.value = action;
    }
    if (lifecycleReason) {
      lifecycleReason.value = "";
    }
    setInlineMessage(lifecycleError);
    openDialog("lifecycle-dialog");
    lifecycleReason?.focus();
  }

  document.querySelectorAll("[data-lifecycle-action]").forEach((button) => {
    button.addEventListener("click", () => {
      openLifecycleDialog(button.dataset.lifecycleAction);
    });
  });

  lifecycleForm?.addEventListener("submit", async (event) => {
    event.preventDefault();
    setInlineMessage(lifecycleError);
    const action = String(lifecycleAction?.value || "");
    const reason = String(lifecycleReason?.value || "").trim();
    if (!["end", "cancel"].includes(action)) {
      setInlineMessage(lifecycleError, "任务操作无效。");
      return;
    }
    if (!reason || reason.length > 120) {
      setInlineMessage(lifecycleError, "操作原因不能为空且不能超过 120 个字符。");
      return;
    }
    const actionLabel = action === "cancel" ? "取消" : "结束";
    if (!window.confirm(`确认${actionLabel}当前任务？此操作不可撤销。`)) {
      return;
    }
    const submitButton = lifecycleForm.querySelector('button[type="submit"]');
    setButtonPending(submitButton, true, "处理中…");
    try {
      await requestData(`${TASKS_API}/${taskId}${LIFECYCLE_PATHS[action]}`, {
        method: "POST",
        body: JSON.stringify({ reason }),
      });
      closeDialog("lifecycle-dialog");
      window.location.reload();
    } catch (error) {
      setInlineMessage(lifecycleError, error.message);
      showGlobalError(error.message, error.requestId);
      setButtonPending(submitButton, false);
    }
  });

  document.querySelectorAll("[data-open-task-dialog]").forEach((button) => {
    button.addEventListener("click", () => {
      openDialog(button.dataset.openTaskDialog);
    });
  });
  document.querySelectorAll("[data-close-task-dialog]").forEach((button) => {
    button.addEventListener("click", () => {
      closeDialog(button.dataset.closeTaskDialog);
    });
  });
  [correctionDialog, lifecycleDialog].forEach((dialog) => {
    dialog?.addEventListener("click", (event) => {
      if (event.target === dialog) {
        dialog.close();
      }
    });
  });

  async function copyText(value, button) {
    const original = button.textContent;
    try {
      await navigator.clipboard.writeText(value);
      button.textContent = "已复制";
    } catch {
      const helper = document.createElement("textarea");
      helper.value = value;
      helper.setAttribute("readonly", "");
      helper.style.position = "fixed";
      helper.style.opacity = "0";
      document.body.append(helper);
      helper.select();
      document.execCommand("copy");
      helper.remove();
      button.textContent = "已复制";
    }
    window.setTimeout(() => {
      button.textContent = original;
    }, 1500);
  }

  document.querySelector("#copy-task-id")?.addEventListener("click", (event) => {
    const value =
      document.querySelector("#task-public-id")?.textContent?.trim() || "";
    copyText(value, event.currentTarget);
  });
  document
    .querySelector("#copy-checkin-path")
    ?.addEventListener("click", (event) => {
      const value =
        document.querySelector("#task-checkin-path")?.textContent?.trim() || "";
      copyText(value, event.currentTarget);
    });
  document.querySelector("#print-task-qr")?.addEventListener("click", () => {
    openDialog("task-qr-dialog");
    window.print();
  });

  if (exportLink?.getAttribute("href")?.endsWith("/export")) {
    exportLink.addEventListener("click", (event) => {
      event.preventDefault();
      window.location.assign(exportLink.href);
    });
  }

  document.querySelectorAll(".task-dialog").forEach((dialog) => {
    dialog.addEventListener("close", () => {
      setInlineMessage(
        dialog.querySelector('[role="alert"]'),
      );
    });
  });

  loadResults();
}

initializeNewTaskPage();
initializeTaskDetailPage();
