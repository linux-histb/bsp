# Headless Mesa for Mali-450

Build `mesa-lima-histb` from the trixie Mesa 25.0.7-2+deb13u1 source
package. Keep the signed .dsc, both orig archives (tar.xz and detached
signature) and debian.tar.xz in one input directory. Check source.sha256
against authenticated Debian Sources metadata. The build checks both the
Debian maintainer signature and the upstream release signature, and applies
the Debian patch series. Keep these inputs when distributing the package.

Use an AArch64 GCC/G++ cross toolchain, dpkg-dev, GnuPG, Meson, Ninja,
pkg-config, bison, flex and Python with Mako, packaging, PyYAML and PLY.
Set DEBIAN_KEYRING to the Debian developer keyring. Set MESA_SYSROOT to
a separate root with trixie arm64 libdrm-dev, libexpat1-dev, libelf-dev,
libzstd-dev, zlib1g-dev and their runtime libraries. Use a clean build
host and write the output outside the checkout.

```sh
bash build.sh "$SOURCE_DIR" /tmp/mesa-lima-histb_25.0.7-2+deb13u1+histb1_arm64.deb
```

The cross build selects Lima, surfaceless EGL, GBM and OpenGL ES 2.
It excludes LLVM, Vulkan, desktop GL, X11 and Wayland. Install the local
package with apt and recommendations disabled. It requires libdrm2.
The loader reads /etc/ld.so.conf.d/histb-mesa-lima.conf after the ldconfig
trigger. The libraries and GBM backend use their own directory under
/usr/lib/aarch64-linux-gnu. No service or shell environment is needed.
Use this stack on the minimal board image. Remove the local package before
switching to another implementation of the same graphics sonames.

Use the Lima render node for GBM. For display sharing, allocate the buffer
on histb-vdp and import its linear DMA-BUF on Lima. Preserve the actual
pitch and plane offsets. Keep the exporting allocation alive until the last
consumer finishes. A successful PRIME import of scattered pages alone
cannot establish direct hardware scanout.
