from __future__ import annotations

from typing import Any

from flask import g, jsonify


def json_response(
    code: int = 0,
    message: str = "ok",
    data: Any = None,
    request_id: str | None = None,
    http_status: int = 200,
):
    response = jsonify(
        {
            "code": code,
            "message": message,
            "data": data,
            "request_id": request_id or getattr(g, "request_id", None),
        }
    )
    return response, http_status
