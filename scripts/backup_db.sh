#!/bin/bash
# scripts/backup_db.sh
# Creates a safe backup of the SQLite database.
set -e
PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB_PATH="${PROJECT_ROOT}/data/state.db"
BACKUP_DIR="${PROJECT_ROOT}/backups"
TIMESTAMP=$(date +%s)
BACKUP_FILE="${BACKUP_DIR}/state_${TIMESTAMP}.db.gz"

mkdir -p "$BACKUP_DIR"

if [ ! -f "$DB_PATH" ]; then
  echo "Error: Database not found at $DB_PATH"
  exit 1
fi

echo "Locking DB and backing up to $BACKUP_FILE..."
# Using SQLite Online Backup API via CLI to safely copy without locking out writers long
sqlite3 "$DB_PATH" ".backup '${BACKUP_DIR}/temp.db'"
gzip -c "${BACKUP_DIR}/temp.db" > "$BACKUP_FILE"
rm "${BACKUP_DIR}/temp.db"
echo "✅ Backup completed successfully."
