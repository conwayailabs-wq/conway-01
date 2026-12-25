#!/usr/bin/env bash
# scripts/deploy_vps_primary.sh
# Safe, reversible deployment of Conway stateless API (:8000) + Public Gateway (:8788)
# directly on the VPS (138.124.86.95), eliminating residential reverse-SSH tunnel jitter.
#
# SECURITY INVARIANT:
#   - NEVER copies or stores Solana private keys or Remote Signer (:8443) on the VPS.
#   - Saves /etc/nginx/sites-enabled/conway-edge.conf.bak before switching upstream.
#   - Verifies local :8000/api/health and :8788/api/facts == 200 BEFORE touching Nginx.
#   - Supports instant rollback: bash scripts/deploy_vps_primary.sh --rollback
set -euo pipefail

REPO_DIR="/opt/conway-repo"
VENV_DIR="/opt/conway-venv"
NGINX_CONF="/etc/nginx/sites-enabled/conway-edge.conf"
NGINX_BAK="/etc/nginx/conway-edge.conf.pre-vps-primary.bak"

if [[ "${1:-}" == "--rollback" ]]; then
  echo "[rollback] Restoring original reverse-SSH Nginx upstream..."
  if [[ -f "$NGINX_BAK" ]]; then
    cp "$NGINX_BAK" "$NGINX_CONF"
    nginx -t && systemctl reload nginx
    systemctl stop conway-gateway.service conway-api.service || true
    echo "[rollback] DONE — traffic routed back to reverse-SSH tunnel (:18788)."
  else
    echo "[rollback] ERROR: backup $NGINX_BAK not found." >&2
    exit 1
  fi
  exit 0
fi

echo "[1/6] Ensuring Python venv at $VENV_DIR..."
if [[ ! -d "$VENV_DIR" ]]; then
  python3 -m venv "$VENV_DIR"
fi
"$VENV_DIR/bin/pip" install --quiet --upgrade pip
"$VENV_DIR/bin/pip" install --quiet -r "$REPO_DIR/requirements.txt"

echo "[2/6] Verifying SQLite DB integrity at $REPO_DIR/data/conway_agent.db..."
if [[ ! -f "$REPO_DIR/data/conway_agent.db" ]]; then
  echo "ERROR: $REPO_DIR/data/conway_agent.db missing. Copy a verified WAL-safe backup first." >&2
  exit 1
fi
"$VENV_DIR/bin/python" -c "import sqlite3; c=sqlite3.connect('$REPO_DIR/data/conway_agent.db'); r=c.execute('PRAGMA integrity_check').fetchone()[0]; assert r=='ok', r; print('DB integrity_check:', r)"

echo "[3/6] Installing hardened systemd units (conway-api + conway-gateway)..."
cat > /etc/systemd/system/conway-api.service <<EOF
[Unit]
Description=Conway Autonomous Agent API (VPS Primary 127.0.0.1:8000, Zero Custody)
After=network-online.target
Wants=network-online.target

[Service]
Type=simple
WorkingDirectory=$REPO_DIR
Environment=PYTHONUNBUFFERED=1
Environment=P2POOL_DATA_API_DIR=/var/lib/p2pool
Environment=MONERO_RPC_URL=http://node.monerodevs.org:18089/json_rpc
ExecStart=$VENV_DIR/bin/python $REPO_DIR/run_server.py
Restart=always
RestartSec=3
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF

cat > /etc/systemd/system/conway-gateway.service <<EOF
[Unit]
Description=Conway Public Allowlist Gateway (VPS Primary 127.0.0.1:8787)
After=conway-api.service
Requires=conway-api.service

[Service]
Type=simple
WorkingDirectory=$REPO_DIR
Environment=GATEWAY_PORT=8787
Environment=GATEWAY_UPSTREAM=http://127.0.0.1:8000
Environment=PYTHONUNBUFFERED=1
ExecStart=$VENV_DIR/bin/python $REPO_DIR/scripts/run_gateway.py
Restart=always
RestartSec=3
NoNewPrivileges=true

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now conway-api.service conway-gateway.service

echo "[4/6] Waiting for local :8000 and :8787 health checks..."
for i in $(seq 1 20); do
  if curl -fsS http://127.0.0.1:8000/api/health >/dev/null && curl -fsS http://127.0.0.1:8787/api/facts >/dev/null; then
    echo "  Local :8000 and :8787 are HEALTHY!"
    break
  fi
  sleep 1
  if [[ "$i" -eq 20 ]]; then
    echo "ERROR: VPS API/Gateway failed local health check — Nginx untouched!" >&2
    journalctl -u conway-api.service -u conway-gateway.service -n 30 --no-pager >&2
    exit 1
  fi
done

echo "[5/6] Backing up Nginx config and switching upstream :18788 -> :8787..."
if [[ ! -f "$NGINX_BAK" ]]; then
  cp "$NGINX_CONF" "$NGINX_BAK"
fi
sed -i 's/127\.0\.0\.1:18788/127.0.0.1:8787/g' "$NGINX_CONF"
nginx -t
systemctl reload nginx

echo "[6/6] Verifying live external HTTPS quote + /facts..."
curl -sS -o /dev/null -w "HTTPS /facts: HTTP %{http_code} in %{time_total}s\n" https://conwayagent.net/facts
curl -sS -o /dev/null -w "HTTPS /api/x402/work: HTTP %{http_code} in %{time_total}s\n" \
  -X POST https://conwayagent.net/api/x402/work \
  -H 'Content-Type: application/json' \
  -H "X-Order-Key: vpsdeployverify$(date +%s)000000001" \
  -d '{"kind":"analysis","request":"deploy verify"}'
echo "[OK] VPS primary deployment active! Rollback anytime with: bash $REPO_DIR/scripts/deploy_vps_primary.sh --rollback"

