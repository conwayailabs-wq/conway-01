# ConwayAI — OCI Always Free (ARM64) Deployment Runbook

## Arquitetura Recomendada (Segurança + Custo Zero)
- **OCI Ampere A1 (2 OCPUs, 12 GB RAM, Ubuntu 22.04/24.04 ARM64, até 200 GB Block Volume)**:
  - `conway-app` (`FastAPI` + `uvicorn` + `DurableScheduler` + `x402` + Storefront)
  - `conway-gateway` (`scripts/run_gateway.py`, `GATEWAY_BIND=127.0.0.1:8788` no mesmo network namespace)
  - `conway-cloudflared` (Cloudflare Tunnel direto para `127.0.0.1:8788`, **0 portas públicas abertas na OCI**)
  - `conway-postgres` (PostgreSQL 16 ARM64) + `conway-redis` (Redis 7 ARM64)
- **PC1 Local (Fora da OCI — Obrigatório)**:
  - **Remote Signer (`:8443`) + `signer.key`** via túnel privado WireGuard/Tailscale (`10.66.0.2:8443`). **Nunca** copiar `signer.key` ou `.secrets/.env` para a OCI.
  - **Mineração PoW (`monerod`, `p2pool`, `xmrig`) e Ollama local** continuam exclusivamente no PC1/PC2.

---

## Passo a Passo (Quando a VM OCI Estiver Criada)

1. **Criar a VM na Oracle Cloud (Console OCI)**:
   - Shape: `VM.Standard.A1.Flex` (Always Free) → `2 OCPUs`, `12 GB RAM`, `Ubuntu 24.04 Minimal aarch64` (ou `22.04`), Boot Volume `100 GB` (dentro do limite Always Free de 200 GB).
   - Security List / NSG: liberar apenas `22/tcp` (seu IP) e `51820/udp` (WireGuard). **Não abrir** `8000`, `8788`, `5432`, `6379` ou `8443`.
   - Salvar a chave SSH privada em `%USERPROFILE%\.ssh\oci_conway_ed25519`.

2. **Bootstrap do Servidor OCI**:
   ```bash
   ssh -i ~/.ssh/oci_conway_ed25519 ubuntu@<OCI_PUBLIC_IP>
   sudo bash -s < deploy/oci/setup_oci_arm64.sh
   ```

3. **Clonar e Configurar `.env.oci`**:
   ```bash
   cd /opt/conway-ai
   git clone <REPO_URL> .
   cp deploy/oci/env.oci.example deploy/oci/.env.oci
   chmod 600 deploy/oci/.env.oci
   # Preencher POSTGRES_PASSWORD, CLOUDFLARE_TUNNEL_TOKEN, MAINNET_SIGNER_URL (IP do túnel),
   # MAINNET_SIGNER_PUBKEY, MAINNET_SIGNER_TOKEN e API_ADMIN_TOKEN
   nano deploy/oci/.env.oci
   ```

4. **Subir Stack e Validar (Antes de Virar o DNS)**:
   ```bash
   docker compose -f deploy/oci/docker-compose.oci.yml up -d --build
   bash deploy/oci/validate_oci.sh
   ```

5. **Backup Automático Diário (Cron)**:
   ```bash
   (sudo crontab -l 2>/dev/null; echo "0 3 * * * /opt/conway-ai/deploy/oci/backup_oci.sh >> /var/log/conway-backup.log 2>&1") | sudo crontab -
   ```

