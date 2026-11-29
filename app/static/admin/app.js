const csrf =
  document.querySelector('meta[name="csrf-token"]')?.content || "";

const shanghaiTimeFormatter = new Intl.DateTimeFormat("en-CA", {
  timeZone: "Asia/Shanghai",
  year: "numeric",
  month: "2-digit",
  day: "2-digit",
  hour: "2-digit",
  minute: "2-digit",
  hour12: false,
});

export function formatShanghaiTime(value, fallback = "--") {
  if (!value) {
    return fallback;
  }
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) {
    return fallback;
  }
  const parts = Object.fromEntries(
    shanghaiTimeFormatter
      .formatToParts(date)
      .filter((part) => part.type !== "literal")
      .map((part) => [part.type, part.value]),
  );
  return `${parts.year}-${parts.month}-${parts.day} ${parts.hour}:${parts.minute}`;
}

export async function api(path, options = {}) {
  const { redirectOnUnauthorized = true, ...fetchOptions } = options;
  const response = await fetch(path, {
    credentials: "same-origin",
    ...fetchOptions,
    headers: {
      "Content-Type": "application/json",
      "X-CSRF-Token": csrf,
      ...(fetchOptions.headers || {}),
    },
  });
  const body = await response.json();
  if (body.code === 10002 && redirectOnUnauthorized) {
    window.location.assign("/admin/login");
  }
  return { response, body };
}

const errorRegion = document.querySelector("#error-region");
const errorMessage = errorRegion?.querySelector("[data-error-message]");
const requestId = errorRegion?.querySelector("#error-request-id");

function clearError() {
  if (errorRegion) {
    errorRegion.hidden = true;
  }
}

function showError(message, id = "") {
  if (!errorRegion || !errorMessage) {
    return;
  }
  errorMessage.textContent = message || "请求未完成，请稍后重试。";
  if (requestId) {
    requestId.textContent = id ? `请求编号：${id}` : "";
    requestId.hidden = !id;
  }
  errorRegion.hidden = false;
  errorRegion.scrollIntoView({ block: "nearest", behavior: "smooth" });
}

function setPending(form, pending, label) {
  const button = form?.querySelector('button[type="submit"]');
  if (!button) {
    return;
  }
  if (!button.dataset.submitLabel) {
    button.dataset.submitLabel = button.textContent.trim();
  }
  button.disabled = pending;
  button.textContent = pending ? label : button.dataset.submitLabel;
}

function formValues(form) {
  return Object.fromEntries(new FormData(form).entries());
}

function responseMessage(body) {
  return body?.message || "请求未完成，请稍后重试。";
}

async function submitLogin(event) {
  event.preventDefault();
  clearError();
  const form = event.currentTarget;
  setPending(form, true, "登录中…");
  try {
    const values = formValues(form);
    const { response, body } = await api("/api/v1/auth/login", {
      method: "POST",
      body: JSON.stringify(values),
      redirectOnUnauthorized: false,
    });
    if (!response.ok || body.code !== 0) {
      showError(responseMessage(body), body.request_id);
      return;
    }
    window.location.assign(
      body.data?.must_change_password
        ? "/admin/change-password"
        : "/admin",
    );
  } catch {
    showError("网络连接失败，请检查网络后重试。");
  } finally {
    setPending(form, false, "登录中…");
  }
}

async function submitPasswordChange(event) {
  event.preventDefault();
  clearError();
  const form = event.currentTarget;
  const values = formValues(form);
  if (values.new_password !== values.confirm_password) {
    showError("两次输入的新密码不一致。");
    return;
  }
  if (values.new_password.length < 12) {
    showError("新密码至少需要 12 个字符。");
    return;
  }

  setPending(form, true, "保存中…");
  try {
    const { response, body } = await api("/api/v1/auth/change-password", {
      method: "POST",
      body: JSON.stringify({
        current_password: values.current_password,
        new_password: values.new_password,
      }),
      redirectOnUnauthorized: false,
    });
    if (!response.ok || body.code !== 0) {
      showError(responseMessage(body), body.request_id);
      return;
    }
    window.location.assign("/admin");
  } catch {
    showError("网络连接失败，请检查网络后重试。");
  } finally {
    setPending(form, false, "保存中…");
  }
}

async function logout() {
  clearError();
  try {
    await api("/api/v1/auth/logout", {
      method: "POST",
      redirectOnUnauthorized: false,
    });
  } finally {
    window.location.assign("/admin/login");
  }
}

document.querySelector("#login-form")?.addEventListener("submit", submitLogin);
document
  .querySelector("#change-password-form")
  ?.addEventListener("submit", submitPasswordChange);

document.querySelectorAll("[data-toggle-password]").forEach((button) => {
  button.addEventListener("click", () => {
    const input = document.getElementById(button.dataset.togglePassword);
    if (!input) {
      return;
    }
    const showing = input.type === "text";
    input.type = showing ? "password" : "text";
    button.textContent = showing ? "显示" : "隐藏";
    button.setAttribute("aria-label", showing ? "显示密码" : "隐藏密码");
  });
});

document.querySelectorAll("[data-dismiss-error]").forEach((button) => {
  button.addEventListener("click", clearError);
});

document.querySelectorAll("[data-logout]").forEach((button) => {
  button.addEventListener("click", logout);
});
