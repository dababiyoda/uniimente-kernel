FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PYTHONPATH=/app \
    GREG_LIVE=false \
    GREG_HOME=/data/greg \
    GREG_STATE_DIR=/data/greg

WORKDIR /app

RUN groupadd --system greg && useradd --system --gid greg --home-dir /data/greg --create-home greg \
    && mkdir -p /data/greg && chown -R greg:greg /data/greg

COPY pyproject.toml requirements-dev.txt ./
RUN pip install --no-cache-dir --upgrade pip \
    && pip install --no-cache-dir -r requirements-dev.txt

COPY --chown=greg:greg . /app

USER greg
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; r = urllib.request.urlopen('http://127.0.0.1:8765/api/health', timeout=3); assert r.status == 200"

ENTRYPOINT ["python", "-m", "greg.app"]
CMD ["--host", "0.0.0.0", "--port", "8765", "--body-dir", "/data/greg"]
