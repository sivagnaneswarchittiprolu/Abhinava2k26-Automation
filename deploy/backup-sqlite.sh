#!/usr/bin/env bash
set -euo pipefail

DB_PATH="${DB_PATH:-/opt/abhinava/data/event.sqlite}"
LOCAL_BACKUP_DIR="${LOCAL_BACKUP_DIR:-/opt/abhinava/backups}"
BACKUP_BUCKET="${BACKUP_BUCKET:-}"
BACKUP_PREFIX="${BACKUP_PREFIX:-abhinava26}"
AWS_REGION="${AWS_REGION:-ap-south-2}"

if [ ! -f "$DB_PATH" ]; then
  echo "[BACKUP] No database found at $DB_PATH yet; skipping."
  exit 0
fi

STAMP="$(date -u +%Y%m%dT%H%M%SZ)"
mkdir -p "$LOCAL_BACKUP_DIR"
chmod 700 "$LOCAL_BACKUP_DIR"

SNAP="$LOCAL_BACKUP_DIR/event-${STAMP}.sqlite"
ARCHIVE="${SNAP}.gz"

# SQLite online backup API is safe while portal.py is actively writing in WAL mode
sqlite3 "$DB_PATH" ".backup '$SNAP'"
gzip -9 "$SNAP"
chmod 600 "$ARCHIVE"

# Keep last 14 days of local snapshots on the encrypted EBS volume
find "$LOCAL_BACKUP_DIR" -name 'event-*.sqlite.gz' -type f -mtime +14 -delete || true
echo "[BACKUP] Saved local snapshot $ARCHIVE"

# Upload to S3 when a bucket and IAM role/credentials are available
if [ -n "$BACKUP_BUCKET" ]; then
  if aws s3 cp "$ARCHIVE" "s3://${BACKUP_BUCKET}/${BACKUP_PREFIX}/event-${STAMP}.sqlite.gz" \
    --region "$AWS_REGION" --only-show-errors 2>/dev/null; then
    echo "[BACKUP] Uploaded s3://${BACKUP_BUCKET}/${BACKUP_PREFIX}/event-${STAMP}.sqlite.gz"
  else
    echo "[BACKUP] S3 upload skipped (no IAM role/credentials attached yet); local EBS snapshot retained."
  fi
fi
