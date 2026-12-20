#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Keep donor-derived artifacts outside the donor-free build.
set -euo pipefail

work=${1:?missing board output directory}
[[ $work == "$PWD/out/${BOARD:?}" ]] || exit 2
src=$(PYTHONPATH=scripts python3 -c 'from sources import current,component;print(component(current(),"u-boot"))')
export ARCH=arm CROSS_COMPILE=${UBOOT_CROSS_COMPILE:-arm-linux-gnueabihf-}
unset KBUILD_OUTPUT KBUILD_SRC LOCALVERSION
umask 077
dest="$work/uboot"
donor=${UBOOT_DONOR:-}
if [[ -n $donor ]]; then
    dest="$work/uboot-local"
fi
[[ ! -L $dest ]] || exit 2
tmp=$(mktemp -d "$work/.uboot.XXXXXXXX")
trap 'rm -rf -- "$tmp"' EXIT
obj=$tmp/obj
defconfig=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["board"]["uboot_defconfig"])' <"$work/plan.json")
make -C "$src" O="$obj" "$defconfig"
# A host-tool-only revision can reproduce a previously built payload.
# Pass the explicit label through after scripts/build clears MAKEFLAGS.
version=()
if [[ -n ${UBOOTRELEASE:-} ]]; then
    [[ $UBOOTRELEASE =~ ^[0-9][a-zA-Z0-9.+_-]{0,63}$ ]] || exit 2
    version+=("UBOOTRELEASE=$UBOOTRELEASE")
fi
make -C "$src" O="$obj" -j"${JOBS:?}" "${version[@]}"
mode=$(python3 -c 'import json,sys; print(json.load(sys.stdin)["board"]["uboot_dtb_mode"])' <"$work/plan.json")
case "$mode" in
    separate)
        grep -qx 'CONFIG_OF_SEPARATE=y' "$obj/.config"
        cmp "$obj/u-boot.bin" "$obj/u-boot-dtb.bin"
        ;;
    embed) grep -qx 'CONFIG_OF_EMBED=y' "$obj/.config" ;;
    *) exit 2 ;;
esac
mkdir "$tmp/artifacts"
cp "$obj/u-boot.bin" "$tmp/artifacts/"
if [[ -n $donor ]]; then
    python3 scripts/uboot_donor.py "$donor" "$obj/u-boot.bin" "$tmp/artifacts/fastboot-open.img"
fi
python3 scripts/sources.py "${HISTB_VAULT:-$HOME/.local/share/histb}" --uboot
(
    cd "$tmp/artifacts"
    sha256sum ./* >SHA256SUMS
    sha256sum -c SHA256SUMS
)
mkdir -p "$dest"
for file in "$tmp/artifacts/"*; do
    mv -fT -- "$file" "$dest/${file##*/}"
done
echo "U-Boot output in $dest"
