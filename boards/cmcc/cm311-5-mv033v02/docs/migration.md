# First-time migration from factory Android (CM311-5 ZG)

[Board overview](../README.md) · [Board diagram](board.svg) · [RAM rescue](../../../../rescue/README.md) · [Debian rootfs](../../../../rootfs/README.md)

This manual procedure converts a stock 22-partition Android **China Mobile CM311-5 ZG (`MV033V02`)** board to the verified five-partition Linux layout (`BOARD=cm311-5-mv033v02`). Automated RAM rescue updates require this five-partition layout to already exist and never write `p1` through `p3`.

> **Hardware and safety warnings**
>
> - Confirm the PCB silkscreen reads `MV033V02` with a **GK6323V100C** SoC, **2 GiB single-rank LPDDR4**, and **8 GB eMMC** before writing any image.
> - **Never run `fdisk`, `gdisk`, or `parted` on `/dev/mmcblk0`.** The GK6323 BootROM reads `fastboot` directly from byte `0` (LBA `0`); Linux discovers partitions from the kernel `blkdevparts` command line rather than an MBR or GPT header.
> - **Do not casually bridge `C110`** on the back of the PCB; slipping onto nearby `C104` (1.8 V) or `C108` (3.3 V) shorts a power rail. Normal UART console access and USB rescue do not require jumpering `C110`.

## 1. Connect the UART serial console

Disconnect board power and USB before attaching leads. Locate the four-pad header **`J307`** on the front of the PCB (see [board.svg](board.svg)) and connect a **3.3 V** USB-UART adapter at **`115200 8N1`**:

| Pad from square pad | Board signal | Adapter connection |
| --- | --- | --- |
| Pin 1 (square) | `GND` | `GND` |
| Pin 2 | `RX` | `TX` |
| Pin 3 | `TX` | `RX` |
| Pin 4 | Unconnected | Leave unconnected (never connect `VCC`) |

## 2. Back up the factory eMMC off-device (mandatory)

**Before any eMMC write**, take a cold backup of the complete factory
eMMC user area while its filesystems are offline. Store it off the board,
record the original sector count and SHA-256 digest, and verify both
against a second read. Prove that your recovery route can access the
backup and restore the entire user area even if the installed bootloader
does not start. Stop if the backup or the restore route is unverified.
Keep both available through final acceptance and any rollback in section 7.

Extract the unit's factory identity and optional reference slices from that
verified backup. The ranges exclude the upper endpoint. They cannot recover
the Android partitions overwritten by `p3`, `p4` and `p5`.

- `22-24 MiB` (`deviceinfo`) supplies the unit's Ethernet MAC and serial number
  for generating `hwconfig.img`.
- `1-2 MiB` (`bootargs` and `bootargsbak`) records the factory environment.
- `0-1 MiB` (`fastboot`, 1,048,576 bytes) is optional for building U-Boot:
  `make uboot` uses the bundled `boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin`
  out of the box, while `UBOOT_DONOR` still accepts this carrier or its
  `0x3000..0xefff` slice as an override after verifying the SHA-256 digest.

Keep full eMMC backups, per-unit device profiles (`MAC`, `SERIAL`, `hwconfig.img`),
SSH keys, and personalized `rootfs.img` images outside Git.

## 3. Build all five target artifacts on the host

