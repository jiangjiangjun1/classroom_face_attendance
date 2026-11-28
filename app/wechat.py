from __future__ import annotations

import hashlib
import json
from urllib.parse import urlencode
from urllib.request import urlopen


class WechatError(RuntimeError):
    """Raised when a WeChat login code cannot be exchanged."""


class WechatClient:
    def __init__(
        self,
        *,
        mode: str = "live",
        app_id: str | None = None,
        app_secret: str | None = None,
        timeout_seconds: float = 5.0,
    ) -> None:
        self.mode = mode.lower()
        if self.mode not in {"live", "mock"}:
            raise ValueError("WECHAT_MODE must be 'live' or 'mock'")
        self.app_id = app_id
        self.app_secret = app_secret
        self.timeout_seconds = timeout_seconds

    def exchange_code(self, code: str) -> str:
        normalized_code = str(code).strip()
        if not normalized_code:
            raise WechatError("WeChat login code is required")
        if self.mode == "mock":
            material = f"{self.app_id or 'mock'}:{normalized_code}".encode("utf-8")
            return hashlib.sha256(material).hexdigest()
        if not self.app_id or not self.app_secret:
            raise WechatError("WeChat credentials are not configured")
        query = urlencode(
            {
                "appid": self.app_id,
                "secret": self.app_secret,
                "js_code": normalized_code,
                "grant_type": "authorization_code",
            }
        )
        try:
            with urlopen(
                f"https://api.weixin.qq.com/sns/jscode2session?{query}",
                timeout=self.timeout_seconds,
            ) as response:
                payload = json.loads(response.read().decode("utf-8"))
        except Exception as exc:
            raise WechatError("WeChat login service unavailable") from exc
        openid = str(payload.get("openid", "")).strip()
        if not openid:
            raise WechatError("WeChat login failed")
        return openid


def create_wechat_client(config) -> WechatClient:
    mode = str(config.get("WECHAT_MODE", "live")).lower()
    allow_mock = bool(
        config.get("TESTING")
        or config.get("WECHAT_ALLOW_MOCK")
        or config.get("DEBUG")
    )
    if mode == "mock" and not allow_mock:
        raise RuntimeError("mock WeChat mode is restricted to tests or local demo")
    return WechatClient(
        mode=mode,
        app_id=config.get("WECHAT_APP_ID"),
        app_secret=config.get("WECHAT_APP_SECRET"),
    )
