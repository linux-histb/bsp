# Goke GK6323V100C

[soc.toml](soc.toml) defines the AArch32 standalone boot ABI.
U-Boot stages a gzip uImage at `0x01ffffc0` and decompresses it to
`0x12000000`. The trampoline places BL31 at `0x08020000`, the device
tree at `0x20000` and the arm64 Image at `0x02000000`. A rescue
bundle also places its initramfs at `0x10000000`.

Linux reads its command line from the embedded DTB. Reserve the complete
low 1 MiB (`[0x0, 0x00100000)`) in three segments — `handoff@0`
(`[0x0, 0x20000)`, `no-map`), `dtb-guard@20000` (`[0x20000, 0x30000)`,
mapped without `no-map` to avoid `-EBUSY` against early FDT reservation),
and `smmu-guard@30000` (`[0x30000, 0x100000)`, `no-map`) — plus the 2 MiB
BL31 window (`[0x08020000, 0x08220000)`, `no-map`). VDEC uses a static
`SZ_4M` 1:1 page table. VPSS uses a `SZ_4M` 1:1 table and a dynamic IOVA
pool in `histb-media-smmu.c`. Their per-engine SMMUs translate
`[1 MiB, 2 GiB)` with `SCR = 0x30008`. VENC V500, VDP, TDE, JPGD and PNG
use physical DMA bypass below 2 GiB. TDE, JPGD, PNG, VDEC, VPSS and VENC
explicitly manage their local SMMU fault masks. The default 384 MiB CMA
pool stays below 1 GiB.

Multicipher separately clears and verifies the channel 1 translation bits
(`BIT(0)` and `BIT(16)` at `0x410`, `0x414` and `0x810`) for physical DMA.
It uses a 32-bit DMA mask and rejects a coherent allocation extending
past 2 GiB. Its channel completion interrupts are independent of the media
SMMU fault masks.

See [hardware register reference](reference/README.md) for disassembly-verified SoC register maps, MMIO census, and S3/DRAM specifications.

See [board profiles](../../README.md) for memory population, pin
assignments, bootloader inputs and the partition map.

## Linux driver coverage

A driver in the kernel tree does not prove that its pins are connected. The table describes SoC software support alongside the verified board profile. New paths need hardware tests before deployment.

