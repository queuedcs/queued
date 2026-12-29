FROM python:3.12-slim

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    HOST=0.0.0.0 \
    PORT=8798

RUN groupadd --system --gid 10001 queued \
 && useradd --system --uid 10001 --gid queued --home-dir /app --shell /usr/sbin/nologin queued \
 && mkdir -p /app/data /app/owner \
 && chown -R queued:queued /app

WORKDIR /app
COPY --chown=queued:queued . .

USER queued
EXPOSE 8798
VOLUME ["/app/data"]

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
  CMD ["python", "-c", "import urllib.request; urllib.request.urlopen('http://127.0.0.1:8798/healthz', timeout=4)"]

CMD ["python", "-u", "app.py"]
