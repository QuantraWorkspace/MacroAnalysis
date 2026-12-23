# Macro Terminal web (UI + API) for Cloud Run.
# Build from repo root after `npm run build`.
FROM python:3.12-slim

WORKDIR /app

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PORT=8080 \
    MACRO_WEB_MODE=1 \
    MACRO_BIND_HOST=0.0.0.0 \
    MACRO_PUBLIC_HOSTS=macro.finhubkh.com \
    PYTHONPATH=/app/scripts:/app/py

RUN apt-get update && apt-get install -y --no-install-recommends \
      ca-certificates \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt /app/requirements.txt
RUN pip install --no-cache-dir -r /app/requirements.txt

COPY scripts /app/scripts
COPY py /app/py
COPY data /app/data
COPY web /app/web

# Fail the build if the baked dashboard / feed seeds are missing (seeds hydrate into .local/cache at boot).
RUN test -f /app/web/index.html \
 && test -f /app/web/current.json \
 && test -f /app/data/quantra.db \
 && test -f /app/data/seed/fx-scorecards.json \
 && test -f /app/data/seed/fed.json

EXPOSE 8080

CMD ["python", "scripts/serve_web.py"]
