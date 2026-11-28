from __future__ import annotations

import os

from dotenv import load_dotenv


load_dotenv()


class Config:
    APP_ENV = os.getenv("APP_ENV", "development")
    LOG_LEVEL = os.getenv("LOG_LEVEL", "INFO")
    SECRET_KEY = os.getenv("SECRET_KEY")
    SQLALCHEMY_DATABASE_URI = os.getenv(
        "DATABASE_URL", "sqlite:///instance/attendance.db"
    )
    SQLALCHEMY_TRACK_MODIFICATIONS = False
    AUTO_CREATE_DB = os.getenv("AUTO_CREATE_DB", "true").lower() == "true"
    TEACHER_USERNAME = os.getenv("TEACHER_USERNAME")
    TEACHER_PASSWORD = os.getenv("TEACHER_PASSWORD")
    TEACHER_MUST_CHANGE_PASSWORD = (
        os.getenv("TEACHER_MUST_CHANGE_PASSWORD", "true").lower() == "true"
    )
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = (
        os.getenv("SESSION_COOKIE_SECURE", "true").lower() == "true"
    )
    # Leave room for multipart framing while enforcing a 5 MiB image payload.
    MAX_CONTENT_LENGTH = 6 * 1024 * 1024
    WECHAT_APP_ID = os.getenv("WECHAT_APP_ID")
    WECHAT_APP_SECRET = os.getenv("WECHAT_APP_SECRET")
    WECHAT_MODE = os.getenv("WECHAT_MODE", "live")
    WECHAT_ALLOW_MOCK = os.getenv("WECHAT_ALLOW_MOCK", "false").lower() == "true"
    ENROLLMENT_TOKEN_TTL_SECONDS = int(
        os.getenv("ENROLLMENT_TOKEN_TTL_SECONDS", "600")
    )
    ENROLLMENT_TOKEN_HASH_KEY = os.getenv("ENROLLMENT_TOKEN_HASH_KEY")
    CONSENT_NOTICE_VERSION = os.getenv(
        "CONSENT_NOTICE_VERSION", "2026-11-28-v1"
    )
    FACE_ENGINE = os.getenv("FACE_ENGINE", "mobilenet")
    FACE_ALLOW_MOCK = os.getenv("FACE_ALLOW_MOCK", "false").lower() == "true"
    FACE_MODEL_WEIGHTS = os.getenv("FACE_MODEL_WEIGHTS")
    FACE_MODEL_VERSION = os.getenv(
        "FACE_MODEL_VERSION", "mobilenetv2-face-128-v1"
    )
    FACE_MATCH_THRESHOLD = float(os.getenv("FACE_MATCH_THRESHOLD", "0.75"))
    TEMPLATE_AES_KEY = os.getenv("TEMPLATE_AES_KEY")
    IDEMPOTENCY_WAIT_SECONDS = float(
        os.getenv("IDEMPOTENCY_WAIT_SECONDS", "30")
    )
    IDEMPOTENCY_LEASE_SECONDS = float(
        os.getenv("IDEMPOTENCY_LEASE_SECONDS", "60")
    )
