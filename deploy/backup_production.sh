#!/usr/bin/env bash
# Daily consistent backup for the single-node production SQLite deployment.
# Install as /usr/local/bin/ai-portal-backup.sh and run via ai-portal-backup.timer.
set -euo pipefail

DATA_DIR="${AI_PORTAL_DATA:-/opt/ai-portal/var/portal}"
IDENTITY_DIR="${AI_PORTAL_IDENTITY_DATA:-/opt/ai-portal/var/identity}"
DEST_ROOT="${AI_PORTAL_BACKUP_ROOT:-/opt/ai-portal-backups}"
RETENTION_DAYS="${AI_PORTAL_BACKUP_RETENTION_DAYS:-14}"
STAMP="$(date +%Y%m%d-%H%M%S)"
OUT="$DEST_ROOT/$STAMP"

mkdir -p "$DEST_ROOT" "$OUT/db"
chmod 711 "$DEST_ROOT" "$OUT"
chown ai-portal:ai-portal "$OUT/db"
chmod 700 "$OUT/db"

backup_sqlite() {
  local src="$1"
  local dst="$2"
  [ -f "$src" ] || return 0
  local python_bin="/opt/ai-portal/venv/bin/python"
  if [ ! -x "$python_bin" ]; then
    python_bin="/usr/bin/python3"
  fi
  runuser -u ai-portal -- "$python_bin" - "$src" "$dst" <<'PY'
import sqlite3
import sys
from pathlib import Path

src_path = Path(sys.argv[1])
dst_path = Path(sys.argv[2])
src = sqlite3.connect(f"file:{src_path}?mode=ro", uri=True, timeout=30)
dst = sqlite3.connect(str(dst_path), timeout=30)
with dst:
    src.backup(dst)
dst.close()
src.close()
PY
  chmod 600 "$dst"
}

backup_sqlite "$DATA_DIR/portal.sqlite" "$OUT/db/portal.sqlite"
backup_sqlite "$IDENTITY_DIR/identity.sqlite" "$OUT/db/identity.sqlite"

if [ -d "$DATA_DIR/media" ]; then
  cp -a "$DATA_DIR/media" "$OUT/media"
  chmod -R go-rwx "$OUT/media"
fi
for secret in "$DATA_DIR/lead.key" "$IDENTITY_DIR/session.secret" "$IDENTITY_DIR/jwks.json" "$IDENTITY_DIR/clients"; do
  if [ -e "$secret" ]; then
    cp -a "$secret" "$OUT/"
  fi
done
if [ -f /opt/ai-portal/etc/portal.env ]; then
  cp -a /opt/ai-portal/etc/portal.env "$OUT/portal.env"
  chmod 600 "$OUT/portal.env"
fi
chmod -R go-rwx "$OUT"
chmod 711 "$DEST_ROOT" "$OUT"

# Keep the newest backups within the retention window.
find "$DEST_ROOT" -mindepth 1 -maxdepth 1 -type d -mtime +"$RETENTION_DAYS" -exec rm -rf {} +
echo "backup_complete $OUT"
