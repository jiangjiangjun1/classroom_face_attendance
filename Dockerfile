FROM python:3.12-slim AS runtime

ARG INSTALL_MODEL_DEPS=true

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1 \
    PIP_DISABLE_PIP_VERSION_CHECK=1

WORKDIR /app

COPY pyproject.toml ./
COPY app ./app
COPY migrations ./migrations
COPY docs ./docs
COPY scripts ./scripts
COPY wsgi.py ./

RUN python -m pip install --upgrade pip \
    && if [ "$INSTALL_MODEL_DEPS" = "true" ]; then \
         python -m pip install ".[model]" "gunicorn>=23,<24"; \
       else \
         python -m pip install . "gunicorn>=23,<24"; \
       fi \
    && groupadd --system app \
    && useradd --system --gid app --home-dir /app app \
    && mkdir -p /app/instance \
    && chown -R app:app /app/instance

USER app

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=20s --retries=3 \
    CMD ["python", "/app/scripts/healthcheck.py"]

CMD ["gunicorn", "--bind", "0.0.0.0:8000", "--workers", "1", "--threads", "4", "--timeout", "120", "--error-logfile", "-", "wsgi:app"]
