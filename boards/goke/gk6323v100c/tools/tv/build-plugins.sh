#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build only the two GStreamer plugins used for direct hardware playback.
set -euo pipefail
here=$(dirname "$(realpath "$0")")
sdk=$(realpath "${1:?arm64 SDK usr directory}")
lib=$(realpath "${2:?arm64 runtime library directory}")
input=$(realpath "${3:?upstream archive and patch directory}")
output=$(realpath "${4:?output directory}")
archive=gst-plugins-bad-1.26.2.tar.xz
patchfile=9e4243441b018b272ab8de06b6fb01866cd4fdeb.patch
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
(
    cd "$input"
    sha256sum --check <<EOF
cb116bfc3722c2de53838899006cafdb3c7c0bc69cd769b33c992a8421a9d844  $archive
e8f1682032c1644a84e0b2d0d89921456ad9b4bbddb29f6560637d2c9ec67c24  $patchfile
EOF
)
tar -C "$work" -xf "$input/$archive" gst-plugins-bad-1.26.2/{sys/v4l2codecs,sys/kms,gst-libs/gst/codecs}
src=$work/gst-plugins-bad-1.26.2
patch --batch --fuzz=0 -d "$src" -p3 <"$input/$patchfile"
patch --batch --fuzz=0 -d "$src" -p1 <"$here/kms-source.patch"
build_plugin() (
    local name=$1
    shift
    cd "$src/sys/$name"
    "${CC:-aarch64-linux-gnu-gcc}" -O2 -fPIC -Wall -Werror -fstack-protector-strong -D_FORTIFY_SOURCE=2 \
        '-DGST_LICENSE="LGPL"' -D_GNU_SOURCE -DHAVE_MAKEDEV_IN_SYSMACROS=1 -DHAVE_MAKEDEV_IN_MKDEV=0 -DHAVE_MAKEDEV_IN_TYPES=0 \
        '-DVERSION="1.26.2.1"' '-DPACKAGE="gst-plugins-bad"' '-DGST_PACKAGE_NAME="GStreamer Bad Plug-ins"' \
        '-DGST_PACKAGE_ORIGIN="https://gstreamer.freedesktop.org/"' \
        -I. -I"$sdk/include" -I"$src/gst-libs" -I"$sdk/include/gstreamer-1.0" -I"$sdk/include/glib-2.0" \
        -I"$sdk/lib/aarch64-linux-gnu/glib-2.0/include" -I"$sdk/include/gudev-1.0" -I"$sdk/include/libdrm" \
        -shared -Wl,-z,relro,-z,now,-z,defs,--as-needed -L"$lib" -L"$sdk/lib/aarch64-linux-gnu" -Wl,-rpath-link,"$lib" \
        ./*.c "$@" -o "$output/libgst$name.so"
    sha256sum "$output/libgst$name.so"
)
common=(-l:libgstreamer-1.0.so.0 -l:libgobject-2.0.so.0 -l:libglib-2.0.so.0
    -l:libgstvideo-1.0.so.0 -l:libgstallocators-1.0.so.0)
build_plugin v4l2codecs -l:libgstcodecs-1.0.so.0 -l:libgstcodecparsers-1.0.so.0 "${common[@]}" \
    -l:libgudev-1.0.so.0 -l:libgstpbutils-1.0.so.0 -l:libgstbase-1.0.so.0
build_plugin kms "${common[@]}" -l:libgstbase-1.0.so.0 -l:libdrm.so.2 -lm
