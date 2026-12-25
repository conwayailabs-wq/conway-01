#!/usr/bin/env bash
# ConwayAI OCI Always Free ARM64 (Ubuntu 22.04 / 24.04) Host Bootstrap & Hardening
# Run as root or with sudo on the fresh OCI Ampere A1 instance.
set -euo pipefail

echo "[1/6] Updating system packages..."
export DEBIAN_FRONTEND=noninteractive
apt-get update && apt-get upgrade -y
apt-get install -y --no-install-recommends \
    ca-certificates curl gnupg lsb-release ufw fail2ban wireguard unattended-upgrades git jq

echo "[2/6] Installing Docker Engine & Compose v2 plugin (ARM64)..."
if ! command -v docker >/dev/null 2>&1; then
    install -m 0755 -d /etc/apt/keyrings
    curl -fsSL https://download.docker.com/linux/ubuntu/gpg | gpg --dearmor -o /etc/apt/keyrings/docker.gpg
    chmod a+r /etc/apt/keyrings/docker.gpg
    echo "deb [arch=$(dpkg --print-architecture) signed-by=/etc/apt/keyrings/docker.gpg] https://download.docker.com/linux/ubuntu $(. /etc/os-release && echo "$VERSION_CODENAME") stable" \
        > /etc/apt/sources.list.d/docker.list
    apt-get update
    apt-get install -y docker-ce docker-ce-cli containerd.io docker-buildx-plugin docker-compose-plugin
    systemctl enable --now docker
fi

echo "[3/6] Hardening SSH (key-only authentication)..."
sed -i 's/^#\?PasswordAuthentication.*/PasswordAuthentication no/' /etc/ssh/sshd_config
sed -i 's/^#\?PermitRootLogin.*/PermitRootLogin no/' /etc/ssh/sshd_config
sed -i 's/^#\?KbdInteractiveAuthentication.*/KbdInteractiveAuthentication no/' /etc/ssh/sshd_config
systemctl reload ssh || systemctl reload sshd

echo "[4/6] Configuring UFW firewall (zero public app/DB/signer ports)..."
ufw default deny incoming
ufw default allow outgoing
ufw allow 22/tcp comment "SSH key-only"
ufw allow 51820/udp comment "WireGuard private tunnel to remote signer"
ufw --force enable

echo "[5/6] Enabling fail2ban and unattended security updates..."
systemctl enable --now fail2ban
dpkg-reconfigure -f noninteractive unattended-upgrades

echo "[6/6] Preparing /opt/conway-ai workspace..."
mkdir -p /opt/conway-ai /opt/conway-backups
chmod 750 /opt/conway-ai /opt/conway-backups

echo "Bootstrap complete. Next: clone repo into /opt/conway-ai, configure WireGuard + deploy/oci/.env.oci (chmod 600), and run docker compose -f deploy/oci/docker-compose.oci.yml up -d --build"

