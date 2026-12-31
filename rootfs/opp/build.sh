#!/bin/bash
# SPDX-License-Identifier: GPL-2.0-only
# Build the authenticated OPP receiver from the unmodified BlueZ release tarball.
set -euo pipefail
here=$(cd "$(dirname "$0")" && pwd)
archive=$(realpath "${1:?supply bluez_5.82.orig.tar.gz}")
output=$(realpath -m "${2:?supply output .deb path}")
printf '%s  %s\n' 818e2bfa64d3d26b49cc857448f00f4fc7bb76949266de8d7f4c07f8057bf95c "$archive" | sha256sum -c -
work=$(mktemp -d)
trap 'rm -rf -- "$work"' EXIT
cd "$work"
tar --strip-components=1 -xf "$archive"
patch -p1 <"$here/opp.patch"
export SOURCE_DATE_EPOCH=1754697600
export CFLAGS="-Os -fstack-protector-strong -D_FORTIFY_SOURCE=2 -fPIE"
export LDFLAGS="${LDFLAGS:-} -pie -Wl,-z,relro,-z,now"
# Only the unused PBAP phonebook backend needs iCalendar.
export ICAL_CFLAGS=' ' ICAL_LIBS=' ' LIBS="-lsystemd"
./configure --host=aarch64-linux-gnu --prefix=/usr --disable-monitor --disable-client --disable-tools --disable-udev --disable-cups --disable-systemd --disable-manpages --disable-library --disable-datafiles --disable-mesh --disable-btpclient
make obexd/src/builtin.h 'obexd_builtin_modules=filesystem bluetooth opp' lib/bluetooth/{bluetooth,hci,hci_lib,sdp,sdp_lib,rfcomm,l2cap,sco,bnep,cmtp,hidp,iso,uuid,mgmt}.h
# Hand GNU make its own object list expression, literally.
# shellcheck disable=SC2016
make -j"${JOBS:-$(nproc)}" obexd/src/obexd \
    'obexd_builtin_modules=filesystem bluetooth opp' \
    'am__objects_15=obexd/plugins/obexd-filesystem.o obexd/plugins/obexd-bluetooth.o obexd/plugins/obexd-opp.o' \
    'obexd_src_obexd_OBJECTS=$(filter-out obexd/client/%,$(am_obexd_src_obexd_OBJECTS))'
readelf -h obexd/src/obexd | grep -q 'Machine:.*AArch64'
aarch64-linux-gnu-strip obexd/src/obexd
install -Dm755 obexd/src/obexd pkg/usr/libexec/bluetooth/obexd
install -Dm644 "$here/histb-opp.service" pkg/usr/lib/systemd/system/histb-opp.service
install -Dm644 COPYING pkg/usr/share/doc/bluez-obexd/COPYING
install -Dm644 COPYING.LIB pkg/usr/share/doc/bluez-obexd/COPYING.LIB
install -Dm644 "$here/copyright" pkg/usr/share/doc/bluez-obexd/copyright
mkdir -p pkg/{DEBIAN,usr/lib/{sysusers.d,tmpfiles.d}}
echo 'u histb-opp - "Bluetooth inbox"' >pkg/usr/lib/sysusers.d/histb-opp.conf
echo 'd /var/lib/bluetooth/inbox 0700 histb-opp histb-opp -' >pkg/usr/lib/tmpfiles.d/histb-opp.conf
cat >pkg/DEBIAN/control <<EOF
Package: bluez-obexd
Version: 5.82-1.1+histb1
Architecture: arm64
Section: net
Priority: optional
Maintainer: Gkxie <27680715+Gkxie@users.noreply.github.com>
Depends: bluez, dbus-daemon, libc6 (>= 2.38), libdbus-1-3, libglib2.0-0t64, libsystemd0, systemd
Installed-Size: $(du -sk pkg/usr | cut -f1)
Description: BlueZ Object Push receiver for headless HiSTB
 Local OPP-only build with mandatory authentication and per-PUT trust checks.
EOF
dpkg-deb -Zxz --root-owner-group --build pkg "$output"
