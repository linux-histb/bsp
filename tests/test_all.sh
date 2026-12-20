#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."

bash scripts/lint.sh
python3 scripts/privacy_scan.py --workspace
for config in boards/*/*/board.toml; do
    board=$(basename "$(dirname "$config")")
    BOARD="$board" python3 scripts/board_plan.py >/dev/null
    echo "Validated plan: $board"
done
# Hardware-specific regression tests run against the verified reference.
BOARD=$(python3 -c 'import json; print(json.load(open("sources.lock"))["default_board"])')
export BOARD
python3 scripts/board_plan.py >/dev/null
echo "Validated plan: $BOARD"
python3 -m unittest discover -s tests -p 'test_*.py' -v
python3 -m unittest discover -s rescue/tests -p 'test_*.py' -v
echo 'ARM64 QEMU file-only guard tests'
HISTB_ARM_TEST=1 python3 -m unittest discover -s rescue/tests -p 'test_*.py' -v
if [[ -n ${BSP_DIST:-} ]]; then
    python3 tests/artifacts.py "$BSP_DIST"
fi
