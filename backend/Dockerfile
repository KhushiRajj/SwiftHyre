FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    SWIFTHYRE_DATA_PATH=/app/instance/swifthire.sqlite3

WORKDIR /app

RUN addgroup --system swifthire && adduser --system --ingroup swifthire swifthire

COPY pyproject.toml ./
COPY src ./src

RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir . \
    && mkdir -p /app/instance/logs /app/instance/private_uploads/cv /app/instance/private_uploads/documents \
    && chown -R swifthire:swifthire /app

USER swifthire

EXPOSE 5000

HEALTHCHECK --interval=30s --timeout=5s --start-period=15s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:5000/api/health', timeout=3)" || exit 1

CMD ["gunicorn", "--workers", "2", "--worker-class", "gthread", "--threads", "4", "--timeout", "120", "--max-requests", "1000", "--max-requests-jitter", "100", "--bind", "0.0.0.0:5000", "--access-logfile", "-", "--error-logfile", "-", "swifthire:create_app()"]
