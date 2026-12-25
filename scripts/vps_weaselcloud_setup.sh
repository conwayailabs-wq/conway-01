#!/usr/bin/env bash
# scripts/vps_weaselcloud_setup.sh
# =========================================================================
# Setup 24/7 blindado para VPS WeaselCloud (VPS Elara SE - Ubuntu 22.04/24.04)
# Configura:
#   - venv Python + dependencias
#   - systemd Restart=always para FastAPI (:8000), Gateway (:8788) e Agent Daemon
#   - Firewall ufw (bloqueia :8000 e :8788 da internet direta; expoe via Cloudflare Tunnel)
#   - Cron diario de backup SQLite online + PRAGMA integrity_check
#   - Validacao de .env com gateway APInex (https://api.apinex.bond/v1)
# =========================================================================
set -euo pipefail

APP_DIR="${1:-/opt/conway-autonomous-agent}"
WITH_OLLAMA="${2:-}"
RUN_USER="${SUDO_USER:-$USER}"
PYTHON_BIN="${APP_DIR}/venv/bin/python"
BACKUP_DIR="${APP_DIR}/backups"

echo "=== [WEASELCLOUD VPS SETUP] Preparando Conway 24/7 em ${APP_DIR} ==="

if [[ ! -d "${APP_DIR}" ]]; then
  echo "[ERRO] Diretorio ${APP_DIR} nao encontrado. Clone o repositorio primeiro." >&2
  exit 1
fi

sudo apt-get update -y
sudo apt-get install -y python3 python3-venv python3-pip sqlite3 ufw curl zstd

if [[ "${WITH_OLLAMA}" == "--with-ollama" ]]; then
  echo "[->] Instalando/verificando Ollama + llama3.2:1b na VPS..."
  if ! command -v ollama >/dev/null 2>&1; then
    curl -fsSL https://ollama.com/install.sh | sh
  fi
  sudo systemctl enable ollama || true
  sudo systemctl start ollama || true
  sleep 2
  ollama pull llama3.2:1b || true
fi

if [[ ! -x "${PYTHON_BIN}" ]]; then
  python3 -m venv "${APP_DIR}/venv"
fi
"${APP_DIR}/venv/bin/pip" install --upgrade pip
"${APP_DIR}/venv/bin/pip" install -r "${APP_DIR}/requirements.txt"

mkdir -p "${BACKUP_DIR}" "${APP_DIR}/data" "${APP_DIR}/logs"

# 1. Servicos systemd com Restart=always e limite seguro de memoria (8 GB RAM VPS)
sudo tee /etc/systemd/system/conway-web.service > /dev/null <<EOF
[Unit]
Description=Conway FastAPI Server (127.0.0.1:8000)
After=network-online.target
Wants=network-online.target

[Service]
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${PYTHON_BIN} run_server.py
Restart=always
RestartSec=3
MemoryMax=2G
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

sudo tee /etc/systemd/system/conway-gateway.service > /dev/null <<EOF
[Unit]
Description=Conway Public Gateway (127.0.0.1:8788)
After=conway-web.service
Requires=conway-web.service

[Service]
User=${RUN_USER}
WorkingDirectory=${APP_DIR}
ExecStart=${PYTHON_BIN} scripts/run_gateway.py
Restart=always
RestartSec=3
MemoryMax=1G
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

# Nota (A-06): AutonomyLoop e DurableScheduler ja rodam dentro de conway-web.service (main.py).
# Removemos conway-agent.service legado para evitar crash-loop sem __main__ em agent_core.production_runner.
sudo systemctl disable --now conway-agent 2>/dev/null || true
sudo rm -f /etc/systemd/system/conway-agent.service

# 2. Firewall UFW: permite apenas SSH; portas :8000/:8788 ficam privadas para cloudflared
sudo ufw allow 22/tcp >/dev/null || true
sudo ufw deny 8000/tcp >/dev/null || true
sudo ufw deny 8788/tcp >/dev/null || true
echo "y" | sudo ufw enable >/dev/null || true

# 3. Backup diario atomico com PRAGMA integrity_check (retencao 14 dias)
BACKUP_RUNNER="/usr/local/bin/conway-sqlite-backup"
sudo tee "${BACKUP_RUNNER}" > /dev/null <<EOF
#!/usr/bin/env bash
set -euo pipefail
STAMP=\$(date -u +"%Y%m%d_%H%M%S")
SRC="${APP_DIR}/data/conway_agent.db"
if [[ ! -f "\${SRC}" ]]; then
  SRC="${APP_DIR}/conway_agent.db"
fi
if [[ -f "\${SRC}" ]]; then
  DST="${BACKUP_DIR}/conway_agent_\${STAMP}.db"
  "${PYTHON_BIN}" -c "import sqlite3,sys; s=sqlite3.connect(r'\${SRC}'); d=sqlite3.connect(r'\${DST}'); s.backup(d, pages=5000); d.close(); s.close(); c=sqlite3.connect(r'\${DST}'); ok=c.execute('PRAGMA integrity_check').fetchone(); c.close(); sys.exit(0 if ok and ok[0]=='ok' else 1)"
  ls -1t "${BACKUP_DIR}"/conway_agent_*.db 2>/dev/null | tail -n +15 | xargs -r rm -f
fi
EOF
sudo chmod +x "${BACKUP_RUNNER}"
echo "15 3 * * * ${RUN_USER} ${BACKUP_RUNNER} >> ${APP_DIR}/logs/backup_cron.log 2>&1" | sudo tee /etc/cron.d/conway-sqlite-backup > /dev/null

sudo systemctl daemon-reload
sudo systemctl enable conway-web conway-gateway
sudo systemctl restart conway-web conway-gateway

if [[ ! -f "${APP_DIR}/.env" ]] || ! grep -q "OPENAI_API_KEY=" "${APP_DIR}/.env"; then
  echo ""
  echo "[AVISO] Configure ${APP_DIR}/.env com sua chave APInex antes de usar o LLM externo:"
  echo "  LLM_PROVIDER=openai"
  echo "  OPENAI_BASE_URL=https://api.apinex.bond/v1"
  echo "  OPENAI_API_KEY=sk-apx_SUA_CHAVE_AQUI"
  echo "  OPENAI_MODEL=gpt-4o-mini"
fi

echo "[OK] WeaselCloud VPS 24/7 configurada!"

