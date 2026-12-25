#!/usr/bin/env bash
# scripts/vps_autodeploy_hook.sh
# ==============================
# Git post-receive deploy script for /var/lib/conway-repo.git -> /opt/conway-repo.
# Runs automatically on the VPS whenever a push updates refs/heads/main.

set -euo pipefail

BARE_DIR="/var/lib/conway-repo.git"
WORK_DIR="/opt/conway-repo"
LOG_FILE="/var/log/conway-autodeploy.log"

log_deploy() {
  local ts
  ts="$(date -u +%Y-%m-%dT%H:%M:%SZ)"
  printf '[%s] %s\n' "$ts" "$1" >> "$LOG_FILE"
  echo "[autodeploy] $1"
}

mkdir -p "$WORK_DIR"

OLD_REV=""
NEW_REV=""
TARGET_REF=""

while read -r oldrev newrev refname; do
  if [ "$refname" = "refs/heads/main" ]; then
    OLD_REV="$oldrev"
    NEW_REV="$newrev"
    TARGET_REF="$refname"
  fi
done

# Allow manual invocation without stdin (e.g. initial bootstrap)
if [ -z "$TARGET_REF" ]; then
  if [ "${1:-}" = "--bootstrap" ]; then
    NEW_REV="$(git --git-dir="$BARE_DIR" rev-parse refs/heads/main 2>/dev/null || true)"
    OLD_REV="0000000000000000000000000000000000000000"
    TARGET_REF="refs/heads/main"
  else
    exit 0
  fi
fi

if [ -z "$NEW_REV" ] || [ "$NEW_REV" = "0000000000000000000000000000000000000000" ]; then
  exit 0
fi

git --git-dir="$BARE_DIR" --work-tree="$WORK_DIR" checkout -f main >/dev/null 2>&1

CHANGED_FILES=""
if [ -n "$OLD_REV" ] && [ "$OLD_REV" != "0000000000000000000000000000000000000000" ]; then
  CHANGED_FILES="$(git --git-dir="$BARE_DIR" diff --name-only "$OLD_REV" "$NEW_REV" 2>/dev/null || true)"
else
  CHANGED_FILES="BOOTSTRAP_ALL"
fi

log_deploy "Received push on main: ${OLD_REV:0:7} -> ${NEW_REV:0:7}"

need_standby_restart="false"
need_failover_apply="false"
need_monitor_apply="false"
need_hook_refresh="false"
need_snapshot_refresh="false"

if [ "$CHANGED_FILES" = "BOOTSTRAP_ALL" ]; then
  need_standby_restart="true"
  need_failover_apply="true"
  need_monitor_apply="true"
  need_hook_refresh="true"
  need_snapshot_refresh="true"
else
  while IFS= read -r f; do
    [ -z "$f" ] && continue
    case "$f" in
      scripts/vps_edge_standby_server.py)
        need_standby_restart="true"
        ;;
      scripts/setup_vps_edge_failover.sh)
        need_failover_apply="true"
        ;;
      scripts/setup_vps_uptime_monitor.sh)
        need_monitor_apply="true"
        ;;
      scripts/vps_autodeploy_hook.sh)
        need_hook_refresh="true"
        ;;
      api/*|main.py|docs/public_claims.json)
        need_snapshot_refresh="true"
        ;;
    esac
  done <<< "$CHANGED_FILES"
fi

if [ "$need_hook_refresh" = "true" ] && [ -f "$WORK_DIR/scripts/vps_autodeploy_hook.sh" ]; then
  tr -d '\r' < "$WORK_DIR/scripts/vps_autodeploy_hook.sh" > /usr/local/bin/conway-vps-deploy.sh
  chmod 755 /usr/local/bin/conway-vps-deploy.sh
  log_deploy "Updated /usr/local/bin/conway-vps-deploy.sh"
fi

if [ "$need_standby_restart" = "true" ] && [ -f "$WORK_DIR/scripts/vps_edge_standby_server.py" ]; then
  tr -d '\r' < "$WORK_DIR/scripts/vps_edge_standby_server.py" > /usr/local/bin/conway-standby-server.py
  chmod 755 /usr/local/bin/conway-standby-server.py
  systemctl restart conway-standby
  log_deploy "Updated and restarted conway-standby"
fi

if [ "$need_failover_apply" = "true" ] && [ -f "$WORK_DIR/scripts/setup_vps_edge_failover.sh" ]; then
  tr -d '\r' < "$WORK_DIR/scripts/setup_vps_edge_failover.sh" | bash >/dev/null
  log_deploy "Re-applied setup_vps_edge_failover.sh"
fi

if [ "$need_monitor_apply" = "true" ] && [ -f "$WORK_DIR/scripts/setup_vps_uptime_monitor.sh" ]; then
  tr -d '\r' < "$WORK_DIR/scripts/setup_vps_uptime_monitor.sh" | bash >/dev/null
  log_deploy "Re-applied setup_vps_uptime_monitor.sh"
  need_snapshot_refresh="false"
fi

if [ "$need_snapshot_refresh" = "true" ] && [ -x /usr/local/bin/conway-uptime-check.sh ]; then
  /usr/local/bin/conway-uptime-check.sh >/dev/null 2>&1 || true
  log_deploy "Refreshed /var/lib/conway-standby snapshots"
fi

log_deploy "Auto-deploy complete at ${NEW_REV:0:7}"

