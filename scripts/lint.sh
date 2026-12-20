#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
set -euo pipefail
cd "$(dirname "$0")/.."
work="out/${BOARD:?}/lint"
vault=${HISTB_VAULT:-$HOME/.local/share/histb}
mkdir -p "$work"
host=(build.sh scripts/build scripts/*.sh tests/*.sh rootfs/opp/build.sh rootfs/mesa/build.sh)
target=(
    rescue/histb-storage-trng-audit rescue/init rescue/daily-init rescue/job rescue/lights rescue/dhcp
    rootfs/overlay/usr/local/sbin/histb-zram rootfs/overlay/usr/local/sbin/histb-hwconfig
)
python=(scripts/*.py tests/*.py rescue/tests/*.py rootfs/*.py rootfs/opp/*.py)
ruff --version
ruff format --check --config ruff.toml "${python[@]}"
ruff check --config ruff.toml "${python[@]}"
python3 -m py_compile "${python[@]}"
clang-format --version
clang-format --dry-run --Werror rescue/flash.c rescue/audit.c
checker=src/linux/scripts/checkpatch.pl
if [[ ! -x $checker ]]; then
    checker="$work/checkpatch.pl"
    linux_rev=$(python3 -c 'from json import load
print(load(open("sources.lock"))["sources"]["linux"]["commit"])')
    while read -r digest tool; do
        dest="$work/$tool"
        if [[ ! -s $dest && ${OFFLINE:-0} != 1 ]]; then
            curl -fsSL --retry 3 "https://raw.githubusercontent.com/linux-histb/linux/$linux_rev/scripts/$tool" -o "$dest"
        fi
        printf '%s  %s\n' "$digest" "$dest" | sha256sum -c -
    done <scripts/checkpatch.sha256
fi
perl "$checker" --no-tree --file rescue/flash.c rescue/audit.c
python3 scripts/layout_header.py >"$work/layout.h"
for compiler in gcc aarch64-linux-gnu-gcc; do
    "$compiler" -Os -Wall -Wextra -Werror -I"$work" rescue/flash.c -o "$work/$compiler-guard"
    "$compiler" -Os -Wall -Wextra -Werror -static -I"$work" rescue/audit.c -o "$work/$compiler-audit"
    echo "$compiler production guard and read-only audit OK"
done

shellcheck --version
shfmt --version
shellcheck "${host[@]}" "${target[@]}"
shfmt -i 4 -ci -ln bash -d "${host[@]}"
shfmt -i 4 -ci -ln posix -d "${target[@]}"
python3 scripts/sources.py "$vault" --tools-only
busybox=$(python3 -c 'import json
with open("sources.lock") as lock:
    print("debs/" + next(p["filename"].split("/")[-1] for p in json.load(lock)["debian"]["packages"] if "/busybox-static_" in p["filename"]))')
dpkg-deb -x "$vault/$busybox" "$work/tools"
for script in "${target[@]}"; do
    qemu-aarch64 "$work/tools/usr/bin/busybox" ash -n "$script"
done
echo 'All static checks and ARM64 BusyBox syntax checks passed'
