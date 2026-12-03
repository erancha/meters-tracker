#!/usr/bin/env bash
# Render a backup folder's rows as one Markdown page, to read a stack's data at a glance.
#
#   ./scripts/tools/backup-report.sh <folder> [--out <file>]
#
# folder: a backup that ./scripts/tools/backup-restore.sh backup wrote.
# --out <file>: where the page is written; without it, report.md inside the folder, which
# backups/ keeps out of git.
#
# The page names the stack and when the backup was taken, then lists every app table: its rows
# ordered by key, a column per attribute. The photos are not on the page. It reads the folder
# alone, so it needs no credentials, and prints the path of the page it wrote.
# The page holds the accounts' private data: keep it out of git and off shared drives.
#
#   ./scripts/tools/backup-report.sh backups/20261105-000000
#   ./scripts/tools/backup-report.sh backups/20261105-000000 --out /tmp/backup.md
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=lib/app-env.sh
source "$SCRIPT_DIR/lib/app-env.sh"

OUT=() POSITIONAL=()
while [ $# -gt 0 ]; do
  case "$1" in
    -h|--help) print_help; exit 0 ;;
    --out)
      [ $# -ge 2 ] || usage_error "--out needs a file"
      OUT=(--out "$2"); shift ;;
    -*) usage_error "Unknown option: $1" ;;
    *) POSITIONAL+=("$1") ;;
  esac
  shift
done
[ ${#POSITIONAL[@]} -eq 1 ] || usage_error "Expected one backup folder"
require_venv
exec "$APP_FOLDER/.venv/bin/python" "$SCRIPT_DIR/tools/backup_report.py" "${POSITIONAL[0]}" \
  "${OUT[@]}"
