#!/usr/bin/env bash
# `tofu apply` with the state backed up either side of it.
#
# OpenTofu has no post-apply hook, so this is a wrapper rather than something
# that fires automatically. A bare `tofu apply` still bypasses it — see the
# README. Use this, or alias it.
#
#   ./scripts/apply.sh                    # plan, confirm, apply, back up
#   ./scripts/apply.sh saved.tfplan       # apply a plan file
#
# Backs up BEFORE as well as after: the "before" copy is what you restore if an
# apply leaves state wrong, and it costs nothing when unchanged because the
# backup is content-addressed.
set -euo pipefail

cd "$(dirname "$0")/.."

if [ -z "${PROXMOX_VE_API_TOKEN:-}" ]; then
  if [ -r "$HOME/.config/pve-token" ]; then
    PROXMOX_VE_API_TOKEN="$(cat "$HOME/.config/pve-token")"
    export PROXMOX_VE_API_TOKEN
  else
    echo "PROXMOX_VE_API_TOKEN is unset and ~/.config/pve-token is unreadable." >&2
    exit 1
  fi
fi

echo "── backing up current state before touching anything ──"
./scripts/backup_state.py

echo
echo "── tofu apply ──"
tofu apply "$@"
apply_rc=$?

echo
echo "── backing up the new state ──"
# The apply already happened. A failed backup must be loud but must not be
# reported as a failed apply, or someone will re-run the apply to "fix" it.
if ! ./scripts/backup_state.py; then
  echo >&2
  echo "WARNING: the apply SUCCEEDED but the state backup FAILED." >&2
  echo "         terraform.tfstate is now the only copy of what Tofu owns." >&2
  echo "         Re-run ./scripts/backup_state.py once the NAS is reachable." >&2
  exit 3
fi

exit "$apply_rc"
