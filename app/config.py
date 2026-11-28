from __future__ import annotations

import os

from dotenv import load_dotenv


load_dotenv()


class Config:
    SECRET_KEY = os.getenv("SECRET_KEY", "dev-only-change-me")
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
    MAX_CONTENT_LENGTH = 5 * 1024 * 1024
    WECHAT_APP_ID = os.getenv("WECHAT_APP_ID")
    WECHAT_APP_SECRET = os.getenv("WECHAT_APP_SECRET")
    WECHAT_MODE = os.getenv("WECHAT_MODE", "live")
    FACE_ENGINE = os.getenv("FACE_ENGINE", "mobilenet")
    FACE_MODEL_WEIGHTS = os.getenv("FACE_MODEL_WEIGHTS")
    FACE_MATCH_THRESHOLD = float(os.getenv("FACE_MATCH_THRESHOLD", "0.75"))
    TEMPLATE_AES_KEY = os.getenv("TEMPLATE_AES_KEY")
