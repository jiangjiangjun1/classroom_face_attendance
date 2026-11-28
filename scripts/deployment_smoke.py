from __future__ import annotations

import argparse
import http.cookiejar
import json
import time
import urllib.error
import urllib.request


def _json_request(opener, request):
    with opener.open(request, timeout=5) as response:
        return response.status, json.loads(response.read())


def run_smoke(
    base_url: str,
    *,
    username: str,
    password: str,
    wait_seconds: float = 30,
) -> None:
    base_url = base_url.rstrip("/")
    opener = urllib.request.build_opener(
        urllib.request.HTTPCookieProcessor(http.cookiejar.CookieJar())
    )
    deadline = time.monotonic() + wait_seconds
    while True:
        try:
            status, health = _json_request(
                opener,
                urllib.request.Request(f"{base_url}/api/v1/health"),
            )
            if status == 200 and (health.get("data") or {}).get("status") == "healthy":
                break
        except (OSError, ValueError, urllib.error.URLError):
            pass
        if time.monotonic() >= deadline:
            raise SystemExit("deployment smoke failed: health did not become ready")
        time.sleep(1)

    _, csrf_body = _json_request(
        opener, urllib.request.Request(f"{base_url}/api/v1/auth/csrf")
    )
    csrf_token = csrf_body["data"]["csrf_token"]
    login_request = urllib.request.Request(
        f"{base_url}/api/v1/auth/login",
        data=json.dumps(
            {"username": username, "password": password}
        ).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-CSRF-Token": csrf_token,
        },
        method="POST",
    )
    status, login = _json_request(opener, login_request)
    if status != 200 or login.get("code") != 0:
        raise SystemExit("deployment smoke failed: teacher login failed")
    print("deployment smoke passed: health=healthy login=ok")


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--url", default="http://127.0.0.1:8000")
    parser.add_argument("--username", required=True)
    parser.add_argument("--password", required=True)
    parser.add_argument("--wait-seconds", type=float, default=30)
    args = parser.parse_args()
    run_smoke(
        args.url,
        username=args.username,
        password=args.password,
        wait_seconds=args.wait_seconds,
    )


if __name__ == "__main__":
    main()
