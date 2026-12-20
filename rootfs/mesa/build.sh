#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build the private GBM and EGL stack from signed Debian sources.
set -euo pipefail
umask 022
export LC_ALL=C TZ=UTC PYTHONHASHSEED=0
here=$(cd "$(dirname "$0")" && pwd)
src=$(realpath "${1:?directory containing the Debian source package}")
output=$(realpath -m "${2:?output .deb}")
keyring=$(realpath "${DEBIAN_KEYRING:-/usr/share/keyrings/debian-keyring.gpg}")
sysroot=$(realpath "${MESA_SYSROOT:?arm64 development sysroot}")
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$src"
sha256sum -c "$here/source.sha256"
export GNUPGHOME="$work/gnupg"
mkdir -m 700 "$GNUPGHOME"
cp "$keyring" "$GNUPGHOME/trustedkeys.gpg"
dpkg-source --require-valid-signature -x mesa_25.0.7-2+deb13u1.dsc "$work/source"
cd "$work/source"
gpg --batch --dearmor <debian/upstream/signing-key.asc >"$work/mesa.gpg"
gpgv --keyring "$work/mesa.gpg" "$src/mesa_25.0.7.orig.tar.xz.asc" \
    "$src/mesa_25.0.7.orig.tar.xz"
SOURCE_DATE_EPOCH=$(dpkg-parsechangelog -STimestamp)
export SOURCE_DATE_EPOCH
version=$(dpkg-parsechangelog -SVersion)+histb1
triplet=aarch64-linux-gnu
lib="$sysroot/usr/lib/$triplet"
prefix="/usr/lib/$triplet/mesa-lima"
pkg="$work/pkg"
cat >"$work/cross.ini" <<EOF
[binaries]
c = ['$triplet-gcc', '-B$lib/']
cpp = ['$triplet-g++', '-B$lib/']
ar = '$triplet-ar'
strip = '$triplet-strip'
pkg-config = 'pkg-config'
[host_machine]
system = 'linux'
cpu_family = 'aarch64'
cpu = 'cortex-a53'
endian = 'little'
[properties]
sys_root = '$sysroot'
pkg_config_libdir = '$lib/pkgconfig'
[built-in options]
c_args = ['-ffile-prefix-map=$work=.', '-ffile-prefix-map=$sysroot=/']
cpp_args = ['-ffile-prefix-map=$work=.', '-ffile-prefix-map=$sysroot=/']
c_link_args = ['-L$lib', '-Wl,-z,relro,-z,now']
cpp_link_args = ['-L$lib', '-Wl,-z,relro,-z,now']
EOF
meson setup "$work/build" --cross-file "$work/cross.ini" --wrap-mode=nodownload \
    --prefix=/usr --libdir="lib/$triplet/mesa-lima" --buildtype=minsize \
    -Dstrip=true -Db_ndebug=true -Dbuild-tests=false -Dgallium-drivers=lima \
    -Dvulkan-drivers= -Dllvm=disabled -Dplatforms= -Degl=enabled -Dgbm=enabled \
    -Dgles2=enabled -Dgles1=disabled -Dglx=disabled -Dopengl=false -Dglvnd=disabled \
    -Dlibunwind=disabled -Dshader-cache=disabled -Dgallium-va=disabled -Dxmlconfig=disabled
ninja -j"${JOBS:-$(nproc)}" -C "$work/build"
DESTDIR="$work/install" meson install --no-rebuild -C "$work/build"
for name in libEGL.so.1 libGLESv2.so.2 libgbm.so.1 libgallium-25.0.7.so gbm/dri_gbm.so; do
    file="$work/install$prefix/$name"
    readelf -h "$file" | grep -q 'Machine:.*AArch64'
    needed=$(readelf -d "$file" | sed -n 's/.*Shared library: \[\(.*\)\]/\1/p')
    for so in $needed; do
        case "$so" in
            libc.so.6 | libm.so.6 | ld-linux-aarch64.so.1 | libdrm.so.2 | libgcc_s.so.1 | libstdc++.so.6 | libz.so.1 | libgbm.so.1 | libgallium-25.0.7.so) ;;
            *)
                echo "Unexpected dependency: $name $so" >&2
                exit 1
                ;;
        esac
    done
    # Meson can leave a removed build RUNPATH in the ELF string table.
    if grep -aFq -e "$work" -e "$sysroot" "$file"; then
        echo "Build path in $name" >&2
        exit 1
    fi
    install -Dm644 "$file" "$pkg$prefix/$name"
done
doc="$pkg/usr/share/doc/mesa-lima-histb"
install -Dm644 debian/copyright "$doc/copyright"
install -m644 "$here/copyright" "$doc/copyright.histb"
mkdir -p "$pkg/etc/ld.so.conf.d" "$pkg/DEBIAN"
echo "$prefix" >"$pkg/etc/ld.so.conf.d/histb-mesa-lima.conf"
echo /etc/ld.so.conf.d/histb-mesa-lima.conf >"$pkg/DEBIAN/conffiles"
echo 'activate-noawait ldconfig' >"$pkg/DEBIAN/triggers"
cat >"$pkg/DEBIAN/control" <<EOF
Package: mesa-lima-histb
Version: $version
Architecture: arm64
Section: libs
Priority: optional
Maintainer: Gkxie <27680715+Gkxie@users.noreply.github.com>
Depends: libc6 (>= 2.38), libdrm2 (>= 2.4.121), libgcc-s1, libstdc++6 (>= 11), zlib1g
Installed-Size: $(du -sc --apparent-size -k "$pkg/usr" "$pkg/etc" | tail -1 | cut -f1)
Description: Headless Lima graphics runtime for HiSTB
 Mesa GBM, EGL and OpenGL ES 2 libraries for Mali-450.
EOF
find "$pkg" -exec touch -h -d "@$SOURCE_DATE_EPOCH" {} +
dpkg-deb --root-owner-group -Zxz --threads-max=1 --build "$pkg" "$output"
