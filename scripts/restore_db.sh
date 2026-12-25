#!/bin/bash
# scripts/restore_db.sh
# Restores a gzipped SQLite database backup.
set -e
if [ -z "$1" ]; then
  echo "Usage: bash scripts/restore_db.sh <backup_file.db.gz>"
  exit 1
fi

PROJECT_ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
DB_PATH="${PROJECT_ROOT}/data/state.db"
BACKUP_FILE="$1"

if [ ! -f "$BACKUP_FILE" ]; then
  echo "Error: Backup file $BACKUP_FILE not found."
  exit 1
fi

echo "⚠️  WARNING: This will overwrite the current database."
echo "Restoring from $BACKUP_FILE to $DB_PATH..."

# Backup the current one just in case
if [ -f "$DB_PATH" ]; then
  mv "$DB_PATH" "${DB_PATH}.pre_restore.bak"
  echo "Current DB safely moved to ${DB_PATH}.pre_restore.bak"
fi

gunzip -c "$BACKUP_FILE" > "$DB_PATH"
echo "✅ Restore completed successfully."
