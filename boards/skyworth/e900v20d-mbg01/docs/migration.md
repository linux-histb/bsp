# Skyworth E900V20D (`5800-2AMBG01`) First-Time Migration

`BOARD=e900v20d-mbg01` · [Board profile](../README.md) · [RAM rescue](../../../../rescue/README.md) · [Debian rootfs](../../../../rootfs/README.md)

`e900v20d-mbg01` preserves the factory 25-partition eMMC sector map (`emmc-sectors-v1`) and reads factory MAC/serial identity natively from `/dev/mmcblk0p17` (`macid`, `skyworth-macid-v1`). All factory calibration and carrier identity partitions (`p2..p14`, `p16..p24`) remain untouched and read-only.

## 1. Prerequisites and read-only verification

1. Connect a 3.3 V UART adapter (`115200 8N1`) to the staggered surface-mount `JU01` pads on the front-left PCB edge (`pad 1 = GND`, `pad 3 = RX`, `pad 4 = TX`; leave `pad 2 = 3V3` disconnected — see [`board.svg`](board.svg)).
2. Confirm unlocked non-CA hardware (`ID word is unlocked`, `TEE status: Disabled`, and zeroed external RSA key and signature fields in `p1` offsets `0x0010..0x020f` and `0x0260..0x03ff`) on mainboard `5800-2AMBG01` (`2 GiB` LPDDR4, `15,147,008`-sector eMMC).
3. Back up `mmcblk0`, `mmcblk0boot0`, and `mmcblk0boot1` over Ethernet before any write, verify SHA-256 digests offline, and record the unit's MAC and serial from `p17` (`macid`) into a private copy of [`device.example.conf`](../device.example.conf) outside Git.

## 2. Build open-source boot, release, and diagnostic artifacts

```sh
export BOARD=e900v20d-mbg01
export HISTB_DEVICE="$HOME/private/e900v20d-dev1.conf"
make prepare
make check
UBOOT_DONOR="$HOME/private/p01-fastboot.bin" make uboot
make release && make verify
make diagnostic && make verify-diagnostic
```

Assemble a `4 KiB`-aligned ext4 root image labeled `E900_ROOT` with `rootfs/assemble_p5.py` (`BOARD=e900v20d-mbg01`). Copy `rtl8761at_fw.bin` and `rtl8761at_config.bin` from the unit's factory `/vendor/etc/firmware/` backup into `/lib/firmware/rtl_bt/` inside the private root filesystem.

## 3. Boot read-only RAM diagnostics

Copy `out/e900v20d-mbg01/diagnostic/dist/E900RSC.IMG` onto the first FAT32 MBR partition of a USB 2.0 drive, boot it in RAM, and run `histb-diag storage` and `histb-diag trng` over SSH (`port 2222`) to confirm eMMC geometry (`15,147,008` sectors) and `p17` identity parsing before modifying flash.

## 4. Deploy onto `p25`, `p15`, and `p1`

1. Populate `/dev/mmcblk0p25` (`userdata`, LBA `6950912`, `8,196,096` sectors) with the `E900_ROOT` ext4 filesystem containing `/usr/lib/modules/6.18.68-e900v20d` and `/etc/histb-layout` matching `out/e900v20d-mbg01/dist/`. Either stage `E900RSC.IMG` + `E900DAY.IMG` + `rootfs.img` via `scripts/flash_plan.py` to write and verify `p25` and `p15` (`15 MiB` active window at LBA `229376`), or write and SHA-256-verify `p25` and `p15` directly from a verified live maintenance session.
2. Write `out/e900v20d-mbg01/uboot-local/fastboot-open.img` (`1 MiB`) to `/dev/mmcblk0p1` (`fastboot`, LBA `0`) and verify the full `1,048,576`-byte direct readback SHA-256 digest before rebooting.
3. Cold-boot via `SP01` without USB media attached: open-source `U-Boot 2026.10` performs two-stage hardware `HS400 100 MHz` calibration, loads `p15` (`E900DAY.IMG`), validates `/etc/histb-layout` on `E900_ROOT`, and hands off to Debian 13 with read-only `p17` MAC restoration. Subsequent kernel or rootfs updates run directly via `E900RSC.IMG` on FAT32 USB.