| Area | Implementation and limits |
| --- | --- |
| Boot and power | Position-independent AArch32 U-Boot pairs open-source text DDR tables with bundled 48 KiB DDR PHY training microcode (`firmware/ddr-auxcode-48k.bin`, verified by `soc.toml` SHA-256) to emit `u-boot.bin` and `bootloader.img` in `uboot/`. BL31 starts/hotplugs secondary cores (PMC `0xf5040000` power-down), implements factory-aligned PSCI `SYSTEM_OFF` (8051 AON core power-down on non-secure silicon with `SYS_GEN0 = 0` IR cold boot and legacy WDT0 fallback) and PSCI `SYSTEM_SUSPEND` (true S3 Suspend-to-RAM with LPDDR4 self-refresh, BootROM `.reg` section `0x000b` wake, IR/Timer0 wake, bounded 8051 recovery watchdog, and direct GIC-600/CRG/USB2/eMMC context resume on non-secure silicon). |
| Platform | The clock controller provides 55 IDs, including separate card phases, TMDS derived from the pixel clock, per-engine gates, and S3 syscore save/restore. SoC revision reports a 37-bit hardware ID. Four-core Cortex-A55 PMUv3 (`SPI 8..11`) and the architectural timer stay active. A disabled SP804 controller describes one clocksource and four CPU event windows. |
| Storage | DW MMC supports 100 MHz HS400 eMMC, fallback to 50 MHz SDR, sleep callbacks and retuning. SD0 and SDIO1 have bank-aware clocks, phase settings and IOShare pad states. SD0 adds a switchable I/O supply. SDIO1 has an optional reset and card-detect sequencer. Both ports stay disabled. |
| USB and buses | EHCI/OHCI host mode is the default. The shared USB2 PHY can route data to a DWC2 peripheral with bounded FIFOs and configfs ACM. Both sockets source VBUS. Isolate VBUS before any device-mode test. Three I2C controllers support reset, 400 kHz timing and arbitration-loss recovery. |
| Networking and control | Fast Ethernet uses the optional OTP production selector for +3 or +5 internal PHY trim. UART2 carries RTL8761B Bluetooth. The kernel includes GPIO LEDs, a hardware RNG, an NEC keymap, a watchdog, thermal sensing and voltage control. |
| Display and audio | Mali-450 Lima, VDP and HDMI 2.0 support CEC, RGB and YCbCr 4:4:4, 4:2:2 and 4:2:0, 8/10/12-bit links, GCP AVMUTE hygiene, and HDCP 2.2 TX (`request_firmware` 8051 MCU bundled at `firmware/gk6323-hdcp22-mcu-8051.bin`, verified by `soc.toml` SHA-256 and installed into `/usr/lib/firmware/goke/` by `rootfs/assemble_p5.py`). VDP exposes VHDR/GHDR color pipelines (`CTM`, `DEGAMMA_LUT`, `GAMMA_LUT`) alongside BT.601/709/2020 video CSC and pre-encoded HDR10/HLG. HDMI audio uses IEC 61937 over internal S/PDIF, N values derived from the 180-row ACR table and automatic CTS. AIAO and the V730 DAC allow separate playback. PAL/NTSC composite and sliced VBI require a routed SDATE/VDAC connector. |
| Video | VDEC reserves 64-row linear slots, uses MDMA0 for tiled/MBAFF repair and SCD for hardware start-code scanning, and gates `0xf8c3a004` idle clocks cleanly. VPSS supports flips, 2-node 90/270-degree rotation, 180-degree rotation, unscaled linear NV16/NV61 alongside NV12/NV21 and linear NV15 to P010 through V4L2, SNR/DB/DM, TNR, 2-pass TNR+SNR, 4-field MA-DEI, single-pass MCDI up to 960 px, 4-strip 64 px-overlap `1920x1080i` MCDI, and IFMD film-cadence scheduling with 1..4 active strip records. The fifth slot is reserved for tracing. VENC V500 supports AVBR and CBR same-frame retries. JPEG reports frame luma and native line progress. V0 can scan out HT10 directly. See the [VPSS transfer matrices](reference/pq-hardware-atlas.md) and [codec contracts](reference/jpgd-png-venc-v500.md). The optional DVB demux handles transport-stream DMA with software PID filtering. |
| Optional accelerators | V4L2 TDE handles 2D copy/mirror, fill, ROP, colorkey, CLUT, deflicker, scaling, color conversion and multi-pass HWC (`GKCP`/`GKCM`/`GKPL` v1-v5) composition. Multicipher supplies DMA-backed 18-algorithm AES/SM4 (ECB/CBC/CTR plus AES CFB/OFB), 3DES (ECB/CBC/CFB/OFB), SHA-1/224/256/384/512, and SM3 (`priority = 200`, below ARMv8 Crypto Extensions `300`) with Crypto API self-tests and reset recovery. Confirm non-secure ownership before enabling either engine. |
| Board-dependent I/O | FMC100 supports single-bit SPI NOR/NAND commands. PL022, the CT1642 display and key scanner, and two independent SCI serial lines require appropriate wiring and resources. |

The SoC tree leaves TDE, Multicipher, demux, FMC100, PL022, KeyLED, SD0, SDIO1 and all five SP804 windows disabled by default; CM311-5 ZG enables TDE, Multicipher and the PWM core voltage regulator under open-source TF-A BL31. Enabling drivers in the kernel configuration alone does not activate disabled DT nodes. Static SoC microcode (`ddr-auxcode-48k.bin` and `gk6323-hdcp22-mcu-8051.bin`) ships directly in Git under `boards/goke/gk6323v100c/firmware/` (verified by `soc.toml`), while per-unit identity (`MAC`, `SERIAL`, `hwconfig.img`), SSH keys, full factory backups, and personalized images stay outside Git.
