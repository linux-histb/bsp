# China Mobile CM311-5 ZG

`BOARD=cm311-5-mv033v02` · MV033V02 · [GK6323V100C](../../goke/gk6323v100c/README.md) · [Board diagram](docs/board.svg) · [First-time migration](docs/migration.md)

Verified hardware uses 2 GiB single-rank LPDDR4, 8 GB eMMC, 100 Mb/s Ethernet, and Realtek RTL8761BTV Bluetooth 5.1 on UART2. WLAN and SDIO1 are disabled. Verify both the PCB marking and fitted memory population before deploying boot images.

| Subsystem | Verified configuration |
| --- | --- |
| Boot | U-Boot 2026.10 (PIE entry at `0x00c10000` eMMC and `0x01010000` UART; v120 slot 6 for single-rank LPDDR4), TF-A BL31 (PSCI `SYSTEM_SUSPEND` true S3 and `SYSTEM_OFF` 8051 AON core power-down verified live), 8051 PMOC, Linux 6.18.68 (full 2 GiB RAM unlocked, Cortex-A55 PMU, 105 °C IPA thermal trip) |
| Storage | 8-bit 1.8 V HS400 at 100 MHz (~125 MB/s sequential read), with automatic fallback to 50 MHz high-speed SDR when calibration is absent or CMD21 fails |
| Controls | Red LED `GPIO5_0`, green LED `GPIO5_4`, active-high Bluetooth enable `GPIO4_2` (owned by kernel drivers) |
| Infrared | `rc-cm311` combines [seven factory NEC profiles](ir/README.md) (284 distinct scan codes); short power press enters true S3 suspend, long power press (5 s) enters 8051 AON core power-down, and eight factory power codes wake from either state |
| Audio | Concurrent ALSA playback across HDMI (`PCM 0`) and Tianlai V730 stereo analog DAC (`PCM 1`) |
| Display | Mali-450 with [headless Mesa Lima](../../../rootfs/mesa/README.md), V4L2 TDE 2D blitter (`gk-tde`), VDP VHDR/GHDR color pipeline, HDMI 2.0 deep color/YCbCr/HDR10/HLG/IEC 61937/GCP AVMUTE, optional HDCP 2.2 8051 MCU (`request_firmware`), and interrupt-driven HDMI CEC on GICv3 interrupt ID 179 |
| Media | HiVXE-2.0 VDEC, VPSS (flips, 180-degree rotation, NV12/NV21/NV16/NV61, SNR/DB/DM, TNR, 2-pass TNR+SNR, 4-field MA-DEI, and single-pass MCDI up to 960 px width with 1080i MA-DEI fallback), VENC, JPGD, and PNG with 384 MiB reusable CMA below 1 GiB (use tiled decoding for 1280×720 HEVC CTU32 and VP9) |
| Runtime | 384 MiB LZ4 zram, 37-bit SoC hardware ID, USB2 manual role switch + DWC2 gadget UDC, hardware RNG `f8005200.rng`, Multicipher DMA (14 algorithms: `AES/SM4 ECB/CBC/CTR`, `3DES ECB/CBC`, `SHA-1/224/256/384/512`, `SM3`), and Armv8 Crypto Extensions |

## Partition layout and migration

Automated RAM rescue updates require an existing five-partition Linux layout on eMMC and only write `p4` and `p5`. For first-time conversion from the factory 22-partition Android layout, follow the [first-time migration guide](docs/migration.md). Ranges below are relative to the eMMC user area with upper bounds excluded.

| MiB range | Factory Android (22 partitions) | Linux (5 partitions) |
| --- | --- | --- |
| 0–1 | `fastboot` | `p1` bootloader |
| 1–2 | `bootargs` and `bootargsbak` (512 KiB each) | `p2` environment |
| 2–3 | `recovery` header | `p3` `hwconfig` (`HISTB-HWCONFIG-v1`) |
| 3–19 | `recovery` body | `p4` daily kernel bundle |
| 19–end | remaining partitions (`deviceinfo` at 22–24 MiB) | `p5` `HISTB_ROOTFS` ext4 |

