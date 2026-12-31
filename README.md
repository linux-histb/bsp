<div align="center">

# Linux HiSTB BSP

**Open-source boot, firmware, kernel, and Debian platform for HiSilicon and Goke arm64 devices.**

English | [Simplified Chinese](README.zh-CN.md)

[![CI](https://github.com/linux-histb/bsp/actions/workflows/ci.yml/badge.svg)](https://github.com/linux-histb/bsp/actions/workflows/ci.yml)
[![License](https://img.shields.io/github/license/linux-histb/bsp)](LICENSE)

</div>

Linux HiSTB BSP builds [U-Boot](https://github.com/linux-histb/u-boot), [TF-A](https://github.com/linux-histb/trusted-firmware-a) with open-source 8051 standby firmware, [Linux](https://github.com/linux-histb/linux), kernel modules, and a RAM rescue system from declarative board profiles. Component revisions and Debian rescue packages are pinned by commit, tree, and SHA-256 in `sources.lock`. Debian root filesystems are staged and assembled separately under `rootfs/`.

Each `BOARD` selects a SoC, a storage layout and a board overlay. Builds use a private output directory and lock per board. [Board profiles](boards/README.md) explain how sector-based eMMC maps, Android v1 images and optional daily initramfs work. The [GK6323V100C driver guide](boards/goke/gk6323v100c/README.md) distinguishes the default hardware paths from experimental modules.

## Quick start

Use Ubuntu 24.04 x86-64 (or WSL2) on a case-sensitive filesystem with no spaces in the checkout path.

```sh
sudo apt-get update
sudo apt-get install -y --no-install-recommends \
  git curl build-essential python3 python3-dev python3-pytest python3-setuptools \
  python3-pyelftools pipx swig gcc-aarch64-linux-gnu libc6-dev-arm64-cross \
  gcc-arm-linux-gnueabihf libc6-dev-armhf-cross clang-18 clang-format-18 llvm-18 \
  lld-18 flex bison libssl-dev libelf-dev libgnutls28-dev libncurses-dev bc \
  device-tree-compiler kmod cpio e2fsprogs zstd dwarves qemu-user openssh-client \
  ccache shellcheck shfmt
pipx install ruff==0.12.12
export PATH="$HOME/.local/bin:/usr/lib/llvm-18/bin:$PATH"
```

### Build a verified board

Replace `<board>` with a verified ID from [Supported hardware](#supported-hardware). No SSH keys or device profile are required.

```sh
git clone https://github.com/linux-histb/bsp.git
cd bsp
export BOARD='<board>'
make prepare
make check
make uboot
make release && make verify && make bundle
```

For disconnected builds, set `OFFLINE=1`, point `HISTB_MIRROR` to local bare Git mirrors (including the annotated U-Boot base tag), and set `HISTB_VAULT` to a local cache directory containing verified `debs/`.

### Build targets

| Goal | Command |
| --- | --- |
| Show resolved board and layout parameters | `make BOARD=<board> plan` |
| Fetch pinned sources and verify package digests | `make BOARD=<board> prepare` |
| Run linters, privacy scan, and file-backed tests | `make BOARD=<board> check` |
| Build locked daily kernel, modules, and RAM rescue | `make BOARD=<board> release` |
| Verify image structure, CRCs, DTB, and module closure | `make BOARD=<board> verify` |
| Repackage verified objects into `dist/` without recompiling the kernel | `make BOARD=<board> package` |
| Verify and archive the pinned release | `make BOARD=<board> bundle` |
| Build U-Boot payload (`u-boot.bin`) and BootROM image (`bootloader.img`) | `make BOARD=<board> uboot` |
| Override bundled `Auxcode` from an optional local `p1` or slice file | `UBOOT_DONOR=/path/to/p1.img make BOARD=<board> uboot` |
| Reuse objects against locally modified source trees | `make BOARD=<board> dev` |
| Remove intermediate build objects before a release | `make BOARD=<board> clean` |

The public outputs in `out/$BOARD/uboot/`, `dist/` and `bundles/` contain no per-unit keys or identifiers. Build U-Boot first so the release records its digests. `make bundle` produces `bundles/<board>-<12-character BSP revision>.tar.zst` and a matching `.sha256` file. After extraction, run `sha256sum -c SHA256SUMS` in `<board>/`. The optional `UBOOT_DONOR` build stays in `uboot-local/` and never enters the archive.

The archive’s `manifest.json` (format 1) records source commits and trees, board compatibility, SoC firmware, storage geometry and the policy and `/etc/histb-layout` digests. Partition images carry their write windows. The kernel also carries a SHA-256 digest of its zero-padded window. The [offline guard](rescue/README.md) still restricts writes to the authorized kernel and root filesystem.

For CM311-5, copy `out/$BOARD/dist/rescue.img` to the root of the first FAT32 primary partition on an MBR USB drive as `CM311RSC.IMG`. The `dist/bootargs.img` environment for `p2` tries USB first and falls back to `p4`. A saved eMMC-only command overrides automatic USB boot. The offline rescue requires a separate [guarded update job](rescue/README.md) to write anything. If the bootloader is damaged, use [J307 UART](boards/cmcc/cm311-5-mv033v02/docs/migration.md#1-connect-the-uart-serial-console) and BootROM to load `uboot/bootloader.img` into RAM.

## Boot chain overview

```text
BootROM (SoC)
  └─► U-Boot 2026.10 PIE (p1: open-source DDR register tables + bundled SoC Auxcode)
        ├─► USB FAT32 rescue (CM311RSC.IMG) ──► Offline guarded update
        └─► eMMC daily bundle (p4)
              └─► AArch32-to-AArch64 trampoline
                    └─► TF-A BL31 (+ 8051 NEC IR standby/wake firmware)
                          └─► Linux 6.18.y (DTB + modules)
                                └─► Debian 13 rootfs (p5 + factory MAC restore)
```

## What it provides

- Independent board and SoC profiles, sector-exact partition maps, per-board build locks, and a shared read-only source cache. See [board profiles](boards/README.md) for the storage and boot contracts.
- Reproducible `sources.lock` pinning across U-Boot, TF-A, Linux, and Debian arm64 rescue packages with recorded `provenance.json` component digests.
- AArch32-to-AArch64 BL31 handoff trampoline and open-source 8051 NEC infrared standby firmware.
- Guarded offline USB recovery (updating `p4`/`p5` on the five-partition profile, or declared kernel/root slots on sector layouts) with two-key IR confirmation or explicit one-shot triggers.
- Clean `mmdebstrap` Debian 13 (`trixie`) arm64 root filesystem assembly with per-board root volume labels and `HISTB-HWCONFIG-v1` MAC restoration.

## Supported hardware

| BOARD | Device | SoC | Verified stack |
| --- | --- | --- | --- |
| `cm311-5-mv033v02` | [China Mobile CM311-5 ZG (MV033V02)](boards/cmcc/cm311-5-mv033v02/README.md) | [GK6323V100C](boards/goke/gk6323v100c/README.md) | U-Boot 2026.10, TF-A BL31 + 8051 PMOC, Linux 6.18.y, Debian 13 |

CI validates every discovered plan and builds verified profiles. Only physically verified revisions are listed here.

## Security and data boundaries

- Build targets generate ordinary host files and never write to block devices.
- Static SoC microcode (`ddr-auxcode-48k.bin` and `gk6323-hdcp22-mcu-8051.bin`) ships directly in Git under `boards/goke/gk6323v100c/firmware/` (verified by `soc.toml` SHA-256 digests); only per-unit identity (`MAC`, `SERIAL`, `HISTB-HWCONFIG-v1` profiles, `hwconfig.img`), SSH keys, full factory eMMC backups, and personalized `rootfs.img` images stay outside Git, and `scripts/privacy_scan.py` blocks accidental commits.
- RAM rescue starts no network or SSH service. Follow progress on the console and LEDs.
- Automated USB recovery writes only the declared kernel and root partitions (`p4`/`p5` on the verified five-partition profile, or declared kernel/root slots on `emmc-sectors-v1` layouts) while locking all other partitions read-only; first-time migration from factory Android and bootloader writes remain separate procedures.

## Documentation

- [Board profiles](boards/README.md) — board directory layout, declarative `board.toml` / `layout.toml` keys, and onboarding rules.
- [Goke GK6323V100C SoC](boards/goke/gk6323v100c/README.md) — boot ABI, memory windows, driver coverage and hardware test limits.
- [China Mobile CM311-5 ZG](boards/cmcc/cm311-5-mv033v02/README.md) — hardware baseline, five-partition map, bootloader build, and peripheral notes.
- [First-time Android migration (CM311-5 ZG)](boards/cmcc/cm311-5-mv033v02/docs/migration.md) — UART setup, mandatory eMMC backup, RAM test-boot, and five-partition cutover.
- [RAM rescue and updates](rescue/README.md) — `HISTB-HWCONFIG-v1` identity files and guarded offline USB updates.
- [Debian root filesystem](rootfs/README.md) — `mmdebstrap` staging, root partition assembly, UART Bluetooth, and [headless Mesa Lima](rootfs/mesa/README.md).

## Acknowledgments

- Foundational GK6323/Hi3798 Linux 6.18.y drivers and device trees, TF-A `gk6323v100c` BL31 platform support, and the AArch32 handoff trampoline build upon prior work by `hiper25` and the [HiSilicon-Development](https://github.com/HiSilicon-Development) community (including [HiSilicon-Development/build](https://github.com/HiSilicon-Development/build/tree/9d27eff02cb7bfa9f3f530ee76ae10c024a49608)).
- Built on upstream [U-Boot](https://docs.u-boot.org/), [Trusted Firmware-A](https://www.trustedfirmware.org/), [Linux](https://www.kernel.org/), [Mesa](https://www.mesa3d.org/) (Lima), and [Debian](https://www.debian.org/).

Linux HiSTB is an independent open-source project and is not affiliated with, authorized by, or endorsed by HiSilicon, Goke, China Mobile, or any hardware manufacturer.

## Contributing

Ask usage or bring-up questions in [GitHub Discussions](https://github.com/linux-histb/bsp/discussions). Before submitting changes, read the [contributing guide](CONTRIBUTING.md), install the repository hooks, and run the default verification entry point:

```sh
bash scripts/install_hooks.sh
make BOARD=<board> check
```

BSP scripts, trampoline code, rescue tools, and overlays are licensed under [GPL-2.0-only](LICENSE). Component repositories retain their respective upstream licenses and authorship.
