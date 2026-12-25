#!/usr/bin/env bash
# Automated PostgreSQL & data backup for ConwayAI OCI deployment
# Recommended cron: 0 3 * * * /opt/conway-ai/deploy/oci/backup_oci.sh >> /var/log/conway-backup.log 2>&1
set -euo pipefail

BACKUP_ROOT="${BACKUP_ROOT:-/opt/conway-backups}"
RETENTION_DAYS="${RETENTION_DAYS:-14}"
TIMESTAMP="$(date -u +%Y%m%d_%H%M%SZ)"
OUT_DIR="${BACKUP_ROOT}/${TIMESTAMP}"

mkdir -p "${OUT_DIR}"
chmod 700 "${OUT_DIR}"

echo "[$(date -u +%FT%TZ)] Starting PostgreSQL dump..."
docker exec conway-postgres pg_dump -U "${POSTGRES_USER:-conway}" -d "${POSTGRES_DB:-conway_prod}" -Fc \
    > "${OUT_DIR}/conway_prod.dump"

sha256sum "${OUT_DIR}/conway_prod.dump" > "${OUT_DIR}/SHA256SUMS.txt"

echo "[$(date -u +%FT%TZ)] Pruning backups older than ${RETENTION_DAYS} days..."
find "${BACKUP_ROOT}" -mindepth 1 -maxdepth 1 -type d -mtime "+${RETENTION_DAYS}" -exec rm -rf {} +

echo "[$(date -u +%FT%TZ)] Backup complete: ${OUT_DIR}/conway_prod.dump"

