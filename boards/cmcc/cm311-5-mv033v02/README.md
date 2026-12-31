# China Mobile CM311-5 ZG

`BOARD=cm311-5-mv033v02` · MV033V02 · [GK6323V100C](../../goke/gk6323v100c/README.md) · [Board diagram](docs/board.svg) · [First-time migration](docs/migration.md)

Verified hardware uses 2 GiB single-rank LPDDR4, 8 GB eMMC, 100 Mb/s Ethernet, and Realtek RTL8761BTV Bluetooth 5.1 on UART2. WLAN and SDIO1 are disabled. Verify both the PCB marking and fitted memory population before deploying boot images.

The table combines board wiring, software support and earlier hardware results.
The [parity ledger](../../goke/gk6323v100c/reference/cm311-5-parity.md)
tracks changes awaiting regression on the final image.

| Subsystem | Board configuration and support |
| --- | --- |
| Boot | U-Boot 2026.10 (PIE entry at `0x00c10000` eMMC and `0x01010000` UART; v120 slot 6 for single-rank LPDDR4), TF-A BL31 (PSCI `SYSTEM_SUSPEND` true S3 and `SYSTEM_OFF` 8051 AON core power-down verified live), 8051 PMOC, Linux 6.18.68 (full 2 GiB RAM unlocked, Cortex-A55 PMU, 105 °C IPA thermal trip) |
| Storage | 8-bit 1.8 V HS400 at 100 MHz (~125 MB/s sequential read), with automatic fallback to 50 MHz high-speed SDR when calibration is absent or CMD21 fails |
| Controls | Red LED `GPIO5_0`, green LED `GPIO5_4` + `GPIO5` standby wakeup, active-high Bluetooth enable `GPIO4_2` (owned by kernel drivers) |
| Infrared | `rc-cm311` combines [284 vendor NEC codes and the measured voice key](ir/README.md) for 285 distinct scans. Raw IR is available through `rc-core` while awake. A short power press enters true S3 suspend. A long power press (5 s) enters 8051 AON core power-down, and the 8051 accepts eight factory NEC power codes in either state (one handset verified over the air). [Runtime standby selection](ir/README.md#standby-selection) covers four decoded and six raw profiles. |
| Audio | Concurrent ALSA playback across HDMI (`PCM 0`) and Tianlai V730 stereo analog DAC (`PCM 1`) |
| Display | Mali-450 MP2 (`0x03` 2-domain PMU gating) with [headless Mesa Lima](../../../rootfs/mesa/README.md), V4L2 TDE/HWC 2D blitter & compositor (`gk-tde`), VDP VHDR/GHDR + PQ (`SHARP`/`ACC`/`LCACM`/`ART_DS`) + `WBC_DHD0` writeback, HDMI 2.0 deep color/YCbCr/HDR10/HLG/IEC 61937/GCP AVMUTE and HDCP 2.2 8051 MCU (`request_firmware`, bundled at `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin`). Linux handles HDMI CEC at runtime on GIC SPI 147 (INTID 179). During S3/S5, TF-A quiesces the GIC and the 8051 PMOC MCU polls AON CEC RX bit 12 at `0xf8ce4034` for wake events. |
| Media | HiVXE-2.0 VDEC (VDH + BPD + MDMA0 + SCD, `SZ_4M` SMMU PT), VPSS (flips, 2-node 90/270-degree & 180-degree rotation, NV12/NV21/NV16/NV61 CAPTURE, packed YUV input and linear NV15 to P010 conversion, SNR/DB/DM, TNR with progressive SD motion compensation, 2-pass TNR+SNR, LCHDR, 4-field MA-DEI, single-pass MCDI up to 960 px, 4-strip 64 px-overlap `1920x1080i` MCDI, and active IFMD with 1..4 strip records and a five-slot trace window), VENC V500 (ten input formats, eight regions of interest, cyclic intra refresh, row slices, optional HEVC B pictures with a CPU-built predictor, AVBR and CBR retries), JPGD (`SOF1`, `NV42`, opt-in `GK4V`, luma sums and native line events), and PNG (all 11 non-indexed & indexed formats) with 384 MiB reusable CMA below 1 GiB |
| Runtime | 384 MiB LZ4 zram, 37-bit SoC hardware ID, dual-socket EHCI 2.0 + OHCI 1.1 host + USB2 role switch + DWC2 gadget UDC, hardware RNG `f8005200.rng`, Multicipher DMA (18 algorithms: `AES ECB/CBC/CTR/CFB/OFB`, `SM4 ECB/CBC/CTR`, `3DES ECB/CBC/CFB/OFB`, `SHA-1/224/256/384/512`, `SM3`, `priority = 200` below Armv8 CE `300`), and Armv8 Crypto Extensions |

The [graphics and image trials](../../goke/gk6323v100c/reference/cm311-5-parity.md#312-graphics-and-image-scheduling)
cover native indexed scanout, colour keys, pattern fill, packed RGB output,
independent filtering and hardware packing of indexed PNGs. The ledger
separates individual RAM tests from installed modules. The optional
[live TV example](../../goke/gk6323v100c/tools/tv/README.md) uses both
video codecs, IR channel selection, KMS direct presentation and HDMI audio.

The AV jack between HDMI and DC power has a [composite video
route](../../goke/gk6323v100c/reference/display-hdmi-hdcp-tde-pq.md#composite-video).
Select `Composite-1` with a PAL 576i or NTSC-M 480i mode in DRM.
HDMI and composite share one timing generator. Disconnect HDMI from
the CRTC in the same atomic commit when selecting composite. There is
no plug detection. The DAC and timing were tested on the board.
External signal levels and the pinout of the cable still need measurement.

For ten-bit playback, V0 accepts the decoder's native HT10 layout.
The [4K tests](../../goke/gk6323v100c/reference/cm311-5-parity.md)
cover two synthetic VP9 profile 2 streams. The [VPSS color paths](../../goke/gk6323v100c/reference/pq-hardware-atlas.md)
use the per-stream transfer and colorimetry request.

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
make uboot
make release && make verify && make bundle
```

`make uboot` builds both `u-boot.bin` and BootROM-ready `bootloader.img` out of the box: `mkhistb_boot.py` compiles the open-source DDR register tables from text and embeds the bundled 48 KiB DDR PHY training `Auxcode` (`boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin`, SHA-256-verified against `soc.toml`). Setting `UBOOT_DONOR` optionally overrides the bundled file with a local 1 MiB `p1` carrier (`0x3000..0xefff`) or raw 48 KiB slice matching the same SHA-256 digest. Both `ddr-auxcode-48k.bin` and `gk6323-hdcp22-mcu-8051.bin` ship directly in Git under `boards/goke/gk6323v100c/firmware/` (verified by `soc.toml`), while only per-unit identity (`MAC`, `SERIAL`, `hwconfig.img`), SSH keys, full factory backups, and personalized images stay outside Git.

Copy `out/$BOARD/dist/rescue.img` to the first FAT32 primary partition of
an MBR USB drive as `CM311RSC.IMG` at its root. The default U-Boot command
loads it directly. A saved `p2` environment takes precedence. The supplied
`dist/bootargs.img` stages USB data in low memory for stock U-Boot and
falls back to `p4`. The previously installed eMMC-only environment skips USB.
The [offline guard](../../../rescue/README.md) accepts a separate job only
on the approved layout. If U-Boot itself fails, use BootROM over
[J307 UART](docs/migration.md#1-connect-the-uart-serial-console) with
`uboot/bootloader.img` for a RAM boot. Keep the cold backup and restore route.

## USB connector map

The MV033V02 board has two Type-A sockets. The PCB markings and a
480 Mb/s mouse moved between sockets gave the following mapping.
Linux bus numbers can change with controller probe order.

| Socket | Position relative to Ethernet J7 | EHCI path observed | USB wake bit |
| --- | --- | --- | --- |
| J13 | Farther from J7 | `1-1` | `0x1` |
| J12 | Closer to J7 | `1-2` | `0x2` |

A flash drive booted the RAM rescue image from J12. The factory
[data switch](../../goke/gk6323v100c/reference/usb-ioshare-sd-fmc-peripherals.md#usb-data-mux-and-dwc2)
selects root port index 0 or DWC2. The host mapping points to J13.
An [empty-bus trial](../../goke/gk6323v100c/reference/cm311-5-parity.md#311-mv033v02-board-inspection-and-usb-role-test)
confirmed the selection in hardware. Enumeration by an external host
remains unverified. Both sockets source VBUS. Isolate VBUS before
connecting a peripheral-mode fixture.
The [PHY wake policy](../../goke/gk6323v100c/reference/usb-ioshare-sd-fmc-peripherals.md#selecting-remote-wake-ports)
uses the root port of each wake-enabled device.

## Serial console during playback

After early boot, [the board sysctl](overlay/etc/sysctl.d/90-histb-console.conf)
keeps notices, warnings and errors on UART0. Informational messages remain
available in `dmesg`. Sending the resume burst at 115200 baud delayed 4K
presentation on this board. For a serial suspend trace, use `dmesg -n 7`
and restore the normal level with `dmesg -n 6` afterwards.

## Wireless module population

On the inspected MV033V02, U600 carries a Realtek RTL8761BTV.
The UART2 H5 response and the active-high `GPIO4_2` enable were
verified on this board. The six unpopulated positions next to U600
(`R620`, `R619`, `R616`, `R617`, `C614`, `R618`) each have a via on the
module side. The layout matches the SDIO group of a combination
module. The fitted controller provides Bluetooth only.

The ANT1 and ANT2 mounting positions are empty. A separate trace on
the back runs from under U600 through populated R21 and R8 to the
printed pattern at W1. The link under the module is hidden. Bluetooth
file transfers verify the radio link without identifying the feed
electrically.

## Bluetooth interrupt affinity

The board root filesystem enables `histb-bt-irq-affinity.service` under both
`multi-user.target` and `bluetooth.target`. Before udev coldplug, UART2 has
no IRQ affinity file yet. The helper parks the console printer `pr/ttyAMA0`
on CPU2 if available, away from both the initial CPU0 interrupt and its
destination CPU1. This covers the first H5 exchange before HCI registration.
The Bluetooth target runs the helper again. It routes the PL011 interrupt at
`0xf8b02000` to CPU1 before returning the printer to CPU0. Both runs require
CPU1 online.

An earlier cold start logged three UART overruns and five H5 errors. With
the new service, a normal reboot and three timer wakes had zero overruns
and zero H5 errors. After the RFCOMM listener was ready, the bonded Windows
peer connected on the first attempt and transferred 128 KiB in each direction.
A manual power cycle on BSP `dc4ddabb3d50` verified a clean cold start.
The helper finished before udev coldplug and again before BlueZ started.
UART2 used CPU1, the console printer used CPU0, and HCI Read Local
Version succeeded without UART overruns or H5 errors.

## MPEG transport input

The board enables the [DVB memory adapter](../../goke/gk6323v100c/reference/media-vdec-vpss-dmx-crypto.md#memory-input-on-gk6323).
Use `dvr0` and `demux0` for application-supplied MPEG-TS packets. No tuner
is connected. The [optional TV player](../../goke/gk6323v100c/tools/tv/README.md)
also handles authorised clear UDP or RTP multicast using GStreamer. Its
channel list and the operator network settings stay local to the installation.

## Peripheral verification

UART2 boots at `115200 8E1` and switches to 1.5 Mbaud H5. Use the
[unmodified Debian RTL8761B firmware and configuration](../../../rootfs/README.md#uart-bluetooth-and-object-push).
When the PL011 receive FIFO reaches its threshold, automatic RTS asks
the controller to pause. The controller drops CTS while idle but needs a
host packet to wake. Only this port sets `cts-override` to keep TX available.
UART0 retains the default PL011 flow control policy.

With BSP `0000e12afa91`, the RAM trial transferred 128 KiB each way
after S3 on the first connection once the listener and page scan were
ready. Both digests matched without new UART overruns or H5 errors.
After installation and a normal reboot, UART2 reported `CR=0x4f01`
and the controller answered a version query with idle CTS low.

A later cold start verified the installed UART2 configuration with the
updated VDP module. The operator confirmed 15 seconds without power.
No instrument measured that interval. UART2 retained `CR=0x4f01` and
the controller reported Bluetooth 5.1 with no UART overruns or H5 errors.

With a CEC-capable TV connected (`HPD` high and EDID readable), copy `scripts/cec_verify_tool.py` to the board and run once per boot:

```sh
python3 cec_verify_tool.py status
python3 cec_verify_tool.py configure
python3 cec_verify_tool.py poll
python3 cec_verify_tool.py --timeout 15000 receive
```

`configure` claims a playback logical address and enables remote keys
through the Linux input subsystem. A CEC-aware application can make
the same claim. Repeat this configuration after a cold boot. With
`cec_wake` enabled the bridge supplies the playback path for S3. A TV
selecting that path can wake the box with Set Stream Path. A power
status query alone leaves it asleep. See the [projector and handset tests](../../goke/gk6323v100c/reference/cm311-5-parity.md#310-handset-projector-and-usb-tests-on-2026-12-29).

## Hardware parity and earlier live verification

- **Display, HDMI 2.0, HDR10 & TDE**: verified on live `CM311-5` hardware with an HDMI 2.0 / HDR10 sink at `2560x1440@60Hz` 12-bit RGB (`362.25 MHz` TMDS with `gc_pd_rterm = 0x55`, OTP `0x4fc` HDMI PHY IO trim in `SYSCTRL 0xf800005c[11:8]`, SCDC scrambler/4-lane lock), V0 `NV12` crop/scale/position + `P010` HDR10 PQ + G0 SDR OSD coexistence (`GHDR` + HDMI DRM InfoFrame), DPMS off/on (`CRG[0x34c] BIT(29)`), HDMI PCM audio, CEC physical address discovery, and TDE `AR24 -> VUYA32` hardware CSC (`TDE_CSC_MUX 0x2b0`). With the bundled HDCP 2.2 MCU firmware (`boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin`, `v0.26.4.18`), a 4K60 projector reached `Enabled` for SDR Type 0 and Type 1 and HDR10 Type 0. SDR Type 0 reauthenticated automatically after a timer wake. See [the board ledger](../../goke/gk6323v100c/reference/cm311-5-parity.md) `#47`.
- **Media, Thermal IPA & Power**: verified live for VPSS `1920x1080i` 4-node horizontal split MCDI and 2-node `90°` rotation, VDEC `0xf8c3a004 = 0x2aaa`, Energy Model + IPA `power_allocator` governor, LPDDR4 high-temp refresh guard arming, CPU/GPU HPM OPP voltage calibration, FEPHY OTP trim (zero ATE timeout), `sp805-wdt`, `/dev/hwrng`, and True S3 Suspend-to-RAM (timer and physical IR remote wake).
- **Hardware-bounded items not physically testable without specialized fixtures**: composite CVBS analog cable output (VDAC rotated register mapping `0xf8cc0134` verified against `stock` disassembly), physical `>95 °C` oven heating for LPDDR4 refresh doubling (arming and register paths verified), and HDCP 2.2 repeater topologies beyond direct display sinks.
