# Conway Autonomous Agent — production image (Phase 5 deployment)
# Python 3.11-slim + no build tools at runtime. App runs as non-root user.
FROM python:3.11-slim AS base

ENV PYTHONDONTWRITEBYTECODE=1 \
    PYTHONUNBUFFERED=1 \
    PIP_NO_CACHE_DIR=1

WORKDIR /app

# System deps: none beyond runtime (solders/nacl ship manylinux wheels).
RUN apt-get update \
    && apt-get install -y --no-install-recommends curl \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY . .

# Defense in depth (Phase DOCKER-HARDENING 2026-09-28): refuse to build if any
# secret-bearing file reached the image despite .dockerignore. Build-time only;
# the runtime command and environment are unchanged.
RUN set -e; \
    leaked="$(find /app \( -path /app/.secrets -o -name '.env' -o -name '.env.*' \
        -o -name '*.env' -o -name '*.key' -o -name '*.pem' -o -name '*keypair*.json' \
        -o -name 'signer_auth_token' -o -name '.last_self_code' \
        -o -name 'config_dump.txt' \) -print)"; \
    if [ -n "$leaked" ]; then \
        echo "SECURITY: secret-bearing files in build context, refusing to build:" >&2; \
        echo "$leaked" >&2; exit 1; \
    fi

# Non-root runtime user; /app/data is the only writable mount point.
RUN useradd --create-home --shell /usr/sbin/nologin conway \
    && mkdir -p /app/data \
    && chown -R conway:conway /app
USER conway

ENV CONWAY_DB_PATH=/app/data/conway_agent.db

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=5s --start-period=10s --retries=3 \
    CMD curl -fsS http://127.0.0.1:8000/api/health || exit 1

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
