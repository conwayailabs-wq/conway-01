#!/usr/bin/env bash
# scripts/setup_vps_git_autodeploy.sh
# ====================================
# Initializes the bare git receiver (/var/lib/conway-repo.git) and clean checkout
# (/opt/conway-repo) on the VPS so every push to main automatically updates VPS
# scripts, standby responder, nginx failover, and cached snapshots.

set -euo pipefail

BARE_DIR="/var/lib/conway-repo.git"
WORK_DIR="/opt/conway-repo"
DEPLOY_BIN="/usr/local/bin/conway-vps-deploy.sh"

mkdir -p "$BARE_DIR" "$WORK_DIR"
if [ ! -f "$BARE_DIR/HEAD" ]; then
  git init --bare --initial-branch=main "$BARE_DIR"
fi
git --git-dir="$BARE_DIR" symbolic-ref HEAD refs/heads/main

cat <<'EOF' > "$BARE_DIR/hooks/post-receive"
#!/usr/bin/env bash
exec /usr/local/bin/conway-vps-deploy.sh
EOF
chmod 755 "$BARE_DIR/hooks/post-receive"
chmod 755 "$DEPLOY_BIN"

echo "[OK] VPS bare git auto-deploy receiver ready at $BARE_DIR (worktree: $WORK_DIR)."

