#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."

BOARD=${BOARD:-$(python3 -c 'import json; print(json.load(open("sources.lock"))["default_board"])')} \
    bash scripts/lint.sh
python3 scripts/privacy_scan.py --workspace --all-refs
for config in boards/*/*/board.toml; do
    board=$(basename "$(dirname "$config")")
    BOARD="$board" python3 scripts/board_plan.py >/dev/null
    echo "Validated plan: $board"
done
mapfile -t verified < <(
    python3 -c 'import sys; sys.path.insert(0, "scripts"); from board_plan import verified_boards; print("\n".join(verified_boards()))'
)
export HISTB_POST_BUILD=1
for board in "${verified[@]}"; do
    export BOARD="$board"
    echo "=== Regression suite for verified board: $BOARD ==="
    unset HISTB_BL31
    platform=$(PYTHONPATH=scripts python3 -c 'from board_plan import current; print(current().soc["platform"])')
    firmware="$PWD/out/$BOARD/tfa-out/$platform/release"
    if [[ -f $firmware/bl31/bl31.elf ]]; then
        export HISTB_BL31="$firmware"
    fi
    python3 -m unittest discover -s tests -p 'test_*.py' -v
    python3 -m unittest discover -s rescue/tests -p 'test_*.py' -v
    echo "ARM64 QEMU file-only guard tests ($BOARD)"
    HISTB_ARM_TEST=1 python3 -m unittest discover -s rescue/tests -p 'test_*.py' -v
done
if [[ -n ${BSP_DIST:-} ]]; then
    BOARD=$(python3 -c 'import json, sys; print(json.loads(open(sys.argv[1]).read())["board"])' "$BSP_DIST/manifest.json") \
        python3 tests/artifacts.py "$BSP_DIST"
fi
