#!/usr/bin/env bash
# scripts/setup_vps_uptime_monitor.sh
# ===================================
# External Cloud Uptime Monitor + Warm Read-Only Snapshot on VPS (Item 6).
#
# Runs independently of the home edge PC every 5 minutes via cron:
#   1. Probes https://conwayagent.net/api/health, /api/facts, /try, /mining
#   2. Saves read-only cloud fallback snapshots (/var/lib/conway-standby/*.json)
#   3. Logs every check to /var/log/conway-uptime.jsonl
#   4. Optionally sends Telegram alert on state change (disabled by default;
#      opt in via ENABLE_TELEGRAM_ALERTS="true" in /etc/conway-monitor.env).

set -euo pipefail

MONITOR_BIN="/usr/local/bin/conway-uptime-check.sh"
ENV_FILE="/etc/conway-monitor.env"
STANDBY_DIR="/var/lib/conway-standby"
STATE_FILE="/var/lib/conway-standby/state.txt"
LOG_FILE="/var/log/conway-uptime.jsonl"

mkdir -p "$STANDBY_DIR"
chmod 750 "$STANDBY_DIR"

if [ ! -f "$ENV_FILE" ]; then
  cat <<'EOF' > "$ENV_FILE"
# Populate with your Telegram bot token and founder chat ID, then chmod 600
ENABLE_TELEGRAM_ALERTS="false"
TELEGRAM_BOT_TOKEN=""
TELEGRAM_CHAT_ID=""
CONWAY_BASE_URL="https://conwayagent.net"
EOF
  chmod 600 "$ENV_FILE"
  echo "[INFO] Created $ENV_FILE (chmod 600). Telegram alerts are disabled by default (ENABLE_TELEGRAM_ALERTS=false)."
fi

cat <<'EOF' > "$MONITOR_BIN"
#!/usr/bin/env bash
set -euo pipefail

ENV_FILE="/etc/conway-monitor.env"
STANDBY_DIR="/var/lib/conway-standby"
STATE_FILE="$STANDBY_DIR/state.txt"
FAIL_FILE="$STANDBY_DIR/fail_count.txt"
LOG_FILE="/var/log/conway-uptime.jsonl"

[ -f "$ENV_FILE" ] && source "$ENV_FILE"
BASE="${CONWAY_BASE_URL:-https://conwayagent.net}"
TS="$(date -u +%Y-%m-%dT%H:%M:%SZ)"

send_tg() {
  [ "${ENABLE_TELEGRAM_ALERTS:-false}" = "true" ] || return 0
  local msg="$1"
  if [ -n "${TELEGRAM_BOT_TOKEN:-}" ] && [ -n "${TELEGRAM_CHAT_ID:-}" ]; then
    curl -sS --max-time 10 -X POST "https://api.telegram.org/bot${TELEGRAM_BOT_TOKEN}/sendMessage" \
      -d "chat_id=${TELEGRAM_CHAT_ID}" \
      --data-urlencode "text=${msg}" >/dev/null 2>&1 || true
  fi
}

check_code() {
  local path="$1"
  local code
  code="$(curl -sS -o /dev/null -w "%{http_code}" --max-time 25 "${BASE}${path}" 2>/dev/null || true)"
  echo "${code:-000}"
}

c_health="$(check_code /api/health)"
c_facts="$(check_code /api/facts)"
c_try="$(check_code /try)"
c_mining="$(check_code /mining)"

all_ok="true"
if [ "$c_health" != "200" ] || [ "$c_facts" != "200" ] || [ "$c_try" != "200" ] || [ "$c_mining" != "200" ]; then
  all_ok="false"
fi

SNAP_SRC=""
if [ "$(curl -sS -o /dev/null -w "%{http_code}" --max-time 5 "http://127.0.0.1:18788/api/health" 2>/dev/null || true)" = "200" ]; then
  SNAP_SRC="http://127.0.0.1:18788"
elif [ "$all_ok" = "true" ] && ! curl -sSI --max-time 6 "${BASE}/api/health" 2>/dev/null | grep -qi "X-Conway-Origin: vps-standby"; then
  SNAP_SRC="${BASE}"
fi
if [ -n "$SNAP_SRC" ]; then
  cache_snap() {
    local route="$1" out="$2"
    curl -fsS --max-time 25 "${SNAP_SRC}${route}" -o "${STANDBY_DIR}/${out}.tmp" 2>/dev/null \
      && [ -s "${STANDBY_DIR}/${out}.tmp" ] \
      && mv "${STANDBY_DIR}/${out}.tmp" "${STANDBY_DIR}/${out}" \
      || rm -f "${STANDBY_DIR}/${out}.tmp"
  }
  cache_snap "/api/facts" "facts.json"
  cache_snap "/api/mining/proof" "mining.json"
  cache_snap "/" "home.html"
  cache_snap "/facts" "facts.html"
  cache_snap "/mining" "mining.html"
  cache_snap "/verified" "verified.html"
  cache_snap "/robots.txt" "robots.txt"
  cache_snap "/sitemap.xml" "sitemap.xml"
fi

printf '{"ts_utc":"%s","ok":%s,"health":%s,"facts":%s,"try":%s,"mining":%s}\n' \
  "$TS" "$all_ok" "$c_health" "$c_facts" "$c_try" "$c_mining" >> "$LOG_FILE"
tail -n 2000 "$LOG_FILE" > "${LOG_FILE}.tmp" && mv "${LOG_FILE}.tmp" "$LOG_FILE"

prev_state="$(cat "$STATE_FILE" 2>/dev/null || echo "OK")"
fails="$(cat "$FAIL_FILE" 2>/dev/null || echo "0")"

if [ "$all_ok" = "true" ]; then
  echo "0" > "$FAIL_FILE"
  if [ "$prev_state" = "DOWN" ]; then
    echo "OK" > "$STATE_FILE"
    send_tg "[CONWAY RECOVERED] ${BASE} is back online at ${TS} (health=${c_health} facts=${c_facts} try=${c_try} mining=${c_mining})."
  fi
else
  fails=$((fails + 1))
  echo "$fails" > "$FAIL_FILE"
  if [ "$fails" -ge 2 ] && [ "$prev_state" != "DOWN" ]; then
    echo "DOWN" > "$STATE_FILE"
    send_tg "[CONWAY ALERT] ${BASE} DOWN at ${TS} (health=${c_health} facts=${c_facts} try=${c_try} mining=${c_mining}). Standby snapshot preserved in ${STANDBY_DIR}."
  fi
fi
EOF

chmod 755 "$MONITOR_BIN"

# Install 5-minute cron job (idempotent)
(crontab -l 2>/dev/null | grep -v "conway-uptime-check.sh" || true; echo "*/5 * * * * $MONITOR_BIN") | crontab -

echo "[OK] External uptime monitor installed. Running initial check now..."
"$MONITOR_BIN"
tail -n 1 "$LOG_FILE"

