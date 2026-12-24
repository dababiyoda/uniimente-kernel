FROM python:3.11-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    GREG_LIVE=false \
    GREG_STATE_DIR=/data/greg

WORKDIR /app

RUN groupadd --system greg && useradd --system --gid greg --home-dir /data/greg --create-home greg \
    && mkdir -p /data/greg && chown -R greg:greg /data/greg

COPY pyproject.toml requirements*.txt ./
RUN pip install --no-cache-dir -r requirements.txt pyyaml "cryptography>=41"

COPY . /app

USER greg
EXPOSE 8765

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD python -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8765/api/status', timeout=3).read()"

CMD ["python", "-m", "greg.app", "--host", "0.0.0.0", "--port", "8765", "--state-dir", "/data/greg"]