Factory `deviceinfo` (22–24 MiB) and Linux `p3` (2–3 MiB) use incompatible layouts and offsets. Extract the unit's MAC address and serial number from a verified full-disk backup into a private copy of [`device.example.conf`](device.example.conf) outside Git, then generate `p3` offline with `scripts/hwconfig_tool.py` as documented in [RAM rescue and updates](../../../rescue/README.md).

## Bootloader and USB rescue files

```sh
export BOARD=cm311-5-mv033v02
UBOOT_DONOR="$HOME/private/p1-original-fastboot.img" make uboot
```

`mkhistb_boot.py` compiles the open-source DDR register tables from text and extracts only the SHA-256-verified 48 KiB DDR PHY training `Auxcode` (`0x3000..0xefff`) from the local 1 MiB `p1` donor backup. Keep `fastboot-open.img` private.


The USB rescue filename on the first FAT32 MBR partition is `CM311RSC.IMG`. Open-source U-Boot loads `CM311RSC.IMG` directly when no saved `p2` `bootcmd` overrides it; `bootargs-usb-rescue.img` provides a chunked low-memory fallback compatible with the stock non-relocated bootloader.

## Peripheral verification

UART2 boots at `115200 8E1` and switches to `1.5 Mbaud` three-wire H5 without hardware CTS flow control so idle controller wake-up cannot stall; see [Debian root filesystem](../../../rootfs/README.md) for firmware preparation and Object Push setup.

With a CEC-capable TV connected (`HPD` high and EDID readable), copy `scripts/cec_verify_tool.py` to the board and run once per boot:

```sh
python3 cec_verify_tool.py status
python3 cec_verify_tool.py configure
python3 cec_verify_tool.py poll
python3 cec_verify_tool.py --timeout 15000 receive
```

`configure` claims a playback logical address and enables remote-key passthrough to the Linux input subsystem. Physical TV bus acknowledgements and remote key events must be validated against an actual television.

## Hardware parity & live verification summary

- **Display, HDMI 2.0, HDR10 & TDE**: verified on live `CM311-5` hardware with an HDMI 2.0 / HDR10 sink at `2560x1440@60Hz` 12-bit RGB (`362.25 MHz` TMDS with `gc_pd_rterm = 0x55`, OTP `0x4fc` HDMI PHY IO trim in `SYSCTRL 0xf800005c[11:8]`, SCDC scrambler/4-lane lock), V0 `NV12` crop/scale/position + `P010` HDR10 PQ + G0 SDR OSD coexistence (`GHDR` + HDMI DRM InfoFrame), DPMS off/on (`CRG[0x34c] BIT(29)`), HDMI PCM audio, CEC physical address discovery, and TDE `AR24 -> VUYA32` hardware CSC (`TDE_CSC_MUX 0x2b0`). HDCP 2.2 MCU firmware (`v0.26.4.18`) boots, passes W1C interrupt handling, and parses sink certificates/RxIDs.
- **Media, Thermal IPA & Power**: verified live for VPSS `1920x1080i` 4-node horizontal split MCDI and 2-node `90°` rotation, VDEC `0xf8c3a004 = 0x2aaa`, Energy Model + IPA `power_allocator` governor, LPDDR4 high-temp refresh guard arming, CPU/GPU HPM OPP voltage calibration, FEPHY OTP trim (zero ATE timeout), `sp805-wdt`, `/dev/hwrng`, and True S3 Suspend-to-RAM (timer and physical IR remote wake).
- **Hardware-bounded items not physically testable without specialized fixtures**: composite CVBS analog cable output (VDAC rotated register mapping `0xf8cc0134` verified against `stock` disassembly), physical `>95 °C` oven heating for LPDDR4 refresh doubling (arming and register paths verified), and certified retail TV HDCP 2.2 end-to-end encryption completion.