On an Ubuntu 24.04 x86-64 (or WSL2) host with the prerequisites installed from the [BSP build guide](../../../../README.md#quick-start):

```sh
BSP=$PWD
export BOARD=cm311-5-mv033v02

make prepare
make check

# Build u-boot.bin and BootROM-ready bootloader.img before release records their digests.
make uboot
make release
make verify
make bundle
```

Next, generate the unit's private `p3` identity image and Debian 13 root filesystem image outside Git:

1. Copy [`device.example.conf`](../device.example.conf) to `$HOME/private/device.conf` (`umask 077`), populate the board's real `MAC` and `SERIAL` extracted from your `deviceinfo` backup, and generate + verify the 1 MiB `HISTB-HWCONFIG-v1` image:
   ```sh
   python3 scripts/hwconfig_tool.py "$HOME/private/device.conf" --output "$HOME/private/hwconfig.img"
   python3 scripts/hwconfig_tool.py "$HOME/private/device.conf" --compare "$HOME/private/hwconfig.img"
   ```
2. Stage Debian 13 (`trixie`) arm64 and assemble `$HOME/private/rootfs.img` (`HISTB_ROOTFS`) following [rootfs/README.md](../../../../rootfs/README.md).

The assembler runs under `sudo` and creates a root-owned `0600` file.
Complete the ownership handoff in the rootfs guide as the invoking user.
Return to the BSP root and check readability before staging. Stop on failure.

```sh
sudo chown "$(id -u):$(id -g)" "$HOME/private/rootfs.img" &&
  chmod 0600 "$HOME/private/rootfs.img" &&
  cd "$BSP" && test -r "$HOME/private/rootfs.img"
```

Use the following five files for cutover.

- `out/cm311-5-mv033v02/uboot/bootloader.img` (`1 MiB`)
- `out/cm311-5-mv033v02/dist/bootargs.img` (`1 MiB`, USB first with eMMC fallback)
- `$HOME/private/hwconfig.img` (`1 MiB`)
- `$HOME/private/cutover/kernel.img` (zero-padded to exactly 16 MiB)
- `$HOME/private/cutover/rootfs.img` (exact 4 KiB-aligned `HISTB_ROOTFS` ext4 image)

Create the last two transfer files from this build in a new private directory.
The planner checks the module release and pads the kernel deterministically.
Use the staged images and their recorded digests for manual cutover. Keep
the job metadata and trigger off the USB drive during conversion.

```sh
python3 scripts/flash_plan.py "$HOME/private/cutover" --id cutover \
  --kernel "out/$BOARD/dist/kernel.img" --rootfs "$HOME/private/rootfs.img"
(cd "$HOME/private/cutover" && sha256sum -c SHA256SUMS && stat -c '%n %s' *.img)
```

## 4. Test-boot Linux in RAM before touching eMMC

Copy only `out/$BOARD/dist/rescue.img` to the root of the first primary
FAT32 partition on a clean MBR USB drive as `CM311RSC.IMG`. Keep both
`FLASH_PLAN` and `FORCE_FLASH` off this drive. Interrupt stock U-Boot on
UART and load the RAM image. Never save this temporary command sequence.

```text
usb start
mw.l 0x80000 0 0x10; mw.l 0x1ffffc0 0 0x10; mw.l 0x21fffc0 0 1
fatload usb 0:1 0x80000 CM311RSC.IMG 0x540000 0; cp.l 0x80000 0x1ffffc0 0x150000
fatload usb 0:1 0x80000 CM311RSC.IMG 0x540000 0x540000; cp.l 0x80000 0x253ffc0 0x150000
fatload usb 0:1 0x80000 CM311RSC.IMG 0x540000 0xa80000; cp.l 0x80000 0x2a7ffc0 0x150000
bootm 0x1ffffc0
```

Watch UART for Linux `6.18.68-cm311-5` and the USB rescue banner. A factory
Android layout lacks the Linux `p3` record, so identity validation should
disable flashing. Rescue runs offline without SSH or a login shell. A RAM
boot alone does not validate the backup, identity or target geometry.

If the installed bootloader fails, use the three J307 leads and the
BootROM UART loader to test `uboot/bootloader.img` entirely in RAM
(PIE entry `0x01010000`). Keep VCC disconnected. Verify the fallback path
before cutover and transfer large payloads separately from the UART console.

## 5. Write the five-partition Linux layout

All offsets below use 512-byte logical sectors on the eMMC user area and match `layout.toml` (`blkdevparts=mmcblk0:1M(fastboot),1M(bootargs),1M(hwconfig),16M(kernel),-(rootfs)`):

| Partition | Name | MiB range | Start LBA (hex / dec) | Capacity (sectors / hex) | Image |
| --- | --- | --- | --- | --- | --- |
| `p1` | `fastboot` | `0–1` | `0x0` (`0`) | `2048` (`0x800`) | `bootloader.img` |
| `p2` | `bootargs` | `1–2` | `0x800` (`2048`) | `2048` (`0x800`) | `bootargs.img` |
| `p3` | `hwconfig` | `2–3` | `0x1000` (`4096`) | `2048` (`0x800`) | `hwconfig.img` |
| `p4` | `kernel` | `3–19` | `0x1800` (`6144`) | `32768` (`0x8000`) | `kernel.img` |
| `p5` | `rootfs` | `19–end` | `0x9800` (`38912`) | remaining | `rootfs.img` |

**Capacity is an upper bound.** For each file, record its exact byte
length `N` and SHA-256 on the host. Reject a non-sector-aligned file or one
that exceeds the target. The three 1 MiB files each transfer `0x800` sectors.
Use the padded `p4` file for all `0x8000` sectors. For `p5` use only
`N / 512` sectors of the 4 KiB-aligned image, starting at `0x9800`. Verify
that this span fits the measured disk. Never copy the remaining capacity.

Use an offline maintenance system with the eMMC unmounted or a verified
UART bootloader session. For the stock FAT loader, work in 512-byte-aligned
chunks starting at byte offset `o = 0`. At each step load exactly
`n = min(0x540000, N - o)` bytes from offset `o` into RAM at `0x80000`,
within `[0x80000, 0x5c0000)`. Check the reported transfer count before
`mmc write 0 0x80000 <start_lba + o/512> <n/512>`. Supply the computed
sector values in hex. Stop on any short load or write. Advance `o` by
`n` and use the actual remaining length for the last chunk. Apply the
same limits to readback and hash the concatenated bytes in file order.

Before cutover, check the BootROM image on the host against the release
pin. Run this check again immediately before writing `p1`. `make verify`
checks all pinned U-Boot products and their companion `provenance.json`
records. The explicit lookup below confirms that `make uboot` ran before
`make release` recorded the default `uboot/bootloader.img`. Local donor
outputs in `uboot-local/` stay outside the public bundle. Stop if the
entry is missing, either check fails or the image changes before transfer.

```sh
make verify && python3 - "out/$BOARD" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

work = Path(sys.argv[1])
pin = json.loads((work / "pinned.json").read_text())
name = "uboot/bootloader.img"
digest = hashlib.sha256((work / name).read_bytes()).hexdigest()
if pin["build_mode"] != "release" or pin["compiled_sha256"].get(name) != digest:
    raise SystemExit("Missing or mismatched p1 release digest")
print(digest, name)
PY
```

1. Write `p3`, padded `p4` and `p5` while retaining the original bootloader
   and environment. Flush writes and compare each exact `N`-byte readback
   with its host SHA-256, including all kernel padding and every written
   rootfs byte. Finish before first boot or filesystem growth changes `p5`.
2. Write the chosen `p2` environment, flush and verify its full 1 MiB
   readback. Power off and **remove the rescue USB drive** containing
   `CM311RSC.IMG` before testing a cold boot into Debian under the stock
   bootloader. The USB-first environment would otherwise boot rescue again.
3. After that test, shut down Debian and return to offline maintenance.
   Confirm that no eMMC filesystem is mounted. Write `p1`
   (`bootloader.img`) **last**. Flush and verify the entire 1 MiB
   readback against the host image before resetting or removing power.

## 6. First-boot verification

Remove the USB drive and power-cycle the board. Verify on serial or SSH:

```sh
uname -r                                  # expects 6.18.68-cm311-5
systemctl is-system-running               # expects running
ip link show eth0                         # confirms factory MAC restored from p3
df -h /                                   # confirms x-systemd.growfs expanded p5
cat /sys/class/misc/hw_random/rng_current # expects f8005200.rng
```

The supplied `bootargs.img` on `p2` enables automatic USB recovery for
later `p4` and `p5` updates. An older saved eMMC-only command takes
precedence over U-Boot's default USB path. The rescue job
requires remote confirmation for `FLASH_PLAN`. Unattended updates require
both USB-first boot and a one-shot `FORCE_FLASH` job. See
[the guarded update procedure](../../../../rescue/README.md#run-a-guarded-kernel--rootfs-update).

## 7. Reverting to stock Android

To restore Android, use the proven recovery route from section 2 with eMMC offline. Restore the verified off-device cold backup to the complete user area at its original LBAs. Flush and verify the original sector count and full readback SHA-256 before rebooting. The bootloader, environment and identity slices alone cannot restore Android.
