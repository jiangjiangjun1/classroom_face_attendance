from __future__ import annotations

import argparse
import json
import os
import sys
import urllib.request


def health_payload_is_ready(payload: dict, *, allow_degraded: bool) -> bool:
    data = payload.get("data") or {}
    status = data.get("status")
    if status == "healthy":
        return True
    database = (data.get("checks") or {}).get("database") or {}
    return (
        allow_degraded
        and status == "degraded"
        and database.get("status") == "ok"
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--url",
        default=os.getenv(
            "HEALTHCHECK_URL", "http://127.0.0.1:8000/api/v1/health"
        ),
    )
    parser.add_argument(
        "--allow-degraded",
        action="store_true",
        default=os.getenv("HEALTH_ALLOW_DEGRADED", "false").lower() == "true",
    )
    args = parser.parse_args(argv)
    try:
        with urllib.request.urlopen(args.url, timeout=4) as response:
            payload = json.loads(response.read())
    except Exception:
        print("health unavailable", file=sys.stderr)
        return 1
    status = (payload.get("data") or {}).get("status", "unavailable")
    print(f"health status={status}")
    return 0 if health_payload_is_ready(
        payload, allow_degraded=args.allow_degraded
    ) else 1


if __name__ == "__main__":
    raise SystemExit(main())
