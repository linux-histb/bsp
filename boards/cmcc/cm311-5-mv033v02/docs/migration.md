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

Before writing a single sector to eMMC, take a verified backup onto external host storage and record SHA-256 digests:

- **Full user-area backup** (recommended so you can always revert to stock Android).
- At bare minimum, capture and verify:
  - **`0–1 MiB`** (`fastboot`, exact `1048576` bytes): required as `UBOOT_DONOR` to supply the SHA-256-verified 48 KiB DDR PHY training `Auxcode` (`0x3000..0xefff`).
  - **`1–2 MiB`** (`bootargs` / `bootargsbak`): stock boot environment reference.
  - **`22–24 MiB`** (`deviceinfo`): holds the unit's factory Ethernet MAC address and serial number.

Store all backups, extracted identifiers, and private builds strictly outside Git.

## 3. Build all five target artifacts on the host

On an Ubuntu 24.04 x86-64 (or WSL2) host with the prerequisites installed from the [BSP build guide](../../../../README.md#quick-start):

```sh
export BOARD=cm311-5-mv033v02
export HISTB_DEV_PUB="$HOME/.ssh/id_ed25519.pub"

# 1. Fetch pinned sources, run checks, and build daily + rescue + diagnostic images
make prepare
make check
make release
make verify
make diagnostic
make verify-diagnostic

# 2. Build the private BootROM image from your local 1 MiB factory p1 backup
UBOOT_DONOR="$HOME/private/p1-original-fastboot.img" make uboot
```

Next, generate the unit's private `p3` identity image and Debian 13 root filesystem image outside Git:

1. Copy [`device.example.conf`](../device.example.conf) to `$HOME/private/device.conf` (`umask 077`), populate the board's real `MAC` and `SERIAL` extracted from your `deviceinfo` backup, and generate + verify the 1 MiB `HISTB-HWCONFIG-v1` image:
   ```sh
   python3 scripts/hwconfig_tool.py "$HOME/private/device.conf" --output "$HOME/private/hwconfig.img"
   python3 scripts/hwconfig_tool.py "$HOME/private/device.conf" --compare "$HOME/private/hwconfig.img"
   ```
2. Stage Debian 13 (`trixie`) arm64 and assemble `$HOME/private/rootfs.img` (`HISTB_ROOTFS`) following [rootfs/README.md](../../../../rootfs/README.md).

You should now have five verified local files ready for cutover:

- `out/cm311-5-mv033v02/uboot-local/fastboot-open.img` (`1 MiB`)
- `out/cm311-5-mv033v02/dist/bootargs-usb-rescue.img` (`1 MiB`, or `bootargs-emmc.img` if USB rescue fallback is not desired)
- `$HOME/private/hwconfig.img` (`1 MiB`)
- `out/cm311-5-mv033v02/dist/kernel.img` (`<= 16 MiB`)
- `$HOME/private/rootfs.img` (`HISTB_ROOTFS` ext4)

## 4. Test-boot Linux in RAM before touching eMMC

Copy `out/cm311-5-mv033v02/diagnostic/dist/CM311RSC.IMG` to the root of the first primary FAT32 partition on an MBR USB drive, plug the drive into the board, interrupt U-Boot on UART, and load the diagnostic image in RAM without modifying eMMC:

```text
usb start
mw.l 0x80000 0 0x10; mw.l 0x1ffffc0 0 0x10; mw.l 0x21fffc0 0 1
fatload usb 0:1 0x80000 CM311RSC.IMG 0x540000 0; cp.l 0x80000 0x1ffffc0 0x150000
fatload usb 0:1 0x80000 CM311RSC.IMG 0x540000 0x540000; cp.l 0x80000 0x253ffc0 0x150000
fatload usb 0:1 0x80000 CM311RSC.IMG 0x540000 0xa80000; cp.l 0x80000 0x2a7ffc0 0x150000
bootm 0x1ffffc0
```

Confirm over serial and SSH (Dropbear port `2222`, using your `$HISTB_DEV_PUB` key) that Linux `6.18.68-cm311-5` boots cleanly, Ethernet acquires an address, and `histb-diag storage` + `histb-diag trng` succeed. This validates hardware compatibility before any eMMC write occurs.

## 5. Write the five-partition Linux layout

All offsets below use 512-byte logical sectors on the eMMC user area and match `layout.toml` (`blkdevparts=mmcblk0:1M(fastboot),1M(bootargs),1M(hwconfig),16M(kernel),-(rootfs)`):

| Partition | Name | MiB range | Start LBA (hex / dec) | Length (sectors / hex) | Image |
| --- | --- | --- | --- | --- | --- |
| `p1` | `fastboot` | `0–1` | `0x0` (`0`) | `2048` (`0x800`) | `fastboot-open.img` |
| `p2` | `bootargs` | `1–2` | `0x800` (`2048`) | `2048` (`0x800`) | `bootargs-usb-rescue.img` |
| `p3` | `hwconfig` | `2–3` | `0x1000` (`4096`) | `2048` (`0x800`) | `hwconfig.img` |
| `p4` | `kernel` | `3–19` | `0x1800` (`6144`) | `32768` (`0x8000`) | `kernel.img` |
| `p5` | `rootfs` | `19–end` | `0x9800` (`38912`) | remaining | `rootfs.img` |

Write the partitions in a staged order (via U-Boot `fatload` + `mmc write 0 <ram_addr> <start_lba> <sector_count>`, an unmounted non-diagnostic Linux shell using `dd ... bs=512 seek=<start_lba> conv=fsync`, or vendor eMMC burning tools with the exact LBA table above):

1. Write **`p3` (`hwconfig.img`)**, **`p4` (`kernel.img`)**, and **`p5` (`rootfs.img`)** first. These regions do not alter the existing bootloader while `p1` and `p2` stay untouched.
2. Write **`p2` (`bootargs-usb-rescue.img`)** so U-Boot checks for `CM311RSC.IMG` on USB before booting `p4`/`p5`.
3. Read back `p2`–`p4` and verify their SHA-256 digests against the host files, then test a cold boot into Debian on the existing bootloader.
4. Write **`p1` (`fastboot-open.img`)** **last**, and verify the full 1 MiB readback SHA-256 against `out/cm311-5-mv033v02/uboot-local/fastboot-open.img` before resetting or removing power.

## 6. First-boot verification

Remove the USB drive and power-cycle the board. Verify on serial or SSH:

```sh
uname -r                                  # expects 6.18.68-cm311-5
systemctl is-system-running               # expects running
ip link show eth0                         # confirms factory MAC restored from p3
df -h /                                   # confirms x-systemd.growfs expanded p5
cat /sys/class/misc/hw_random/rng_current # expects f8005200.rng
```

After this one-time migration, future kernel (`p4`) and rootfs (`p5`) upgrades are handled hands-free from USB RAM rescue without opening the enclosure; see [rescue/README.md](../../../../rescue/README.md).

## 7. Reverting to stock Android

To return to stock Android, write back your verified off-device full eMMC backup (or restore the saved factory `fastboot`, `bootargs`, and Android partition images at their original LBAs) and verify readback digests before rebooting.
