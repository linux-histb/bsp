#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."
if git config --get core.hooksPath >/dev/null; then
    echo "Custom hooksPath in use. Install the privacy gate manually." >&2
    exit 1
fi
directory=$(git rev-parse --path-format=absolute --git-path hooks)
mkdir -p "$directory"
hook="$directory/pre-commit"
if [[ -L $hook ]] || { [[ -e $hook ]] && ! grep -q '^# HiSTB privacy gate$' "$hook"; }; then
    echo "Existing hook left untouched: $hook" >&2
    exit 1
fi
cat >"$hook" <<'HOOK'
#!/bin/sh
# SPDX-License-Identifier: GPL-2.0-only
# HiSTB privacy gate
# Resolve HISTB_DEVICE, HISTB_PRIVATE and HISTB_VAULT at commit time.
exec python3 -B scripts/privacy_scan.py --index
HOOK
chmod 755 "$hook"
echo 'Installed BSP pre-commit privacy gate'
