#!/usr/bin/env bash
# scripts/deploy_vps_ubuntu_24x7.sh
# ============================================================
# Deploy 24/7 em Cloud VPS (Ubuntu 22.04 / 24.04 LTS) com systemd
# Garante Restart=always para FastAPI (:8000), Public Gateway (:8788)
# e Conway-01 Autonomous Agent Daemon (UCBE v2.6 + 100 Specialists).
# ============================================================
set -euo pipefail

APP_DIR="${1:-/opt/conway-autonomous-agent}"
PYTHON_BIN="${APP_DIR}/venv/bin/python"

echo "=== [CONWAY 24/7 VPS DEPLOY] Configurando servicos systemd em ${APP_DIR} ==="

sudo tee /etc/systemd/system/conway-web.service > /dev/null <<EOF
[Unit]
Description=Conway FastAPI Server (:8000)
After=network.target

[Service]
WorkingDirectory=${APP_DIR}
ExecStart=${PYTHON_BIN} run_server.py
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/conway-gateway.service > /dev/null <<EOF
[Unit]
Description=Conway Public Gateway (:8788)
After=conway-web.service

[Service]
WorkingDirectory=${APP_DIR}
ExecStart=${PYTHON_BIN} scripts/run_gateway.py
Restart=always
RestartSec=3
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

# Note (A-06): AutonomyLoop and DurableScheduler already run inside conway-web.service (main.py).
# Disable/remove legacy conway-agent.service (agent_core/production_runner.py has no __main__ entrypoint).
sudo systemctl disable --now conway-agent 2>/dev/null || true
sudo rm -f /etc/systemd/system/conway-agent.service

sudo systemctl daemon-reload
sudo systemctl enable conway-web conway-gateway
sudo systemctl restart conway-web conway-gateway
echo "[OK] Conway 24/7 systemd services active and enabled on boot!"

