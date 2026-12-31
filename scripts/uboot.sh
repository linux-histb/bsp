#!/usr/bin/env bash
# SPDX-License-Identifier: GPL-2.0-only
# Keep UBOOT_DONOR overrides separate from the default bundled build.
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
python3 scripts/uboot_provenance.py "$tmp" "${dest##*/}" --start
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
    python3 scripts/uboot_donor.py "$donor" "$obj/u-boot.bin" "$tmp/artifacts/bootloader.img"
else
    python3 scripts/uboot_donor.py "$obj/u-boot.bin" "$tmp/artifacts/bootloader.img"
fi
python3 scripts/sources.py "${HISTB_VAULT:-$HOME/.local/share/histb}" --uboot
python3 scripts/uboot_provenance.py "$tmp" "${dest##*/}"
(
    cd "$tmp/artifacts"
    sha256sum -c SHA256SUMS
)
mkdir -p "$dest"
rm -f -- "$dest/SHA256SUMS" "$dest/fastboot-open.img" "$dest/bootloader.img"
for file in "$tmp/artifacts/"*; do
    [[ ${file##*/} != SHA256SUMS ]] || continue
    mv -fT -- "$file" "$dest/${file##*/}"
done
mv -fT -- "$tmp/artifacts/SHA256SUMS" "$dest/SHA256SUMS"
echo "U-Boot output in $dest"
