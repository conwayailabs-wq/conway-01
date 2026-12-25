#!/usr/bin/env bash
# Phase 5 — OCI Deployment Validation Script
# Run on the OCI ARM64 server after `docker compose -f deploy/oci/docker-compose.oci.yml up -d`.
set -euo pipefail

echo "=== 1. Container Health ==="
docker compose -f deploy/oci/docker-compose.oci.yml ps

echo "=== 2. App & Gateway Loopback Endpoints (inside conway-app namespace) ==="
docker exec conway-app curl -fsS http://127.0.0.1:8000/api/health && echo ""
docker exec conway-app curl -fsS http://127.0.0.1:8788/.well-known/x402.json | head -c 300 && echo ""
docker exec conway-app curl -fsS http://127.0.0.1:8788/.well-known/agent-card.json | head -c 300 && echo ""
docker exec conway-app curl -fsS http://127.0.0.1:8788/api/stats | head -c 200 && echo ""

echo "=== 3. PostgreSQL & Redis ==="
docker exec conway-postgres pg_isready -U "${POSTGRES_USER:-conway}" -d "${POSTGRES_DB:-conway_prod}"
docker exec conway-redis redis-cli ping

echo "=== 4. Security Posture (No public app/DB ports, no PoW miners) ==="
ss -tulnp | grep -E ':(8000|8788|5432|6379|8443)\b' && echo "WARNING: unexpected host port bound!" || echo "OK: no app/DB/signer ports exposed on host."
pgrep -fa "xmrig|monerod|p2pool" && echo "FATAL: PoW miner detected!" && exit 1 || echo "OK: zero PoW mining processes."

echo "=== 5. Remote Signer Tunnel Check (must NOT be localhost on OCI) ==="
SIGNER_URL=$(grep -E '^MAINNET_SIGNER_URL=' deploy/oci/.env.oci | cut -d= -f2- || true)
echo "Configured MAINNET_SIGNER_URL=${SIGNER_URL}"
if [[ -n "${SIGNER_URL}" && "${SIGNER_URL}" != *"127.0.0.1"* && "${SIGNER_URL}" != *"localhost"* ]]; then
    SIGNER_CODE=$(docker exec conway-app curl -s -o /dev/null -w '%{http_code}' --max-time 5 "${SIGNER_URL}/health" || echo "000")
    echo "Remote signer HTTP probe status=${SIGNER_CODE}"
    [[ "${SIGNER_CODE}" != "000" ]] || echo "WARN: remote signer not reachable yet over tunnel"
fi

echo "Phase 5 validation complete."

