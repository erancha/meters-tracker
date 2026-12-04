#!/usr/bin/env bash
# Copy one account's places, meters, readings and photos into another account of a deployed
# stack, replacing everything the target held, with a clean chat: the source's opening message,
# then each reading's photo, the link card it was confirmed on, the confirm and the reply.
#
#   ./scripts/tools/clone-account.sh <source> <target> [--yes]
#
# The stack is the one the git branch selects, as in deploy.sh: meters-tracker on main,
# meters-tracker-fb on any other branch.
# source, target: the accounts' Google addresses.
# --yes: back the stack up with backup-restore.sh, reset the target as reset-account.sh does,
# then write the copy. Without it the script prints what it would copy and what the target holds
# now, writes nothing, and exits 1.
#
# A source with bills, tariffs or waiting cards, or a reading not confirmed on a link card, is
# refused (exit 2) before anything is written. The target's access row is not copied; the app
# creates it at the target's next sign-in. Requires scripts/lib/aws-config.sh.
#
#   ./scripts/tools/clone-account.sh clean@gmail.com owner@gmail.com
#   ./scripts/tools/clone-account.sh clean@gmail.com owner@gmail.com --yes
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
# shellcheck source=lib/app-env.sh
source "$SCRIPT_DIR/lib/app-env.sh"

YES=false POSITIONAL=()
for arg in "$@"; do
  case "$arg" in
    -h|--help) print_help; exit 0 ;;
    --yes) YES=true ;;
    -*) usage_error "Unknown option: $arg" ;;
    *) POSITIONAL+=("$arg") ;;
  esac
done
[ ${#POSITIONAL[@]} -eq 2 ] || usage_error "Expected a source and a target address"
connect_stack
require_venv
CLONE=("$APP_FOLDER/.venv/bin/python" "$SCRIPT_DIR/tools/clone_account.py" "$STACK_NAME"
  "${POSITIONAL[@]}")
if [ "$YES" != true ]; then
  exec "${CLONE[@]}"
fi
# The dry run checks the source first, so a refused clone takes no backup; it exits 1 when the
# clone can go ahead.
status=0
refusal="$("${CLONE[@]}" 2>&1 >/dev/null)" || status=$?
[ "$status" -eq 1 ] || { echo "$refusal" >&2; exit "$status"; }
"$SCRIPT_DIR/tools/backup-restore.sh" backup
exec "${CLONE[@]}" --yes
