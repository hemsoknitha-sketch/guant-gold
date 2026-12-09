#!/usr/bin/env bash
# Backup-QuantGoldVPS.sh
# Full backup of the Quant Gold system on the VPS.
# Run on the VPS via SSH (hemsoknitha@quant-gold). NEVER stops or
# restarts the service, NEVER deletes anything, safe to re-run.
# The backup tarball contains the FULL source tree (code, tests,
# configs, .env, a consistent copy of bot_database.db), the systemd
# unit file (if found), plus MANIFEST.txt (sha256 of every file)
# and GIT-INFO.txt (branch, HEAD, last 5 commits, tracked status).
# Usage:
#   ./Backup-QuantGoldVPS.sh [source-dir]
#   source-dir defaults to ~/quant-gold (pass a test dir to test it).
# Pure ASCII. Requires: tar, gzip, sha256sum, find, sort, git.
# sqlite3 CLI or python3 is used for a consistent DB snapshot.
set -euo pipefail

SRC="${1:-$HOME/quant-gold}"
STAMP="$(date +%Y%m%d-%H%M%S)"
BACKUP_DIR="$HOME/backups"
OUT="$BACKUP_DIR/quant-gold-full-backup-$STAMP.tar.gz"

if [ ! -d "$SRC" ]; then
    echo "ERROR: source dir not found: $SRC"
    exit 1
fi

mkdir -p "$BACKUP_DIR"
# Never silently overwrite an earlier backup: two runs inside the
# same second share a timestamp, so append -2, -3, ... if needed.
N=2
while [ -e "$OUT" ]; do
    OUT="$BACKUP_DIR/quant-gold-full-backup-$STAMP-$N.tar.gz"
    N=$((N + 1))
done
STAGE="$(mktemp -d)"
trap 'rm -rf "$STAGE"' EXIT
ROOT="$STAGE/quant-gold-full-backup-$STAMP"
mkdir -p "$ROOT/quant-gold"

echo "Backing up: $SRC"
echo "Staging in: $STAGE"

# --- 1. Copy the full tree, excluding what must not be backed up ---
# Excluded: .git/ contents (GIT-INFO.txt covers it), __pycache__/ and
# *.pyc, the top-level backups/ dir (no recursion), *.log files and
# logs/ dirs.
tar --exclude='./.git' \
    --exclude='./__pycache__' --exclude='*/__pycache__' \
    --exclude='*.pyc' \
    --exclude='./backups' \
    --exclude='*.log' --exclude='./logs' --exclude='*/logs' \
    -cf - -C "$SRC" . | tar -xf - -C "$ROOT/quant-gold"

# --- 2. Consistent snapshot of the live SQLite DB ---
# The service keeps running. NEVER copy the live DB file directly.
DB_SRC="$SRC/bot_database.db"
DB_DST="$ROOT/quant-gold/bot_database.db"
DB_NOTE=""
if [ -f "$DB_SRC" ]; then
    if command -v sqlite3 >/dev/null 2>&1; then
        sqlite3 "$DB_SRC" ".backup '$DB_DST'"
        echo "DB: consistent snapshot via sqlite3 CLI."
    elif command -v python3 >/dev/null 2>&1; then
        python3 - "$DB_SRC" "$DB_DST" <<'PYEOF'
import sqlite3
import sys
src_path, dst_path = sys.argv[1], sys.argv[2]
src = sqlite3.connect("file:%s?mode=ro" % src_path, uri=True)
dst = sqlite3.connect(dst_path)
src.backup(dst)
dst.close()
src.close()
PYEOF
        echo "DB: consistent snapshot via python3 sqlite3 backup API."
    else
        DB_NOTE="WARNING: neither sqlite3 CLI nor python3 is available, so bot_database.db was copied as a plain file while the service runs. It may be INCONSISTENT (partial write). Treat it as a last-resort copy only."
        echo "$DB_NOTE"
    fi
else
    echo "DB: no bot_database.db found in $SRC (nothing to snapshot)."
fi
if [ -n "$DB_NOTE" ]; then
    echo "$DB_NOTE" > "$ROOT/DB-NOTE.txt"
fi

# --- 3. Systemd unit file (if present) ---
UNIT=""
if [ -f /etc/systemd/system/quant-gold.service ]; then
    UNIT="/etc/systemd/system/quant-gold.service"
elif [ -f "$HOME/.config/systemd/user/quant-gold.service" ]; then
    UNIT="$HOME/.config/systemd/user/quant-gold.service"
fi
if [ -n "$UNIT" ]; then
    mkdir -p "$ROOT/systemd"
    cp "$UNIT" "$ROOT/systemd/quant-gold.service"
    echo "Systemd unit copied from: $UNIT"
else
    echo "Systemd unit not found (looked in /etc/systemd/system/ and ~/.config/systemd/user/)."
fi

# --- 4. GIT-INFO.txt (branch, HEAD, last 5 commits, tracked status) ---
{
    echo "branch: $(git -C "$SRC" branch --show-current 2>/dev/null || echo unknown)"
    echo "HEAD: $(git -C "$SRC" rev-parse HEAD 2>/dev/null || echo unknown)"
    echo "--- git log (last 5) ---"
    git -C "$SRC" log --oneline -5 2>/dev/null || echo "(no git log available)"
    echo "--- git status (tracked files only) ---"
    git -C "$SRC" status --porcelain --untracked-files=no 2>/dev/null || echo "(no git status available)"
} > "$ROOT/GIT-INFO.txt"

# --- 5. MANIFEST.txt (sorted file list + sha256 of every file) ---
(cd "$ROOT/quant-gold" && find . -type f -print0 | sort -z | xargs -0 sha256sum) > "$ROOT/MANIFEST.txt"

# --- 6. Create the tarball ---
tar -czf "$OUT" -C "$STAGE" "quant-gold-full-backup-$STAMP"

SIZE="$(du -h "$OUT" | cut -f1)"
SHA="$(sha256sum "$OUT" | cut -d' ' -f1)"
COUNT="$(find "$ROOT" -type f | wc -l)"
echo ""
echo "Backup complete."
echo "Path : $OUT"
echo "Size : $SIZE"
echo "SHA256: $SHA"
echo "Files: $COUNT"
echo ""
echo "Download to your PC (PowerShell, folder E:\\Quant Gold):"
echo "  scp \"hemsoknitha@quant-gold:$OUT\" \"E:\\Quant Gold\\\""
echo ""
echo "Then upload to Google Drive: open drive.google.com in your"
echo "browser and drag the .tar.gz file into Drive. Keep the Drive"
echo "file PRIVATE - it contains .env secrets. NEVER share its link."
