#!/usr/bin/env bash
set -euo pipefail

BACKUP_DIR="${ASHARE_BACKUP_DIR:-/var/lib/a-share-platform/backups}"
STAMP="$(date +%Y%m%d-%H%M%S)"
DB_TMP="$BACKUP_DIR/.ashare-$STAMP.dump.tmp"
DB_BACKUP="$BACKUP_DIR/ashare-$STAMP.dump"
ASSETS_TMP="$BACKUP_DIR/.assets-$STAMP.tar.gz.tmp"
ASSETS_BACKUP="$BACKUP_DIR/assets-$STAMP.tar.gz"

umask 027

cleanup() {
    rm -f "$DB_TMP" "$ASSETS_TMP"
}
trap cleanup EXIT

install -d -m 0750 "$BACKUP_DIR"
pg_dump --format=custom --file="$DB_TMP" ashare
pg_restore --list "$DB_TMP" >/dev/null
mv "$DB_TMP" "$DB_BACKUP"

tar --create --gzip --file="$ASSETS_TMP" \
    --warning=no-file-changed \
    -C /etc a-share-platform \
    -C /var/lib/a-share-platform models
tar --list --gzip --file="$ASSETS_TMP" >/dev/null
mv "$ASSETS_TMP" "$ASSETS_BACKUP"

find "$BACKUP_DIR" -type f \
    \( -name 'ashare-*.dump' -o -name 'assets-*.tar.gz' \) \
    -mtime +7 -delete
