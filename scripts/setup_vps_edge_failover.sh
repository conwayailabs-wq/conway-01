#!/usr/bin/env bash
# scripts/setup_vps_edge_failover.sh
# ==================================
# Eliminates Cloudflare Error 1033 permanently by running cloudflared 24/7 on
# the VPS (127.0.0.1:8788 -> nginx):
#   - Normal mode (Edge PC reverse SSH tunnel 127.0.0.1:18788 alive):
#       proxies 100% transparently to Edge PC (single SQLite, zero split-brain).
#   - Edge PC offline / reboot / Wi-Fi drop (:18788 unreachable):
#       nginx fails over automatically to 127.0.0.1:18789 (conway-standby.service)
#       serving warm HTML/JSON snapshots from /var/lib/conway-standby (200 OK).

set -euo pipefail

STANDBY_DIR="/var/lib/conway-standby"
STANDBY_BIN="/usr/local/bin/conway-standby-server.py"
NGINX_AVAIL="/etc/nginx/sites-available/conway-edge.conf"
NGINX_ENABLED="/etc/nginx/sites-enabled/conway-edge.conf"

if [ ! -f /etc/cloudflared/token ]; then
  echo "[ERROR] /etc/cloudflared/token missing on VPS." >&2
  exit 1
fi

# 1. Harden sshd keepalives so broken reverse tunnels free 127.0.0.1:18788 within ~45s
cat <<'EOF' > /etc/ssh/sshd_config.d/99-conway-tunnel.conf
ClientAliveInterval 15
ClientAliveCountMax 3
AllowTcpForwarding yes
EOF
sshd -t
systemctl reload ssh || systemctl reload sshd

# 2. Install nginx (without exposing port 80 publicly)
if ! command -v nginx >/dev/null 2>&1; then
  DEBIAN_FRONTEND=noninteractive apt-get update -y
  DEBIAN_FRONTEND=noninteractive apt-get install -y nginx
fi
rm -f /etc/nginx/sites-enabled/default

cat <<'EOF' > "$NGINX_AVAIL"
upstream conway_edge_tunnel {
    server 127.0.0.1:18788 max_fails=2 fail_timeout=5s;
    keepalive 16;
}

server {
    listen 127.0.0.1:8788;
    server_name _;

    client_max_body_size 16m;

    # Only fall back to standby when nginx cannot reach the upstream SSH tunnel (502/504).
    # Legitimate 4xx/402/500 responses from Edge PC pass straight through untouched.
    proxy_intercept_errors off;
    error_page 502 504 = @standby;

    location / {
        proxy_pass http://conway_edge_tunnel;
        proxy_http_version 1.1;
        proxy_set_header Connection "";
        proxy_set_header Host $http_host;
        proxy_set_header X-Forwarded-Proto $scheme;
        proxy_set_header X-Forwarded-For $proxy_add_x_forwarded_for;
        proxy_set_header CF-Connecting-IP $http_cf_connecting_ip;
        proxy_connect_timeout 3s;
        proxy_send_timeout 60s;
        proxy_read_timeout 120s;
        proxy_buffering off;
    }

    location @standby {
        proxy_pass http://127.0.0.1:18789;
        proxy_http_version 1.1;
        proxy_set_header Host $http_host;
        proxy_set_header Connection "";
        proxy_connect_timeout 2s;
        proxy_read_timeout 10s;
    }
}
EOF
ln -sf "$NGINX_AVAIL" "$NGINX_ENABLED"
nginx -t

# 3. Install & start read-only standby responder (127.0.0.1:18789)
mkdir -p "$STANDBY_DIR"
chmod 750 "$STANDBY_DIR"
chmod 755 "$STANDBY_BIN"

cat <<'EOF' > /etc/systemd/system/conway-standby.service
[Unit]
Description=Conway VPS Standby HTTP Cache Responder (127.0.0.1:18789)
After=network.target

[Service]
Type=simple
ExecStart=/usr/bin/python3 /usr/local/bin/conway-standby-server.py
Restart=always
RestartSec=2
MemoryMax=128M
Environment=PYTHONUNBUFFERED=1

[Install]
WantedBy=multi-user.target
EOF

# 4. Ensure cloudflared.service restarts always and exposes local metrics for readiness checks
cat <<'EOF' > /etc/systemd/system/cloudflared.service
[Unit]
Description=Cloudflare Tunnel client (24x7 VPS Edge Anchor)
After=network-online.target nginx.service conway-standby.service
Wants=network-online.target nginx.service

[Service]
TimeoutStartSec=20
Type=notify
ExecStart=/usr/bin/cloudflared --no-autoupdate --metrics 127.0.0.1:20241 tunnel run --token-file /etc/cloudflared/token
Restart=always
RestartSec=5s

[Install]
WantedBy=multi-user.target
EOF

systemctl daemon-reload
systemctl enable --now conway-standby
systemctl enable --now nginx
systemctl restart nginx
systemctl enable --now cloudflared

echo "[OK] VPS Edge Failover active on 127.0.0.1:8788 -> tunnel(:18788) / standby(:18789)."

