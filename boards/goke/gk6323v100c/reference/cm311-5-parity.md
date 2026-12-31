# CM311-5 MV033V02 hardware and scheduling ledger for independent rebuild and acceptance

> **Scope and objective.** This is the authoritative record of each factory hardware mode and cross-domain scheduling policy for the **China Mobile CM311-5 ZG MV033V02** (GK6323V100C, 2 GiB single-rank LPDDR4, 8 GB eMMC, integrated FESTA 100M FEPHY and RTL8761BTV Bluetooth on UART2). Document the registers and the contracts for startup, clocks, resets, data flow and arbitration. Supply replacement implementations and reproducible tests. Acceptance requires both an **isolated build** with networking disabled and the factory backup path hidden, and **recorded output from a physical CM311-5**.
> - **Out of scope** are the factory Android userspace, proprietary application behavior and all other boards.
> - **Live evidence.** The [headless regression](#33-cm311-5-live-regression-on-2026-12-28) and [4K HDMI projector acceptance](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28) on 2026-12-28 used different Linux builds. The [subsystem tests and cold boot](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29) on 2026-12-29 add results for individual drivers and U-Boot. The [display and GPU installation](#37-installed-display-and-gpu-modules), [full-stack verification](#38-full-stack-live-verification) and [USB-first deployment](#39-usb-first-deployment-and-hardware-regression) have separate pins, module IDs and results. The [field tests](#310-handset-projector-and-usb-tests-on-2026-12-29) distinguish the installed versions from later RAM trials.
> - **Rollback and backups.** Keep the existing eMMC fallback (`mmcblk0p1..p5`), removable USB test boot path, complete factory cold backup and pre-flash rollback copies usable.

---

The revision IDs in dated tests identify the original hardware builds.
For a new checkout use [sources.lock](../../../../sources.lock). The
consolidated Linux, U-Boot and TF-A commits retain the source trees
used for the last board build. Git-derived firmware version strings
can differ. The original test IDs remain in the measurements.

## Memory input and SDR controls

The 2026-12-30 on-board tests used Linux `9a486c8eb10d` development
sources and their intermediate modules. The results below describe the
tested interfaces. They do not certify a provider account or a physical
audio input.

| Ledger | Verified scope |
| --- | --- |
| #13, #49 | IGMP join on wired Ethernet and reception of 1,522 paced UDP datagrams. The [DVB memory input](media-vdec-vpss-dmx-crypto.md#memory-input-on-gk6323) returned all 10,653 packets or the 7,447 packets of video PID 256 with exact byte equality. Two active PID filters survived timed S3. Forty filter switches checked queued data isolation. |
| #17 | DMAengine copied unaligned and multi-descriptor transfers. Two workers completed 600 copies during AF_ALG use and 32 after S3. A separate compatibility build matched four legacy modes in 18 cases in both directions. |
| #18, #49 | A temporary codec link tested I2S0 receive DMA through ALSA. Production exposes the actual playback wiring. |
| #20, #22 | Two [graphics planes](pq-hardware-atlas.md#42-graphics-hdr-ghdr-algid-19--graphics-csc-algid-16--0xd0000xd548) matched the same reference within one level across 480 digital color components. |
| #31 | The [optional player](../tools/tv/README.md) decoded 100 synthetic AVC frames and 189 AAC buffers via UDP and again via RTP. With 301 reversed packet pairs and a sequence wrap, a serialized allocation query could keep the receiver from reading the delayed packet. Isolating UDP allocation before the jitter buffer restored all 1,522 packets with no late drops. The recovered TS matched the sender. The GStreamer player and the kernel DVB interfaces were exercised separately. |

## 1. Status definitions and acceptance rules

Record each factory mode on **5 independent axes**. A single overall verdict cannot replace these individual assessments.

| Status | Meaning |
| --- | --- |
| `Verified` | Reproducible artifacts and measured output agree for this axis. On-board acceptance applies only to the recorded build and fixtures. |
| `Partial` | Some submodes or samples are covered. The entry lists outstanding defects, untested submodes or boundary conditions. |
| `Implemented` | The candidate tree includes the driver, firmware or build code. Testing on this axis is still pending. |
| `Missing` | The contract, driver implementation or test scripts are incomplete. |
| `Fixture-Blocked` | The board has the hardware, but testing needs physical access or an external fixture such as a display, packet capture equipment, remote control, managed switch, temperature chamber or UART. |
| `Unwired` | The SoC contains this IP, but on the CM311-5 MV033V02 board it is unpopulated, unrouted, unprovisioned (`CA:0, TEE:0`) or intentionally omitted in software (such as irreversible `OTP_WSTART` fuse burning). Keep the contract and omit board acceptance. |
| `Non-HW` | Disassembly confirms that the silicon has no corresponding hardware or that the kernel module is entirely software. Permanently closed. |

Report missing driver support separately from physical limitations. A
rejected ioctl describes the installed driver. Record hardware support
from a board test or identify the specific factory path and its remaining
test coverage. Retire a hardware limitation from the work list only
when evidence establishes it.

**Before setting an entry to `Verified`, retain all three reviews** covering (1) driver code, (2) comparison against the factory mode and (3) an independent isolated rebuild with the factory backup path hidden.

The test and build columns include earlier runs. The board column records
actual coverage. Section 4 retains the [section 3.7 measurements](#37-installed-display-and-gpu-modules)
except where [section 3.8](#38-full-stack-live-verification), [section 3.9](#39-usb-first-deployment-and-hardware-regression) or [section 3.10](#310-handset-projector-and-usb-tests-on-2026-12-29) records a later run. Historical results, standalone diagnostics and RAM-only
experiments retain their original scope. Retain raw logs,
manifests and private inputs outside the repository. See the [graphics and image scheduling trials](#312-graphics-and-image-scheduling) for the scope of the new drivers.

---

## 2. Approved inputs for independent rebuilds without a factory disk image

Use the checked-out BSP and its [source lock](../../../../sources.lock) for
the Linux, TF-A, U-Boot and rescue package pins. The stage 1 archive below
describes the earlier reconstruction. Record the source pins and input
digests separately for each subsequent release.

| Input | Exact archive or source | Purpose | Verification and limits |
| --- | --- | --- | --- |
| **Open-source baseline** | Archived stage 1 source bundles (BSP `1c4682e3ce66`, Linux `b4d869c3457a`, TF-A `bdc172a8355f`, U-Boot `a0568ddd7eb8`) | Restore 4 empty repository mirrors offline | Check the bundle hashes and restore all four mirrors offline. |
| **Incremental hardware patches** | The stage 1 archive (31 Linux patches + `tfa.patch` + `bsp.patch` + `bsp-check-standby-keys.patch`, see `SOURCE.SHA256SUMS`) and the separate optional stage 2 patch `sp804-timer-test.patch` | Supply drivers, diagnostics, fixes and firmware | All are source diffs. `#51` consolidated them into a single candidate commit and verified a clean offline build. |
| **Host toolchain and sandbox** | `aarch64-linux-gnu-gcc`, `clang`, `bwrap`, `zstd`, `qemu-aarch64`, `dosfstools`/`mtools`, `mmdebstrap` and `debian-archive-keyring` | Build and package offline in an isolated `bwrap` environment | `pinned.json` binds the source snapshot, compiled SHA-256 digests and `compile_versions`. `dist/provenance.json` copies those versions to `versions` (including the SHA-256 of the source-only 8051 assembler) and records `packaging_versions` separately. It also records the board, kernel probes, configuration digest and daily/rescue component hashes. Record sandbox and offline mirror utilities separately. |
| **Signed offline Debian mirror** | The signed offline mirror (162 base packages + 3 Mesa Lima/libdrm packages = 165 packages, including the official `InRelease`) + 8 pinned offline rescue packages (16 in the archived build) | Assemble the daily root filesystem and RAM rescue system offline | `debian-mirror.SHA256SUMS` and offline APT signature verification |
| **Shared chip-specific binary microcode** | `boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin` (**48 KiB GK6323V100C LPDDR4 training `Auxcode`**, `49,152` B, `0x3000..0xefff`, SHA-256 `d8b11de96c162925ccb4549d4c30830d3c82d79380de6d1399c53b1a1ca0e454`) | Assemble the `p1` first-stage bootloader | **Specific to the chip model and free of private device data.** Byte-identical across GK6323V100C firmware from different brands and tracked directly in the BSP repository (an explicit `UBOOT_DONOR` path can still supply an alternate raw slice or 1 MiB `p1` carrier). The BSP verifies the slice digest and places only that slice at `0x3000` in a temporary zero-filled carrier for `mkhistb_boot.py`. Register tables come from source. No external factory image is needed. |
| **Minimal private configuration for this unit** | An unversioned `MAC` and `SERIAL` profile using the [device.example.conf](../../../cmcc/cm311-5-mv033v02/device.example.conf) template (plus a local SSH public key for the daily root filesystem only) | Explicitly generate and compare this unit's `p3` `hwconfig` with `scripts/hwconfig_tool.py`. An explicitly generated example `p3` can boot for testing. Missing private input never provisions `p3`. | Only per-unit `MAC` and `SERIAL` identities, local SSH public keys and the complete factory cold backup stay outside Git. |
| **Peripheral and HDMI HDCP 2.2 firmware** | Official Debian `firmware-realtek=20250410-2` (RTL8761BTV Bluetooth), `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin` (`17,668` B, SHA-256 `529de43b7779c81a97abe23954fa84ef8b0a3713be99d9fc73705382625f9157`, installed automatically by `rootfs/assemble_p5.py` as `/usr/lib/firmware/goke/gk6323-hdcp22-mcu-8051.bin` for `request_firmware`), and optional user-supplied `display_hdcp_srm.bin` | Bluetooth H5 firmware loading and HDMI HDCP 2.2 authentication | The SoC-generic HDCP 2.2 8051 MCU microcode contains no per-unit keys, is tracked in `boards/goke/gk6323v100c/firmware/` (outside the Linux kernel source tree) and is installed automatically by `rootfs/assemble_p5.py`. Ordinary HDMI display works without it, and CM311-5 MV033V02 (`CA:0, TEE:0`, zero-filled `p17 trustedcore` and empty `p6 securestore`) carries no separate HDCP 1.4 key data in factory storage. |

---

## 3. Complete factory resource inventory and limits of reverse engineering (55 blocks, 68 GIC SPIs, 47 DT entries and 70 `ioremap` mappings)

The mapping below reconciles the [55-block silicon census](hwc-adsp-mali-catchall-census.md), the [100% MMIO and symbol census](mmio-100pct-census.md) (stock `69,341` + 802 `114,930` = `184,271` symbols and 8 factory `.ko` modules), all **68 distinct GIC SPIs** in the factory DTB, the [47-row DT coverage list](data/factory-coverage.tsv), the [70-entry ioremap crosswalk](data/ioremap-crosswalk.tsv) and the [17-module PQ atlas](pq-hardware-atlas.md). It accounts for every block (`35 + 5 + 12 + 3 = 55`) and 68/68 GIC SPIs.

| Category | Census rows and count | Ledger IDs |
| --- | --- | --- |
| **Ordinary hardware applicable to the CM311-5 MV033V02** | **35 rows** (`#1–4, #6–16, #18, #21–22, #27, #29–33, #35–38, #40–41, #43–44, #46, #50, #52`) | `#01` – `#42` (including separate entries for VDP WBC `#22` and the 7 media SMMUs `#42`) |
| **Cross-domain hardware scheduling, concurrent arbitration and power lifecycle** | Shared arbitration, zero-copy pipelines, S3 and thermal sequencing, and unlock contracts across all applicable blocks | `#43` – `#46` |
| **HDMI HDCP and on-chip security blocks** | **5 rows** (`#19–20, #47–48, #54`) + HDCP in `#40` + secure channels in `#30` + `trusted_core` SPI 64 | `#47` – `#48` |
| **Unpopulated components, unrouted interfaces and unused debug blocks on this board** | **12 rows** (`#5, #17, #23–26, #28, #39, #42, #45, #49, #51`) | `#49` |
| **Factory modules without corresponding silicon or implemented entirely in software** | **3 rows** (`#34, #53, #55`) | `#50` |
| **System-wide acceptance of a unified isolated offline rebuild** | One build covering all applicable hardware and scheduling chains | `#51` |

> **Two limits on what low-level reverse engineering can establish**
> 1. **48 KiB LPDDR4 training `Auxcode` and on-chip BootROM.** The Auxcode audit (archived `auxcode-48k-analysis.md`) measured the entropy of `0x3000..0xefff` at `7.97 bit/B`. Disassembly has not recovered source for its execution core, eye training algorithm or the BootROM verification policy. The v120 plaintext register table, U-Boot proper and packaging format can be rebuilt independently. Retain the 48 KiB `Auxcode` (`boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin`) in the BSP repository as an approved SoC-level opaque microcode slice pinned by SHA-256.
> 2. **No factory chip datasheet.** The analysis covers all hardware references in two factory kernel versions, DT, bootloader, BL31 and vendor images. Reverse engineering alone cannot rule out hidden silicon blocks that the factory firmware never enables or references (see [mmio-100pct-census.md](mmio-100pct-census.md)).

### 3.1 Production defaults and diagnostic switches

The unified image uses module parameters and DT properties to gate extended hardware modes. This keeps private, nonstandard V4L2/DRM extensions out of the default production interface and preserves the ARM architectural timer as the primary timer (see `36-step14-isa-crypto-emmc-bootpart-dmx-vbi-audit.log`).

| Module or DT node | Parameter or property | Configured default | Activation and ledger entries |
| --- | --- | --- | --- |
| `histb_venc` | `avbr_active` | `Y` (enabled out of the box) | `#41` Active AVBR rate control and hardware resubmission of the same frame on overflow are enabled by default. |
| `histb_vpss` | `ifmd_active` / `ifmd_alternate_sd` | `Y` / `N` | `#37` Active IFMD defaults to on for eligible NV12 MCDI streams up to 1920×1088 using MMAP or DMA-BUF on both queues. The [six-slot schedule](#follow-up-tests-on-the-board) retains two input pictures and copies each new input once. With `ifmd_active=0`, `ifmd_alternate_sd=1` keeps the alternating-field diagnostic path. |
| `gk_tde` | `diag_mirror` / `diag_hwc` | `N` / `N` | `#26` Mirroring and `GK2D`, `#27`–`#30` HWC `GKCP/GKCM/GKPL` and `#43` mixed concurrency require `modprobe gk_tde diag_mirror=1 diag_hwc=1`. |
| `histb_vdp` | `diag_g0_ar_gb` | `N` | `#30` The VDP `G0` `AR+GB` compressed direct scanout consumer requires `diag_g0_ar_gb=1`. It has no standard DRM modifier yet. |
| `histb_jpgd` | `diag_422v` | `N` | `#38` Native `GK4V` vertical 4:2:2 output requires `diag_422v=1`. |
| `timer@f8a29000` | DT `status` | `"disabled"` (driver `CONFIG_HISI_HI3798CV200_TIMER=y` built in) | `#10` In normal use `arch_sys_timer` remains primary to avoid preemption during S3. Separate diagnostics test all five channels with the production timer still selected. |
| `demux@f9c00000` | DT `status` | `"okay"` | #49 uses the [memory frontend](media-vdec-vpss-dmx-crypto.md#memory-input-on-gk6323) without external TS clocks or a tuner. |

---

### 3.2 Current Linux integration and regression scope

The 31 Linux patches and board logs in section 2 describe the archived build.
The current tree changes the following common DRM and media paths.

- `drm_bridge_connector.c` checks that connector state exists before HDMI
  reset. The bridge chain determines 4:2:0 support. A color-format property
  no longer overrides that decision. `histb-hdmi-drv.c` and the GK6323
  branch of `histb-hdmi-mv310-drv.c` set `bridge->ycbcr_420_allowed`.
  Plain MV310 remains RGB 8 bpc. `drm_hdmi_state_helper.c` and its header
  cover SCDC validation above 340 MHz, 8 bpc 4:2:0 fallback and reuse of
  unchanged transport settings for a routed power-down after unplug.
- `drm_fb_helper.{c,h}` adds an opt-in `max_upscale` for hotplug probes.
  Zero or one keeps the framebuffer bounds. GK6323 sets `max_upscale = 4`
  to match GP0. The helper multiplies each dimension in 64 bits and caps
  it at the device maximum. The GK6323 backing surface reserves at least
  1024×540 even if composite is the first usable output.
  `drm_client_modeset.c` clips the source to
  the remaining framebuffer extent at each offset, allowing upscaling to
  larger modes and a 1:1 crop for smaller modes.
- `videobuf2-core.c` releases per-plane DMA-BUF references on preparation
  errors. `mc-devnode.c` clears the media device pointer with `WRITE_ONCE`.
  The ioctl and model readers in `mc-device.c` use `READ_ONCE` and return
  `-EIO` after detachment. In `v4l2-event.c` an empty blocking `DQEVENT`
  returns `-ENODEV` on unregister. `v4l2-mem2mem.c` coordinates dispatch,
  cancellation, suspend and `POLLPRI` wakeups with the
  [HiSTB queue and memory lifetimes](media-vdec-vpss-dmx-crypto.md#linux-media-memory-and-device-lifetime).

Three Linux changes since `4fccd33e2388` are installed in the
[full-stack run](#38-full-stack-live-verification).

- `815e00c79aab` in `hisi_femac.c` stops and wakes TX proactively at the
  12-slot hardware FIFO (`ADDRQ_STAT[24]`) and 64-entry software ring
  thresholds. Retried `NETDEV_TX_BUSY` packets no longer count as drops
  or FIFO errors.
- `c2b726698744` in `hi3798cv200-aiao-core.c` publishes `WPTR` in whole
  32-byte DMA bursts and masks and rearms the level-triggered `EMPTY`
  interrupt. Only drain may zero-pad to a 32-byte boundary. Subtracting
  `drain_pad` restores `hw_ptr == appl_ptr`.
- `d7cdbab476d3` in `histb-vdp-hdr.c` packs P010 into NV15 through a
  cacheable 128-sample stack buffer.

The [subsystem runs](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29) cover HDMI audio drain,
installed VDP unload and unbind, decoder seek and timestamp reuse, VENC
rate-control retries and DMA-BUF lifetimes. See section 4 for each result
and its limits.

### 3.3 CM311-5 live regression on 2026-12-28

**The headless zero-taint gate passed.** The release pins were Linux `e9b499b0`
(`6.18.68-cm311-5`), TF-A `ef952eeb`, U-Boot `86e17936` and BSP `98e434dd`.
The UART0 console confirmed `BL31: v2.15.0(release):ef952ee`. U-Boot is a source
pin here. The run replaced only the module tree on `p5` and left `p1` and
`p4` unchanged. The padded 16 MiB `p4` matched the release kernel. All 212
installed files (199 modules) and the running kernel, `videodev` and `gk-vdec`
build IDs matched after wake. Both rollback copies passed their checks.
The detailed report (`live-regression-final-report.md`) stays outside Git.

**Final kernel counters** were `tainted=0`, `WARNING=0`, `Oops=0`, `BUG=0`,
`call traces=0` and `VDEC SMMU faults=0`. USB writes were zero sectors. The four
error-level records comprised one unexpected Bluetooth H5 header checksum
error before RTL8761BTV firmware loaded, two expected disconnected HDMI audio
errors and the intentional VP8 rejection. The Bluetooth controller subsequently powered up.

**Decoder gates (`#31–32`).** GK6323V100C defaults to tiled VDH reconstruction
with HFBC when eligible. VPSS delivers linear `NV12/NV21` CAPTURE buffers.
HEVC 10-bit and VP9 profile 2 enumerated the
29-byte `HT10` description `HiSilicon 10-bit Tiled YUV420` with a terminating
NUL and zero warnings. `TRY_FMT` retained `P010` and `HT10`. This run checked format negotiation only for these 10-bit formats.

- The textured AVS2 I+F test matched 24/24 frames byte for byte across
  `force_linear=-1/0/1`, `hfbc=-1/1` and both `STOP` and zero-byte EOS.
  These settings exercise the selection rules without proving a physical
  layout from a parameter alone.
- At both defaults (`-1`), 13/13 textured two-picture cases passed bit-exact
  comparisons for H.264, HEVC, VP8, VP9, AVS and MPEG-2. MPEG-2 covered the
  I-picture pattern and predicted luma at eight widths from 256 to 1920.
  Together the probes passed 50/50 frames, with PXP and VPSS each adding
  50 completions and the SMMU fault count unchanged at zero.
- A separate forced-linear VP8 probe matched the intra picture. The driver
  rejected its use as a prediction reference with `-EINVAL`. Userspace saw
  error flags on both queues and zero CAPTURE bytes. Both overrides returned
  to `-1`. See the [VDH reference layout](media-vdec-vpss-dmx-crypto.md#reference-frame-layout).

| Domain | Measured coverage on this release |
| --- | --- |
| M1 | PSCIv1.1, non-offlinable CPU0 and individual CPU1–3 hotplug passed. CPU OPPs at 400/600/800/1200 MHz read back with voltage votes of 1045/1045/1045/1075 mV. Thermal readout was 43 °C with 95/105/120 °C trips. TRNG supplied 4096 bytes. HS400 eMMC read 64 MiB at 117 MB/s. |
| M2 | A USB 3.0 drive ran at USB 2.0 high speed (480 Mb/s) with read-only I/O. FEMAC negotiated 100 Mb/s full duplex and passed 15/15 pings before sleep. The IR keymap, LED nodes and powered Bluetooth controller were present. |
| M3 | Four Tianlai analog playback runs at 48 kHz stereo completed without underrun. Opening disconnected HDMI audio returned `-ENODEV`. No acoustic measurement was made. |
| M4 | Headless VDP writeback (WBC) passed 6/6 color and fence checks. Seven PQ properties and CEC adapter capabilities were enumerated. Lima GEM patterns matched on both nodes and runtime power cycled through suspended, active and suspended. |
| M5 | Five explicitly selected `*-gk6323` MultiCipher vectors passed (AES ECB/CBC/CTR, SHA-1 and SHA-256). TDE copy, scale, blend and CSC passed, as did baseline JPGD to NV21 and RGBA and indexed PNG to ARGB. |
| M6 | VPSS flip, rotate, scale and CAPTURE `SET_CSC` LCHDR samples passed. Stateful MPEG-1 stayed within tolerance. MPEG-4 and VC-1 Annex G/L patterns matched. All eight drain runs produced one LAST and one EOS each. |
| M7 | A short 320×240 H.264 encode produced three frames. FFmpeg `-xerror` decoded all three and exited successfully. |

**Two RTC timer wakes from real S3 passed.** CPUs 0–3 returned online in
the first cycle. CPU3 stayed offline throughout the second (CPUs 0–2) and
was restored afterward. Both tracefs captures showed USB2 `suspend_late`
and `resume_early` and FEMAC resume with `err=0`. Post-wake USB reads,
FEMAC (10/10 pings), all five MultiCipher vectors, TDE and VPSS passed.
FEMAC `tx_dropped` rose from 0 before S3 to 5 and then 10 across the two
carrier-down windows. RX/TX errors stayed zero. See `#13` for the subsequent
carrier and packet-counter checks.

**Open on `e9b499b0`.** HDMI-A-1 was physically disconnected. EDID, HDMI
modesetting, 4K/HDR output, sink audio, HDCP 2.2 authentication
and physical CEC traffic and wake were fixture-blocked in this run.
This run omitted 4K HFBC, 10-bit pixel decode, 1080i MCDI/IFMD
3:2 MSE, the 600 s eight-engine stress run, SCD self-test, the full
12-case AVBR retry suite, IR handset wake, Bluetooth peer transfer,
AC cold boot, WoL and watchdog reset.

### 3.4 CM311-5 live 4K HDMI acceptance on 2026-12-28

**The projector suite passed on Linux `771fd7ba` and BSP `b16aecda`.**
This was a modules-only deployment on `6.18.68-cm311-5`. TF-A `ef952eeb`
and U-Boot `86e17936` are source pins. Boot firmware stayed in place and
the full 16 MiB `p4` remained unchanged. All 212 archive files matched at
exchange. On the board, `depmod` regenerated five binary indexes and added
`modules.weakdep`. All 199 modules still matched the archive. All 213 files
matched the post-`depmod` manifest at boot and after sleep and cleanup.
The live GNU build IDs for the kernel, `histb_vdp` and `drm_kms_helper`
matched the release artifacts.

**HPD and EDID.** HDMI-A-1 was connected. Both blocks of the 256-byte EDID
passed checksum validation. The 36 modes included UHD and DCI 4K at
60/50/30/25/24 Hz. The sink advertised 600 MHz in the HF-VSDB, SCDC, a
YCbCr 4:2:0 map, BT.2020, HDR10 (PQ) and HLG, five SADs and CEC physical
address `2.0.0.0`. ELD showed all five SADs after the first PCM startup.
Sink scrambling registers were not read directly.

**Display matrix.** All 360/360 page-flip events passed, including the 50 HDR10
flips below and 90/90 consecutive SDR flips (30 each at 1080p60, 2160p30
and 2160p60). At each timing, V0 displayed 1080p and native 4K NV12 with
a 1080p ARGB8888 G0 UI, and 1080p P010 both alone and with the UI. Each
combination passed 10/10.

- Video-only 4K60 passed 10/10 each in RGB8 and YCbCr 4:2:0 8-bit at
  594 and 297 MHz TMDS respectively. GP0 was disabled and `CBM_MIX1=0x01`.
  G1 alone passed 10/10 at 2160p30 and returned `-EINVAL` at 2160p60.
- All seven PQ controls read back the requested values and returned to
  neutral. PQ and post-`ACTIVE` flips each passed 10/10 at each timing.
  All six `ACTIVE` transition fences signaled. An oversized G0 source
  (3840×2160 beyond the 1920×1080 limit) and a nonlinear `GAMMA_LUT` each
  returned `-EINVAL` at all three timings. Together with G1, all seven
  `TEST_ONLY` rejections were expected.

**HDR10.** The five cases passed 50/50 flips with valid AVI and HDR DRM InfoFrame
checksums and zero DHD0 underflows. The mixed case selected GHDR SDR-to-HDR
conversion for the UI. Clearing HDR restored RGB8 SDR and 10/10 consecutive
4K60 flips.

| HDR10 output | Layers | Flips |
| --- | --- | --- |
| 1080p60 RGB10 | V0 P010 | 10/10 |
| 2160p30 RGB10 | V0 P010 | 10/10 |
| 2160p60 YCbCr 4:2:0 10-bit | V0 P010 | 10/10 |
| 2160p60 YCbCr 4:2:0 10-bit | V0 P010 + G0 UI | 10/10 |
| 2160p60 YCbCr 4:2:0 10-bit | G0 XRGB alone | 10/10 |

The six SDR and four HDR P010 series achieved about **2.1–2.2 updates/s**
on the CPU P010-to-NV15 repack path. These were functional checks at the
listed output timings. Repack cost was not profiled separately and real-time
P010 playback remained unproven in this run.

**Audio and reprobes.** HDMI `hw:0,0` passed 38/38 runs across 48, 44.1
and 96 kHz. Concurrent Tianlai `hw:0,1` passed 3/3 at 48 kHz. AIAO recorded
430 interrupts. During 600/600 consecutive 4K60 flips, 129 forced detects
returned identical EDID and eight HDMI PCM starts and drains completed
with zero `-ENODEV` errors, xruns or underruns. Playback used stereo silence.

**CEC and HDCP.** Playback LA 4 contacted TV LA 0 before the first S3 and
after the second. Each exchange returned 5/5 ACKs and 4/4 replies.
The HDCP Type 0 request reached `Desired`. Five requests for
`goke/gk6323-hdcp22-mcu-8051.bin` returned `-ENOENT`. Content protection
never reached `Enabled`. Teardown restored `Undesired`, followed by 30/30
consecutive flips and successful HDMI PCM. The firmware was absent in this run. The [later firmware test](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29)
reached `Enabled` and checked reauthentication across S3.

**Deep S3 and console handoff.** Both RTC wakes succeeded with 4K60 RGB8
held active (2/2, zero failures). Each cycle had ten pre-sleep flips and
four post-wake runs of 30 consecutive flips each with 48 kHz HDMI PCM.
Each cycle resumed at 2160p60, then switched to 1080p60, 2160p30 and back
to 2160p60. All 240/240 post-wake flips passed. Immediately on each DRM
master release, `fbcon` retained all 36 modes and scaled its 1920×1080
framebuffer to 3840×2160p60 without manual `detect`. The suite validated
1,250 flip events across all phases.

**Separate pre-release evidence.** With nine temporary modules, VDP unload
after VT unbind passed with `fbcon` still scanning out at 4K60. Reload passed.
After a nonblocking 4K60 modeset, DRM master close overlapped VDP unbind.
The second test kept the master open through unbind. Both rebinds passed
with zero warnings and zero taint. A runtime off/detect cycle also restored
all 36 modes. The original nine module build IDs were restored.

**Final checks and limits.** Kernel `tainted=0`. WARNING, Oops, BUG, Call
Trace, SMMU faults, DHD0 underflows and `master_errors` were all zero.
Written-sector deltas were zero for `p1–p4`, `boot0` and `boot1` in both
boot windows. Both read-only backups retained their original digests.
This run did not verify optical output, audible quality, HDCP authentication,
physical sink swap, S5 or CEC wake. The official and pre-release
reports (`live-hdmi-4k-final-report.md` and `live-hdmi-4k-review-polish-report.md`)
remain outside Git.

### 3.5 CM311-5 subsystem tests and cold boot on 2026-12-29

The test baseline was Linux `771fd7baafdb` (`6.18.68-cm311-5`), BSP
`13d70256122d` and TF-A `ef952eebd475`. UART0 reported BL31 `ef952ee`.
The boot test changed `p1` separately.

**Boot and standby.** A BootROM UART0 trial ran the U-Boot `86e179361201`
PIE image in RAM at `0x01010000` and left `p1` unchanged. Dynamic HS400
calibration selected phase 2 and element 13 with a 118/128 window. An RTC
wake and read-only HS400 checks passed. A separate Ethernet transfer supplied
the 1 MiB image for `p1`. Full readback matched its SHA-256 (`da10413e…`).
After 8.267 s without power the board booted from eMMC and reached SSH in
28.83 s. The three low-memory reservations totaled 1 MiB. Linux reported
`MemTotal=2036996 kB` and `CmaTotal=393216 kB`.

On warm reboot the U-Boot prompt survived 18.504 s of idle time, then
`run bootcmd` returned to Linux with an empty PMOC mailbox. Both USB host
controllers enumerated their root hubs. No USB rescue medium was attached.
With CPU3 offline, `SYSTEM_OFF` entered S5 and the board stayed off past a
12 s RTC alarm. Restoring external power booted Linux with CPUs 0–3 online.
A further RTC wake from deep S3 passed.

**Subsystem measurements.** Section 4 records the individual test cases.
The board remained untainted. The SCD test deliberately provoked one
unmapped read, checked the fault address and verified recovery.

| Area | Scope on this build |
| --- | --- |
| Memory, clocks and I/O | Six passes over 96 MiB of locked RAM, 72 CPU/GPU frequency changes, four-core PMU counters, GPIO controls and 100 MHz HS400 reads. The high-memory sample covered 11,992 pages of the top 256 MiB. |
| Graphics and media | Five Lima framebuffer formats, 120 1080p renders, 31 TDE/HWC groups, six compressed G0 checks, 21 JPGD/PNG groups and 12 V500 groups with 239 decoded loopback frames. |
| Video decode | Textured prediction pairs, field order, queue restart, timestamp reuse and VP9 reference replacement passed. Seven damaged 720p cases exercised MDMA0. All seven SCD checks and both subsequent decode checks passed. |
| HDMI | The HLG and transfer matrix delivered 80/80 flips. The 21 fractional-rate PCM runs and 30 drain tests passed. With `goke/gk6323-hdcp22-mcu-8051.bin` staged in `/lib/firmware` (supplied separately in this `13d70256122d` run and now tracked in `boards/goke/gk6323v100c/firmware/`), HDCP 2.2 reached `Enabled` and reauthenticated 428 ms after `rtcwake` returned. See `#47` for the HDCP 1.4/2.2 boundary. |
| Driver findings | The baseline clipped WBC highlights (`#22`), misplaced the 10-bit MDMA0 low plane (`#33`), wrapped ZME output wider than 2048 pixels (`#36`) and failed to lock 3:2 cadence (`#37`). Each affected row distinguishes the original result from any follow-up. |

#### Follow-up tests on the board

These measurements used temporary modules on the baseline system. The
identifiers below are module build ID prefixes. Sections 3.6–3.8 record the
later installations. Section 4 lists remaining fixture checks.

| Module | Scope |
| --- | --- |
| `histb_vdp` `eae4e8cf04c0` | The repeated 41-capture run restored the G0 gray levels. V0 showed the native-size residuals investigated in section 3.7. All 41 fences completed with zero underflows or master errors. |
| `gk_vdec` `12ca3f8092ab` | All 14 MDMA0 cases passed, including both truncated Main 10 formats. |
| `gk_vdec` `f772ec3433f1` | The 11-geometry HEVC matrix in `#34` and all 14 concealment cases passed. |
| `histb_vpss` `1080c05d812e` | The ZME and field scheduling changes restored 3:2 lock. Two SD 2:2 checks still failed at smoothing ratio `0x40`, giving 18/20 in the original suite. |
| `histb_vpss` `a33c5e81ecd0` | A diagnostic disabled edge smoothing alone. The three top-field-first 2:2 cases retained first lock at field 57 and reported steady-state MSE and excess combing of 0.000. |
| `histb_vpss` `959b1307b554` | With the GK6323 ratio `0x20` and edge smoothing enabled for 2:2, all 20 original cases passed. The discovery, nine scaling boundaries and 18 cadence and video controls also passed 28/28. |

**IFMD scheduling.** Each six-slot window covers two preceding input
pictures and the current one. PRIME produces the first output. Once
history is available, HISTORY processes the previous picture's second
field at offset 1. CAPTURE at offset 2 consumes the committed statistics
of the preceding field, advances the decision once and delivers the
current first field. Its padded NX2 slot supplies no persistent statistics
and the history head stays put. Starting with the third input, REPLAY
runs first at offset 0 and reuses the previous CAPTURE decision. A real
same-parity successor now allows the hardware statistics to be committed.
The two history surfaces swap roles and each input is copied once.

Both ratios passed the separate 28-case suite. Its timing and image
comparisons differ from the original absolute 2:2 limit. Across 18
streams each run produced 2,070 paired shadow and alternate records.
They covered 708 outputs including 18 PRIME jobs, 690 HISTORY jobs and
672 REPLAY jobs. Every replay matched its CAPTURE decision, preceding
field number and control word. Across the two runs only the ratio bits
changed in those traces. With either field order the first 3:2 lock
was at field 30 and the first 2:2 lock at field 57. All six video
controls stayed unlocked. The six 3:2 streams had zero measured MSE
in steady state and on the mixed BC/CD pairs. Video measurements
were unchanged.

**2:2 image quality.** Each cell below gives steady-state luma MSE and
excess combing for frames 30–47 of a 48-frame clip. TFF and BFF mean top
and bottom field first. The combing metric averages positive increases in
the magnitude of the vertical second difference over the reference.
Spatial smoothing can also affect it. The original TFF checks required
combing below 0.5 and MSE below one quarter of both MCDI and MA.

| Input | MCDI TFF | `0x40` TFF | `0x40` BFF | `0x20` TFF | `0x20` BFF |
| --- | --- | --- | --- | --- | --- |
| 720×480i | 42.651 / 3.125 | 5.865 / 0.678 | 5.427 / 0.640 | 1.457 / 0.333 | 1.278 / 0.306 |
| 720×576i | 42.603 / 3.122 | 5.887 / 0.680 | 5.447 / 0.642 | 1.462 / 0.334 | 1.283 / 0.307 |
| 1920×1080i | 15.534 / 1.308 | 2.239 / 0.258 | 2.072 / 0.244 | 0.556 / 0.127 | 0.488 / 0.117 |

In the TFF diagnostic the first locked word changed from `0x35104000`
to `0x35004000` when bit 20 was cleared. The `0x20` module kept bit
20 enabled at 2:2 lock and wrote `0x35102000`. The original threshold
was unchanged.

### 3.6 Previous CM311-5 release and offline reconstruction

The 2026-12-29 UTC release used BSP `4e821355d7c2`, Linux `b09a63d74a0b`,
TF-A `ef952eebd475` and U-Boot `86e179361201`. The earlier results in
sections 3.3–3.5 retain their own build identities. Documentation updates
after packaging do not change these pins.

**Build evidence.** CM311-5 passed an isolated clean build,
release verification and host checks. The linked BL31 suite passed 10/10
and the full post-build suite passed 112/112. No build warnings were
recorded.

A second checkout used four local Git base snapshots and their commit
bundles, including the annotated U-Boot release tag. Each repository
passed `git fsck` and matched its recorded commit and tree. The rebuild
had no network, factory backup, shared Git objects, compiler cache or
prior build output. With identical approved inputs it reproduced every
release file, including the manifests, as well as `pinned.json`,
`vmlinux` and BL31. The CM311-5 bootloader and separate read-only rescue
build also matched byte for byte. At BSP `4e821355d7c2`, only the verified
48 KiB Auxcode slice (`d8b11de9...`, now committed in-tree at
`boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin`) was supplied from
the external chip microcode archive.

| CM311-5 artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `kernel.img` | 6,802,485 | `3cb65167b6559a7eeb47dfb1dccaec54b0f868a4cec3b515eaeea21d07853a9a` |
| `modules.tar.zst` | 3,246,144 | `074dbf5a21825cb6903bfea9619f3598d9a3809ae51320598fecf51bc365ffaa` |

**Installation.** The kernel image matched the corresponding bytes on
`p4` and the running kernel build ID was `0435e67e942b`. The rebuilt `p1`
and the locally generated `p3` each matched a full readback. During this
release update only the module tree on `p5` was exchanged. All three
previous trees were retained. After S5 and 10.741 s without AC, U-Boot
selected HS400 phase 2, element 14 and a 118/128 window. Linux returned
to 100 MHz 8-bit HS400 with all four CPUs, `MemTotal=2036996 kB` and
36 HDMI modes. All 212 files matched before `depmod`. After indexing,
the 199 modules and three build indexes matched the release, the 14
`modules.*` files matched the previous installation and all 82 loaded
module IDs passed readback.
Write counters for `p1` through `p4` and both eMMC boot areas stayed zero.

Four of the 199 modules changed from Linux `771fd7baafdb`. Only
`histb_vdp` changed from the intermediate build `6de54a42a4bb`.

| Module | Installed build ID prefix | Contract exercised |
| --- | --- | --- |
| `gk_vdec` | `f772ec3433f1` | MDMA0 low-bit plane offset and full CTU rows before linear HEVC chroma. |
| `histb_vpss` | `959b1307b554` | 2048-pixel ZME output ceiling, same-parity history and one IFMD decision per field. |
| `sp805_wdt` | `f39d042f6f71` | Live time-left reads on GK6323 without reloading the watchdog. |
| `histb_vdp` | `e7d85d4a7b9c` | Studio-range writeback and loading the fixed filters before enabling DHD0. |

**Rescue.** The 10,798,626-byte read-only diagnostic `CM311RSC.IMG`
booted in RAM under U-Boot after a wired transfer and readback check.
The standard release contains a separate rescue build. In diagnostic
mode there was no write job or eMMC mount. The disk, its five partitions
and both boot areas were read-only with zero writes. Sequential reads
over 512 MiB reached 116.12 MiB/s and 4 KiB reads reached 4,341 IOPS.
Five readback passes agreed. A fresh BootROM event and the original
kernel ID confirmed return to the installed system. Removable-media
discovery and a physical rollback on this release remain open.

**Display and writeback.** On `6de54a42a4bb` four of five wake cycles
returned incorrect pixels at all 64 sample points on the first writeback.
The next two frames in each cycle passed. After moving the filter request
to CRTC enable, 15 wake cycles on the candidate produced 45 good frames.
The installed driver passed the same first-frame check and two independent
41-capture runs. The native V0 residuals prompted the tests in section 3.7.

The installed HDMI matrix recorded 1,684 flip events across plane checks,
CEC, EDID, PQ, SDR, HDR, audio and two deep S3 cycles. Repeated reads of
the same EDID overlapped 600 flips and eight PCM streams. The 129 probes
and 48 additional mode changes produced no underflow or master error.
Physical unplug, a different receiver, visual quality and audible output
remain separate tests.

**Ethernet accounting.** During a 32 MiB transmit trace, 23,527 packets
completed. The installed driver counted 3,048 `NETDEV_TX_BUSY` returns as
TX FIFO errors and drops. The trace paired 2,836 successful retries and
212 further busy returns, leaving no unresolved packet, timeout, lost
trace event or TCP retransmission. The separate link-down IPv6 drops in
`#13` occurred without TX FIFO errors.

A RAM-only kernel trial stopped the transmit queue before the FIFO or
software ring filled and woke it on reclamation. Three 32 MiB repeats
completed 23,530, 23,530 and 23,529 packets with zero busy returns or
counted drops. The board then booted the installed kernel again. This
experiment was outside the release pins. The accounting defect remained
open on installed `p4` through section 3.7. The `p4` update in
[section 3.8](#38-full-stack-live-verification) resolved it.

### 3.7 Installed display and GPU modules

The CM311-5 revision built on 2026-12-29 UTC uses BSP `82a09082c4fb`
and Linux `4fccd33e2388`. TF-A and U-Boot retain their section 3.6 pins.
These pins record the exact binaries installed on the board before subsequent BSP commits checked the SoC microcode slices into `boards/goke/gk6323v100c/firmware/`.

**Reconstruction.** A standalone copy restored from the four archived
repositories and a separate build from the local integration branches
both ran offline with empty output directories, no compiler cache and
no access to the factory backup. All release files, `pinned.json`,
`vmlinux`, BL31, the locally built U-Boot files and the separate
read-only diagnostic build matched byte for byte. Both builds and both
verification passes reported zero warnings. The linked host suite passed
113/113 tests, including 10 BL31 tests. All 13 Linux changes since
`771fd7baafdb` passed `checkpatch.pl --strict` individually and together.
In that `82a09082c4fb` build (prior to committing `ddr-auxcode-48k.bin`
in-tree), the standalone `u-boot.bin` payload built without microcode also
matched the payload packed with the 48 KiB Auxcode into the `p1`
first-stage image. This release targets CM311-5.

| CM311-5 artifact | Bytes | SHA-256 |
| --- | ---: | --- |
| `kernel.img` | 6,802,485 | `3cb65167b6559a7eeb47dfb1dccaec54b0f868a4cec3b515eaeea21d07853a9a` |
| `modules.tar.zst` | 3,246,682 | `433b410dfc0da5d9dc954d31a07a62558cdf2b3491156fb04f1adef5e5903ecb` |
| Read-only `CM311RSC.IMG` | 10,798,626 | `322b2f9b65b81d00dcbf230b60c79f4717560ec6a632b808f5c55d3697536c9b` |

**Deployment.** Only `histb_vdp` (build ID prefix `cddb3ae4a98a`)
and `lima` (`9e170ede1ffb`) changed among 199 modules. The other
197 and all 13 packaged indexes matched section 3.6. Both modules ran
together from RAM before installation. Thirteen display probes matched
the independently checked captures. GLES2 readback and processor
interrupts passed before and after the display tests. The system then
reloaded the previous modules and their IDs matched.

Each of the 212 archive files passed SHA-256 verification before indexing.
The installation exchanged the module directory on `p5` in one rename
and preserved four earlier trees. After S5 and 10.808 s without AC,
HS400 selected phase 2, element 13, with a 119/128 window. Linux reached
100 MHz 8-bit HS400, four active CPUs, 36 HDMI modes and a 4K60 console.
Readback matched 199 modules, three build indexes and all 82 loaded IDs.
All 14 `modules.*` files matched across the four 199-module trees.
The kernel matched the first 6,802,485 bytes of `p4` and build ID
`0435e67e942b`. The `p1` through `p4` and boot-area write counters
remained zero during the update.

**V0 geometry and filtering.** On the earlier module a wide
1920×2160 to 1920×180 reduction at 1080p60 could starve DHD0. With
all rows enabled, six of eight stress sweeps encountered underflows.
With the new line schedule, 316 steps across nine sweeps at 1080p60
and 2160p60 passed. Step exponents 0, 1, 2 and 3 covered 132, 78, 64
and 42 cases respectively. The 1,152 Mpixel/s working budget reflects
these tests. Other timings and simultaneous workloads need their own
measurements.

A five-tap vertical luma filter and the half-line phase correction
restored flat levels and row alignment. At native size, bypassing the
horizontal FIRs preserved alternating columns. In 178 captures, 104
format comparisons and 22 comparisons with software row selection
matched all 140,121,984 compared Y, Cb and Cr bytes. Another 26 paired
NV15 and P010 tests matched 33,250,763 bytes with nonzero low bits.
Clearing the two low bits changed 12,798,483 bytes in the controls.
These comparisons end at 8-bit writeback. See the
[scaler contract](pq-hardware-atlas.md#43-vdp-video-zme1--zme2--hpzme-algid-12-gp0-zme-algid-17-wbc-zme--wbc-cscdither)
for phase, row selection and storage.

**Writeback.** At equal width a single enabled horizontal path skewed
the RGB channels. Bypassing both restored the gray edges. Full-frame
480p testing then exposed another error hidden by center samples.
At width and pitch 720 the final luma burst cleared the first 16 adjacent
chroma bytes. Extra guard space exposed the same 16-byte tail on the
chroma plane. The corrected pitches removed all 3,072 chroma differences
in 192 captures. Across NV12, NV21, NV16 and NV61, 180 guarded layouts
passed and 36 undersized layouts returned `-EINVAL` at `TEST_ONLY`.

**Lima lifetime.** The old scheduler retained its last client VM on
removal, leaving one 4 KiB directory and three 32 KiB tables. Repeated
clients can recycle the same addresses while a reference remains.
After the fix, the first removal released the final cold-start client's
four DMA allocations. Five further load, render and unload cycles
matched all 55 DMA allocations by address and size, including all 35 CMA
allocations (280 pages). The two traces retained 66/66 and 233/233
events. The scheduler holds the current VM while loaded and releases
it on replacement or teardown.

**Concurrent work.** The 600.027 s run in `#45` started tracing before
Lima probe and ended after removal. These counts exclude the preliminary
15 s run. Every worker and interrupt counter advanced. Shared interrupts
and multi-stage jobs can yield different totals.

| Worker | Jobs | Interrupts |
| --- | ---: | ---: |
| VDEC | 1,996 | 1,994 |
| VPSS | 11,441 | 24,869 |
| VENC | 29,738 | 89,160 |
| TDE/HWC | 57,847 | 57,816 |
| JPGD | 62,907 | 62,869 |
| PNG | 14,596 | 33,024 |
| Mali-450 | 57,007 | 167,700 |
| Multicipher | 50,014 | 2,499,234 |

The seven non-GPU workloads and shared setup accounted for 372,459
CMA allocations and 41,921,919 pages. The remaining seven allocations
and 56 pages matched the Lima probe and two client generations on
both sides of the trace. A post-drain 4K allocation also passed.
The VDEC SMMU fault interrupt count stayed constant throughout this run.

**System checks.** The installed system completed 23 deep sleep cycles
without a suspend failure before the recovery tests. The four deliberate
scanner faults in `#44` and one in `#35` all reported a read at `0x80000`.
Six other SMMU diagnostic lines matched the fault probes in `#42`.
Across 53 health snapshots covering this release, the running kernel
and sampled module IDs matched, the kernel stayed untainted and no
DMA-BUF remained after drain. See `#13` and `#15` for the Ethernet
counters and Bluetooth header errors.

**Native root filesystem.** The offline mirror passed three Debian
signature checks. Signed package indexes covered 162 base packages,
two libdrm packages and 11 build tools. The local Mesa Lima package
had its own hash. All 16 rescue packages matched the BSP lock. The board
used private mount and network namespaces to build a 165-package, 1 GiB
ext4 image in RAM. The package inventory matched, `dpkg --audit` was
clean, both filesystem checks passed and all 212 module archive files
matched. The image has an empty machine ID and no SSH host keys.
Keep the image and its local access configuration outside Git.

Five services were enabled in the read-only loop mount. Mesa Lima
rendered 288 expected green pixels. The loop device wrote zero sectors
and the image digest stayed unchanged. This image was never installed
over the daily system.

**Return to the daily system.** The rebuilt `p1`, the eMMC boot
environment and the in-memory `p3` image each matched all 1 MiB on
the board. The standard and read-only rescue images have different
contents. U-Boot verified the read-only image staged over Ethernet,
then ran it in RAM. The diagnostic had no flash job or eMMC mount.
Read-only checks covered the disk, five partitions and both boot areas
before and after testing. The 512 MiB read reached 115.75 MiB/s.
Random 4 KiB reads reached 4,294 IOPS. Five readback passes agreed.
A second BootROM event confirmed the return to eMMC. The temporary
staging file was removed.

After the watchdog reset in `#09`, the final S5 and 10.856 s AC
interruption produced a fresh boot with phase 2, element 14 and a
118/128 HS400 window. The board restored the four CPUs, 4K60 console,
36 modes, neutral PQ controls and the installed module IDs. Both
decoder overrides were back at `-1`. The optional display, JPEG and
TDE diagnostics were off. IFMD and AVBR were on. Both playback
streams were closed and the watchdog was inactive. Physical
USB discovery and an actual rollback remain open for this release.

### 3.8 Full-stack live verification

The board ran Linux `d7cdbab476d3` (`vmlinux` build ID `d90479fedd9d`),
U-Boot `4df3c8adba35` and TF-A `ef952eebd475`. BSP `5cd658f92d17` packaged
the live run. The subsequent packaging change standardizes the names below
and replaces the wired audit image with a keyless offline USB rescue.
Hardware results belong to the recorded payloads. This run predates the USB-first deployment in section 3.9.

**Boot and storage (`#01`, `#04`, `#51`).** A BootROM UART trial ran the
1,048,576-byte `uboot/bootloader.img` (`a137ae35...`) entirely in RAM at
`0x01010000`. The packer consumed the in-tree `ddr-auxcode-48k.bin`.
A wired-staged read-only RAM audit measured 115.42 MiB/s sequential read
and 4,366 IOPS with zero writes on `mmcblk0`, `p1..p5` and `boot0..1`.

| Installed item | Readback and deployment |
| --- | --- |
| `p1` | All 1,048,576 bytes matched `a137ae35...`. |
| `p2` | The retained eMMC-direct environment matched `5beb5ce0...`. The USB-first `dist/bootargs.img` (`ab0b5360...`) was not installed. |
| `p4` | `dist/kernel.img` was 6,802,327 bytes (`48a35495...`). The full zero-padded 16 MiB readback matched `beaf04e6...`. |
| Modules | Atomic exchange installed 199 modules from `dist/modules.tar.zst` (3,247,082 bytes, `5bd97228...`), including `histb-vdp.ko` `43e5c49e4dcd` and `hi3798cv200-aiao.ko` `a5daf4c71942`. |

After 16.664 s without AC, the cold boot matched all 82/82 loaded module
IDs. The HS400 window was 117/128, `tainted=0` and the kernel logged no
warnings, splats or SMMU faults.

**FEMAC (`#13`).** Four ftrace-monitored 32 MiB TX runs, three before
and one after S3, sent 128 MiB in 94,126 packets. There were zero
`NETDEV_TX_BUSY` returns, active-link drops, FIFO or RX/TX errors and
TCP retransmits. During the 8 s S3 link outage, `tx_dropped` rose from
0 to 7 for unroutable stack packets. `tx_fifo_errors` stayed at zero.

**Bluetooth (`#15`).** A Windows 11 Bluetooth 5.x peer and RTL8761BTV
completed fresh SSP pairing, bonding and trust. Random payloads on encrypted
RFCOMM channel 19 matched SHA-256 in 8/8 transfers. All 270/270 ACL
samples showed `AUTH ENCRYPT`. Rates below give both directions in KiB/s.

| Condition | Direction 1 | Direction 2 |
| --- | ---: | ---: |
| Awake, 128 KiB | 48.21 | 87.03 |
| Awake, 1 MiB | 49.78 | 100.89 |
| After 8 s S3 | 58.44 | 97.13 |
| After five rapid 6 s S3 cycles with 2.49–2.90 s awake | 51.61 | 114.38 |

All 6/6 wakes and `0x1001` HCI version queries passed in 1.08–2.69 s.
Both reconnects reused the bond. HCI logged zero TX timeouts and zero
RX/TX errors. On `ttyAMA1` the PL011 overrun count (`OE`) rose 1→8 (+7).
H5 invalid headers/checksums rose 1→5 (+4), short packets 1→7 (+6) and
out-of-order packets 0→6 (+6). The final S3 check also recorded two
transient H5 resume errors.

**Display (`#18`, `#20`).** Six 120-flip KMS sequences paired V0 native
NV15 and buffered P010 at 1080p60 SDR, 2160p60 SDR and 2160p60 HDR10.
NV15 sustained 60.00 Hz without a skipped vblank. P010 rose from 2.22 to
12.00 Hz at 1080p (5.40x) and from 0.531 to 3.333 Hz at both 2160p
settings (6.28x, 300 ms per flip). No underflows or master errors
occurred. The 4,147,200-byte `WBC_DHD0` captures at both resolutions
had 0/0/0 Y/Cb/Cr mismatches against native NV15.

**AIAO (`#24`).** Initial hardware CTS matched in 1.03–1.70 ms and audio
unmuted in 4.76–4.89 ms at 2160p60 with 48, 192 and 176.4 kHz and at
2160p59.94 with 48 kHz. Eight encoded IEC 61937 AC-3 bursts showed
`AES0=0x06`, `ENC=1` and `TX_BYPASS=1`. All 19/19 odd-tail and burst-aligned
drains passed. Coverage included 44,100 frames at 176.4 and 44.1 kHz,
1/2/3/4/7/12,001 frames on HDMI and Tianlai, a 12,003-frame pre-drain
`EMPTY` pause and AC-3. Replaying the original 176.4 kHz incident produced
22 audio IRQs with no interrupt storm, RCU stall or XRUN.

**HDCP 2.2 SRM (`#47`).** On the direct 4K60 projector with bundled MCU
`0.26.4.18`, a non-revoking `display_hdcp_srm.bin` allowed Type 0 and cached
Type 1 to reach `Enabled`. A matching sink RxID returned `-EKEYREJECTED`
(`-129`) on all three attempts with `ENC=0/0` and `AMUTE=0x36`. A truncated
list returned `-EINVAL` (`-22`) on all three attempts. Removing the SRM
restored Type 0 and allowed clean teardown to `Undesired`.

**Public release.** `dist/provenance.json` records the daily and rescue
components. `make bundle` exports `bundles/<board>-<rev>.tar.zst` with the
first 12 BSP commit digits and the default bootloader provenance. Copy
`dist/rescue.img` to the FAT32 root as `CM311RSC.IMG`. The offline image
runs without keys or networking. An update additionally requires a
verified identity and a guarded job. Keep the rollback route available.

---

### 3.9 USB-first deployment and hardware regression

On 2026-12-29 BSP `df36d9a4c32a` paired Linux `ccb9fabf5cb0` (build ID
`f9f69c26e92e`), BL31 `c139566fe86b` and U-Boot `4df3c8adba35`. Two clean
offline builds reproduced the artifacts. This run used the new USB-first
environment with **no USB storage detected**. The physical FAT32 rescue
tests followed in section 3.10. Rollback remains separate.

**Installation and boot (`#01`, `#04`, `#51`).** The wired RAM trial
used a verified contiguous extent on `p5` and a U-Boot CRC check before
`bootm`. The trial left `p4` unchanged. After installing the kernel and
exchanging the module tree, an intermediate reboot verified the old
environment before the separate `p2` update.

| Item | Verified deployment |
| --- | --- |
| `p1` | Unchanged 1 MiB bootloader, SHA-256 prefix `a137ae35`. |
| `p2` | `bootargs.img`, 1 MiB, `ab0b5360`. After 16.841 s without AC the USB lookup missed and MMC loaded 32,768 blocks from LBA 6144. |
| `p4` | `kernel.img`, 6,802,275 bytes, `bcf0f662`. Full zero-padded 16 MiB readback `31981f20`. |
| Modules | `modules.tar.zst`, 3,255,401 bytes, `94e74747`. All 213 files and 200 module IDs matched. Both cold boots matched 83/83 loaded IDs. |

Clearing the inherited DLL settings and separately forcing a bad CMD21
point (phase 6, element 13) each selected 50 MHz 8-bit SDR. Direct
64 MiB reads measured 43.51 and 43.48 MiB/s. A normal reboot restored
100 MHz HS400 at 111.26 MiB/s. All 15 MMC error counters stayed zero.
The reset callback explains the recovery sequence. The electrical
`RST_N` pulse was not measured.

**CPU and standby (`#02`, `#08`, `#12`).** CPUs 1–3 cycled separately
and together. CPU0 exposed no offline control. A 9 s timer wake preserved
the boot ID with CPU3 offline. Each core executed the ISA checks and
received the eMMC IRQ exclusively while selected. A warm reset cleared
the seeded mailbox. With CPU3 spinning outside WFI for 2.5 s, Linux
reported a stop timeout on `SYSTEM_OFF`. Power stayed at 0 W until
external recovery. The result is consistent with the BL31 cold standby
path. The firmware branch was inferred from source and timing.

The IR emitter acknowledged 24 requests. Eight distinct awake keys
produced no receiver interrupts, LIRC samples or input events. Four
power requests in each standby state failed to wake the board by IR.
S3 resumed by timer with the memory canary intact. S5 required an AC
cycle. The later handset tests in section 3.10 confirmed reception and
wake. Optical delivery from this emitter remains unverified.

**DMA and recovery (`#17`, `#42`).** With the production Multicipher
module unloaded, a probe exercised direct DMA at `0x70000000` and
`0x70001000`, forced a timeout (`-110`) and completed fresh AES and
SHA-256 jobs after reset. The probe compared the output threshold and
owner readback against the working reset baseline. The reloaded driver
registered all 18 algorithms and passed the sampled AF_ALG operations.
The probe used its own recovery routine and allocated kernel pages.

A temporary VDP probe translated G0 through high and low non-identity
IOVAs, observed the expected read fault at unmapped `0x80000` and
restored bypass. VENC used a physical command page and high IOVAs for
input, reconstruction and bitstream. H.264 and HEVC IDR/P pairs matched
all 98,304 detiled reconstruction bytes after independent decoding.
The probe reset the core and SMMU between launches, retaining reference
buffers. The second launch without reset returned invalid length/tail.

**Video and audio (`#18–20`, `#24`, `#47`).** Each V0 case ran 120 flips.
Write-combined P010 regressed from section 3.8. The cacheable PRIME
column used a temporary system DMA heap absent from the release.
Both P010 paths matched native NV15 exactly in 4,147,200-byte NV16
writebacks at both source sizes. No underflows or master errors occurred.

| Mode | Native NV15, Hz | Installed P010 WC, Hz | Temporary P010 PRIME, Hz | Sink SCDC `0x20/0x21` |
| --- | ---: | ---: | ---: | --- |
| 1080p60 SDR | 60.00 | 8.5612 | 59.9986 | `00/00` |
| 2160p60 SDR | 60.00 | 2.0690 | 29.7523 | `03/01` |
| 2160p60 HDR10 | 60.00 | 2.0690 | 29.8758 | `03/01` |

A 24.256 ms IRQ hold left the stale vblank unable to complete the new
flip. An 86.150 ms hold returned `-EIO` on the fence. Recovery restored
five consecutive flips. The LA4 claim, clear and restore sequence moved
the CEC capture and PMOC masks together (`0x10 → 0 → 0x10`). Five CEC
queries returned five ACKs and four replies.

Both PCM endpoints advanced past 5-, 33- and 441-frame free-running
tails, drained 1,021 frames exactly with either start sequence and
rejected `SYNC_PTR` during drain with `EBADFD`. With CTS displaced by
4,096 counts, unmute took 28.233 ms. Restoring CTS reduced it to
1.255 ms. The direct Type 0 receiver stayed disabled for 2,668 samples
with three rejections under a matching Gen-2 SRM. Replacing the list
restored encryption without rebinding.

**Ethernet and Bluetooth (`#13`, `#15`).** Two 100 Mb/s bursts showed
3,257 and 3,198 paired TX queue stop/clear transitions. TCP payloads
matched. The UDP sender submitted 8,192 datagrams at a payload rate
of 254.80 Mb/s in the second burst. Its transmit queue rejected 4,326
with `QDISC_OVERLIMIT`. All 3,866 remaining datagrams reached the
driver, matching the receiver count. Ten IPv6 drops across two
S3 link negotiations matched `QDISC_DROP` events, with zero FEMAC
losses. HDCP resumed automatically after 437.666 and 427.325 ms.

The first boot ran the affinity service before HCI registration.
Enabling it under `bluetooth.target` as well as `multi-user.target`
on the board restored CPU1 affinity on subsequent boots. All 303,873
measured UART2 interrupts ran on CPU1. Four encrypted Windows RFCOMM
transfers matched, all 209 ACL samples showed authentication and
encryption, and three timer wakes completed with no new UART overruns
or H5 errors in the measured run. Windows needed two connection attempts.
Acceptance took 27.096 s from the return of `rtcwake`. The final cold
boot still recorded two overruns, two short packets and two invalid
headers.

After 12.65 s without AC the final boot restored four cores, 100 MHz
HS400, 4K60, the wired link and Bluetooth. Taint was zero. No test
modules or DMA-BUF objects remained. The prior environment, kernel,
layout and matching 199-module tree were retained together for rollback.

### 3.10 Handset, projector and USB tests on 2026-12-29

The installed software was the USB-first build in section 3.9. The
following results separate that software from two temporary RAM boots.

**Earlier evidence and scope.** On 2026-12-24, archived record 29
identified a wired CEC Power On command (`04:44:6d`) as the source of
a 6 s S3 wake. Record 32 on 2026-12-25 shows the same command in S5,
a new boot ID, RTC source `cec` and PMOC reason 3. These results cover
Power On. The later Set Stream Path implementation applies to S3 only.

Record 30 on 2026-12-24 separately verifies an encrypted 65,536-byte
OBEX Object Push from an Android projector. The Windows tests in
sections 3.8 and 3.9 used RFCOMM test payloads. The two completed
series matched eight and four payloads respectively, six in each
direction in total. This count excludes connection attempts. The
second series included a 22.783 s connection timeout before the retry
succeeded. Record 40 on 2026-12-25 covers an earlier bootloader
partition rollback and cold boot. It does not establish a rollback
of the current kernel and HDMI module together.

**Handset and projector.** The original handset delivered NEC words
`0x35cadd22` and `0x2dd2dd22`. Each had 34 pulses. Linux reported scans
`0x22ca` and `0x22d2`, then complete Up and Down input events. A power
press resumed S3 after 13 s. The serial trace and RTC agreed on IR and
`0x23dcdd22`. A 4 MiB RAM sample and boot ID survived. The projector
also powered off during this press. A separate power press with HDMI
disconnected started the board from S5 after 20 s with the same IR
word and a new boot ID. The projector stayed on. Those two trials alone
could not distinguish the IR and HDMI paths.

At 4K60 the graphics test scaled a 1920×1080 XRGB8888 source through
GP0. The video tests used native 3840×2160 NV15 in SDR and HDR10.
Alternating marker positions produced visible flicker. With both
markers present on every frame the operator saw stable bars and
ramps. The fixed-marker trials had no gaps in the reported vblank
sequences, underflows or master errors. These were visual checks
without calibrated colorimetry.

After a physical HDMI disconnect and reconnect on the same projector,
the 256-byte EDID matched, all 36 modes returned and 4K60 resumed.
The transmitter reported both scrambling bits at 594 MHz TMDS. A
Type 0 HDCP 2.2 request reached Enabled after 1,337.61 ms. Removing
the request cleared both encryption bits and restored Undesired.

The projector forwarded Up, Down, Select and Right as four LA 0 to LA 4
press/release pairs with matching Linux HDMI input events. Selecting
the input while awake produced a power query followed by
`0f:86:20:00`. In the installed S3 trial the timer expired at 91 s.
The section 3.9 firmware did not recognize Set Stream Path.

**USB and rescue.** A 480 Mb/s mouse and a 480 Mb/s flash drive shared
EHCI. Four direct 32 MiB reads across timer S3 matched at 28.66–30.89
MiB/s with zero additional write sectors. During a separate 224 MiB
read the mouse reported 8,802 relative input events. This sample did
not exercise the OHCI companion.

The same drive on J12 had a 64 MiB primary FAT32 partition and an
ext4 second partition. Both trials added only the verified
`CM311RSC.IMG` to the existing FAT32 root. U-Boot found one storage
device, read 5,505,024 and 3,947,593 bytes and found no data at the
third offset. The 9,452,617-byte section 3.9 rescue image reached `IDLE` twice
without a flash trigger. The first manual return used an extra MMC
device argument and stopped at the prompt. The corrected command read
32,768 blocks from LBA 6144 and verified CRC32 `6dd4ebab` before
`bootm`. The second return ran this sequence without intervention.
After each trial the original three files and `p1` through `p4` matched
their previous hashes and the temporary image was removed. This
verified content equality. An actual update, recovery from interruption
and cold boot of a rolled-back release require separate tests.

**Diagnostic RAM boot.** Enabling all USB wake lines on the installed
software led to immediate `reason=usb` even with no devices. A temporary
BL31 with the same kernel exposed the pre-wake IRQ state. Masks
`1`, `2`, `3` and `4` asserted the signal at entry on an empty bus.
Mask zero allowed the timer to expire at 10 s. With only the occupied
port armed, a mouse on J13 slept until an 11 s timer in the quiet
control. Mouse clicks then woke J13 at 30 s and J12 at 22 s.
A separately staged CEC physical address allowed the projector's
`0f:86:20:00` frame to wake the board at 24 s. The no-action control
resumed by timer at 96 s.

**Paired release.** BSP `146248ebc7c2` paired Linux `3705a2a66d4c`,
BL31 `4645f7590b87` and U-Boot `4df3c8adba35`. Two clean offline builds
produced identical sets of 15 release files, `vmlinux`, BL31 and 200
modules. Each passed 127 host, 16 native rescue and 16 ARM64 QEMU
rescue tests without compiler warnings. All existing symbol versions
matched the installed release. The only changed module was
`histb-hdmi-mv310.ko`.

With this kernel and BL31 in RAM and the matching bridge loaded from
tmpfs, input selection woke S3 after 36 s without staging an address.
The USB tests used the standard device wake switches. After the
11 s quiet control and a 96 s timer expiry with uncertain operator
timing, the two mouse trials had the following results.

| Socket | Position relative to Ethernet J7 | EHCI | PERI + `0xb4` write | UART and RTC |
| --- | --- | --- | --- | --- |
| J12 | Nearer | `1-2` | `0x2` | USB, 15 s |
| J13 | Farther | `1-1` | `0x1` | USB, 92 s |

After removal, both PHY register samples were zero. The timer woke
the board at 12 s even though the PHY wake switch was enabled. The
boot ID, RAM sample and boot partition hashes matched across each
of these S3 tests. See the [connector map](../../../cmcc/cm311-5-mv033v02/README.md#usb-connector-map)
and [route selection rules](suspend-to-ram.md#cec-input-selection-in-s3).

**Installation and cold boot.** The 6,802,501-byte kernel replaced
the previous 6,802,275-byte image. The full 16 MiB partition matched
the new image with a zero-filled tail (`a24ac0ee`). Only the HDMI
bridge file changed in the deployed module directory. Direct readback
matched before the AC test. The write count was 32,768 sectors on
`p4` with zero writes on `p1` through `p3` and the two eMMC boot
areas. The previous kernel partition and module remain available for
rollback.

After a verified shutdown and 12.725 s at zero input power, BootROM
ran U-Boot, the empty USB search fell back to eMMC and BL31 booted
Linux (build ID prefix `79453a55`). All 213 module tree files, 200
module IDs and 83 loaded IDs matched. Four CPUs, 100 MHz HS400, 100
Mb/s Ethernet and 4K60 returned. Kernel taint, display errors and all
15 MMC error counters were zero. UART2 ran on CPU1. Bluetooth
started with three UART overruns, two short H5 packets and three
invalid header checksums. The handset produced the same two direction
scans on the installed kernel. After a fresh playback address claim,
the cold-booted system resumed from S3 with CEC after 121 s. The
145 s safety timer had not expired. The serial trace and RTC agreed,
and the RAM sample and boot partition contents matched.

**Audio observation.** Both 48 kHz PCM endpoints drained 61,440
stereo frames per stage without XRUN. The projector reproduced both
channels, but an audible transient followed some tones. It persisted
with 38,400 additional silent frames. A continuous HDMI test used two
identical 1.28 s bursts in one 445,440-frame stream. The listener
reported the transient at the end of both bursts. The first ended
8 s before drain completed. No display mode change or stream stop
coincided with that first transient.

An offline check found an error in the test generator. It restarted
the envelope 400 ms into the final 480 ms tone and truncated the
result. Fixing the final segment index reduced the peak absolute
sample in the last millisecond from 4,100 to 4. The last ten frames
were zero. All 61,440 stereo frames matched between ARM64 QEMU and
the board and agreed with an independent calculation within one
16-bit step. In a subsequent listening check on the same projector,
both runs drained 445,440 frames. The operator reported no transient
on either burst of the corrected sequence after replay.

A separate emitter beside the box returned eight acknowledgements.
One Up request coincided with scan 0x22ca and a matching press and
release. The capture split the raw pulse train. No power command was
sent in this trial. Two later attempts produced no receiver events.
Emitter reliability is outside board acceptance.

**Shared power code and voice key.** With HDMI connected and box CEC
disabled, both IR receivers recorded a power press and release from the
supplied handset. The box reported `0x22dc` and the projector reported
`0x22dddc` for the same NEC bytes. With input delivery enabled, the
projector recorded a power-button sleep and sent CEC Standby itself.
Separate Mi Home app controls isolated the two power actions in the
observed trials. The box command produced `0xb3dc` only on the box.
The projector command produced scan `0x801910` on the box without a key
event and woke the projector. These were manual app actions.
A later test sent the captured projector command twice from the
living-room IR emitter. Both transmissions produced scan `0x801910`
without a box key event and the projector woke on both occasions.
This covers direct IR playback of one code only.

Under BSP `5a7ed97287e1`, the installed map matched the module tested
by replaying the recorded long and short presses through rc-core.
Each replay produced one `KEY_VOICECOMMAND` press and release. The long
press also produced eight repeats. The eight standby keys were unchanged.

**Installed VDP and Bluetooth update.** BSP `dc4ddabb3d50` kept the kernel
image unchanged. Only the VDP module, the board IRQ helper and its
systemd unit changed on the root filesystem. A normal eMMC reboot
loaded production BL31 and the expected VDP build. All 213 module tree
files and 83 loaded module IDs matched. After three timer wakes, all
six writebacks completed without underflow or master errors. At both
1080p and 2160p, P010 matched the NV15 reference in every byte of the
4,147,200-byte NV16 capture.

The initial CPU placement completed before udev coldplug. UART2 reached
CPU1 by the time BlueZ started. The restart and three wakes produced no
UART overrun, short H5 packet or header checksum error. The controller
reported the expected version after each wake. Windows connected in
2.394 s on its first attempt after the RFCOMM listener was ready.
Both 128 KiB transfers matched the opposite endpoint's SHA-256.

A subsequent manual power cycle started the installed build from eMMC
with a new boot ID. The board helper completed at 5.469 s, before udev
coldplug at 5.805 s, and again at 8.993 s, before BlueZ started at 9.037 s.
The controller reported firmware `0x9dc6d922`. HCI Read Local Version
succeeded with zero UART2 overruns, H5 short packets, header checksum
errors, out-of-order packets or TX timeouts. The board retained the
expected p1–p4 hashes and all 83 loaded module IDs matched.

**UART2 flow control, 2026-12-30 UTC.** The older system timed out
after 5.190 s when the peer dialed during S3. Deferring the call until
RFCOMM was listening and HCI page scan was active yielded a first-attempt
connection in 1.398 s. Both transfers matched, but the UART logged one
overrun and H5 logged one short and three out-of-order packets. The
earlier 22.783 s timeout lacks enough timing evidence for a unique cause.

BSP `0000e12afa91` with Linux `99f43f7119e4` uses the Debian controller
configuration and automatic RTS on UART2. The port ignores idle CTS for
transmission. After S3 in the RAM trial, the peer waited for page scan
and connected in 1.540 s on its first attempt. The peer sent and received
128 KiB with matching digests. All 21 ACL samples showed authentication
and encryption. UART overruns and H5 errors stayed at zero. Both the
kernel partition and controller configuration matched on readback.
A normal reboot verified the installed pair.

**Display resume with the projector off.** An IR wake after 15 s
completed while the projector was off. DRM logged `-EINVAL` during
mode replay. The subsequent projector wake restored HPD. That log did
not capture the active mode. In a separate A/B test on the board,
a diagnostic VDP module injected a disconnected connector and cleared
EDID at the S3 resume probe. Replaying the saved 594 MHz mode reproduced
the error. With the [HDMI-only resume change](display-hdmi-hdcp-tde-pq.md),
the helper returned zero without an RGB warning. A fresh probe of the
physical projector restored the same EDID, 36 modes and active 4K60.
The test simulated sink loss at the probe only.

BSP `ed3bc5420ea0` with Linux `9da54ac168d7` changed only
`histb-vdp.ko` in the 213-file module tree. The kernel and rescue
images were identical to `0000e12afa91`. With HDMI connected throughout
an 8 s timer suspend, the production module restored the same EDID,
36 modes and 4K60. The board reported zero underflows, master errors
and kernel taint. The installed file matched the loaded build, all
83 loaded IDs matched and p1 through p4 were unchanged.

A later field test used this installed module with the same projector.
The projector entered standby during a 56 s timer S3. The
first sample after rtcwake returned showed HPD low, no EDID, no modes
and an inactive CRTC. No RGB warning or DRM resume error appeared.
The initial SSH reconnect failed while the network was coming back.
A second sample on the same boot confirmed HPD low before an IR command
woke the projector. The identical EDID, 36 modes and active 4K60 at
594 MHz returned. The display error counters and kernel taint stayed
at zero. Neither the boot ID nor the suspend count changed during
reconnection.

**Cold start with UART2 flow control and the updated VDP module.**
On 2026-12-30 UTC, the operator confirmed disconnecting power for 15 s
after shutdown. No instrument measured the unpowered interval. The serial
trace showed BootROM, eMMC fallback after an empty USB search, a valid
kernel checksum and login. The boot ID changed. The p1–p4 and controller
configuration hashes matched their pre-shutdown values. The audit covered
213 module tree files, 200 module IDs and 83 loaded IDs. All four CPUs,
100 MHz HS400, 100 Mb/s Ethernet and 4K60 returned with zero display
underflows, master errors and kernel taint.

The IRQ helper finished at 5.427 s before udev coldplug and again at
9.473 s before BlueZ startup. UART2 used CPU1 with `CR=0x4f01`.
The controller reported Bluetooth 5.1 and firmware `0x9dc6d922`.
No UART2 overrun, H5 short packet, checksum error, out-of-order packet
or TX timeout appeared during this boot.

**P010 display on BSP `13985574b9de`.** The installed VDP module
matches the build used in the [parallel packing tests](display-hdmi-hdcp-tde-pq.md).
The kernel image, boot partitions and other 212 module-tree files
were unchanged. The earlier AC test covered the preceding VDP build.

A separate V4L2 request test decoded a short 1920×1080 VP9 Profile 2
sequence to P010 and exported the capture buffers directly to DRM.
Each of 50 frames matched 432 YUV sample values from libvpx. With
blocking decode and then a separate producer, 47 and 31 flips missed
their target refresh respectively, despite an average of 24 frames/s.
With four buffers and earlier submission, all 49 flips matched their
targets. After the first flip, the 48 intervals alternated between
three and two refreshes at 60 Hz. The sample used 25 key/inter pairs.
It does not establish sustained decoding at 60 frames/s.

**4K P010 presentation on Linux `2826c935ca2a`.** A local, linear
3840×2160 P010 frame took 10.98 ms to copy with TDE in a separate
V4L2 benchmark. Using [cacheable readback](display-hdmi-hdcp-tde-pq.md)
before the CPU pack raised HDMI scanout from 19.94 to 30.00 flips/s
on the same write-combined buffer layout. The moving 24 fps pattern
hit 120 consecutive targets at 60 Hz. This test excludes decoding.
On BSP `35075fd19dbf` the installed HDR10 path also hit all 120
targets at 10 bpc, YUV 4:2:0 and 371.25 MHz TMDS. Both the AVI and
DRM InfoFrames passed checksum validation. Immediately after timer
resume, 4 of 24 SDR targets were late. A trace reproduced 5 misses
in 48 flips. Reusing the read-only DMA mapping without redundant
cache cleans reduced median time from submission to TDE interrupt
from 15.2 to 12.2 ms and hit all 48 targets in a separate RAM test.
With the installed Linux `805dbf8facf4` modules, writeback matched
NV15 and HDR10 hit 120/120 targets. After S3, SDR flip 4 missed by one
refresh (119/120). The factory kernel requests CPU1 for both display
and blitter interrupts and uses `quiet` on normal boots. Manually
rerouting both interrupts after resume hit 120/120. Setting affinity
before sleep lost both bindings during CPU offlining and also hit
120/120. These samples alone cannot establish an affinity fix.

With normal IRQ placement, keeping INFO off the UART reduced the
longest observed console printer overlap in the first 33 ms after
submission from 28.37 ms to 0.10 ms across two 48-flip traces.
Both traces hit 48/48 targets. The
[board console policy](../../../cmcc/cm311-5-mv033v02/README.md#serial-console-during-playback)
keeps notices and warnings visible. After a normal eMMC reboot on BSP
`3e89d06cc37e`, the console level was 6. All 213 module-tree files and
83 loaded module IDs matched the release. The same SDR test after timer
resume hit 120/120 targets over 300 refreshes (23.999995 fps). Both
interrupts ran on CPU0. Underflow and AXI error counts stayed at zero.
This covers presentation of a generated pattern for five seconds.
The previous power-cycle result applies to the earlier module set.

**Native decoder output.** On the GK6323 V0 candidate, eight NV16
writebacks compared HT10 against NV15 at 1080p and 4K. Preserving and
clearing the low two bits changed all three components. Each matching
pair had zero differing bytes. Two local HT10 framebuffers completed
120 flips over 120 refreshes at 4K60. Separately, a moving 3840×2160
VP9 profile 2 test stream with 61 key/inter pairs exported four HT10
CAPTURE buffers to DRM. All 210,816 sample comparisons against libvpx
matched, and 121 flips met the 24 fps targets over 120 intervals.
The blitter interrupt count stayed constant.

On BSP `b89a275dc3d2`, the same 122 frames hit all 121 targets at 60 fps
over HDR10 in the RAM trial. Both infoframes passed their checksums.
After installation and a normal reboot, SDR scanout resumed from timer
S3 and hit all 121 targets at 60 fps. A second 3840×2160 profile 2 test
used 602 distinct frames, 21 keyframes and six HT10 buffers, with the
next 600 intervals measured after the first flip. All 1,040,256 samples
agreed with libvpx. The 601 flips hit consecutive targets and the
decoder remained ahead of scanout despite 20 submissions taking more
than one refresh period. These synthetic tests exercise the native
HT10 path. Results for linear P010 and arbitrary streams remain separate.

### 3.11 MV033V02 board inspection and USB role test

On 2026-12-30, the board ran BSP `4cc8b8b742f8` from eMMC. At the
start of the test both Type-A sockets were empty. EHCI and OHCI
each returned `0x0100` with no connection or change on ports 1 and 2.
DWC2 had no gadget function bound. With
`automatic_role` enabled for one cycle, the PHY role callback read
`PERI+0x12c[28]` through the USB role switch. The first `device` sample
was at 4.612 s and the next `host` sample at 5.637 s. The poll loop slept
20 ms between reads. After disabling automatic selection, all four
port reports matched the initial values.
The kernel log was unchanged and taint stayed zero.

The [connector map](../../../cmcc/cm311-5-mv033v02/README.md#usb-connector-map)
and factory port filter identify J13 as the likely shared data pair.
The test covered the internal switch. An external host and an isolated
VBUS path are still needed to verify enumeration and transfer.

The [wireless module](../../../cmcc/cm311-5-mv033v02/README.md#wireless-module-population)
has a Bluetooth-only controller. Earlier SDIO probes returned no valid
CMD5 response. The optional component positions do not establish a
second radio or a general-purpose expansion connector.

### 3.12 Graphics and image scheduling

The installed baseline for these RAM trials was BSP `4cc8b8b742f8`,
Linux `1227ce65e7bf`. The trials used separate in-tree modules. The
record for one module does not certify the complete candidate set.

| Operation | Evidence on this board |
| --- | --- |
| G0 and G1 formats, key, alpha, palette and reflection | `54757c7c2322` and the plane registration helper in `88e3f9e84979`. Each plane reported 13 formats and 15 format/modifier pairs. All 42 pairs of hardware writebacks matched Y and UV. Seven invalid combinations were rejected. No DHD0 underflows or AXI errors occurred. |
| TDE pattern fill | `08fef165fafa`. The original driver rejected operation 10. The first candidate stalled on a pattern larger than its destination. Bounding the initial fetch gave 20 successful operations including legacy controls, 11,469,736 matching pixels and five rejected inputs without a completion IRQ. |
| Packed destinations | `2474ecf80643`. All 17 jobs across 12 target layouts and six one-bit alpha thresholds matched an independent reference with saturating RGB rounding. |
| Indexed PNG | `151dce930c82`. The 44 depth/target combinations and seven [tile and band cases](indexed-png.md#cm311-5-implementation-and-verification) matched 5,767,842 pixels, with 63 TDE completions including the separate palette and recovery cases. A bad palette index produced no TDE job. |
| SRC2 filter controls and reductions | Observed separate RGB and alpha controls in both directions. Twelve decimation pairs matched independently sampled references. The packet tests distinguished 0x30 luma and 0x34 colour, covered both 4:2:2 directions and compared six packed layouts. |
| Direct YUV | A RAM-only format callback fault was traced to a null private argument before DMA. The fixed callback uses the V4L2 file handle. All 13 inputs ran at unity, enlargement and 16:1 reduction. Five one-axis tile tests matched 1,311,360 pixels. Four tiles of a 4104×4098 NV12 image matched 16,818,192 pixels from nine overlapping reference windows. Five invalid jobs were refused without an IRQ. |
| UHD ZME and SHARP | Replayed 16 geometries from the original UHD branch. Changing sharpness from 0 to 100 and back changed luma on HD sources and left the native UHD control unchanged. Three SD sizes previously returned `ERANGE`. They now pass the same comparisons. Across both trials 18 writebacks completed without underflow or AXI errors. |
| Decoder to blitter | The 641×479 JPEG exports previously failed layout negotiation. TDE now accepts the actual 704-byte pitch. NV21, NV61, NV42 and GREY matched 1,064,448 interior samples within two codes. All 11 indexed PNG outputs exported to TDE at 257×37 matched 104,599 expanded pixels exactly. Seven-layer GKCP plus both positioned controls passed after separating the stack layout from packed RGB. |

### 3.13 Live TV and decoder parameter lifetime

The [optional TV player](../tools/tv/README.md) uses the IR receiver,
GStreamer, the video decoder, VPSS, HDMI audio and KMS together.
Program lists stay local. All hardware comparisons used separate
per-session state. The baseline player failed the second decode request
on H.264 and HEVC streams that supplied the SPS only at sequence start.
See [parameter lifetime](media-vdec-vpss-dmx-crypto.md#stateless-sequence-parameters).

* A 720p H.264 segment produced 250 hardware frames and 250 matching
  software frames. At 1080p an initial comparison terminated two pipelines
  separately and included different drained frames. Demultiplexing once
  and feeding the same 15 complete access units to each decoder produced
  identical pixels for H.264 and HEVC. Three two-slice H.264 pictures
  used a single SPS and only slice controls on each second submission.
  All 196,608 luma samples matched.
* The stock GStreamer 1.26.2 HEVC element copied a full frame for bottom
  padding. The first 10.34 seconds displayed two frames. With the
  [upstream change](https://github.com/GStreamer/gstreamer/commit/9e4243441b018b272ab8de06b6fb01866cd4fdeb),
  the player presented 504 frames between 10.38 s and 30.52 s, with no
  sink drops. At 1080p the V0 source window covers 1080 visible rows
  of a 1088-row buffer.
* The UHD plane check and KMS placement both affected 720×576 video with
  64:45 pixel aspect ratio. Passing 1024 as the source width exceeded
  the buffer. The [KMS change](../tools/tv/kms-source.patch) keeps the
  source at 720×576 and places the image at 3840×2160. A live run rendered
  737 frames by 30.46 seconds with zero sink drops.
* A separate 1080p H.264 run rendered 2,733 frames by 110.78 s including
  startup. Both VDH and VPSS IRQ counts advanced. The source was 25 fps
  and HDMI refreshed at 60 Hz. These runs verify HD and SD input at UHD
  output. Native UHD tests remain in their original ledger entries.

---

## 4. Hardware capability and scheduling ledger (`#01` – `#51`)

### Domain 1. Boot chain, memory, storage, clocks and power (`#01` – `#12`)

| ID | Factory mode or module (MMIO / SPI / clocks and resets) | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Missing implementation or tests, required fixtures and hardware boundaries | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#01** | **BootROM, U-Boot first stage and boot environment** (`p1`/`p2`/`p3`, LPDDR4 v120 slot 6 and the `.reg` `section 0x000f` bus QoS arbitration table covering `PERI_QOS 0xf8a20044..0x0060, 0x08c0, 0x08cc` / `AXI_CFG & QOSBUF 0xf8a30008..0x0400, 0xf8a34000..0x4304` / `DMC0/1 0xf8a38000..0x8600, 0xf8a39000..0x9600`, eMMC `0x00c10000` / UART `0x01010000` PIE) | `Partial` (complete v120 DDR/QoS tables and image header. **The 48 KiB `Auxcode` (`boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin`, `49,152` B, `d8b11de9...`, tracked in-tree as a SoC microcode slice) and on-chip BootROM policy remain opaque binary silicon boundaries.**) | `Implemented` (U-Boot 2026.10 + `mkhistb_boot.py` + in-tree `boards/goke/gk6323v100c/firmware/ddr-auxcode-48k.bin` + `hwconfig_tool.py`. Before Linux handoff, CM311-5 `board_preboot_os()` calls `histb_mmc_calibrate_hs400()` for dynamic two-stage hardware edge and `CMD21` `SAP_DLL` calibration. `histb_mmc_remove()` polls `CRG+0x3a0` `SAP_DLL_LOCKED (BIT(8))` and checks tap count readiness. Calibration failure safely falls back to 50 MHz SDR.) | `Verified` (archived image generation, BootROM RAM boot, read-only USB rescue, `p1` readback, AC cold boot, S3 and rollback cold boot) | `Verified` (independent sandbox rebuild of `p1`/`p3` and RAM rescue) | `Partial` (BootROM ran U-Boot `4df3c8adba35` in RAM. The 1 MiB `p1` matched on readback. With `ab0b5360` installed on `p2`, a cold boot with no USB storage fell back to eMMC automatically. Two physical FAT32 boots reached idle rescue and returned to the daily system.) | Archived record 40 verifies a previous `p1` rollback. The current `p4` and module pair has backups and no rollback trial. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [Installed release](#37-installed-display-and-gpu-modules), [Board notes](../../../cmcc/cm311-5-mv033v02/README.md), [boot results](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29), archived records `38–40` |
| **#02** | **TF-A BL31 + PSCI + media bus unlock + 4×A55 SMP (including Armv8.2 cryptography/CRC/DotProd execution units) + GICv3 (unified kernel default `CPU0` SPI affinity and factory `drv_sys_set_irq_affinity` 3-core distribution) + Arch Timer** (`0xf1000000`, `0xf1040000`, `0xf8ca0820..e0`, `0xf8a80010`, PPI 13/14, `/timer` declares `arm,no-tick-in-suspend`) | `Verified` (On cold boot and S3 resume, BL31 rewrites EL3-only TZPC `0xf8ca0820/60/a0/e0` to set `0x00040040` and applies `0xf8a80010 = 0 -> 0x3eb6f7bc` to unlock media. Before a warm reboot via `gk6323_system_reset` it clears wake mailbox `0xf8407ff0..0xf8407ffc` to prevent stale wake reasons. PSCI `CPU_OFF` denies CPU0. A secondary disables its GIC interface, arms PMC power-down and parks in a WFI loop. `CPU_ON` separately waits up to `100 × 10 µs` for power-down when reset is not already asserted. `SYSTEM_SUSPEND` and `SYSTEM_OFF` poll peers for up to `100 × 100 µs` with `SEV`. An `AFF_STATE_OFF` peer is excluded only once reset or power-down is confirmed. On timeout BL31 `c139566` denies suspend with `PSCI_E_DENIED` before committing to S3. System off falls back to cold standby. **SPI affinity differs.** Factory `stock` uses `drv_sys_set_irq_affinity` (`0x004072e4`) to keep network/USB/eMMC/UART on `CPU0`, bind VDP/TDE/JPGD/PNG/Multicipher and media `.ko` modules to `CPU1`, and route peripherals such as `ir_s2` to `CPU2`. Unified Linux 6.18 has no hard-coded pinning. GICv3 routes to `CPU0` by default. Userspace can change affinity through procfs. The board service selects CPU1 for the UART2 Bluetooth IRQ. All 4 Cortex-A55 `MIDR=0x412fd050` r2p0 cores support `aes/pmull/sha1/sha2/crc32/fphp/asimdhp/asimddp`.) | `Implemented` (TF-A BL31 + `irq-gic-v3` + `armv8-timer` + 14 kernel `*-ce` architectural crypto acceleration drivers) | `Verified` (35 TF-A simulations, 9 consecutive S3 cycles, CEC cold boot from S5 soft power-off, PSCI `SYSTEM_RESET` (`SP805 WDT0`), an 8-second AC power cycle on the `#51` unified system, **physical BootROM UART load of the `#51` rebuilt TF-A BL31 (`1fbc01760590`), cold boot, PSCI `CPU3` hotplug and replay on wake from resident true S3**, and per-core `CPU0..3` Armv8.2 cryptography/CRC/DotProd instruction tests) | `Verified` | `Partial` (BL31 `c139566` booted all four cores. CPU hotplug, per-core ISA and IRQ routing, CPU3-offline S3 and warm-reset mailbox clearing passed. A forced CPU3 stop timeout on `SYSTEM_OFF` ended in sustained shutdown. Delaying CPU1 power-down by 30 ms in a diagnostic BL31 triggered the `SYSTEM_SUSPEND` timeout. Linux returned `EPERM` before S3 and all four CPUs ran tasks afterward.) | BL31 cold standby is inferred from the shutdown trace. The suspend timeout test used an instrumented BL31 in RAM. | [USB-first run](#39-usb-first-deployment-and-hardware-regression), [S3 and PSCI](suspend-to-ram.md), [boot results](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29), archived records `27–28`, `32`, `36` and `39` |
| **#03** | **2 GiB LPDDR4 (dual-slot `p1` supports the `slot 0` dual-rank main table and `slot 6` MV033V02 single-rank board table), DMC0/DMC1 memory controllers and S3 DDR self-refresh retention** (`0xf8a38000`, `0xf8a39000`, `0xf8a3c/d000`. DTS covers all 2 GiB `0x0..0x80000000` and reserves the low `1 MiB` `[0x0, 0x100000)` to match the 1:1 SMMU `[0, SZ_1M)` null-pointer guard hole. Media CMA is pinned to `<1 GiB` `[0x28000000,0x40000000)`.) | `Verified` (0 TZASC writes, nonsecure access to all 2 GiB and the S3 `0xf8a38/9/c/d` self-refresh retention sequence confirmed. The 48 KiB training input has the same limits as `#01`.) | `Implemented` (v120 text table, `dmc0`/`dmc1` syscon and BL31 self-refresh retention) | `Verified` (full 2 GiB mapping, 3 read/write patterns over the top 256 MiB, 3 true S3 cycles with `512 MiB` targeting the top 256 MiB and `mlock()` retention, and an 8-second AC power cycle with `1440 MiB` and top 256 MiB verification) | `Verified` | `Partial` (Cold boot retained the three 128/64/832 KiB reservations below 1 MiB and 384 MiB of media CMA below 1 GiB. Six passes over 96 MiB of locked pages found zero bad words and included 11,498 pages in the upper 256 MiB. A 512 MiB locked sample retained all 27,947 upper-region pages across deep S3 with zero bad words or bit flips.) | The samples cover the allocated pages. Preserve the reservations and repeat after changes to the memory map. | [2 GiB and TZASC audit](tzasc-2gib-analysis.md), archived records `23` and `27–28` |
| **#04** | **eMMC HS400 / 50 MHz fallback, hardware `boot0/boot1/RPMB` partition boundaries, IOShare pins and warm-reboot `RST_N` contract** (`0xf9830000`, `0xf8a21000`, SPI 35, eMMC `CRG+0xa0` with independent BIU bit 0 and CIU bit 1 gates, `SAP_DLL CRG+0x39c` / `EMMC_SAP_DLL_STATUS CRG+0x3a0`. `CRG+0x9c` belongs to disabled SD0. GK6323 has no separate `DRV_DLL`. Drive and sampling phases are in `CRG+0xa0[18:16]`/`[14:12]`.) | `Verified` (Physical partition checks found `mmcblk0boot0`/`boot1` each `4 MiB` `force_ro=1`, all zeros (`bb9f8df6...`) with no hidden firmware, and `RPMB` `4 MiB` `raw_rpmb_size_mult=0x20`. The measured eMMC boot path starts at user-area LBA 0 (`p1`). `dw_mmc` fixes single-block completion for `stop_cmdr==0`. On non-ES eMMC 5.0, `HS400` `CMD8` (`SEND_EXT_CSD`) switches internal `SAP_DLL` DDR sampling dynamically and checks `CRG+0x3a0` `SAP_DLL_LOCKED` (`BIT(8)` + `[7:0]` master taps). **Tuning and hardware reset.** Disassembly confirms that factory `stock` `gkmciv300_execute_tuning` (`0xa07e47dc`) also targets eMMC (`f9830000.gkmciv200.MMC`) and restores the boot-supplied `(g_emmc_boot_tuning_phase, g_emmc_boot_dll_element)` without scanning with `CMD21`. The three-stage dynamic `mix -> edge -> dll` scan applies only to `SD0`/`SDIO1`. For the CM311-5's unwired `SD0`/`SDIO1`, the unified SD path `dw_mci_hi3798mv200_execute_tuning_mix_mode()` performs only an 8-phase coarse scan, without writing the `SDMMC_TUNING_CTRL(+0x118)[0]` hardware edge-detection enable or stepping `SAP_DLL` at single-element granularity. Unified `gk6323_execute_tuning()` inherits U-Boot `(boot_phase, boot_element)` and adds 3× `CMD21` validation. If U-Boot omits HS400 handoff, `SAP_DLL` locking times out or temperature/voltage drift invalidates the inherited point, clear `SAP_DLL_CTRL_DLLMODE`/`boot_element` and return a clean error at `CMD21` to fall back to 50 MHz SDR. Once the card enters `HS400`, the host must never silently revert to SDR alone. Enabling `cap-mmc-hw-reset` / `MMC_CAP_HW_RESET` and `gk6323_emmc_hw_reset()` (matching the factory `gkmciv300_hw_reset @ 0xa07e1670` `20 µs` low pulse and `300..1000 µs` settling time) provides hardware recovery from runtime/S3 drift and kexec via `RST_N`. On shutdown, halt or reboot, MMC core `mmc_shutdown()` sends `EXT_CSD_POWER_OFF_LONG`, then `gk6323_emmc_shutdown` (when `EXT_CSD[162]==1`, covering `RESTART`/`POWER_OFF`/`HALT`) drives `EMMC_HARDWARE_RESET (0xf9830078[0])` `RST_N` low to reset the card to BootROM 1-bit SDR.) | `Implemented` (`dw_mmc-hi3798mv200.c` HS400, `MMC_CAP_HW_RESET` / `gk6323_emmc_hw_reset()`, non-ES `CMD8` internal DDR sampling switch, `EMMC_SAP_DLL_STATUS` lock check and host/card DDR synchronization guard, 50 MHz High-Speed SDR fallback, `crg-hi3798mv310.c` `CRG+0xa0[1:0]` dual BIU/CIU gates and phase control, `CRG+0x39c` SAP DLL, IOShare switching, S3 `CDTHRCTL`/`DTO_FIX`/`RST_N` restore and `shutdown` `RST_N` assertion) | `Verified` (HS400 at 100 MHz across 9 S3 cycles, PSCI `WDT0` warm reboot, `SP805` timeout reset and an 8-second AC power cycle. Read-only on-board `caps2` gating forced a fallback to 50 MHz `MMC_TIMING_MMC_HS` 8-bit SDR. S3 revalidated the inherited point and restored 100 MHz `HS400`. Read-only `boot0/boot1` checks confirmed all zeros.) | `Verified` | `Verified` (The wired RAM audit recorded 115.42 MiB/s and 4,366 IOPS with zero writes. Both missing calibration and failed CMD21 validation fell back to 50 MHz 8-bit SDR with error-free 64 MiB reads. Reboot restored 100 MHz HS400. The final cold boot had a 119/128 window.) | Functional fallback and recovery were observed. Electrical `RST_N` timing follows the code contract. | [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [eMMC and IOShare](usb-ioshare-sd-fmc-peripherals.md#sd0-sdio1-and-emmc), `src/linux/drivers/mmc/host/dw_mmc-hi3798mv200.c`, `src/linux/drivers/clk/hisilicon/crg-hi3798mv310.c` (archived acceptance records in `35-step14-04-emmc-50mhz-fallback-live.log`, `36-step14-isa-crypto-emmc-bootpart-dmx-vbi-audit.log`, `34-step14-51-unified-coldboot-regression.log`) |
| **#05** | **CRG clocks and resets, SYSCTRL, PERI_CTRL, nonsecure OTP reads and 37-bit chip ID** (`0xf8a22000`, `0xf8000000`, `0xf8a20000`, `0xf8ab0000`, `0xf8000ee0`/`0xf8a20840[20:16]`. Factory `gk6323v100c_restart @ 0xa0118d84` and the unified stack both use `SP805 WDT0 0xf8a2c000` for warm reboot, leaving `SC_SYSRES 0xf8000004` unused. For privacy, the per-chip value read by factory `drv_sys_get_die_id[_64bit]` from `OTP+0x170..0x17c, 0x1d0`, the `DIE_ID`, is excluded from `socinfo`.) | `Verified` | `Implemented` (`crg-hi3798mv310.c` with GPU gate protection and full S3 syscore restore of 36 `gk6323_crg_pm_regs[]` entries including `0x3ac` SDIO1 SAP DLL, `syscon`, `hi3798mv310-otp.c` with read-only mapping of `0x178`/`0x258`/`0x44c..0x44f`/`0x4fc`, `histb-socinfo.c` with 37-bit raw `revision`) | `Verified` (clock, reset, OTP trim and socinfo readback across multiple drivers) | `Verified` | `Verified` (All 36 saved CRG registers matched across deep S3, including `CRG+0x3ac=0x00090101`. CPU and GPU OPP tests and the PHY, HDMI and media regressions exercised the restored clocks.) | Nonsecure readback only. Fuse programming remains excluded under `#48`. | [chip ID and PHY reference](chip-phy-timer.md), [CRG and peripheral reference](usb-ioshare-sd-fmc-peripherals.md), [OTP atlas](trustzone-sm2-otp-klad-atlas.md) |
| **#06** | **CPU/GPU OPP frequency scaling and shared PWM1 rail regulation (including the `core_floor_uv` undervoltage guard, GPU `HPM>=261` monotonic clamp, `5 mV` step alignment, preemptive FCM/DSU slowdown via `CRG+0x48[8:6]` before frequency increases, `clk_notifier` voltage coordination and LPDDR4 cold compensation) plus Cortex-A55 PMU** (`0xf8a2301c`, SPI 8, 9, 10, 11) | `Verified` (Factory closed-loop AVS is disabled. BootROM `.reg` (`section 0x000f`) initially writes APLL `800 MHz` (`CRG+0x48=0x700` `div=4`) and `PWM1=0x006900dd` (`1010 mV`). On cold boot and S3 warm resume the 48 KiB `Auxcode` measures HPM, writes `SC_GENM6[9:0]` and adjusts `PWM1` to the per-chip `boot_uv` (`900 mV`=`0x009500dd` on this unit). The unified driver adds explicit static open-loop margins to the raw factory HPM curve for CPU `<=800 MHz` and all GPU OPPs `200..675 MHz` (both `+60 mV`), and CPU `1.2 GHz` (`+30 mV`). Shared `VDD_CPU+GPU+CORE` rail rules include **LPDDR4 (`ddr_type==8`) cold compensation (enter at `<=30°C` and recover at `>39°C`). On top of the factory curve, CPU `<=800 MHz` and GPU `200..675 MHz` receive `+50 mV`. CPU `1.2 GHz` initially receives `+0 mV`, then `mv310_cpu_opp_uv_temp()` applies a monotonic floor (`>= 800 MHz` cold voltage). On this board at `HPM=272/OTP=0`, the `800 MHz` cold voltage satisfies `1060 mV <= 1.2 GHz` `1075 mV`, leaving `1075 mV` unchanged for a net `+0 mV`. Only on fast silicon with `HPM>=307` does the clamp also raise the `1.2 GHz` cold voltage.** On fast silicon with `corner_hpm>=261`, GPU voltage for `>540 MHz` must be at least the voltage for `<=540 MHz`, rounded up to `5 mV`. Before raising the CPU to `1.2 GHz`, switch `CRG+0x48[8:6]` to `div=2` to keep FCM/DSU within `533 MHz`. A timeout aborts the increase and latches `rate_fault`. **Frequency ceiling and integer APLL policy.** GK6323 deliberately caps CPU OPPs at `1200 MHz` (`400/600/800/1200 MHz`), omitting Ref802's OPP 5, the overclocked setting `1400 MHz` `axi_div=1`. Voltage and divider branches for `>1.2 GHz` are unreachable on GK6323. `clk-histb-cpu.c` uses integer-only APLL tuning (`HISTB_APLL_TUNE_FRAC = 0`). Targets `400/800 MHz` land on integer multiples `396/792 MHz` within `±10 MHz` tolerance. BootROM uses fractional tuning for `400/800 MHz`. On S3 resume, `gk6323_regulator_syscore_early_resume()` checks the calibrated rail target and waits `10 ms` only if it raises PWM1. The CRG `resume_noirq` callback consumes a valid `saved_rate` once (`400..1200 MHz`).) | `Implemented` (`hi3798mv310-regulator.c` centralizes LPDDR4 cold compensation, `core_floor_uv`, monotonic clamping at high GPU frequencies, `5 mV` vote alignment and coordinated CPU/GPU `clk_notifier` voltage scaling. `clk-histb-cpu.c` switches `CRG+0x48[8:6]` before raising frequency and refreshes the BootROM rate with `clk_get_rate()`. A different saved rate goes through `clk_set_rate()` and the PWM1 notifier. An unchanged rate still requires a valid AXI divider. `crg-hi3798mv310.c` coordinates syscore/noirq with `cpufreq-dt`, `devfreq`, `arm-pmu`.) | `Verified` (4 CPU × 6 GPU OPPs, 72 full-load switches, `core_floor_uv`, ARM PMU and measured 4-core PMU and OPP recovery after S3/cold boot) | `Verified` | `Partial` (At room temperature three sweeps of four CPU and six GPU OPPs passed 72/72 transitions under CPU load. The 400/600/800/1200 MHz CPU settings produced integer APLL rates of 396/600/792/1200 MHz, AXI dividers 5/5/4/2 and PWM1 votes of 1045–1075 mV. All four PMUs counted and no `rate_fault` occurred. Two S3 trials restored the selected 1200 and 400 MHz settings respectively. After wake, four CPU and six GPU OPPs, all four PMUs and a further 72/72 loaded transitions passed.) | Ambient operation only. LPDDR4 cold compensation and the temperature thresholds in `#07` need a thermal fixture. | [PMC and AVS evidence](pmc-avs-hpm.md), `src/linux/drivers/regulator/hi3798mv310-regulator.c`, `src/linux/drivers/clk/hisilicon/clk-histb-cpu.c` (archived acceptance records in `23-mali-opp-pmu-ram.log`, `27-step17-s3-active-media-resume.log`, `28-step17-sysres-wdt-ac-coldboot.log`) |
| **#07** | **TSENSOR, IPA and LPDDR4 refresh** (`0xf8a23028`, DMC0/1). The first passive trip switches IPA on at 95 °C. Below 95 °C the governor stops throttling. The second passive trip sets the 105 °C control target (2500 mW sustainable power). The critical trip triggers shutdown at 120 °C. All three use 5 °C hysteresis. On cooling, LPDDR4 refresh returns to normal at or below 90 °C. Passive polling stays at 100 ms at exactly 90 °C and returns to 200 ms only below 90 °C (stock normal interval 1000 ms, `802` `temp_control_thread` 100/20 ms). The factory DTB binds only `cluster0` to IPA and uses `mali_adp_get_temp_ctrl` to poll `SC_GENM13` for GPU control. Linux 6.18 reports temperature bands in `SC_GENM13` and gives `&cpu0` and `&gpu` equal IPA weights of `1024` each in `map0` (dynamic power coefficients `200` and `300` respectively). `gov_power_allocator` allocates in proportion to weighted requested power, caps grants and redistributes surplus. CPU and GPU grants can differ. | `Verified` | `Implemented` (`hisi_thermal.c` synchronous first sample, CPU and GPU IPA, `SC_GENM13` and DMC refresh protection) | `Partial` (room-temperature readings and arming verified. Overtemperature thresholds have yet to trigger.) | `Verified` | `Fixture-Blocked` (**2026-12-28.** The sensor reported 43 °C and trips at 95/105/120 °C. Earlier room-temperature readings were 47–69 °C. A later CM311-5 trace recorded 13 samples at 40–41 °C with intervals of 203.980–204.012 ms. Both CPU and GPU cooling devices were bound to trip 1 with weight 1024. During s2idle resume the 17.250 ms sensor callback reached the valid-sample mailbox read before checking both DMC refresh fields at 129.) | **Thermal fixture pending.** The resume trace does not cover initial probe. Check active throttling, refresh, passive polling and recovery under controlled heating and cooling. | [thermal control and IPA reference](usb-ioshare-sd-fmc-peripherals.md#cpu-pmu-and-thermal-ipa-parameters), `src/linux/drivers/thermal/hisi_thermal.c` |
| **#08** | **PMOC 8051 deep standby S3, soft power-off S5, PSCI `SYSTEM_RESET` (`SP805 WDT0`) warm reboot, RTC mailbox (including injection of S3 sleep seconds and clearing after consumption) and S3 SRAM** (`0xf8400000`, `0xf8407000`, `0xffff2800`/`9000`) | `Verified` | `Implemented` (`rtc-gk6323-pmoc.c` + `# CONFIG_RTC_HCTOSYS is not set` + `/timer` `arm,no-tick-in-suspend`. Linux owns the alarm until deep suspend hands it to the 8051 in `suspend_noirq`. A final syscore check rejects a due alarm. Resume reads and clears `0xf8407ff0..0xf8407ffc` before calling `timekeeping_inject_sleeptime64(&sleep_ts)` for nonzero elapsed time, keeping `CLOCK_REALTIME`, `CLOCK_BOOTTIME` and virtual `rtc0` in sync. Linux resumes alarm ownership and delivers any pending expiry. Explicit CEC disable or unregister clears `0xf840704c` `WAKE_CEC` to prevent spurious 8051 proxy replies for `LA 4`. The 8051 firmware polls `Timer0` with `0xc2` `IE=0` and stops the timer before wake to avoid spuriously triggering Linux `SPI 24`. CEC wake synchronizes the 15-bit logical address mask at `0xf8407054`. The later S3 implementation snapshots the physical playback path separately at `0xf8407058`. The chain includes BL31 S3/S5 and `SP805 WDT0` warm-reset mailbox cleanup.) | `Verified` (8051 simulation, nine consecutive S3 cycles with display and media, PSCI warm reset, CEC wake from S3/S5, UART0 timing, GPIO5 polarity checks and post-S3 OHCI transfers on earlier builds) | `Verified` | `Partial` (In deep S3, `CLOCK_BOOTTIME` advanced 9.0000 s more than `CLOCK_MONOTONIC`, matching 9 s of standby. The four PMOC mailbox words were zero and SPI 24 stayed quiet. Earlier tests covered warm reboot and `SYSTEM_OFF` with CPU3 offline. RTC alarm did not wake S5. A physical NEC handset woke S3 and S5 with the same power word. The later RAM build resumed by CEC and by USB with the expected physical triggers.) | Physical GPIO wake needs a distinct stimulus. Record 32 covers S5 CEC Power On on the earlier build. See `#13` for Ethernet wake filters. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [8051 simulation](../../../../tests/test_gk6323_pmoc_8051.py), [standby contract](suspend-to-ram.md), archived records `27–29`, `32` and `37` |
| **#09** | **SP805 hardware watchdog and MCU timeout recovery** (`0xf8a2c000`, `CRG+0x178[4]`) | `Verified` | `Implemented` (`sp805_wdt.c` retains `watchdog_hw_running` across S3 and uses `watchdog_stop_ping_on_suspend()` to avoid MMIO while clocks are off. On `goke,gk6323v100c-sp805`, the time-left query unlocks `WDTLOCK` for a fresh `WDTVALUE` read and relocks it without reloading the timer, changing control bits or clearing the interrupt.) | `Verified` (`step17-wdt-ram-test.c` on the board, with keepalive pings followed by a real hardware timeout and hard reset after pinging stops) | `Verified` | `Verified` (On the original driver, 20/20 locked reads repeated the preceding value. On the installed driver all 32 samples matched the two-stage 24 MHz countdown, including raw interrupt assertion and reload after a ping. The active 15 s watchdog reported 14 s after deep S3, 12 s two seconds later and 14 s after a ping. Magic close stopped it. A separate 6 s expiry test fed the device six times over 12.011 s. UART recorded BootROM 6.018 s after the final ping. The board returned to Linux and the installed modules passed readback.) | The interval ends at the first BootROM log line. | [Installed release](#37-installed-display-and-gpu-modules), Wave 2B watchdog on the board log (`28-step17-sysres-wdt-ac-coldboot.log`), `src/linux/drivers/watchdog/sp805_wdt.c` (archived tests in `step17-wdt-ram-test.c`), [board configuration](../../../cmcc/cm311-5-mv033v02/README.md) |
| **#10** | **Factory 5-channel SP804 timer** (`0xf8a29000–0xf8a2b020`, SPI 26, 59, 27, 60) | `Verified` | `Implemented` (`sp804-clockevent-priority.patch` + `sp804-hotplug-broadcast.patch` merged into the `#51` unified stack. The daily DTS leaves optional `&gksp804` disabled and `arch_sys_timer` primary. The silicon acceptance module is `sp804-10-live-test.c`.) | `Verified` (GCC/Clang 12/12 lifecycle reproductions, ARM64 QEMU hotplug and 15/15 on silicon for all channels, hotplug, wrap and S3) | `Verified` (archived stage 1 driver and separate diagnostic build) | `Verified` (The SP804 diagnostic passed all 15 checks, including the 24 MHz source, 32-bit wrap, four one-shot and periodic channels, SPI 27 migration, CPU2 hotplug, deep S3 callbacks and post-wake retests.) | The daily image keeps the architectural timer primary. | silicon acceptance log (`33-step15-sp804-5ch-live.log`), `src/linux/drivers/clocksource/timer-hi3798cv200.c` (archived records in `sp804-10-live-test.c`, `sp804-factory-policy.md`, `sp804-lifecycle.log`) |
| **#11** | **GPIO4 / GPIO5 on-board controls** (`0xf8b24000` Bluetooth enable, `0xf8004000` red/green LEDs and standby wake, SPI 112, 113) | `Verified` | `Implemented` (`gpio-pl061.c` + `leds-gpio` + `rtc-gk6323-pmoc.c` `gpio_wake_*`) | `Verified` (red/green LEDs, Bluetooth enable and `GPIO5` PL061->8051 standby wake at both polarities on hardware) | `Verified` | `Partial` (GPIO5_0 and GPIO5_4 changed level with the red and green LED controls, then returned to their prior states. GPIO4_2 stayed high for Bluetooth. An earlier build verified both GPIO5_3 polarities in standby.) | Repeat the two GPIO5 wake polarities with a physical trigger. | GPIO5 standby wake on the board log (`37-step17-18-uart-s3-latency-gpio5-usb-ohci.log`), [board configuration](../../../cmcc/cm311-5-mv033v02/README.md) |
| **#12** | **IR reception and standby wake protocols** (`0xf8001000`, SPI 47, `SYSCTRL+0x48`. Runtime `rc-core` raw FIFO with the full kernel decoder set and `/dev/lirc0` raw pulse widths. The standby MCU handles decoded words or raw pulses.) | `Verified` (The 802 `g_c51_code` reference contains four decoded presets, four pulse-distance profiles, RC5 and RC6. The retail kernel has no matching standby symbol. The retail `g_8051_code` belongs to HDMI.) | `Implemented` (Linux retains `rc-core` and raw LIRC. The PMOC RTC `ir_wake` selector overrides the default table for S3 and S5. BL31 prepares one of four hardware timings or raw timing windows for `raw-12`, `raw-nec`, `raw-48`, `raw-40`, `rc-5` and `rc-6-6a`. The 8051 handles fragmented FIFO input, timeout, overflow and toggle bits.) | `Verified` (`tests/test_pmoc_ir.py` exercises the BL31 loader and standby assembly with good and bad frames. The original default table retains all eight power words.) | `Verified` | `Partial` (The section 3.9 system reported matching raw NEC frames, scans and key events for Up and Down. The handset woke S3 after 13 s and S5 after 20 s with `0x23dcdd22`. The updated system repeated the direction-key test after cold boot. Raw frames and scans matched 19 press/release pairs across 18 additional keys. The original map reported voice scan `0x22ff` without `EV_KEY`. On-board replay of both captured NEC sequences through rc-core with the updated map produced `KEY_VOICECOMMAND` press and release pairs. The 284 existing entries and eight wake keys were unchanged. The physical MCU ran 54 SRAM-fed cases in 101 batches with 31 expected matches. The receiver and power transitions were bypassed for this test.) | The voice key reports input events. [Android receiver replay](../../../cmcc/cm311-5-mv033v02/ir/README.md#voice-button-and-the-android-receiver) used the reference XML because the retail XML was unreadable. Only the supplied NEC remote has physical wake evidence. Additional protocols require matching optical signals. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [NEC keymap](../../../cmcc/cm311-5-mv033v02/ir/README.md), [complete 8051 hardware and raw IR contract](wol-pmoc-vbi-hdcp14-ddr-atlas.md#24-factory-8051-hardware-ir-protocol-timing-tables-0xf80010040xf8001018), `src/linux/drivers/media/rc/ir-hix5hd2.c`, `src/trusted-firmware-a/plat/hisilicon/gk6323v100c/standby_ir.asm`, `src/linux/Documentation/ABI/testing/sysfs-driver-rtc-gk6323-pmoc` |

---

### Domain 2. Wired and wireless peripherals and hardware security acceleration (`#13` – `#17`)

| ID | Factory mode or module (MMIO / SPI / clocks and resets) | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Missing implementation or tests, required fixtures and hardware boundaries | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#13** | **FEMAC Ethernet, integrated FESTA FEPHY and WoL** (`0xf9c30000`, MAC SPI 72, **dedicated PHY interrupts SPI 73, 107**, OTP `0xf8ab0178` + `0xf8ab04fc` trim) | `Verified` (The factory DTB `gketh_phy@0` declares SPI 73/107, but on silicon `GICD_ISPENDR` showed that during link transitions and all 4 FESTA `0x1f00` WoL triggers, SPI 73/107 remained at `0`. The working paths are MDIO polling and FEMAC MAC PMT `+0x500` + `GLB_IRQ_ENA[19]` -> `8051 SFR 0xbc[4]`. GK6323 `ethtool` exposes only the WoL modes `WAKE_UCAST \| WAKE_MAGIC`, proven in S3. Enabling WoL under `!IFF_UP` wakes FESTA for link negotiation. If `saved_link` is unavailable before S3 suspend, wait up to `3 s` polling `phy_read_status()` for `link == 1`, then synchronize `MAC_PORTSET` to the actual 10M/100M rate and duplex so MII RX does not silently drop magic packets. `.shutdown` (`hisi_femac_drv_shutdown`) drains and stops RX/TX DMA before reboot, shutdown or kexec.) | `Implemented` (`hisi_femac.c` drains NAPI RX bursts, keeps `IRQ_INT_TX_FIFO_EMPTY` enabled for deadlock-free `CONFIG_BQL=y` TX reclamation, refills via `rx_refill_work` and stops DMA in `.shutdown`. `hisi_femac.c` resolves the PHY2 OTP cells (`fephy-trim` at `0x178` and `fephy-otp` at `0x4fc` for the base trim when no bootloader trim is available), caches the adjustment and applies it during MDIO reset before PHY discovery. `hisilicon-festa.c` handles the separate PHY-ID-specific patches and energy-detect setup. MAC PMT S3 `WAKE_UCAST \| WAKE_MAGIC` waits for link negotiation and updates `MAC_PORTSET` in real time. TX stops and wakes at the FIFO and ring thresholds. Retried packets do not count as errors or drops.) | `Verified` (large packets at 1400B MTU across 4 speed/duplex settings `10M/Half`, `10M/Full`, `100M/Half`, `100M/Full`, silicon checks of 4 FESTA WoL modes and SPI 73/107, and a 3-cycle true S3 `WAKE_MAGIC`/`WAKE_UCAST`/`WOL_OFF` positive/negative filter matrix) | `Verified` | `Verified` (Earlier tests passed 10 and 100 Mb/s at both duplex settings, automatic negotiation and positive and negative magic and unicast wake checks. The section 3.8 kernel sent 94,126 packets in four 32 MiB traces across S3 with zero busy returns, active-link drops, FIFO or RX/TX errors and TCP retransmits. Two later bursts exercised TX backpressure and both S3 traces attributed the five drops per wake to the qdisc.) | S3 negotiation drops occurred before carrier returned. The UDP burst exceeded link capacity. The send queue accounted for the entire packet count difference. | [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [Installed release](#37-installed-display-and-gpu-modules), [Ethernet and PMT](wol-pmoc-vbi-hdcp14-ddr-atlas.md#1-ethernet-wake-on-lan-festa-s28v112-phy--femac-mac-pmt), [PHY reference](chip-phy-timer.md), `src/linux/drivers/net/ethernet/hisilicon/hisi_femac.c`, `src/linux/drivers/net/phy/hisilicon-festa.c` (archived acceptance records in `31-step18-femac-10m-wol-spi.log`) |
| **#14** | **USB 2.0 host (OHCI/EHCI), DWC2 gadget and PHY role switching** (`0xf9865/6/960`, `0xf988/89/8c`, `PERI+0x12c`, SPI 66, 67, 68) | `Verified` (512 timing cases, `3000/1500/1000 ms` dwell, 288 disconnects. Unified DT declares `ohci`/`ehci` as peer `/soc` nodes. `ehci` enables `async_suspend`. Only `ehci_platform_resume()` uses `companion = <&ohci>` and `device_pm_wait_for_dev()` to enforce **`ohci` resume before `ehci`**. Suspend has no `ehci->ohci` parent-child barrier, so `phy-hi3798mv310-usb2.c` defers PHY clock gating until `suspend_late` and turns clocks on early in `resume_early` when `pwr_state != GK6323_USB2_PWR_OFF` to prevent unclocked MMIO bus faults during `ehci/ohci_platform_suspend()`.) | `Implemented` (`phy-hi3798mv310-usb2.c` `suspend_late`/`resume_early` clock protection, `goke_peri 0x1000` + `companion = <&ohci>` resume ordering and `gk6323-auto-role.patch` with manual default and optional automatic mode) | `Verified` (offline driver replay and model verification, concurrent transfers over two physical ports with EHCI `1-2` and OHCI 1.1 `2-1`, and OHCI transfers after S3) | `Verified` (archived USB build and deployment) | `Partial` (Two concurrent high-speed devices resumed with matching direct reads. The earlier EHCI/OHCI run established companion traffic. Its zero-second USB resume did not establish a physical trigger. Arming empty ports reproduced immediate wake. In RAM, the new kernel selected the occupied port for both delayed mouse wakes. The empty-bus control resumed by timer. The idle PHY switched from host to DWC2 and back.) | Physical OHCI wake needs a low/full-speed HID. Verify DWC2 enumeration and transfer with VBUS isolated. | [Idle role switch](#311-mv033v02-board-inspection-and-usb-role-test), [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), dual-port EHCI+OHCI 1.1 and S3 wake on the board log (`37-step17-18-uart-s3-latency-gpio5-usb-ohci.log`), `src/linux/drivers/phy/hisilicon/phy-hi3798mv310-usb2.c`, [USB routing reference](usb-ioshare-sd-fmc-peripherals.md#usb-data-mux-and-dwc2) |
| **#15** | **UART0 console and UART2 RTL8761BTV Bluetooth 5.1 H5** (`0xf8b00000`, `0xf8b02000`, SPI 49, 51) | `Verified` | `Implemented` (`amba-pl011.c` + `hci_uart`/`btrtl` H5 at 1.5 Mbaud with automatic RTS and UART2 CTS override) | `Verified` (firmware reload across 9 S3 cycles, PSCI `WDT0` warm reboot, `SP805` timeout reset and an 8-second AC power cycle, over-the-air discovery/SDP/120 KB bidirectional L2CAP, actual SSP pairing and bonding, and encrypted RFCOMM OBEX 64 KiB file transfer with SHA-256 verification) | `Verified` | `Partial` (In section 3.8 Windows 11 Bluetooth 5.x and RTL8761BTV completed SSP pairing, bonding, trust and 8/8 encrypted bidirectional RFCOMM transfers with matching SHA-256. All 6/6 wakes and HCI queries passed, including five rapid 6 s cycles. Both reconnects reused the bond. No HCI timeout or RX/TX error occurred. With UART2 on CPU1, four more transfers and three wakes had zero new OE or H5 errors. That run required a reconnect retry. With the updated service, a normal reboot, three timer wakes and a manual AC cold start had no OE or H5 errors. Windows connected on its first attempt after the listener became ready and both 128 KiB transfers matched. The later UART2 RAM trial passed the first connection after page scan. A cold start of the installed flow-control update showed no UART2 overruns or H5 errors.) | The client waits for the RFCOMM listener and HCI page scan before connecting. | [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [Bluetooth peripheral verification](../../../cmcc/cm311-5-mv033v02/README.md#peripheral-verification), archived records `27–30` |
| **#16** | **Hardware true random number generator (TRNG)** (`0xf8005200`) | `Verified` | `Implemented` (`histb-rng.c` includes S3 restore and all-0/all-F guards) | `Verified` | `Verified` | `Verified` (The first 64 KiB read reached 564.96 KiB/s. It and a post-S3 read both included all 256 byte values with no stuck-word flags. The block checks passed on 26/26 and 26/26 blocks respectively. Both runs met the sample test criteria.) | These are functional sample checks. They provide no entropy certification. | `src/linux/drivers/char/hw_random/histb-rng.c`, archived records `23` and `27–28` |
| **#17** | **Nonsecure Multicipher multi-algorithm hardware encryption and decryption** (`0xf9a00000`, SPI 75, `CRG+0x3c0`, capability mask `0x1981ef1f`. **18 algorithms** registered across `AES ECB/CBC/CTR/CFB/OFB`, `SM4 ECB/CBC/CTR`, `3DES ECB/CBC/CFB/OFB`, `SHA-1..512`, `SM3`. At transform allocation, `crypto/api.c` selects an exact driver name or the highest-priority eligible provider for the requested algorithm. Transfer size never selects the provider. For overlapping modes such as `cbc(aes)`, ARM64 `aes-ce-blk` has priority `300` and Multicipher has `MC_PRIORITY=200`. The CM311-5 configuration built from `cm311_5_defconfig` disables `CONFIG_CRYPTO_SHA1`, while Multicipher registers `sha1-gk6323` at priority `200`. The four single-DES modes require `CONFIG_CRYPTO_USER_API_ENABLE_OBSOLETE` and remain disabled on this board. DMAengine exposes `alg=5` copy mode on the shared engine.) | `Verified` (Confirmed the full nonsecure SYMC/HASH mask including `BIT(28)` `alg=5` pass-through DMA, `<2 GiB` 32-bit physical DMA bypass guard, timeout recovery by hardware reset via `mc_recover()`, `.shutdown` DMA shutdown on power-off/kexec, SM1 disabled and the single-DES/`alg=5` registration exclusions. **Dependency on open-source TF-A.** Factory `stock` `nsec_hard_info_table` (`0x1653d98`) sets `flags=0x3c` to prevent the nonsecure kernel from touching shared `CRG+0x3c0[4]/[0]` and disrupting secure-world channel 0. In this unified stack, open-source TF-A BL31 unlocks TZPC and no TEE occupies channel 0, so `gk6323-multicipher-{core,symc,hash}.c` can safely pulse `CRG+0x3c0` and reconfigure `MC_SEC_CFG (0x304) = 0x00010001`.) | `Implemented` (`gk6323-multicipher-{core,symc,hash}.c` covers 18 algorithms including `cfb/ofb(aes)` and `cfb/ofb(des3_ede)`, `mc_recover()` transient hardware reset recovery, idempotent hard reset assertion on suspend/remove/`.shutdown` and NIST startup self-tests. The skcipher and hash paths copy scatterlist data into coherent buffers with `memcpy_from_sglist()`.) | `Verified` (all 18 algorithms, 16-segment input over 64 KiB, unaligned tails, concurrent operations and earlier S3/cold-boot checks) | `Verified` | `Partial` (All 18 selected nonsecure transforms matched references before and after S3. Tests included 16 segments totaling 69,632 bytes, unaligned input, tails, streaming hashes and 800 operations across four processes. After S3, input from a userspace page in the upper 256 MiB also produced correct results through the driver copy path. A separate probe demonstrated direct high-address DMA and reset recovery after a forced timeout. With the production driver bound, withholding a hash completion IRQ triggered `mc_recover()`. The request returned `-ETIMEDOUT` after 254 ms. The next self-test passed. SHA-256 and SM3 also passed through AF_ALG.) | The production copy path does not DMA directly to user pages. Secure channels remain outside scope. | [USB-first run](#39-usb-first-deployment-and-hardware-regression), `src/linux/drivers/crypto/hisilicon/gk6323-multicipher-core.c`, `src/linux/drivers/crypto/hisilicon/gk6323-multicipher-symc.c`, `src/linux/drivers/crypto/hisilicon/gk6323-multicipher-hash.c`, `22-jpgd-png-multicipher.log`, Wave 2A/2B log (`27-step17-s3-active-media-resume.log`) |

---

### Domain 3. Display, audio and 2D/3D graphics (`#18` – `#30`)

| ID | Factory mode or module (MMIO / SPI / clocks and resets) | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Missing implementation or tests, required fixtures and hardware boundaries | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#18** | **HDMI 2.0 TX + PHY + DDC/EDID/HPD + SCDC/YCbCr/HDR** (`0xf8ce0000`, `0xf8d30000`, SPI 88, `SYSCTRL+0x44[24:21]` IO mux and OTP `0x4fc` IO trim. Includes `>340 MHz` termination `0x55`, `up594m-y420` 4K60 4:2:0, 30-SCL recovery for DDC SDA stuck low, GCP AVMUTE 120–130 ms before stopping and at least 500 ms of settling before unmuting at startup, bounded `SCDC_TMDS_CONFIG (0x20)` retries and `0x21` diagnostics. On sink replacement the HPD worker stops HDCP, refreshes EDID/ELD/SCDC capabilities and rechecks active scrambling before link recovery. Includes preferential `AUTO` `BT2020_YCC` HDR promotion and sleeping without the lock to avoid starving the shared AON IRQ.) | `Verified` (Factory `stock` `drv_hdmi_prod_io_cfg_set @ 0x5c56bc` clears `SYSCTRL+0x44[24:21]` (`bic #0x01e00000`, preserving BootROM `[20:18]`). Factory `stock` `vdp_disp_set_intf_rgb_mode_en @ 0x4b9a34` and `hal_hdmi_ctrl_videopath_set @ 0x5b0ca8` require RGB input to set VDP `INTF_HDMI_CTRL (0xc600) BIT(6)=0` (mapping internal VDP `(R,G,B)` onto HDMI parallel bus `(G,B,R)`) with HDMI `VIDEO_DMUX (0x09a8) = 0x88` (`0,1,2`, or `0xe3` `3,4,3` for 4:2:2). This corrects the previous `0xc600[6]=1 + 0x09a8=0x11` settings whose effects canceled in RGB but risked rotating all YCbCr 4:4:4/4:2:2/4:2:0 channels and misaligning luma and chroma. For `drm_hdmi_state_helper.c:hdmi_compute_hdr_ycc_config()`, the `color_format = AUTO` + `HDR_OUTPUT_METADATA` + `BT2020_YCC` combination follows factory `hdmi_color_and_bit_strategy @ 0x5cf234` and promotes directly to `>=10-bit` YCbCr (`>340 MHz` uses `YUV420 -> YUV422`, `<=340 MHz` uses `YUV444 -> YUV422 -> YUV420`). This includes VIC 1 and per-bpc SCDC scrambling checks, prevents `WBC_DHD0` / `ALLOW_MODESET=0` from spuriously setting `mode_changed` and uses the bridge EDID cache `sink_bt2020_rgb`/`sink_bt2020_ycc`. Factory `stock` `hal_hdmi_scdc_attr_set @ 0x5b3fd8` / `scdc_scramble_get @ 0x5b3844` retries with linearly increasing waits of `20..200 ms`, checking only `SCDC[0x20] BIT(1)` (`TMDS_Bit_Clock_Ratio`) and logging `SCDC[0x21] BIT(0)` for diagnosis. Unified `mv310_scdc_verify_locked()` enforces the stricter HDMI 2.0 check `(SCDC[0x20] & 0x3) == 0x3` and logs `SCDC[0x21]` for diagnosis. A full pass includes 11 post-OE and 10 pre-OE waits of 20–22 ms each, at least 420 ms before DDC time. Unplug or `-ENODEV` aborts verification. Only the replacement-sink call (`oe_on == NULL`) rejects a cached `!sink_scdc` before trying. Linux omits the factory periodic `hal_hdmi_scdc_mach_enable` thread. `scdc_verifying` and `scdc_wait` serialize verification. Sleeps release `hdmi->lock` for the shared AON HPD/CEC IRQ. After the 120–130 ms mute delay `mv310_disable()` checks only `mode_gen` and power. After the HDMI enable settle of at least 500 ms, `mv310_enable()` additionally checks suspend, removal, the pre-enabled link and connection. `mode_is_hdmi` pairs `Clear_AVMUTE` with `pre_enable`'s `Set_AVMUTE`. When `mv310_enable()` sees `!mv310_connected(hdmi)`, it first disables the PHY, enters `link_state = MV310_LINK_OFF` and clears `scdc_active`. A monotonic `hpd_seq` guards unlocked `mv310_scdc_verify_locked()` and the `500 ms` AVMUTE settling wait. If, while sleeping with `link_state != MV310_LINK_READY`, a short HPD pulse or delayed `sink_scdc` refresh arrives, revalidate SCDC with bounded retries and restart the `>= 500 ms` settling interval from the last PHY OE enable or pulse before sending GCP `Clear_AVMUTE`, matching factory `drv_hdmi_avmute_set @ 0x5cf9cc`. `mv310_irq()` latches `hpd_irq_seen` and increments `hpd_seq`. `mv310_suspend()` resets `last_status = connector_status_unknown`. On reconnect or a connected-to-connected HPD pulse, the worker sets `hpd_reinit`, starts audio refresh and stops HDCP before refreshing EDID, ELD and SCDC capabilities. It revalidates active scrambling for the replacement sink before link recovery. A direct `GETCONNECTOR` reprobe above 340 MHz also checks live `SCDC[0x20]` with `poll=0`. An identical valid link keeps PCM running. A changed ELD stops PCM immediately. The worker waits for `hw_done` before validating the published transport, retrains on lost scrambling and allows one same-timing modeset retry if the link is off or incompatible. Failure shuts down output, sets `DRM_LINK_STATUS_BAD` and signals hotplug. PCM and HDCP can restart only after validation. The worker drops `hdmi->lock` before `drm_bridge_hpd_notify()`. S3 invalidates the CEC physical address and clears live logical address capture until a fresh EDID permits address reclamation.) | `Implemented` (`histb-hdmi-mv310-{drv,phy,cec,hdcp}.c`) | `Verified` (`step16-display-hdmi-cec-audio-live-test.c`, Wave 2A/2B 4K60 across S3/cold boot and full-chain physical hot-unplug/replug retest) | `Verified` | `Partial` (The projector matrix produced 290 SDR and 130 HDR events. All 13 HDR tests matched the AVI and DRM checksums and transfer controls, including HLG, SDR overlays and PQ/HLG conversions. Two loaded 4K60 wakes delivered 150 events each. The later V0 runs passed SDR and HDR10 writeback comparisons at 1080p SDR and 2160p SDR/HDR10. All 129 EDID reprobes and four runs of 48 timing changes used the same receiver. Direct DDC reads confirmed the SCDC scrambler at 4K60. Physical HPD restored the same EDID and 4K60 mode. Fixed markers were stable in SDR and HDR10. With HDMI connected, section 3.9 measured WC P010 at 8.56 Hz at 1080p and 2.07 Hz at 4K. A separate PRIME test used a temporary heap. Parallel packing reached 60.00 and 19.94 flips/s on WC buffers respectively. With TDE staging, the same SDR buffers reached 60.00 and 30.00 flips/s.) | The 4K P010 tests verified 24 fps presentation with SDR and HDR10 on a 60 Hz sink. Use native NV15 for real-time 60 Hz 10-bit playback. Optical color and transfer, sink swap, and stuck-low DDC recovery remain open. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [HDMI register reference](display-hdmi-hdcp-tde-pq.md#hdmi-20-phy-otp-io-trim-ddc-recovery-scdc--hdcp-22-mcu), `src/linux/drivers/gpu/drm/bridge/hisilicon/histb-hdmi-mv310-drv.c`, `src/linux/drivers/gpu/drm/bridge/hisilicon/histb-hdmi-mv310-cec.c` (archived acceptance records in `26-step16-hdmi-vdp-g0-cec-audio.log`, `27-step17-s3-active-media-resume.log`, `29-step16-19-hdmi-hpd-cec-s3-bt-rf.log`) |
| **#19** | **HDMI CEC hardware transmit/receive and standby wake** (`0xf8ce4800`, SPI 147) | `Verified` | `Implemented` (`histb-hdmi-mv310-cec.c` CEC and `rtc-gk6323-pmoc.c` 8051 wake. The condition `hdmi->cec_enabled && (hdmi->suspending \|\| adap->phys_addr == CEC_PHYS_ADDR_INVALID) && num_log_addrs > 0 && log_addr_type[0] != UNREGISTERED && log_addr[0] != UNREGISTERED` preserves the separate PMOC wake mask while clearing live capture during HPD loss, S3/S5 suspend or shutdown draining and asynchronous `wake_capture` polling backoff. `mv310_quiesce()` serves both `mv310_suspend()` and `mv310_shutdown()` by masking HPD IRQ, canceling `hpd_work`, draining `is_configuring` and `config_completion`, powering down, stopping transmission and reconciling state. `histb_mv310_connector_init()` binds `hdmi->connector` at probe so HPD, EDID and PA recover after headless operation or standby wake. `cec_wake_configured`/`cec_wake_synced` gating prevents idle HPD loss, monitor-only opens and probe rollback from inadvertently disabling board default `goke,cec-wake-default`. In `cec-adap.c`, under `adap->lock`, propagate clears, `UNREGISTERED` and `ALLOW_UNREG_FALLBACK` fallback to LA 15 synchronously, strictly before `cec_post_state_event()` and multi-waiter `complete_all(&adap->config_completion)`. `cec_pa_lock` serializes `mv310_edid_read()` with `mv310_quiesce()`/`mv310_cec_release()`. On entry to `cec_config_thread_func()`, validate `phys_addr`/`num_log_addrs` to prevent an invalid PA from setting `is_configured`. `mv310_cec_reconcile_wake` covers exhausted polls on a busy bus and S3/S5 shutdown reconciliation. Explicit clear or unregister suppresses `0xf840704c` `WAKE_CEC` to prevent false proxy replies. `/sys/.../cec_wake` reads the effective wake bit. Explicitly writing `1` lifts suppression and restores LA 4 fallback.) | `Verified` (host CEC mock tests, wired `/dev/cec0` logical address claim and 6 transmit/receive transactions, communication after S3 wake, physical remote key passthrough and wired CEC wake from deep S3) | `Verified` | `Partial` (Five CEC query sets each returned five ACKs and four replies, including after timer wake. Earlier builds covered physical key passthrough and CEC wake. The LA4 claim, clear and restore sequence changed both wake masks and the sysfs state in step. The projector passed four key pairs. The section 3.9 version resumed by timer after input selection. The new bridge and BL31 resumed by CEC both in RAM and after installation.) | Record 32 verifies S5 CEC Power On. The installed release has S3 playback path selection evidence. Additional sinks would extend compatibility coverage. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [CEC mock tests](../../../../tests/test_hdmi_cec.py), `src/linux/drivers/gpu/drm/bridge/hisilicon/histb-hdmi-mv310-drv.c`, `src/linux/drivers/gpu/drm/bridge/hisilicon/histb-hdmi-mv310-cec.c` (archived acceptance records in `26-step16-hdmi-vdp-g0-cec-audio.log`, `27-step17-s3-active-media-resume.log`, `29-step16-19-hdmi-hpd-cec-s3-bt-rf.log`) |
| **#20** | **Base VDP display pipeline (V0/V1, G0/G1, V0 10-bit `NV15`/`P010` and direct scanout limits, VHDR/GHDR, V0 HPZME/ZME1/ZME2, GP0 ZME, DHD0 `BIT(3)` underflow, `0x8044[5:0]` AXI bus errors and clamping)** (`0xf8cc0000`, SPI 90, SMMU `0xf8cce000`) | `Verified` (Independent V0/V1 Y2R matrices and simultaneous G0/G1. **Silicon tests established the GK6323V100C `G0` pixel clock domain limit.** `4K60` uses G0 up to 1920×1080 with GP0 scaling, matching factory `g_gfx_cap`. Factory `disp_cb_pre_process @ 0x4ffd10` confirms DHD0 underflow is `VOINTSTA BIT(3)` (DSD0 uses `BIT(7)` and `BIT(29)` actually signals `WBC_DHD0` low-latency partial completion) and polls and clears VDP SMMU faults (`0xe018`/`0xe028`/`0xe01c`/`0xe02c`). Since VDP uses global SMMU bypass, the unified driver also uses each VDP interrupt and `vdp_regs` debugfs sample to poll and clear `0x8044[5:0]` AXI master errors (`0x8040 BIT(0)`). Linux `histb-vdp-drv.c` on GK6323 supports `V0` linear 8/10-bit `NV12/NV21/NV16/NV61/NV15/P010` and transparently converts 4K HFBC to linear via `histb_vpss_detile` for display. HDR output rejects visible V1 and SDR video on V0. Only GHDR converts SDR graphics to HDR. Visible graphics preclude programmable degamma. When `gk_vhdr_mode != OFF` or `gk_gfx_sdr_to_hdr` occupies VHDR/GHDR, atomic validation rejects conflicting CRTC `CTM`/`DEGAMMA_LUT`/`GAMMA_LUT`. **UHD enlargement.** The normal retail branch at `0x449b2c` uses `ZME1 -> SHARP -> ZME2` for at least 2x enlargement on both axes with a display of at least 3840×2160. SHARP requires both the input and intermediate sizes to fit 1920×1080.) | `Implemented` (`histb-vdp-{drv,timing,gfx,video,output,hdr,zme}.c` / `drm_client_modeset.c` corrects DHD0 underflow to `VOINTSTA BIT(3)`, uses each VDP interrupt and `vdp_regs` sample to detect/clear `0x8044[5:0]` AXI errors, and, before `clk_set_rate`, releases `div_reset`. `atomic_check` enforces the `G0`/`G1` `32..1920×32..1080` `g_gfx_cap` hardware limit. Legacy 1:1 `SETCRTC` and native `>1080p` `G0` commits return `-EINVAL`. At 4K60 use scaled `G0 <= 1920×1080` via GP0 ZME or direct V0 scanout. Without visible graphics, the driver disables GP0. G1 alone requires an unscaled canvas and a pixel clock at or below 297 MHz. Kernel `fbdev`/`fbcon` uses `histb_vdp_fbdev_probe()` to set `max_upscale = 4` and clamp the framebuffer to `<=1920×1080` and `drm_client_modeset_commit_atomic()` for `GP0 ZME` upscaling to QHD/4K. After the last layer update, `histb_vdp_atomic_commit_tail()` waits for a fresh DHD0 vblank before retiring video buffers, signaling flip fences or releasing old planes. A pending or previously claimed IRQ cannot satisfy this wait. On a failed copy or latch timeout, `scanout_fault` forces reset and clock gating before buffer reuse. Recovery requires a full modeset. `histb_vdp_pq_hist_show()` (`histb-vdp-output.c`) snapshots under `crtc.mutex` to prevent use-after-free. For V0, FDR selects row `j << n` of each cropped plane for output row `j` (`n=0..3`). ZME1 uses the reduced height, a five-tap vertical luma kernel with half-line phase correction when scaling, and horizontal FIR bypass at equal width. The scaler, atomic validation and PQ share one geometry plan. It selects a half-size intermediate on UHD and applies the 4096×2160 display exception. G0 and G1 use the native colour and indexed formats, a single shared palette, colour keys and vertical reflection.) | `Verified` (`step16-display-hdmi-cec-audio-live-test.c` and Wave 2A/2B 4K60 scanout across 9 S3 cycles and AC cold boot) | `Verified` | `Partial` (At 4K60, full-screen G0 passed the tested boundaries from 960×540 through 1920×1080. Smaller inputs returned `-ERANGE`. Oversized and fractional sources returned `-EINVAL`. At 1080p60 V0 + G0 + G1 passed 10/10 flips. Section 3.7 covers V0 line selection and pixel comparisons. Active unload and concurrent close and unbind recovered 36 modes and the 4K60 console. Unbind took 0.709–219.507 ms and close took 5.634–235.590 ms. Ten flips with 48 kHz PCM then passed. The six 120-flip V0 runs sustained native NV15 at 60.00 Hz, and buffered P010 matched NV15 with 0/0/0 Y/Cb/Cr writeback mismatches and zero underflows or master errors. IRQ hold tests confirmed stale vblank rejection and five successful flips after a latch timeout. Both error counters stayed at zero. An earlier 594 MHz V0 downscale from 3840×2160 to 1920×720 recorded 2,629 DHD0 underflows. The operator confirmed stable fixed markers on scaled G0 and native 4K V0. With HDMI disconnected, paired NEON loads raised WC P010 from 8.57 to 20.00 Hz at 1080p and from 2.07 to 6.67 Hz at 2160p over 120 flips each. SDR writeback matched native NV15 at both sizes. Linux `7bb905fdc9de` packed bands concurrently. With HDMI connected, WC P010 reached 60.00 and 19.94 flips/s respectively. In-place changes to the same framebuffer matched the corresponding NV15 writebacks. With TDE staging, 4K P010 reached 30.00 flips/s. After a normal reboot and timer resume on BSP `3e89d06cc37e`, the 24 fps SDR pattern hit 120 of 120 targets. With initial PAL 720×576 and delayed HDMI, the corrected console allocation restored all 36 modes and 3840×2160 at 60 Hz. The uninstrumented module also passed the HDMI-first case. The graphics RAM trial in section 3.12 matched 42 writeback pairs. Eighteen more UHD captures in section 3.12 covered two-stage enlargement and the native control.) | The retail V0 path at `0x49f3d0..0x49f484` programs separate high and low planes for ten-bit tiled scanout. GK6323 V0 accepts the [native HT10 modifier](display-hdmi-hdcp-tde-pq.md#native-ten-bit-scanout). Calibrated optical output and deliberate DHD0 underflow or AXI master-error injection remain separate checks. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [Installed release](#37-installed-display-and-gpu-modules), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-drv.c`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-hdr.c`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-zme.c`, [VDP register reference](display-hdmi-hdcp-tde-pq.md#vdp-hdr10hlg-cvbs--tde) (archived acceptance records in `26-step16-hdmi-vdp-g0-cec-audio.log`, `27-step17-s3-active-media-resume.log`, `28-step17-sysres-wdt-ac-coldboot.log`) |
| **#21** | **VDP PQ enhancements (ART_DS / SHARP `<=1920×1080` / ACC SDR contrast and dynamic PQ to SDR mapping / LCACM 40-int32 4-zone chroma calibration table / picture controls)** (`0x22f8`, `0x7000`, `0x7200`, `0xb800`, DMA CHN04 `0x0e24`) | `Verified` (Confirmed all registers, 19-word SHARP SD/HD static tables and **2K line-buffer hardware limit `<=1920×1080` gating**. For `V0` input or `ZME1` output with width `>1920` or height `>1080`, force `0x7000[1]=0` to prevent 4K wraparound corruption, matching factory `pq_mng_set_sharpen_en @ 0x460570` and `0xfffe1073=0`. Factory `pq_mng_set_sharp_reso_info @ 0x46080c` also heuristically disables sharpening for PiP/ZME2 `<1.6×` and `<=75%` windows on 4K screens. The unified driver consistently applies the `<=1920×1080` line-buffer limit. Also verified CHN04 DMA, ACC 3×9 10-bit curves and a cumulative 64-bin histogram (`ACC_PIX_TOTAL` counts the `V0` active window). The retail ACC histogram callback feeds the HDR algorithm. SDR contrast uses three nine-knot tables. Dynamic HDR10 to SDR mapping updates the 64-entry VHDR gain curve. Confirmed the **factory `stock` `g_hdr_acm_reg_cfg_default[0]` (`0x1648c64`) 40-int32 HDR10-to-SDR 4-zone LCACM chroma calibration vector** packed into 8 words at `0xb800..0xb81c` (`0xf88f7bde, 0x004c7398, 0x079ad79c, 0, 0x08608463, 0x000f7ffe, 0x0b5a5294, 0`). The factory default SDR `pq-registers.tsv` offsets are all 0. `pq_hal_set_norm_lcacm_cfg` also includes Blue/Green/BG presets. The unified driver gates off ACC and LCACM together on HDR10/HLG output, matching factory `g_pf_pq_hal_get_hdr_lc_acm_cfg @ 0x1648c14`. Silicon requires modeset/S3 restore (`histb_vdp_crtc_atomic_enable`) to pulse `V0_UPD`/`VP0_UPD` to latch PQ, and `MV310_CBM_MIX1` must latch via `DHD0_REGUP` outside modesets.) | `Implemented` (`histb-vdp-pq-wbc.{c,h}` and `histb-vdp-timing.c` `histb_vdp_gk6323_pq_sync` provide 7 atomic CRTC properties `brightness`/`contrast`/`saturation`/`hue`/`sharpness`/`acc_level`/`lcacm_enable`, SHARP `<=1920×1080` hardware gating, dual ACC+LCACM disable for HDR10/HLG, `V0` pixel counting, the factory packed 8-word LCACM table, CHN04 4 KiB DMA and mirrored MMIO, `vdp_pq_hist` debugfs, and modeset/S3 `V0_UPD`/`VP0_UPD` and `DHD0_REGUP` latch fixes. With `acc_level` above zero and V0 converting PQ to SDR, each new video buffer can latch a DCOEF bank based on the preceding histogram.) | `Verified` (GCC UBSan+ASan and Clang UBSan host replay via `check-vdp-pq-wbc.c`, plus 9 on-board `V0 NV12 -> VDP PQ -> WBC_DHD0` pixel and histogram checks via `vdp-pq-wbc-live-test.c`. `tests/test_vdp_tonemap.py` reproduces the retail digest for 262,144 Q8 coefficients and checks empty or torn histograms.) | `Verified` | `Partial` (Fifteen 1080p V0 captures covered bars, a ramp and an edge pattern. Picture controls and ACC changed the output. LCACM changed the ramp. SHARP changed 368,078 edge-pattern luma samples by −20 to +21 codes and 4,320 bar samples. It left the ramp unchanged. The histogram and register readers each completed 385 reads. Earlier tests established 4K SHARP gating and the HDR10 ACC and LCACM gates. The candidate changed three HDR frames after the initial curve, preserved 12 control captures, restored the original ramp on disable and completed 120 consecutive 4K60 NV15 flips without a gap. The UHD peaking and bypass controls are recorded in section 3.12.) | The operator saw stable fixed bars and ramps. Sharpness and color accuracy still need a calibrated check. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [PQ register atlas](pq-hardware-atlas.md#6-unified-implementation--remaining-architectural-boundaries), `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-tonemap.c`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-pq-wbc.c` (archived acceptance records in `vdp-pq-wbc.patch`, `check-vdp-pq-wbc.c`, `vdp-pq-wbc-live-test.c`, `24-vdp-pq-wbc.log`) |
| **#22** | **VDP WBC display writeback** (`WBC_DHD0` writeback via HZME `0x6080` -> downstream CROP `0x6528` -> VZME `0x6300` -> CSC `0x6100` -> CDS `0x6210` -> Dither `0x6280` -> CAP MAC `0x9200..0x92b8`, DMA CHN11/12 `0x0e5c/0x0e64` at 544 B each (272B luma + 272B chroma), SPI 90 `BIT(9)`) | `Verified` (Board tests and Ref802 disassembly established 5 silicon contracts. 1. Pipeline order `HZME -> CROP(dst_w-1, src_h-1) -> VZME`. 2. CHN11/12 each read 544 B (272B luma + 272B chroma Q6 coefficients). **Filter limits.** Factory `g_wbc_dhd_zme_reduce_coef` selects among 7 ratio-dependent 8-tap/6-tap low-pass antialiasing FIR tables. The unified driver uses fixed 2-tap bilinear coefficients with weaker high-frequency antialiasing at `>2:1` ratios. 3. **VZME physical line buffer is limited to 1280 px.** 4:2:0 or vertical scaling requires `dst_w <= 1280`. A 1:1 `NV16/NV61` VZME bypass supports full 1920×1080. 4. Program `CAP_MAC=1` and `CAP_SIZE`, then update `0x6000` by read-modify-write to set `BIT(31)\|BIT(29)\|BIT(26)` (`EN \| UPD_AUTO \| AUTO_STOP`). Factory `stock/802` `vdp_driver_initial` and `pf_set_wbc_enable` set only `BIT(29)` and `BIT(31)`. `vdp_wbc_set_auto_st @ 0x499248` has no callers in either factory binary. The unified driver adds `BIT(26)` for single-frame auto-stop. WBC starts after the shared DHD0 latch wait. On cancel or timeout the driver disables WBC and gates VDP clocks before signaling a draining writeback fence or releasing its GEM buffer. 5. Earlier measurements found one `WBC` cold-start `0->1` first-frame `VOINTSTA BIT(29)` interrupt. Disassembly of factory `disp_cast_create @ 0x4e0b14` identifies it as `WBC_DHD0` low-latency partial completion, distinct from DHD0 underflow. The driver now masks `BIT(29)` and monitors true DHD0 underflow `BIT(3)` and full-frame completion `BIT(9)`. Equal-width writeback bypasses both horizontal paths at `0x6084 = 0x01100000`. CAP completes every line of both planes in 32-byte bursts.) | `Implemented` (standard DRM Writeback Connector with HDMI+WBC cloning on one CRTC, single-frame writeback without modeset, **`<2 GiB` (`0x80000000`) physical DMA, `<16×` Q20/Q12 validation, fixed CHN11/12 filters preloaded on CRTC enable, `check_add_overflow` plane spans and `shadow_object` + `histb_gk6323_direct_import` checks rejecting noncontiguous imports**, `1280px` VZME guard, `0x6000 BIT(31)\|BIT(29)\|BIT(26)` auto-stop, frame-rate-adaptive `max(150ms, 3*vblank)` timeout and `out_fence` signaling after clock gating for a draining job. For full-range RGB to limited-range YCbCr both Q10 matrices have a luma sum of 879, zero-sum chroma rows with a peak coefficient of 450 and offsets 16/128/128. Each plane base and pitch must be 16-byte aligned. Each pitch must cover `ALIGN(dst_w, 32)` bytes. GK6323 returns a compatible pitch for 8-bit dumb buffers.) | `Verified` (GCC UBSan+ASan and Clang UBSan host replay via `check-vdp-pq-wbc.c`, 7 on-board format/scaling/negative tests and 4K60 GP0 scaled writeback via `vdp-pq-wbc-live-test.c`. `tests/wbc_csc.c` checks all 17 filter phases, both DMA addresses and separate filter and capture requests. It reads back both programmed matrices for four formats, verifies offsets and row sums and checks all eight RGB cube vertices. Host and board tests cover equal-width bypass, per-plane burst storage and undersized layouts.) | `Verified` | `Partial` (Both 41-capture runs passed at 480p60, 1080p60 and 2160p60. In each run 56 G0 bar triplets, 56 ramp samples and 1,792 gray samples matched the Q10 reference. Gray 240 and 255 gave Y 222 and 235. Of 160 V0 bar samples, 156 matched exactly. All four differences were on the BT.601 cyan bar (index 2). At native size and 2× enlargement, NV12 and NV16 writeback returned Y/Cb/Cr 169/166/16 for V0 input 170/166/16. The result matched G0 cyan and the Q10 matrix. All 30 frames over ten S3 cycles and 72 frames at initial activation and over 23 DPMS cycles matched at all 64 sample points. Section 3.7 records full-frame and guard checks.) | Visual inspection of the projector does not quantify the HDMI transfer curve. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [Installed release](#37-installed-display-and-gpu-modules), [WBC ZME/CSC/dither registers](pq-hardware-atlas.md#43-vdp-video-zme1--zme2--hpzme-algid-12-gp0-zme-algid-17-wbc-zme--wbc-cscdither), `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-pq-wbc.c` (archived acceptance records in `vdp-pq-wbc.patch`, `check-vdp-pq-wbc.c`, `vdp-pq-wbc-live-test.c`, `24-vdp-pq-wbc.log`) |
| **#23** | **VDP composite video CVBS (SDATE/VDAC) and analog VBI (TTX/CC/WSS)** (`0xf8cc0134`, `0xf8ccce20–ce88`) | `Verified` (PAL/NTSC and VBI registers extracted) | `Implemented` (The V4L2 sliced output node follows the routed DRM composite connector.) | `Partial` (Host packet checks, a digital SDATE trial with the DAC off and a separate live-DAC trial) | `Verified` | `Fixture-Blocked` | **Gaps and fixtures.** The MV033V02 DTS routes VDP port 1 to the AV jack. The stock PDM replay selects CVBS0 on DAC0. An in-memory trial verified DAC0 enable, 12 PAL and 12 NTSC-M frame intervals and HDMI restoration. Continuity between VDAC0 and the fitted jack remains unconfirmed. If routed, verify PAL/NTSC with a composite capture card. The retail driver dispatches VBI data at `0x4d9a58/0x4d9a6c`. The [digital VBI trial](display-hdmi-hdcp-tde-pq.md#sliced-vbi-output) covered TTX DMA, WSS and captions. Physical validation needs a decoding analyzer. | [composite video reference](display-hdmi-hdcp-tde-pq.md#composite-video), [VBI atlas](wol-pmoc-vbi-hdcp14-ddr-atlas.md#4-vdp-sdate-cvbs-vbi--teletext--closed-caption--wss-0xf8ccce000xf8ccce88) |
| **#24** | **AIAO audio transmit (HDMI S/PDIF carrier, 180 entries plus 10/12-bit `/1.001` deep-color ACR N/CTS and IEC 61937 passthrough) and Tianlai V730 analog DAC** (`0xf8cd0000`, `0xf8a20110`, SPI 84) | `Verified` (Confirmed 7 sample rates spanning 32–192 kHz, S/PDIF carrier excluding 8ch HBR, the `176.4k@594M` fixed-pair anomaly, `370,879 kHz × 32 kHz` using `N=5824` to prevent 20-bit hardware CTS overflow (`0x80bf0 <= 0xfffff`), and the precise 10-bit/12-bit integer and fractional `/1.001` deep-color TMDS ACR `N` table. During `prepare`, first set SW CTS (`0x104c`) and `aud_mute_en` (`BIT(1)`). Once `SNDRV_PCM_TRIGGER_START` starts the AIAO S/PDIF TX0 clock, a workqueue switches to HW CTS tracking and polls up to 20 times, sleeping `1000–1200 µs` before each read, for `abs(CTS_HW - CTS_SW) <= 30` (`0x1050[19:0]` versus `0x104c[19:0]`) before clearing `aud_mute_en`. It also unmutes on timeout, matching stock `hal_hdmi_ctrl_audio_mute_set @ 0x5b1e60..0x5b1e90` so non-standard fixed CTS pairs remain audible.) | `Implemented` (`hi3798cv200-aiao-{core,hw}.c` + `hi3798cv200-tianlai.c` + `hdmi-codec.c` `.trigger` + `histb-hdmi-mv310-phy.c` `gk6323_audio_n` includes the exact 10/12-bit deep-color `/1.001` table of `N` and `mv310_audio_unmute_work` to unmute after CTS settles or the 20 polls finish) | `Verified` (ALSA contract tests, `step16` 21 hardware ACR/ELD/IEC 61937 cases, projector listening tests on the board and measured 48 kHz ACR after Wave 2A S3 wake) | `Verified` | `Partial` (The board passed 39 PCM clock checks. The 21 fractional checks covered all seven rates from 32 to 192 kHz at 2160p59.94 RGB8, 2160p29.97 RGB12 and 1080p59.94 RGB12. The other 18 used integer timings. Across 1,950 steady-state CTS samples the largest deviation was 5 counts. At 48 kHz both pointers reached 14,400 bytes in 20 HDMI and 10 analog drains. Four initial CTS checks converged in 1.03–1.70 ms. Eight AC-3 bursts verified IEC 61937 TX framing. All 19/19 drains passed, and the 176.4 kHz replay recorded 22 audio IRQs without a storm, stall or XRUN. Both PCM endpoints passed free-running tails, period-boundary drain and draining pointer protection. The forced CTS mismatch exercised fallback. The projector reproduced left, right and stereo signals. The operator heard a transient during continuous playback. The test generator had a truncated final envelope. Its correction passed numerical and projector listening checks.) | Measure analog output levels and confirm IEC 61937 decode on an external AVR. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [AIAO playback and drain](hwc-adsp-mali-catchall-census.md#23-linux-aiao-playback-and-drain), [audio and N/CTS reference](display-hdmi-hdcp-tde-pq.md#audio), `src/linux/sound/soc/hisilicon/hi3798cv200-aiao-core.c`, `src/linux/sound/soc/hisilicon/hi3798cv200-aiao-hw.c`, `src/linux/sound/soc/codecs/hi3798cv200-tianlai.c` (archived acceptance records in `26-step16-hdmi-vdp-g0-cec-audio.log`, `27-step17-s3-active-media-resume.log`) |
| **#25** | **Mali-450 MP2 GPU** (`0xf9200000`, `0x20000`, SPI 94 ×8, `CRG+0xd4/0x124`. Internal `pmu_domain_config` `0x03` gates the two power domains `GP+L2_0` and `PP0+PP1+L2_1`. Factory `max-frequency` caps the GPU at 675 MHz.) | `Verified` | `Implemented` (`lima` includes `lima_pmu.c` forcing the driver for `goke,gk6323v100c-mali` to write `0x03` to power off both domains, `lima_clk_enable()` `2 µs` reset hold, `lima_sched.c` returning `DRM_GPU_SCHED_STAT_NO_HANG` on spurious timeouts, a second `synchronize_irq()` after masking processor/broadcast/MMU interrupts and a dedicated `lima_system_suspend()` drain of `idle_wq` to prevent scheduler restart during S3. Includes Mesa Lima, CRG `0xd4` gating fix and IPA. After `drm_sched_fini()`, `lima_sched_pipe_fini()` drops the last `current_vm` reference with `lima_vm_put()`.) | `Verified` (EGL 1.5 / GLES2, 5 FBO formats and 1080p render readback, 120-frame stress test and PM/S3/cold-boot retests) | `Verified` (165-package offline Debian mirror includes Mesa) | `Verified` (Lima rendered all five framebuffer formats and 120/120 1080p frames with readback through Mesa 25.0.7 GBM/EGL/GLES2. The dual-domain PMU returned to idle with zero task errors. After S3 all six 128×128 RGBA renders passed the corner and center checks. A separate 512×512 GLES2 render passed after 60 GPU OPP changes during runtime suspend (`#46`). Cold-start and removal traces verified final-client reclamation and five complete reload cycles. See section 3.7 and the timed test in `#45`.) | The PMU and interrupt counts apply to the tested Mali-450 MP2 configuration. | [Installed release](#37-installed-display-and-gpu-modules), [Mali hook census](hwc-adsp-mali-catchall-census.md#section-3-mali-450-utgard-0xf9200000-vendor-platform-hooks-vs-linux-618-lima), `src/linux/drivers/gpu/drm/lima/lima_drv.c`, `src/linux/drivers/gpu/drm/lima/lima_sched.c` (archived acceptance records in `23-mali-opp-pmu-ram.log`, `27-step17-s3-active-media-resume.log`) |
| **#26** | **Base TDE 2D engine and packed copy/mirroring** (`0xf8c10000`, SPI 91. Includes `QuickCopy`/mirroring, `QuickFill`/`SolidDraw`, `AlphaBlend`, `ROP`+`ALPHA_ROP`, `ColorKey`, `Colorize`, `CLUT` 1/2/4/8-bit, `Deflicker`, `PatternFill`, `MbBlit` luma, semiplanar 4:2:0, horizontal and vertical 4:2:2, 4:4:4, packed 4:2:2 and scaling, inner/outer clipping with padded strides, `OverlapCopy` in 4 directions and `>256px` horizontal multi-node ZME/deflicker slice chains. Disassembly confirms TDE has no 90°/270° hardware rotation. Rotation belongs to VPSS `#36`.) | `Verified` (Confirmed 2,048 mirror cases, ICSC `0x2b0` MUX, stock `0x54c96c` SRC2 `BIT(29)` SolidDraw, `0x54cc14` SRC2 `[30:29]=2` single-node hardware `PatternFill`, `0x54c2f8` `OUTCTRL[20]` (`TDE_SCAN_LEFT` `enHScan`) / `OUTCTRL[19]` (`TDE_SCAN_UP` `enVScan`) and `0x54c334` `OUTALPHA[7:0]` (`0x1d8[7:0]` `ARGB1555 AlphaThreshold`, with `g_alpha_threshold_en` unread by `tde_hal_node_set_tqt`), `0x54ce68` ALU mode table `2=ROP`, `0x5519cc..0x551a4c` -> `0x54dbdc..0x54dc44` ColorKey `0x310[9:8]` hardware `ck_mode` (`0=BG`, `2=FG pre-ALU/CSC`, `3=FG post-ALU/CSC`, hardware leaves `1` unused) + `0x314=MIN/0x318=MAX/0x31c=MASK` and `comp_mode 0=IN/1=OUT/2=IGNORE`, `0x54d784` Colorize, `0x54df74` clipping, `0x54e734` 7×34 deflicker coefficients and the `0x554d14` `>256px` ZME/deflicker horizontal 256px slice chain.) | `Implemented` (`gk-tde-{core,2d,clut,hwc,v4l2}.c`. Direct queues accept 12 packed RGB and 13 luma/YCbCr inputs. GK2D v1 has 11 operations including PatternFill. The colour key accepts modes 0, 2 and 3. The driver projects output clipping onto linked 256-pixel slices. It selects row and column intervals for reductions of 16:1 or more. Native RGB destinations, the ARGB1555 threshold and independent alpha and colour filtering are exposed. Direct YCbCr conversion handles 1:1 images through 8192 per axis. Quarantine retains live DMA buffers and clocks after an unconfirmed reset.) | `Verified` (2,048 host mirror cases, 16/16 board controls and the section 3.12 pattern, packing and scaling tests. Host tests also exercise both format queues and all tile spans.) | `Verified` | `Verified` (The 16 base TDE suites covered the original ten GK2D operations, format conversion, scaling and mirror controls. Buffer mapping reported `0→1→0`, 20 allocation cycles completed and the exported 256×256 DMA-BUF copy matched 65,536 pixels. Section 3.12 records the format callback fix, direct YUV, tile joins, RGB inputs and DMA-BUF comparisons.) | Mirroring and extended modes remain opt-in. See the shared allocator check in `#43`. | [TDE and GFX2D reference](display-hdmi-hdcp-tde-pq.md#tde-and-gfx2d), `src/linux/drivers/media/platform/hisilicon/gk-tde-core.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-2d.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-v4l2.c` (archived acceptance records in `tde-mirror.md`, `tde-2d-hwc-v5-live-test.c`, `17-tde-2d-hwc-v5.log`) |
| **#27** | **HWC offline 7-layer packed composition (`GKCP`) and positioning/inner clipping (`GKPL` v1/v2)** (`0xf8c10000`, `diag_hwc=1`) | `Verified` (Silicon confirms `alpha=0 -> 0x00000000` in CBM-covered regions and `bg_color` on uncovered canvas. Translucency blends with 7-bit weights `w=(a==255)?128:(a>>1)`, `((src*w+127)>>7)+((dst*(128-w))>>7)`.) | `Implemented` (`gk-tde-{core,2d,hwc,v4l2}.c` + `gk-tde-hwc.h` + `gk-tde-hwc-clip.h` integrated directly into the unified kernel source) | `Verified` (Ref802 1,792+454+7 descriptors, GCC/Clang UBSan, aligned v1/v2 fixtures and 8 translucency levels) | `Verified` | `Verified` (All three groups passed. Seven-layer GKCP matched the hardware weighting within one code at nine alpha values. GKPL v1 preserved the uncovered background, and v2 signed inner clipping and source offsets matched. The dedicated GKCP format and seven-layer test passed after the packed-format changes.) | An uncovered pixel retains its background. A pixel covered with zero alpha uses the hardware blend rule. | [TDE and GFX2D reference](display-hdmi-hdcp-tde-pq.md#tde-and-gfx2d), `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc.h`, `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc-clip.h` (archived acceptance records in `hwc-packed-driver.md`, `hwc-positioned-driver.md`, `hwc-clip-driver.md`, `16-hwc-gkpl-v1-v4-aligned.log`) |
| **#28** | **HWC semiplanar YUV and 1:1 filtering (`GKPL` v3) and 7 ZME coefficient banks for non-1:1 scaling (`GKPL` v4)** (`0xf8c10000`) | `Verified` (Hardware confirms even enumerators `2/4/6 = CrCb/VU` and odd enumerators `3/5/7 = CbCr/UV`. All 456 descriptors across 126 jobs match Ref802.) | `Implemented` (`gk-tde-{core,2d,hwc,v4l2}.c` + `gk-tde-hwc.h` + `gk-tde-hwc-clip.h` + `gk-tde-hwc-yuv-coeff.h` integrated directly into the unified kernel source, including `GKPL` v3 semiplanar YUV 1:1 filtering, `GKPL` v4 non-1:1 scaling with 7 Ref802 coefficient banks (`gk_tde_hwc_horizontal[7][52]`/`gk_tde_hwc_vertical[7][36]`) and `<256:1`/`VHDVSR < 0x10000` validation after even alignment) | `Verified` (GCC/Clang 19 v3 and 16 v4 cases, full v3/v4 regression with Cb/Cr polarity aligned to silicon and 12 rejection cases) | `Verified` | `Verified` (All three groups passed. The six v3 semiplanar formats kept Cb/Cr polarity across stripes. All seven v4 ZME banks ran. Twelve invalid v4 and four invalid V4L2 cases failed as expected and the queue recovered.) | The test enabled the optional `diag_hwc` interface. | [TDE and GFX2D reference](display-hdmi-hdcp-tde-pq.md#tde-and-gfx2d), `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc-yuv-coeff.h` (archived acceptance records in `hwc-yuv-driver.md`, `hwc-scaled-submission.md`, `16-hwc-gkpl-v1-v4-aligned.log`) |
| **#29** | **Remaining factory HWC modes and driver multipass extensions** (`GKPL` v5 packed YUV inputs 34–39, `NV12`/`NV21`/`NV16`/`NV24` YUV outputs, `OUTCROP` cross-stripe output cropping, driver multipass accumulation with premultiplied `0xff03` for `<=14` layers (factory Ref802 hardware/driver limit `u8MaxLayerNum=7`), and `>=16:1` wide cross-seam prescaling limits) | `Verified` (Board tests established all 6 packed YUV byte orders `0x20=VYUY/0x21=UYVY/0x22=YVYU/0x23=YUYV/0x24=YYUV/0x25=VUYY`, Ref802 OCSC limited-range Rec.709 output with `OUTDSWM`, and **confirmed on silicon that `>=16:1` prescaling horizontal offset `0x60` is `fetch_first * factor`. Ref802 erroneously multiplies by `factor^2`.**) | `Implemented` (`gk-tde-{core,2d,hwc,v4l2}.c` + `gk-tde-hwc.h` + `gk-tde-hwc-clip.h` integrated directly into the unified kernel source, including `>=16:1` prescaling `fetch_first * factor`, packed YUV `0x20..0x25` with even-pixel alignment across `>256px` `shift=1`, YUV OCSC output, `OUTCROP` stripe projection and `GKPL` v5 `<=14` layers of ping-pong multipass accumulation using premultiplied `0xff03` with background seeding for uncovered spans) | `Verified` (`tde-2d-hwc-v5-live-test.c` covers all 5 mode classes and regression across 256px seams) | `Verified` | `Verified` (Five groups passed. Six packed v5 inputs, four Rec.709 outputs, inner and outer clipping, 14-layer multipass and prescaling across seams matched. The 4096×512 to 256×32 comparison found zero differences in 8,192 pixels.) | The multipass test used the opt-in `GKPL` interface. | [TDE and GFX2D reference](display-hdmi-hdcp-tde-pq.md#tde-and-gfx2d), `src/linux/drivers/media/platform/hisilicon/gk-tde-core.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-2d.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-v4l2.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc.h` (archived acceptance records in `tde-2d-hwc-v5-live-test.c`, `17-tde-2d-hwc-v5.log`) |
| **#30** | **HWC AR+GB compression producer (`GKCM`) and VDP G0 compressed direct scanout consumer** (`0xf8c10000` -> `0xf8cc0000`) | `Verified` (**Limits of `0x8b80` decompression error monitoring.** Factory `DRV_GFBG_HAL_GFX_GetDeCmpStatus @ 0x5153b4` reads back `GK6323_GFX_DCMP_STATUS (0xf8cc8b80)` `BIT(2)\|BIT(5)` and writes it back as W1C for continuous steady-state monitoring. Unified `histb-vdp-drv.c` fully resets VDP hardware on each entry to AR+GB mode to clear `0x8b80`. Then `histb_vdp_ar_gb_latched()` samples `0x8b80 & (BIT(2)\|BIT(5))` once after 2 vblanks as the latch acceptance check. Steady-state per-frame vblank interrupts do not continually poll or W1C-clear `0x8b80`.) | `Implemented` (both the `gk-tde-{core,2d,hwc,v4l2}.c` + `gk-tde-hwc.h` `GKCM` producer and `histb-vdp-drv.c` + `histb-vdp-ar-gb.h` `diag_g0_ar_gb=1` consumer integrated directly into the unified kernel source) | `Verified` (896 chains, 302 simulations, 28,193 geometry cases, `check-hwc-g0-live` + `step16` at 3 resolutions with `WBC_DHD0` and Wave 2A retest of linear output after S3 from active compression) | `Verified` | `Verified` (Four GKCM layouts through 2560×1600 and six G0 checks passed with diagnostics enabled. At 720p60 and 1080p60, compressed and linear scanout yielded identical 1,382,400-byte writebacks. A 4K60 scaled transition completed without underflow or decompression error. At 4K60 the pre-S3 compressed frame, post-wake linear frame and re-enabled AR+GB frame each differed from the reference in 0 of 1,382,400 writeback bytes. Decompression errors, underflows and master errors stayed at zero. The test restored the console and disabled the diagnostic.) | This opt-in path has no standard DRM modifier. | [Installed release](#37-installed-display-and-gpu-modules), `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc.h`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-ar-gb.h`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-drv.c` (archived acceptance records in `hwc-compressed-driver.md`, `hwc-g0-consumer.md`, `26-step16-hdmi-vdp-g0-cec-audio.log`, `27-step17-s3-active-media-resume.log`) |

---

### Domain 4. Video codecs, imaging, post-processing and media SMMUs (`#31` – `#42`)

| ID | Factory mode or module (MMIO / SPI / clocks and resets) | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Missing implementation or tests, required fixtures and hardware boundaries | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#31** | **VDH decoding and prediction references** (H.264, HEVC 8-bit, VP8, VP9 8-bit, MPEG-2 frames and I/I, I/P, B/B field pairs, `0xf8c30000`, SPI 137, 149) | `Verified` (On GK6323V100C, `PUB+0x0c` bit 29 can write a correct linear intra picture, but inter prediction reads the wrong rows from a linear reference. Default reconstruction is tiled with HFBC when eligible. VPSS produces linear `NV12/NV21` CAPTURE buffers with a 64-byte aligned pitch. `force_linear=1` is limited to eligible stateless intra-only diagnostics. Stateful codecs (including AVS2) and H.264 MVC bypass the override. 1. **V4L2 stateless FIFO `CAPTURE` pipeline and `decode_gen` reference lookup.** `gk_vdec_find_ref_by_ts()` searches decoded buffers in every state including `ACTIVE`/`QUEUED` and uses monotonically increasing `decode_gen` to select the latest completed frame. It rejects a linear match as a prediction reference, causing preparation to fail with `-EINVAL`. This prevents a stale low-index frame from hiding a reused timestamp on seek or loop. Allocation pressure never evicts a valid reference surface. If no free slot or allocation is available, the request fails without invalidating live references. 2. **Transactional validation across 6 stateless decoders.** H.264/HEVC/VP9/VP8/MPEG-2/AVS commit `ctx->apc[]` and allocate the target surface only after validating all reference geometry, payloads, slices, tiles and channel buffers, so invalid requests preserve the live GOP. 3. **VP8 0-PTS lookup and state guard (`gk-vdec-vp8.c`).** `gk_vp8_resolve_ref()` handles `timestamp==0` through regular lookup for streams starting at PTS 0. Before keyframe state exists (`!ctx->vp8_have_state`), return `-EINVAL` for non-keyframes. `gk_vdec_vp8_reset_state()` clears `cap_vq` buffer validity. 4. **VP9 8-slot DPB, 4-bit `fs_id` and homogeneous GOPs.** `PUB+0x0c` global `linear_en`/`hfbc_en` requires matching reference layouts within a GOP. Reject mixed references and let `INTRA_ONLY` inherit the active GOP layout. Parse VP9 6.2/6.2.2 uncompressed header `refresh_frame_flags` (Profiles 0/2) to maintain `ctx->vp9_dpb[8]` and pin all 8 slots in `ctx->apc[]`. The 15 nonconflicting 4-bit `fs_id` values (`0..14`, `pic[1][19:8]`) prevent collisions for `<=32` CAPTURE buffers. If a client strips the uncompressed header (`uncompressed_header_size==0`), upstream Linux 6.18 `v4l2_ctrl_vp9_frame` lacks `refresh_frame_flags`. The driver falls back to protecting active `refs[0..2]` and deduplicating `<=14` buffers but cannot track 8-slot DPB refresh/eviction after `KEY_FRAME`.) | `Implemented` (`gk-vdec` clamps coded dimensions and filters stateless CAPTURE formats by HEVC SPS or VP9 frame bit depth. H.264 and HEVC retain the sequence for subsequent requests. H.264 can inherit first-slice picture controls on the same held buffer.) | `Verified` | `Verified` | `Verified` (All 13 textured prediction cases passed. Six MPEG-2 field tests ran six pictures each in both orders across three prediction modes. Peak absolute error was one code. The 13 queue and reference cases covered H.264 fields, orphan flush, STREAMOFF restart, 5,033 reader ioctls during concurrent decoding, seek, timestamp reuse and VP8 reference lookup at zero PTS. VP9 used 16 buffers over 20 pictures with no byte differences. Forced-linear VP8 accepted intra and rejected inter with zero CAPTURE bytes. Section 3.13 covers 280 matched live frames and six H.264 slice submissions.) | Higher bit depths and stateful field sequences are tracked separately in `#32`. | [Reference frame layout](media-vdec-vpss-dmx-crypto.md#reference-frame-layout), [2026-12-28 decoder gates](#33-cm311-5-live-regression-on-2026-12-28), [CAPTURE negotiation and drain](media-vdec-vpss-dmx-crypto.md#capture-negotiation-and-drain), [VDH reference](media-vdec-vpss-dmx-crypto.md#vdh-and-its-picture-dma-engine), `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-core.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-mem.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-hw.c` |
| **#32** | **VDH decoding — remaining implemented codecs, higher specifications and VC-1 hardware BPD subengine** (10-bit `P010`/`HT10`, H.264 MVC, MPEG-1/4, VC-1 Annex G/L + **BPD `0xf8c3a700` / SPI 139**, VP6/F/A, AVS/AVS2, 1080p/4K HFBC) | `Verified` (`gk-vdec-vc1.c` polls hardware BPD `0xf8c3a700` including `bpd_mmu_en` bit 21 without attaching SPI 139. AVS2 and H.264 MVC bypass `force_linear=1`. As in `#31`, prediction references must be tiled or eligible HFBC surfaces. With `hfbc=-1`, `gk_vdec_want_hfbc()` automatically enables HFBC for progressive H.264/HEVC/VP9/AVS2 when `dst_fmt` is `NV12/NV21`, VPSS is available, copy geometry meets VPSS detiling alignment/scaling limits and `ALIGN(w,64)×ALIGN(h,64) > 0x7e8fff` (i.e. `>= 4K`, matching factory `pdt_get_cmp_flag @ 0x0077350c`. Intermediate sizes such as `1440p` stay uncompressed at default `hfbc=-1`). `hfbc=1` bypasses only the area threshold. `P010`/`HT10` capture targets and MVC remain ineligible. VC-1 Annex L `MULTIRES`/`RESPIC` matches `ref802` `vc1_set_cur_pic_resolution @ 0xc0731588`. VDH/BPD/MDMA0 decode a macroblock-aligned downsampled grid. Output uses unpadded active sample bounds `act_w`/`act_h` for VPSS ZME or in-place CPU nearest-neighbor upscaling to the container display size. Annex G `DISPLAY_EXT` preserves the full coded macroblock grid, crops at output and supports draining on midstream display-size changes.) | `Implemented` (Explicit STOP and implicit EOS, including empty OUTPUT and VC-1 Annex G end markers, share one drain path. START and seek validate CAPTURE capacity after a resolution change. AVS2 reports paired `V4L2_FIELD_ALTERNATE` sequences and interlaced frame order. All `gk-vdec-*.c` files are built into the module. `gk-vdec-hw.c`/`gk-vdec-scd.c` mask and clear PXP/SCD/SMMU interrupts and drain them with `synchronize_irq()` before launch. Stateful decoders use `codec->lock` + `ctx->state_lock` to protect `S_FMT`/`G_SELECTION` formats and `job_ready()` scheduling state atomically. All 5 use `STREAMON(CAPTURE)` to latch `cap_*` / `capture_configured` and return actual display dimensions in `G_SELECTION(COMPOSE)`. `AVS2` delays committing the new `dpb->sequence` until DPB drain. Fixes cover MPEG-4/VC-1/VP6 `CORE+0x5e4..0x5ec`/`0x618` `field_gap` and `0x5f0..0x5f8=0`, MPEG-4/VP6 `0x580..0x5bc`/`0x61c` 2-bit base addresses (VC-1 stays `0`), AVS2 `off+8` end-LCU report checks, VC-1 Annex L `RESPIC` rejection of cross-resolution P/B and concealment references, `gk_vdec_present_frame_rect(..., scale=true)` active-bounds VPSS ZME/CPU nearest-neighbor upscaling (`gk_vdec_scale_plane_nearest()`), and Annex G `DISPLAY_EXT` full coded grid with midstream change drain/crop.) | `Verified` (the earlier 13-case matrix, plus higher-depth, field-order and drain tests) | `Verified` | `Partial` (**2026-12-28.** All 24 textured 256×256 AVS2 I/F frames matched across `force_linear=-1/0/1`, `hfbc=-1/1` and STOP or zero-byte EOS. All four HEVC/VP9 10-bit `HT10` enumerations returned the 29-byte description without warnings. AVS passed its textured pair. MPEG-1 errors were at most 2 within tolerance 3. MPEG-4 and VC-1 G/L patterns matched with both drains. An earlier 13/13 run covered hardware BPD and had no VDH, MDMA or VDH-SMMU errors. **2026-12-29.** The installed decoder passed 16/16 at defaults and 3/3 with `hfbc=1`. HEVC Main 10 and VP9 Profile 2 intra and predicted pictures matched both planes of `P010` and `HT10`. Automatic 4K HFBC covered HEVC and H.264. Forced 1080p HFBC also covered VP9. The suite exercised MVC, MPEG-1, MPEG-4 field layout, AVS, VP6/F/A, VC-1 Annex G/L BPD and EOS. VC-1 `RESPIC` used VPSS at width 256 and CPU scaling at 258. AVS2 covered a two-slice 256×240 LCU64 tail, a neutral-gray 10-bit I/P pair, TB/BT and alternate fields `TBBTTTB` with sequence `0,0,1,1,2,3,3`.) | Both planes of tiled ten-bit input use CPU detiling for exact `P010`. VPSS supports linear NV15 to P010 via CTS10 (`#36`). A direct tile read lost the low bits on all 92,160 affected samples. For display, V0 consumes native HT10. | [Reference frame layout](media-vdec-vpss-dmx-crypto.md#reference-frame-layout), [2026-12-28 decoder gates](#33-cm311-5-live-regression-on-2026-12-28), [CAPTURE negotiation and drain](media-vdec-vpss-dmx-crypto.md#capture-negotiation-and-drain), [VDH reference](media-vdec-vpss-dmx-crypto.md#vdh-and-its-picture-dma-engine), `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-core.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-stateful.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-mem.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-vc1.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-avs2.c` (archived acceptance records in `vdec-codecs-32a-live-test.c`, `vdec-codecs-32b-live-test.c`, `15-vdec-codecs-hfbc-bpd.log`) |
| **#33** | **VDEC MDMA0 hardware error concealment — tiled mode, HEVC tile mapping and H.264 MBAFF mapping** (`0xf8c3a600`, SPI 95) | `Verified` (Ref802 `0x6f9f1c` / `0x6dcec4` / `0x6afe68`) | `Implemented` (The MDMA0 low-plane tuple in words 8–10 is `stride_2b`, `offset_2b`, `y_bytes_2b`. Tile and MBAFF mappings come from the HEVC and H.264 backends.) | `Verified` (GCC/Clang differential reproduction, offline and on-board dual-vertical-tile HEVC and MBAFF/odd field height tests via `mdma-tile-mbaff-live-test.c`) | `Verified` | `Verified` (On `771fd7ba` all 12 eight-bit cases passed but both Main 10 repairs failed. Using the low-plane offset fixed the fault. All 14 cases passed with the installed decoder, including H.264 MBAFF. On both `P010` and `HT10`, 20/32 damaged-side blocks matched the anchor in the upper eight and lower two bits. Each missing-anchor control returned an error frame without launching MDMA0. Only these two controls logged the expected `-EINVAL`. Surrounding positive cases repaired the missing area and the next frame decoded normally.) | Missing reference data still produces `V4L2_BUF_FLAG_ERROR`. The decoder cannot reconstruct a missing anchor. | [Installed release](#37-installed-display-and-gpu-modules), [MDMA0 reference](media-vdec-vpss-dmx-crypto.md#mdma0), `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-mdma.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-h264.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-hevc.c` (archived acceptance records in `mdma-repair-hevc.md`, `mdma-repair-mbaff.md`, `14-vdec-mdma-tile-mbaff.log`) |
| **#34** | **VDEC MDMA0 hardware error concealment — linear mode (including verification of second window `0xf8c3a680`)** (stateless intra-only `force_linear=1` diagnostics, `0xf8c3a600`, SPI 95) | `Verified` (Disassembly confirmed the factory 802 message formats in both builds at `0x6afe68`/`0x6b01bc`/`0x6b03a4` and established that `0xf8c3a680` is the secure-world SPI 105 channel. Board tests established a GK6323V100C silicon erratum in the MDMA0 `d7 BIT(30)=1` write engine, a hardware displacement of `+64B/row + 256B bank XOR`.) | `Implemented` (`gk-vdec-mdma.c` uses MDMA0 with `BIT(30)=0` for tiled/HFBC output. Forced-linear HEVC places chroma after whole CTU rows of luma while preserving the active SPS height. When vertical padding is needed, an internal reconstruction surface supplies the visible crop. Linear concealment and copy run on the CPU by row or field. VDH rejects linear prediction references (`#31`). Unmapped DMA-BUFs return `-EOPNOTSUPP`.) | `Verified` (offline `bwrap` GCC+Clang UBSan regression passed, plus 9 board cases and measurements with coordinate stamps. FFmpeg independently decoded the three PCM fixtures (2,760 CTUs, 4,147,200 bytes) without a difference.) | `Verified` | `Verified` (Seven damaged 720p tiled cases passed. A standard CTU32 x265 stream had exposed 20,480 incorrect chroma bytes in forced-linear 720p. The installed decoder passed 143 frame checks across 11 geometries. These comprised 33 tiled NV21 pictures, 66 clean linear NV21/NV12 IDRs, 22 linear P pictures rejected with zero payload and 22 truncations with a valid prefix, `ERROR` and subsequent recovery. The independent PCM suite passed 11/11 checks. DT and interrupt inspection showed SPI 95 in use and no SPI 105 mapping.) | The exposed nonsecure repair channel operates on tiled frames. Linear prediction references remain disabled. The secure channel is excluded. | [Installed release](#37-installed-display-and-gpu-modules), [MDMA0 reference](media-vdec-vpss-dmx-crypto.md#mdma0), `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-mdma.c` (archived acceptance records in `mdma-linear-erratum.md`, `13-vdec-mdma-linear-erratum.log`) |
| **#35** | **VDEC SCD Annex-B hardware start-code scanner** (`0xf8c39c00`, SPI 104) | `Verified` (Board tests established all 4 remaining hardware contracts. 1. **SMMU routing.** Positive and negative tests confirm SCD is a bus master on `0xf8c3d000` (SPI 149). Non-1:1 page remapping `0x90000->in_dma` hit exactly and unmapped `0x80000` triggered `VDH SMMU fault=0x4 rd=0x80000`. 2. **Clocks/resets.** Shared `CRG+0x78`/`0xf8c3a004=0x2aaa` and an independent wrapper `0xf8c3a00c`/`0xf8c3a014` `BIT(0)` reset handshake (`ack_mask=0xf`). 3. **Register semantics.** Measurements identify `+0x44<<2` as the 64B-aligned wrapping write pointer, `+0x4c` as the exact byte write pointer and `+0x48` as the input consumption offset of the last start code. 4. Shared `hw_lock` serializes SCD with VDH/MDMA0/BPD. Mask, clear and synchronize `scd_irq` and `smmu_irq` before launch. After completion mask `GK_MMU_MASK (0x0020)`, read fault bits from unmasked raw interrupt register `GK_MMU_RAW (0x0024, SMMU_INTRAW_NS)` and clear via `GK_MMU_CLEAR (0x002c)`. The `scd_selftest` T5 page-table rewrite holds `gk_vdec_hw_get/put` and `hw_lock` exclusively throughout.) | `Implemented` (`gk-vdec-scd.c` implements SCD scanning, SPI 104 IRQ, PM suspend/resume, fault reset and the `scd_selftest` sysfs acceptance entry. `gk6323v100c.dtsi` configures the `scd` registers and SPI 104.) | `Verified` (host model reproduction, `gk-vdec` `scd_selftest` 7 hardware checks and post-fault-reset `#32A` VDH/VPSS regression) | `Verified` | `Verified` (All seven `scd_selftest` checks passed, including split carry, ring wrap, a non-identity mapping and recovery from the injected `0x80000` read fault. The wrapper reported `ack_mask=0xf`. The following P010 and H.264 concealment checks passed without another SMMU fault. Three concurrent rounds and one after rebind in `#44` each produced and recovered from one additional injected fault.) | The injected read targets a deliberately unmapped page. Real decoding resumed after reset. | `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-scd.c`, `src/linux/arch/arm64/boot/dts/goke/gk6323v100c.dtsi` (archived acceptance records in `20-vdec-scd.log`, `gk6323-scd-evidence.md`, `scd-lifecycle.md`) |
| **#36** | **Base VPSS post-processing pipeline and dedicated DMA constraints** (scaling, flipping, 2-node 90°/270° rotation, SNR 43 LUT, TNR 16 alpha LUT, DB, DM, LCHDR, packed YUV, **Solo RCHN/WCHN statistics channels and 160 KiB WSTT, progressive SD MCNR and 3D pixel-MAD `TNR` driven by WSTT MCNR noise statistics (`<=720` SD table / `>720` HD table), 4-node MCDI with 64px stripe overlap, per-instance `dei_st` motion rings, full SMMU `[1 MiB, 2 GiB)` addressing with a `<1 GiB` SMMU `TTBR` software limit and `media_smmu_mem` CMA binding**, `0xf8cb0000`, SPI 93) | `Verified` (All Solo DMA stride formulas, hardware limits and stripe parameters extracted. Board tests and disassembly established the following. 1. `WCHN_OUT0 BIT(26)` (`CTS10`) writes native 16-bit LE `P010` directly (linear 10-bit input via the kernel interface). `RCHN_CF TYPE=1 (TILE)` ignores the `0x50d4/0x50dc` low 2-bit plane and reads only the upper 8 bits. 2. `SNR` hardware is SD-only `<=720×576` (HD line-buffer wrap matches factory `g_pq_soft_reg`). 3. Packed 4:2:2 requires `RCH_TYPE=2 (PACKAGE)` + `RCH_FORMAT=SP422` + `RCH_ORDER[11:8]` `0=UYVY/1=VYUY/2=YUYV/3=YVYU`. V4L2 M2M accepts all four on GK6323. 4. `stock` `pq_mng_update_mcnrcfg @ 0x45db78` applies reverse-triplet weights to `wstt[0x2500..0x2518]` using `c[6]+2c[5]+3c[4]` / (for `>=1920` use `c[2]+2c[1]+3c[0]`, for `<1920` use `3(c[1]+c[0])`). `pq_mng_dbcalc_config_cfg @ 0x462bc4` interprets `wstt[0x2200][6:0]` as raw horizontal block period `hy_size` (`4..63` px, `<=3` disables `0x2100[3]`, `0x2110=(hy_size+7)>>3`, `0x2108[12:8]=0x02`). 5. **Progressive NR, static DEI/DM defaults and LCHDR hardware limits.** For progressive streams the unified driver enables `VPSS_CTRL BIT(18)` pixel-MAD 3D `TNR` (selecting SD/HD tables by `width<=720` and consuming WSTT MCNR statistics). For progressive SD (`128..720` pixels wide, up to 576 lines), the second and later TNR pictures also use `BIT(2)` and `BIT(11)` with a three-slot RGMV/PRJH/PRJV history. The motion thresholds come from the DEI parameter table without enabling field processing. Signed t−1 region vectors select the temporal gain for SD TNR. Combined TNR and SNR use a gain of 28. DEI uses the 84-word factory static defaults without `pq_hal_set_soft_reg @ 0x44dd44` per-frame software register feedback. DM uses static edge/gradient thresholds `0x21ac..0x21dc` without `pq_hal_set_dmapi_reg @ 0x4653a4` WSTT histogram feedback. Only when `mcnr_valid=true` does MCNR `noise_level` adjust `0x2190[15:8]`/`0x2194[2:0]` (standalone SNR keeps the `0x2190[15:8]=0x12` factory default). Retail `g_pf_pq_hal_get_lchdr_path_cfg` at `0x0164d488` has eight transfer conversions, two identity HDR entries, an SDR matrix selector and one unsupported SLF to HLG entry. The driver supports all eight conversions and both SDR chroma matrices. 6. The GK6323 hardware `TTBR` register is 31-bit `[30:0]` (`<2 GiB`). `histb-media-smmu.c` retains a `<1 GiB` software limit and uses `of_reserved_mem_device_init` to bind `media_smmu_mem`. VPSS data can access the full `[1 MiB, 2 GiB)` DRAM range through the SMMU. **Alignment policies differ.** Direct kernel linear `histb_vpss_gk6323_process()` and 4-field MA-DEI `histb_vpss_gk6323_dei_owned()` support `16 B` alignment (`64 B` for tiled input and packed 10-bit output). GK6323 V4L2 M2M `histb_vpss_m2m_buf_prepare()` and 4-stripe MCDI `histb_vpss_gk6323_mcdi_run()` / `histb_vpss_mcdi_process_job()` both require `64 B` DMA/stride alignment.) | `Implemented` (`histb-vpss-{core,tables,gk6323,gk6323-pq,gk6323-lchdr,mcdi,m2m}.c` corrects `RCH_TYPE=PACKAGE` + `RCH_ORDER` and supports linear 10-bit direct writes via `WCH_CTS10` in the kernel interface. GK6323 adds the linear NV15 to P010 pair for equal-size progressive frames. HT10 retains the exact CPU route to P010 and has a separate V0 display path. Also enforces `SNR <=720×576`, matches factory reverse-triplet MCNR noise estimation and raw `hy_size` DB grid period, keeps the factory DM `0x2190[15:8]=0x12` default for standalone SNR, provides independent `ctx->dei_st` per V4L2 instance and direct-kernel continuity checks, reuses 1:1 SMMU mappings for subpage DMABUFs with direct kernel 16B/64B and V4L2/MCDI 64B alignment, rolls back `histb_vpss_suspend()` failures via `quiescing`/`v4l2_m2m_resume()` and shares the CMA assignment through `histb_media_rmem_get()`/`histb_media_rmem_put()`. Both removal and shutdown use `histb_vpss_quiesce()`. CAPTURE advertises colorspace and transfer-function conversion. `V4L2_PIX_FMT_FLAG_SET_CSC` selects supported progressive LCHDR conversions. VHD0 ZME output is limited to 2048 pixels. The limit does not apply to 1:1 paths that bypass ZME.) | `Verified` (`vpss-36-37-live-test.c` covers all 8 pipeline/PQ/boundary cases plus `vdec-codecs-32a-live-test.c` regression. The host mock in `tests/vpss_mock.c` also checks the GK6323 ZME guard. `tests/vpss_motion.c` checks the progressive slot cycle and limits.) | `Verified` | `Verified` (ZME used to wrap above 2048 pixels. All 12 pipeline checks and 11 width and format regressions passed after the fix. These included rotation, PQ, four-strip 1080i MCDI and concurrent contexts. ZME accepted 2048 and rejected 2052, 2560 and 3840. Vertical scaling at 2052 and wide LCHDR with or without cropping returned `-EINVAL`. Unscaled widths 2052 and 3840 and a 3072×2048 crop passed. Both NV12 queue orders and HT10 to NV12/NV21 at 4K had zero differences across 8,294,400 luma and 4,147,200 chroma bytes per frame. Linear NV15 to P010 passed at 324×194, 1080p and 4K. VYUY matched NV16 and NV61 with no byte differences. Both LCHDR ranges matched all 52 reference outputs. Correcting Cr/Cb order before the matrix reduced peak chroma disagreement from 49 to one. Another 48 order and bypass checks passed. 169 progressive frames completed in 195 hardware passes. Alternate contexts reproduced standalone hashes. The region vectors varied with motion only after loading the DEI parameters. Four shapes outside the MCNR gate retained all 52 control hashes in the paired run. The [SD gain update](pq-hardware-atlas.md#progressive-sd-gain) completed 450 pictures in 572 hardware passes. Luma error decreased on 18 independent sequences and stayed zero on two.) | The 2048 limit applies when VHD0 ZME is active. HT10 to P010 remains outside the 8-bit hardware path. | [Installed release](#37-installed-display-and-gpu-modules), `src/linux/drivers/media/platform/hisilicon/histb-vpss-core.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-tables.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-gk6323.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-mcdi.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-m2m.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss.h`, [VPSS in the PQ atlas](pq-hardware-atlas.md#5-vpss-0xf8cb0000-pq-hardware-register-atlas) (archived acceptance records in `vpss-36-37-live-test.c`, `18-vpss-pq-p010-ifmd.log`) |
| **#37** | **VPSS IFMD film mode detection and deinterlacing scheduling** (`0xf8cb0000` node `0x10d4..0x1104`, WBC `0x2300/0x2344..0x2378`) | `Verified` (4,958 decisions, 1,200 five-record schedules and 475 command chains match the factory. Factory `pq_mng_ifmd_dect @ 0xa045a200`, **before** submitting field `t`, consumes field `t-1` WSTT and field `t` parity to compute and write field `t` control word `0x1000`.) | `Implemented` (IFMD programs `dir_mch`, `die_out_sel` and `edge_smooth` before submission using target parity and committed WSTT statistics from the preceding field. CAPTURE advances the shadow decision once. The padded NX2 slot contributes no statistics or history advancement. REPLAY reuses that decision with a real same-parity successor. HISTORY processes the other field of the previous picture. The GK6323 ratio is `0x20` in bits 15–8 and bit 20 follows the 2:2 decision. Statistics aggregate across one to four strips.) | `Verified` (offline model and `vpss-36-37-live-test.c` SD `720×480i/576i` and HD `1920×1080i` 3:2/2:2 cadence sequences, comparing `ifmd_active=0` with `1`. `tests/test_vpss.py` exercises the field scheduler, 2:2 and 3:2 lock and REPLAY reuse with synthetic writeback in both field orders.) | `Verified` | `Verified` (The baseline repeated CUR as NX2 and missed 3:2 lock. With distinct same-parity history and a `0x20` ratio, the installed driver passed the 20 pipeline and image checks with `#36` and the 28 extended checks. The trace covered 18 streams in both field orders. All 2,070 passes for 708 CAPTURE frames used the candidate value. Each of 672 replays preserved the original decision. No video control acquired film lock.) | See [follow-up measurements](#follow-up-tests-on-the-board) for the earlier ratio comparison, field numbers and scores. | [Installed release](#37-installed-display-and-gpu-modules), `src/linux/drivers/media/platform/hisilicon/histb-vpss-core.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-gk6323.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-mcdi.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-m2m.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-ifmd-shadow.h`, [VPSS fields](vpss-fields.tsv) (archived acceptance records in `18-vpss-pq-p010-ifmd.log`) |
| **#38** | **JPGD hardware JPEG decoding** (`0xf8c40000`, SPI 97, SOF0/SOF1, `NV21/NV61/GREY/NV42` + `GK4V` 4:2:2V × 4 scales) | `Partial` (Standard and `GK4V` output verified. Board tests confirm the luma accumulator at `0x114/0x118`. The low-delay path writes two 16-byte line records for unscaled native output.) | `Implemented` (`histb-jpgd.c` includes `SOF1`, autosuspend, `diag_422v=1` and `CAPTURE` `io_modes=VB2_MMAP` with export-only `EXPBUF` zero-copy. In `.buf_init`, hold `q->lock` to pre-export `cap->dbuf`. In `.buf_cleanup`, release synchronously with `__fput_sync()` to prevent transient double CMA usage on in-place `VIDIOC_REQBUFS(N)`. The `.num_users` wrapper discounts the internal reference to preserve `V4L2_BUF_FLAG_MAPPED` semantics and eliminate the `sgt_base` race. `launch_lock` serializes `power_on` and `runtime_suspend` `synchronize_irq()` protects resume.) | `Verified` (32 standard and 8 `GK4V` cases plus SOF0-420/400 NV21/GREY, scaling and negative regression tests) | `Verified` | `Partial` (The JPEG matrix passed 32/32 subsampling and scale checks, 14/14 small, odd, SOF1, restart and output-format cases, and 9/9 opt-in GK4V checks. The IDCT comparison measured zero error on the reference pattern. Five ordinary invalid streams or layouts and one invalid GK4V request failed cleanly. Runtime PM, 55 allocation cycles and 60 DMA-BUF frames completed. A temporary diagnostic matched the hardware luma sum to both the captured Y plane and independent decoding in four cases, including a carry at 7680×4320. The installed module returned exactly 11 luma events for 12 queued pictures with one truncated input. CAPTURE indices, sequence numbers and sums matched.) | User event tests covered both handles, native line notifications, invalid input and luma sums over complete scaled MCUs up through bit 33. Native vertical 4:2:2 still uses its diagnostic format. | [32-case JPGD contract](jpgd-png-venc-v500.md#314-gk6323-downscale-programming-and-buffer-contract), `src/linux/drivers/media/platform/hisilicon/histb-jpgd.c`, `src/linux/drivers/media/platform/hisilicon/histb-jpgd-jpeg.h` (archived acceptance records in `22-jpgd-png-multicipher.log`, `jpgd-422v-evidence.md`) |
| **#39** | **PNG hardware decoding** (`0xf8c70000`, SPI 96, 66 non-indexed combinations, indexed 1/2/4/8-bit in all 11 output formats, `tRNS` + `PACKSWAP` and 16-to-8/interlace limits) | `Verified` (**Hardware confirmed RGB `tRNS` `0x78` `trns_red_low=true`.** `tRNS=(255,0,0)` sets red to `alpha=0` and green to `alpha=255` exactly.) | `Implemented` (`histb-png-{core,v4l2}.c` completes all 11 indexed capture formats `RGBA32/ABGR32/ARGB32/BGRA32/RGB24/BGR24/ARGB444/XRGB444/ARGB555/XRGB555/RGB565`. `CAPTURE` always uses `io_modes=VB2_MMAP` with zero-copy export via `VIDIOC_EXPBUF`. In `.buf_init`, hold `q->lock` to pre-export `cap->dbuf`. In `.buf_cleanup`, release synchronously with `__fput_sync()` to prevent transient double CMA use on in-place `VIDIOC_REQBUFS(N)`. The `.num_users` wrapper discounts the internal reference, preserving `V4L2_BUF_FLAG_MAPPED` semantics and eliminating the race between `png_work` and `VIDIOC_EXPBUF` over `sgt_base`. Before `PNG_START`, take a reference to `active_capture` `dma_buf` and manage all `segment`/`dictionary`/`filter`/`indices` buffers manually via `dma_alloc_coherent`. After a `PNG_RESET_BUSY` timeout, quarantine all physical DMA buffers until reset is confirmed or the system reboots. TDE expands each indexed band into the final target. The 4096 limit applies to a tile. Both paths accept 8191 pixels per axis, subject to available memory.) | `Verified` (RGB `tRNS`, 16->8, Adam7 rejection recovery, hardware cross-check of 11/11 indexed formats and 1080p/4K >256 KiB multisegment IDAT) | `Verified` | `Verified` (All 66 non-indexed and 44 indexed combinations passed, including RGB `tRNS` ordering and palette changes. Adam7 was rejected and the queue recovered. Two 1080p images used 32 and 24 DMA segments and matched all 4,147,200 pixels. Buffer checks covered 55 allocations and 60 DMA-BUF frames. Three 3840×2160 images (RGBA8, RGB8 with `tRNS` and RGBA16) and one 4096×2160 RGBA8 image used 95–254 segments. All 33,730,560 pixels matched and every 64 KiB guard remained intact. The subsequent 51-image indexed matrix and boundary tests passed with all guards intact.) | Separate 8191-wide and 8191-high images passed. The largest two-axis tiled example was 5101×953. CAPTURE uses MMAP with DMA-BUF export. | [indexed PNG contract](indexed-png.md), [PNG audit](jpgd-png-venc-v500.md), `src/linux/drivers/media/platform/hisilicon/histb-png-core.c`, `src/linux/drivers/media/platform/hisilicon/histb-png-v4l2.c`, `src/linux/drivers/media/platform/hisilicon/histb-vb2-isolated.h` (archived acceptance records in `22-jpgd-png-multicipher.log`) |
| **#40** | **VENC V500 hardware encoding basics** (`0xf8c80000`, SPI 101. H.264/HEVC packed/planar inputs, row slices, high resolution, low-latency slice interrupts, eight regions of interest, cyclic intra refresh and HEVC B pictures) | `Verified` (1. **V500 control scope.** The Ref802 path uses I/P references. On GK6323 regions occupy `image[0x40..0x52]` and refresh uses `image[0x91..0x92]`. Both codecs count 16×16 blocks for ROI. Refresh uses 16×16 H.264 macroblocks or 32×32 HEVC coding tree units. 2. **Row slicing (4 slots `MAX_MB`)** is supported. 3. GK6323 generated separate slice interrupts with `VCPI_MODE[5]` and `INT_MASK[1]` set. Completed V4L2 sources keep producer tunnel polling off.) | `Implemented` (`histb-venc-core.c` / `histb-venc-v500.c` / `histb-venc-v500-syntax.c`. `gk6323-v500` supports H.264/HEVC, NV12M/NV21M/NV12/NV21/YUYV/UYVY/YVYU/YUV420/YVU420/VYUY, 4-slot row slicing, 5 P0/P1 fixes, `v4l2_dev.release` reference-counted unbind to prevent use-after-free and `runtime_resume`/`runtime_suspend` `launch_lock`+`synchronize_irq()` serialization. HEVC VPS and SPS signal Main tier level 5.1 through 40,000,000 bit/s and 5.2 above that rate. The GK6323 backend registers `V4L2_CID_HISTB_VENC_ROI_REGIONS`, cyclic refresh by period and an H.264 macroblock count. `V4L2_CID_HISTB_VENC_SLICE_OUTPUT` opts into one CAPTURE buffer per row slice. Whole-frame delivery retains same-picture retries. `V4L2_CID_MPEG_VIDEO_B_FRAMES=1` enables one HEVC B between anchors. The CPU averages both tiled anchors for zero-motion bidirectional prediction. V500 performs the encode.) | `Verified` (`venc-40-41-live-test.c` covers 720p/1080p, 4-slot row slicing, packed/planar inputs, fixed QP=0 overflow reset recovery, control bounds and hardware VDEC loopback decoding. `tests/venc_stream.c` checks split limits, ROI geometry and packing, refresh coverage and retries.) | `Verified` | `Partial` (The shared 12-group V500 suite returned 239/239 frames through hardware decode. Nine input formats produced matching Annex-B bytes. A later trial appended VYUY and matched three NV12 frames per codec byte for byte. A later counter check against independent decoding matched 87/87 H.264 frames. Shared NV12M import, four-slice 720p output, 1080p active crop, concurrent contexts, abrupt close and runtime PM passed. Both codecs returned 128 slices for 40 pictures in eight configurations. All 40 first slices were dequeued before OUTPUT and all 40 reassembled pictures decoded. CAPTURE cancellation, restart, four imported destinations and two original frame-mode retries passed. Eight signed ROI offsets matched independent decode wherever a delta was coded. Eleven cyclic refresh cases matched all 44,880 block locations across 70 pictures. With reordering, software decoding matched V500 reconstruction and VDH output for 77 frames. Of 27 B pictures, 23 used both references. All 101,769 inter units in the B pictures used adjacent POCs. A follow-up moved cyclic refresh to the P picture index. Four P pictures now cover 240 of 240 units. A seven-picture period and forced IDR also passed. VDH and software decoding matched all 41 follow-up pictures.) | [B-picture tests](jpgd-png-venc-v500.md#337-gk6323-v500-b-picture-tests) support HEVC zero-motion merge with whole-picture delivery. Fast pans can cost more bits and time. H.264 inter B timed out. Register readback places cyclic refresh at `0x65c/0x660`. Independent bidirectional motion search remains unverified. | [VENC regions and refresh](jpgd-png-venc-v500.md#336-gk6323-v500-regions-and-refresh), [VENC inputs and board results](jpgd-png-venc-v500.md#334-gk6323-v500-packed-and-planar-input), `src/linux/drivers/media/platform/hisilicon/histb-venc-stream.c`, `src/linux/drivers/media/platform/hisilicon/histb-venc-bframe.c`, `src/linux/Documentation/userspace-api/media/drivers/histb-venc.rst`, `src/linux/drivers/media/platform/hisilicon/histb-venc-v500.c`, `src/linux/drivers/media/platform/hisilicon/histb-venc-v500-syntax.c` (archived acceptance records in `venc-40-41-live-test.c`, `19-venc-v500-avbr.log`) |
| **#41** | **VENC V500 AVBR / CBR rate control and same-frame hardware resubmission** (`0xf8c80000` 44-word hardware report, state machine, active rate control and hardware retries of the same frame) | `Verified` (The rate-control tables, 4,608 same-frame lifecycles and the on-board `status=0x5` (`BIT(0)+BIT(2)`) overflow report contract match Ref802.) | `Implemented` (`histb-venc-core.c` + `histb-venc-avbr-policy.c` + `histb-venc-avbr-model.h` defaults to `avbr_active=true` (`0644`), runs Ref802 AVBR in `VBR` mode and programs `start_qp/target_bits/min_qp/max_qp/config.rc.avbr=1`. When the IRQ thread detects `buffer_full`/`bits_overflow`, reset V500 while balancing the `irq_enabled` reference count and use `histb_venc_avbr_retry_open()` for in-place same-frame resubmission. Runtime `CBR <-> VBR` switching automatically clears RC/AVBR history and forces the next frame to IDR. When `CAPTURE` is busy, reject out-of-bounds `s_fmt(OUTPUT)`/`s_selection`. **Rate control.** 1. `V4L2_MPEG_VIDEO_BITRATE_MODE_CBR` uses the shared GOP budget and V500 same-frame retry for overflow or an oversized initial attempt. H.264 counts Intra16x16 at `0x3ae4` on GK6323. Only the accepted bitstream advances rate history. 2. Active AVBR always honors the current V4L2 `MIN_QP`/`MAX_QP` controls for H.264 and HEVC. They default to `10..51` on open and accept `0 <= min <= max <= 51`. Linux uses the historical Ref802 window (`20/24/26..48`) only if userspace selects those bounds through V4L2. Changes take effect before `open_set_qp()` and `open_set_target()` without disrupting mid-GOP history or same-frame retries. For HEVC I-frames, the model adds two to each raw bound (up to 53), then `picture_qp()` removes the bias and clamps to the active range, including on retries. 3. As with the Ref802 `venc_drv_efl_rc_attr_init` integer frame-rate input, active AVBR uses `DIV_ROUND_CLOSEST(fps_num, fps_den)` to budget target bits at integer `1..60 fps`. Only H.264 SPS/VUI retains the exact fractional rate. HEVC VPS/SPS omit `timing_info`/VUI as in Ref802. Rounding skews budgets at low fractional rates. 4. Active AVBR uses 64-bit intermediates for bitrate scaling, GOP and frame budgets, feedback and overflow retries. Scaled GOP and target bit counts saturate when narrowed to 32 bits. V500 saturates the target per H.264 macroblock or HEVC CTU at 20 bits (`0xfffff`) and the per-row target at 25 bits (`0x1ffffff`). Up to three retries use multipliers `3/4/5` and a 64-bit threshold update `(88ULL * threshold) >> 6`, removing the old `U32_MAX / 88` cutoff. A stalled threshold or unchanged QP still stops recoding.) | `Verified` (offline UBSan `avbr-retry-allowance-check.py` passed 2,048 frames. On-board `venc-40-41-live-test.c` covered static and moving scenes at 720p/1080p, real H.264/HEVC same-frame retries, runtime switching and PSNR checks through VDEC hardware loopback.) | `Verified` | `Verified` (The 12 groups in `#40` issued 401 jobs with three hardware retries and one deliberate fixed-QP overflow. They covered AVBR at 720p and 1080p, live QP limits, fractional timing, 64-bit budgets and `VBR→CBR→VBR` changes. Three GOPs averaged 1,897.1 kbit/s against a 2,000 kbit/s target. H.264 retried once (QP 14→20) and HEVC twice (5→11→18). An IDR restored output after the fixed-QP overflow.) | Later CBR trials on both codecs covered a 75-frame moving scene, I and P overshoot, four-slice P retries and full-range noise. HEVC recovered from three successive full-buffer interrupts. See [host checks](../../../../tests/test_venc.py). | [VENC AVBR audit](jpgd-png-venc-v500.md#333-bugs--parity-gaps-in-histb-venc-), `src/linux/drivers/media/platform/hisilicon/histb-venc-avbr-policy.c`, `src/linux/drivers/media/platform/hisilicon/histb-venc-avbr-model.h`, `src/linux/drivers/media/platform/hisilicon/histb-venc-rc.c` (archived acceptance records in `venc-40-41-live-test.c`, `19-venc-v500-avbr.log`) |
| **#42** | **Hardware SMMUs for 7 media engines and Multicipher (page-table translation, physical bypass, fault interrupts and S3 recovery)** (**`VDEC 0xf8c3d000` SPI 149**, `VPSS 0xf8cbf000`, `VENC 0xf8c8f000`, `VDP 0xf8cce000`, `TDE 0xf8c1f000`, `JPGD 0xf8c4f000`, `PNG 0xf8c7f000` and `Multicipher 0xf9a00440/0x810`) | `Verified` (Confirmed all 7 HiSTB SMMU v2 bases, the requirement to allocate the entire **`SZ_4M` (`1,048,576` PTEs covering `[0, 4 GiB)`)** for the unbounded 32-bit 1-level flat page table, 31-bit `[30:0]` (`<2 GiB`) hardware `TTBR`/`ERR` width, `SCR(0x1->0x30008, ptw_pf=3)`, VDP dual secure `+0xe2f0/+0xe2f4` and nonsecure `+0xe304/+0xe308` fault sinks, VPSS `RCH_BYPASS/WCH_BYPASS` and `VPSS SMMU = 0xf8cbf000`. **Factory and unified Linux SMMU design trade-offs.** Factory `stock` uses `gk_iommu` (`0xa06570a8`) to allocate a single shared `SZ_4M` page table (`drv_smmu_get_page_table_addr` `0xa041b110`) and enables SMMU translation on all 7 media engines plus Multicipher to support direct noncontiguous scatter-gather (SG) page DMA in `[0, 2 GiB)`. Unified Linux enables SMMU translation only for **`VDEC`** (private static **`SZ_4M`** `[1 MiB, 2 GiB)` 1:1 page table, `SCR=0x30008`) and **`VPSS`** (`histb-media-smmu.c` **`SZ_4M`** `[1 MiB, 2 GiB)` 1:1 page table plus `[2 GiB, 0xfff00000)` dynamic pool and `tlb_gen` invalidation on dynamic unmap/wraparound reset, `SCR=0x30008`). **`VENC` (`+0xf000=0x30001`, `+0xf010/+0xf020=0xf`), `VDP` (`+0xe000=0x1`), `TDE` (`+0xf000=0x1`, `+0xf020/+0xf02c=0xf`), `JPGD` (`+0xf000=0x1`, `+0xf020/+0xf02c=0xf`), `PNG` (`+0xf000=0x1`, `PNG_BYPASS=0x3f`) and `Multicipher` (no HiSTB SMMU v2 `+0xf000` wrapper, channel-level `+0x410/+0x414/+0x810` `IN/OUT_SMMU_EN=0` cleared)** use physical bypass with contiguous CMA and a `<2 GiB` physical DMA guard.) | `Implemented` (`VDEC` dedicated `SZ_4M` 1:1 SMMU page table with `0x30008`. `VPSS` `histb-media-smmu.c` `SZ_4M` page table with `<1 GiB` `DMA_BIT_MASK(30)` fallback and `tlb_gen` TLB synchronization. All 6 bypass blocks explicitly set hardware bypass (all `VENC/JPGD/PNG` devices and `VDP` `V0/V1/G0_AR_GB_DIAG` also check `!device_iommu_mapped`) and enforce overflow-safe `<2 GiB` physical bounds. Self-test module `smmu-42-live-test.c`.) | `Verified` (7/7 media SMMUs passed independent on-board SMMU self-tests. Each of 6 non-display engines verified translation, unmapped `0x80000` injected fault readback and reset recovery. VDEC/TDE/VPSS, 3 engines, hit exact non-1:1 IOVA `0x90000` remapped DMA targets. VDP `0xf8cce000` received a read-only bypass audit. Temporary instrumented modules also tested non-identity reads on JPGD, PNG and the VENC luma input.) | `Verified` | `Partial` (All six non-display engines reported the deliberate unmapped read at `0x80000`. TDE, VPSS and SCD demonstrated non-identity remaps. VPSS completed DMA to a dynamic `0x80000000` IOVA. After unmap and TLB synchronization the next access faulted at that IOVA. A later VDP probe verified non-identity G0 remaps and the unmapped read fault, then restored bypass. In separate RAM-only tests, JPGD at `0x80042000`, PNG at `0x80000000` and the 4 MiB VENC luma mapping at `0x80d4e000` recorded 110/110, 221/295 and 404/404 submissions/interrupts with zero mapping errors. VENC passed 12 groups and the decoder returned all 239 frames. The installed modules were restored. A VENC probe translated source, reconstruction and stream buffers. H.264 and HEVC each completed an IDR and a P frame without a reset between frames. All 98,304 decoded bytes matched the detiled reconstructions. A two-page test wrote only to the buffer named by the physical command page. Reading the command register before START resolved the polling probe's invalid second-frame metadata.) | The high-IOVA command test returned `0x40`. A later IDR test returned `0x8` with SMMU read fault `0x4` at `0xffff0000` and no stream. Production bypass policy is unchanged. | [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Installed release](#37-installed-display-and-gpu-modules), `src/linux/drivers/media/platform/hisilicon/histb-media-smmu.c`, [VPSS/VDEC SMMU audit](media-vdec-vpss-dmx-crypto.md#vdh-and-its-picture-dma-engine), [PNG/JPGD/VENC SMMU](jpgd-png-venc-v500.md) (archived acceptance records in `21-media-smmu-7engines.log`, `smmu-42-live-test.c`) |

---

### Domain 5. Cross-domain hardware scheduling, concurrent arbitration and power lifecycle (`#43` – `#46`)

| ID | Cross-domain scheduling, arbitration or lifecycle contract | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Missing implementation or tests, required fixtures and hardware boundaries | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#43** | **TDE and HWC arbitration and mode switching on one silicon block** (shared `0xf8c10000` / SPI 91, concurrent submissions with `LIST_CTRL` `0x03006466` for ordinary TDE and `0x0300647f` for HWC, reset write `0xffffffff` then wait for `==0` for 10ms, job timeouts and `aborting` drain) | `Verified` (Shared hardware locking and list-mode switching established. **Factory and unified Linux arbitration, clocks and timeouts.** Factory `stock` arbitrates via `drv_tde_{lock,unlock,get,set}_working_flag`, pins SPI 91 `IRQF_SHARED` to CPU1, enables both clocks before a batch with `tde_hal_ctl_is_idle_safely` + `tde_hal_set_clock(1)` and after the batch uses `tde_hal_set_clock(0)` to reset/gate only the core `CRG+0x94`, leaving SMMU `CRG+0x330` enabled. Its wait limit is 20s and `tde_osr_isr` resets in hard IRQ context. Unified `gk-tde-{core,2d,hwc,v4l2}.c` serializes via `hw_lock`, enables interrupts per job with `IRQF_NO_AUTOEN`, uses a 500 ms per-pass timeout with reset recovery in process context, and gates both core and SMMU clocks on 500 ms runtime autosuspend/S3 only after reset confirms idle. Concurrent testing established the `GKCM` compressor 2-beat AXI burst contract. When the row header indicates 16B valid, beat 2 `[16..31]` contains residual idle-bus don't-care bytes. The valid 16B and every header byte remain 100% exact under full 8-engine load.) | `Implemented` (`gk-tde-{core,2d,hwc,v4l2}.c` takes runtime PM before `hw_lock` to serialize ordinary and HWC queues. The submitter initializes the engine after clocks resume. Imported DMA-BUF attachments and mappings remain pinned until a confirmed stop. `tde_execute()` waits synchronously `500 ms` per pass for completion or hard-resets and drains on timeout. `tde_reset()` sets `hw_state` (`TDE_HW_DMA_STUCK` / `TDE_HW_UNINIT`) before asserting reset so failed `tde_suspend()` cannot leave stale hard-reset state. In `.buf_init`, hold `q->lock` to pre-export the MMAP quarantine `dma_buf`. In `.buf_cleanup`, release synchronously with `__fput_sync()` to prevent transient double CMA use on in-place `VIDIOC_REQBUFS(N)`. The `.num_users` wrapper discounts internal references to preserve `V4L2_BUF_FLAG_MAPPED` semantics and eliminate the race with `VIDIOC_EXPBUF`.) | `Verified` (archived 600-job run and 400-job threaded run, five termination and recovery cycles, runtime suspend and wake) | `Verified` | `Verified` (Four threads completed 400 mixed TDE/HWC jobs in 1.217 s with 400 interrupts. All five mid-job kills allowed immediate correct GK2D work. Maximum reap time was 2.71 ms. Autosuspend and resume passed. The 31-group TDE/HWC phase paired all 574 CMA allocations by PFN and size, totaling 96,508 pages. The six G0 groups ran separately.) | The allocator trace covers the first phase. See `#30` for the display checks. | [proof of a shared block](hwc-adsp-mali-catchall-census.md#11-definitive-proof-single-silicon-block-shared-by-tde-and-gfx2dhwc), `src/linux/drivers/media/platform/hisilicon/gk-tde-core.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-2d.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-hwc.c`, `src/linux/drivers/media/platform/hisilicon/gk-tde-v4l2.c` (archived acceptance records in `cross-block-43-46-live-test.c`, `25-cross-block-scheduling.log`) |
| **#44** | **VDEC subengine coordination and direct `VDEC <-> VPSS` kernel scheduling** (`VDH/PXP` + `BPD 0xf8c3a700` + `MDMA0 0xf8c3a600` + `SCD 0xf8c39c00` + `SMMU 0xf8c3d000` share `CRG+0x78`/`0xf8c3a004`. `gk-vdec` calls VPSS directly in the kernel via `histb_vpss_get`/`histb_vpss_detile` for hardware detiling, cropping, HFBC decompression and VC-1 Annex L `RESPIC` ZME upscaling.) | `Verified` (Board tests confirmed VDH+MDMA0+BPD+SCD share `hw_lock`, clocks, reset and SMMU `0xf8c3d000`, plus cross-module lock contention with `histb_vpss_detile` and the 16B-aligned direct transfer contract. `gk_vdec_present_frame_rect()` supports ordinary 1:1 detiling/cropping/HFBC decompression (`input_crop_top_left=true`) and VC-1 Annex L `RESPIC` hardware ZME upscaling (`input_crop_top_left=false`, VPSS scales the unpadded active sample bounds `act_w×act_h -> disp_w×disp_h`). If dimensions violate VPSS `(iw\|ow)&3==0` / `(ih\|oh)&1==0` alignment or VPSS is unavailable, fall back to CPU detiling and backward in-place nearest-neighbor scaling via `gk_vdec_scale_plane_nearest()`. `gk-vdec` does not enable `pm_runtime_enable()`. The `histb_vpss_get()` device link with `DL_FLAG_PM_RUNTIME` supplies `dpm_list` S3 suspend/resume ordering and wake at probe. Each direct `histb_vpss_detile()` call explicitly manages VPSS runtime power through `pm_runtime_resume_and_get()`/`pm_runtime_put_autosuspend()`.) | `Implemented` (`gk-vdec` + `gk-vdec-scd.c` + `histb-vpss` with matching symbol versions) | `Verified` (`cross-block-43-46-live-test.c` covers `44.1` 4-way contention and `44.2` corrupt streams and `SIGKILL` isolation between sibling instances. Further checks covered three DMA-BUF chains, unbind with live file descriptors and mappings, and new jobs after rebind.) | `Verified` | `Verified` (All four groups passed. Concurrent 4K HFBC, another H.264 session, VPSS and three SCD rounds completed with the three expected scanner faults. All five truncations returned `ERROR`. Three `SIGKILL` trials took at most 3.3 ms to reap. Siblings completed 97 VDEC and 1,873 VPSS jobs without errors. Seven engines exchanged DMA-BUFs across three chains. Unbind with mappings and exports left stale handles returning `ENODEV`. Both drivers completed new jobs after rebind. DMA-BUF counts went 0→2→0. The trace balanced 3,900 CMA allocations totaling 97,115 pages.) | The deliberate SCD faults belong to the scanner self-test in `#35`. | [Installed release](#37-installed-display-and-gpu-modules), `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-core.c`, `src/linux/drivers/media/platform/hisilicon/gk-vdec/gk-vdec-mem.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-core.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-gk6323.c`, `src/linux/drivers/media/platform/hisilicon/histb-vpss-mcdi.c`, [VDH and VPSS reference](media-vdec-vpss-dmx-crypto.md#vpss) (archived acceptance records in `cross-block-43-46-live-test.c`, `25-cross-block-scheduling.log`) |
| **#45** | **Multi-engine zero-copy pipelines and concurrent 384 MiB CMA / bus scheduling** (`VDEC -> DMABUF -> VPSS -> VENC/VDP` for linear 8-bit `NV12/NV21` CAPTURE from VPSS after tiled or HFBC reconstruction, linear `NV15` direct scanout on `VDP V0`. Monitor CMA fragmentation/quotas and DHD0 `BIT(3)` underflow during concurrent VDEC+VPSS+VENC+TDE+Mali+eMMC.) | `Verified` (CMA strictly `<1 GiB` `[0x28000000,0x40000000)`. Reserve the low `1 MiB` `[0, SZ_1M)` in three regions, `[0, 0x20000)` `handoff@0` (`no-map`), `[0x20000, 0x30000)` `dtb-guard@20000` (mapped FDT, unavailable for reuse) and `[0x30000, 0x100000)` `smmu-guard@30000` (`no-map`). **DMABUF zero-copy and import limits.** 1. `VDEC -> VDP V0` uses zero-copy DMABUF for 8-bit linear `NV12/NV21` including 4K HFBC transparently linearized by `histb_vpss_detile`. GK6323 V0 accepts native HT10 with `DRM_FORMAT_MOD_HISTB_GK6323_10BIT` or linear NV15 for direct ten-bit scanout. The CV200 modifier and compressed HFBC remain invalid on this plane. Linear `P010` uses `histb_vdp_copy_p010()` for CPU repacking into dual-bank `<2 GiB` WC `NV15` buffers. For 10-bit, `gk-vdec` uses `gk_vdec_detile_p010()` to output linear `P010` and does not output `NV15` directly. 2. `HWC GKCM -> VDP G0` is currently an inline diagnostic path. `G0` accepts linear `XRGB8888` and synchronously calls `gk_tde_compress_scanout()` during atomic commit to write private dual-bank `vdp->g0_ar_gb`. It does not import precompressed `GKCM` DMABUFs (see `#30`). 3. `JPGD` and `PNG` expose all `CAPTURE` formats only via `VB2_MMAP` (zero-copy export through `EXPBUF`). 4. In `gk-tde`, `HWC_STACK` (`GKCP`), `HWC_POSITIONED` (`GKPL`) and `TDE2D` (`GK2D`) require `VB2_MMAP` on both queues. Only ordinary 2D Blit imports `VB2_DMABUF`. 5. In `histb-vdp`, `G1`/`V1`/`WBC` and `V0` direct scanout formats (`NV12/NV21/NV16/NV61/NV15` and native GK6323 HT10) reject noncontiguous and SWIOTLB DMABUFs (`shadow_object` / `!histb_gk6323_direct_import()`). `G0` copies linear input with `histb_vdp_copy_shadow()` into a `<2 GiB` WC shadow buffer. Diagnostic `AR+GB` uses `histb_vdp_prepare_ar_gb()` to read via CPU into `gk_tde_compress_scanout()`. It accepts **noncontiguous** DMABUFs that support CPU `vmap` such as Lima `drm_gem_shmem` forwarded through `histb_vdp_shadow_object`. For physically contiguous SWIOTLB bounce DMABUFs, `histb_gk6323_direct_import()` still fails closed (`-EINVAL`). Only `V0` `DRM_FORMAT_P010` (repacked via `histb_vdp_copy_p010()` into `<2 GiB` WC dual-bank `NV15` buffers) accepts both noncontiguous and contiguous SWIOTLB DMABUFs that support `vmap`. 6. In `gk-vdec` all CPU reads of OUTPUT streams use `DMA_FROM_DEVICE` and all CPU writes to CAPTURE framebuffers use `DMA_BIDIRECTIONAL` with paired `dma_buf_begin/end_cpu_access`. DHD0 `BIT(3)` underflow and `0x8044[5:0]` AXI error polling are also established.) | `Implemented` (the drivers support DMABUF zero-copy and CMA pools within the above limits) | `Verified` (`cross-block-43-46-live-test.c` + `step16` physical display tests for 10-bit and `G0` compression, plus Wave 2A/2B 8-engine concurrency retests across S3/cold boot. The allocation trace began before loading Lima and ended after removal. A separate workload model counted buffers and pages by operation.) | `Verified` | `Verified` (The previous module set finished 284,711 operations but left 24 CMA pages outstanding. With the new Lima teardown the eight workers completed 285,546 operations over 600.027 s with no job errors, deadlocks, new VDEC SMMU faults, DHD0 underflows or master errors. The DMA-BUF pipeline delivered 10/10 frames and 15,526 bytes with no CPU frame copy. No DMA-BUF remained after drain. A separate VP9 Profile 2 run exported six HT10 buffers to V0 and hit 601/601 flip targets. All 372,466 CMA allocations (41,921,975 pages cumulatively) matched frees by PFN and size, including seven GPU allocations of 56 pages in total. The trace lost no records. JPEG and indexed PNG exports passed direct blitter import in section 3.12.) | Cumulative allocations count reuse. The largest simultaneous set contained 27 allocations. | [Installed release](#37-installed-display-and-gpu-modules), [Media memory and device lifetime](media-vdec-vpss-dmx-crypto.md#linux-media-memory-and-device-lifetime), `src/linux/drivers/media/platform/hisilicon/histb-media-smmu.c`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-drv.c`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-gfx.c`, `src/linux/drivers/gpu/drm/hisilicon/histb/histb-vdp-video.c`, `src/linux/arch/arm64/boot/dts/goke/gk6323v100c-cm311-5.dts` (archived acceptance records in `25-cross-block-scheduling.log`, `26-step16-hdmi-vdp-g0-cec-audio.log`, `27-step17-s3-active-media-resume.log`) |
| **#46** | **System-wide power, clocks, thermal control and error recovery scheduling** (mandatory BL31 `0xf8ca0820..e0` unlock replay at cold boot and S3, warm-reset wake mailbox cleanup, `/timer` `arm,no-tick-in-suspend` + `timekeeping_inject_sleeptime64` S3 time compensation, `HDMI GCP AVMUTE -> VDP CRG[0x34c] BIT(29) -> AIAO` shutdown/resume ordering, USB2 PHY `suspend_late`/`resume_early` clock retention, suspended GPU IPA frequency change `CRG+0xd4` protection and `lima_pmu 0x03` dual-domain shutdown, shared `PWM1` votes and `CRG+0x48[8:6]` pre-switching, mid-media-job S3 rollback and forced termination drain) | `Verified` | `Implemented` (individual driver PM hooks, `v4l2_m2m_resume` rollback on S3 failure, CRG gating and `synchronize_irq` race fixes merged) | `Verified` (`cross-block-43-46-live-test.c` + `step17-s3-canary-keeper.c` + `run-wave2a-s3.py` + `run-wave2b-reset-wdt-coldboot.py`) | `Verified` | `Verified` (After 60 GPU OPP changes during runtime suspend a 512×512 GLES2 render passed. Three waves of forced termination across six engines took at most 50.9 ms to reap. All six recovered. One interrupted call returned `-EINTR`. A separate eight-engine run crossed two deep S3 cycles of 8 and 9 s. All workers and engine IRQs advanced after each wake. SMMU faults stayed constant. All 7,151 operations and 10/10 post-wake DMA-BUF frames passed. Both runs drained all DMA-BUFs and balanced CMA allocations at 61,000 and 666,947 pages respectively.) | Power sequencing and watchdog reset are in `#08–09`. The ambient tests leave temperature thresholds to `#07`. | [Installed release](#37-installed-display-and-gpu-modules), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [suspend-to-ram.md](suspend-to-ram.md), `src/linux/drivers/clk/hisilicon/crg-hi3798mv310.c`, `src/linux/drivers/regulator/hi3798mv310-regulator.c`, `src/linux/drivers/gpu/drm/lima/lima_drv.c` (archived acceptance records in `25-cross-block-scheduling.log`, `27-step17-s3-active-media-resume.log`, `28-step17-sysres-wdt-ac-coldboot.log`) |

---

### Domain 6. HDMI HDCP and on-chip security blocks (`#47` – `#48`)

| ID | Factory mode or module (MMIO / SPI) | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Missing implementation or tests, required fixtures and hardware boundaries | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#47** | **HDMI HDCP 2.2 8051 MCU and non-MCU HDCP 1.4 hardware block** (`0xf8ce2000`, `0xf8cf0000`, `0xf8cf8000`, `0xf8cfc000`) | `Verified` (transmitter interface, non-MCU HDCP 1.4 block `0xf8ce2000` and HDCP 2.2 8051 MCU `0xf8cf0000/8000/c000` W1C interrupts established; on CM311-5 MV033V02 `CA:0, TEE:0` with 20 MiB zero-filled `p17 trustedcore` and empty `p6 securestore`, factory storage provisions no HDCP 1.4 key data for the separate transmitter) | `Partial` (`histb-hdmi-mv310-hdcp.c` drives the HDCP 2.2 8051 MCU (`0xf8cf0000` 32 KiB PRAM / `0xf8cf8000` / `0xf8cfc000`) via `request_firmware` using in-tree `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin` (`17,668` B, SHA-256 `529de43b...`, installed automatically by `rootfs/assemble_p5.py`), plus optional user-supplied `display_hdcp_srm.bin`. This board lacks usable provision for the separate 1.4 engine. Linux offers 2.2 only.) | `Partial` (HDCP 2.2 authentication, encrypted 4K60 SDR/HDR10 flips with PCM, automatic S3 timer-wake reauthentication and teardown verified on one direct 4K60 projector) | `Verified` (`histb-hdmi-mv310-hdcp.c` plus in-tree `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin` staged automatically by `rootfs/assemble_p5.py`) | `Partial` (With `histb-hdmi-mv310-hdcp.c` and in-tree `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin` (`17,668` B, `529de43b...`, MCU `0.26.4.18`), the 4K60 projector reached `Enabled` for SDR Type 0 and Type 1 and HDR10 4:2:0 10-bit Type 0, and reauthenticated automatically 415.7–428 ms after S3 timer wake. Teardown returned to `Undesired` and restored 36 modes. Live SRM tests accepted a non-revoking list, rejected a matching RxID and a malformed list on 3/3 attempts each, then recovered after removal. Gen-2 replacement revoked the direct Type 0 link and a clean list restored encryption without rebinding. After physical HPD a new Type 0 request reached Enabled after 1,337.61 ms and returned to Undesired. With protection undesired, both internal 1.4 load and self-test commands completed. The self-test failed. The active HDMI mode and 2.2 reset state remained unchanged.) | Repeater topologies require a fixture. The separate 1.4 controller is present but unavailable on the tested unit. | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [Boot and subsystem results](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29), [board notes](../../../cmcc/cm311-5-mv033v02/README.md#hardware-parity-and-earlier-live-verification), [HDCP14 atlas](wol-pmoc-vbi-hdcp14-ddr-atlas.md) |
| **#48** | **TrustZone, fuses, broadcast key ladder and secure channel blocks** (`CA:0, TEE:0` confirmed on this board. Secure Crypto CRG `0xf8a80060`, OTP write port `0xf8ab0008`, ADVCA/KLAD `0xf8a90000`, RSA `0xf9a30000` SPI 79, SM2 `0xf9a38000` SPI 157, secure cipher channel SPI 126, `trusted_core` SPI 64, `SecInvokeirq` SPI 146, secure VDH/SCD/BPD/SMMU SPI 105, 106, 136, 138, 148) | `Verified` (**Disassembly archive covers 100% of the registers, functions and board-specific `CA:0, TEE:0` findings.** 1. Factory `p17` `trustedcore` is 20 MiB of `0x00` and `p6` `securestore` is empty, with no proprietary TEE; `EL3` is 100% controlled by `#02` open-source TF-A `BL31`. 2. For `RSA` the factory kernel makes 0 hardware MMIO calls and runs software RSA exclusively. 3. All 22 `SM2` functions and registers were disassembled, and factory `nsec_hard_info_table` zeros and disables them in nonsecure Linux. 4. Read-only `OTP` is implemented and verified in `#05`, whereas write register `OTP_WSTART` irreversibly blows one-time fuses. 5. Broadcast `KLAD` and secure media channels form the hardwired key descrambling path for paid DVB smart cards, and this board has no DVB tuner or smart-card slot (`CA:0`).) | `Unwired` (On CM311-5 (`CA:0, TEE:0`, `p17` all zeros, no DVB tuner or smart-card slot), `EL3` is 100% controlled by `#02` open-source TF-A `BL31`, read-only `OTP` is implemented and verified in `#05`, RSA/SM2 run in software just like the factory kernel, broadcast `KLAD`/secure media channels have no tuner hardware on this board, and `OTP_WSTART` irreversible fuse programming is intentionally omitted in software to prevent accidental hardware damage.) | `Unwired` | `Unwired` | `Unwired` | Complete register contracts are archived. On CM311-5 (`CA:0, TEE:0`, tunerless, no smart-card slot), broadcast `KLAD` and secure media channels have no attached hardware, RSA/SM2 run in software just like the factory kernel, and irreversible `OTP_WSTART` fuse burning is intentionally omitted to prevent accidental hardware damage. | [55-block census](hwc-adsp-mali-catchall-census.md#section-5-gk6323v100c-blocks-identified-in-the-reviewed-firmware), [complete secure block/SM2/OTP/KLAD register atlas](trustzone-sm2-otp-klad-atlas.md) |

---

### Domain 7. Unpopulated or unrouted hardware and confirmed software-only entries (`#49` – `#50`, permanent record)

| ID | Factory mode or module | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Reason for excluding CM311-5 board acceptance | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#49** | **Unpopulated, unrouted or factory-disabled blocks (12 census rows, external wiring only for DMX and RX0)** include SD0 (`0xf9820000`, SPI 34), SDIO1/WLAN (`0xf9c40000`, SPI 86), FMC100 (`0xf9950000`/`0xfe200000`, SPI 54), DVB Demux (`0xf9c00000`, SPI 82, including external TSI, memory `IPPort +0xc800` and independent queue translation `DMX MMU +0xc700..+0xcf58`), AIAO RX0 (`0xf8cd1000`, SPI 84), KeyLED CT1642 (`0xf8003000`, SPI 48), UART3 (SPI 52), I2C0–2 (SPI 38, 39, 40), SPI0 (SPI 45), SCI0–1 (SPI 36, 37), GPIO0–3/6–8 (SPI 108, 109, 110, 111, 114, 115, 116) and DDR watchzone/watchpoint (`0xf8a35/6000`, SPI 31) | `Verified` (all registers/timings and `Ref802` `DMX IPPort` + `DMX MMU` contracts archived except DDR watchzone/watchpoint and SCI0/1, for which factory driver symbols are absent) | `Implemented` (most drivers and DTSI nodes are present and disabled per board. The demux uses IP port 0 and the AIAO driver provides RX0 as DAI 3. SCI and DDR debug blocks have no confirmed nonsecure driver contract on this board.) | `Unwired` | `Verified` (DTSI compile coverage) | `Unwired` | The inspected [U600 module](../../../cmcc/cm311-5-mv033v02/README.md#wireless-module-population) has no WLAN controller. Other entries include absent peripherals, disabled interfaces and the missing tuner. Memory input and AIAO receive DMA have [separate board evidence](#memory-input-and-sdr-controls). External TS, microphone signal and operator services remain separate from these checks. | [55-block census](hwc-adsp-mali-catchall-census.md), [NAND timing and DMX IPPort/MMU atlas](wol-pmoc-vbi-hdcp14-ddr-atlas.md#8-dvb-demux-0xf9c00000-spi-82-ram-ipport--internal-queue-mmu-contract), CRG gating audit (`36-step14-isa-crypto-emmc-bootpart-dmx-vbi-audit.log`) |
| **#50** | **Factory entries absent from silicon or implemented entirely in software (3 census rows)** include JPGE (SPI 102 actually uses the JPGD clock), ADSP/AOE (entirely ARM kernel threads and NEON), unused virtual interrupts `gsf0` (SPI 71) / `pastc` (SPI 150) and 9 software-only modules (`PDM/MCE/SYNC/ADEC/AENC/crtimer/gkdbe/devfreq_gk/gpio_i2c`) | `Verified` (disassembly confirms zero independent silicon MMIO) | `Non-HW` (replaced by standard Linux audio, media and software stacks) | `Non-HW` | `Non-HW` | `Non-HW` | Disassembly confirms there is no independent hardware block. Permanently closed without claiming hardware drivers. | [JPGE audit](media-vdec-vpss-dmx-crypto.md#jpeg-encoder-audit), [ADSP audit](hwc-adsp-mali-catchall-census.md#section-2-adsp--aoe-0x62e100--ai-audio-input-0x678280-0xf8cd0000) |

---

### Domain 8. End-to-end acceptance of a unified isolated offline rebuild (`#51`)

| ID | Acceptance target | Registers and contracts | Replacement implementation | Reproducible tests | Isolated build | Board acceptance | Remaining work and completion gates | Evidence |
| --- | --- | --- | --- | --- | --- | --- | --- | --- |
| **#51** | **Unified offline rebuild with pinned public artifacts** (network disabled and factory backup hidden). Private `p3` and Debian `p5` provisioning are separate. | `Verified` (workflow and input contracts pinned) | `Implemented` (Linux `ccb9fabf5cb0`, U-Boot `4df3c8adba35` and TF-A `c139566fe86b` build with in-tree SoC microcode. `make uboot` supplies `uboot/bootloader.img`. Release records `dist/provenance.json`. The public `bundles/<board>-<rev>.tar.zst` includes `bootargs.img` and offline keyless `rescue.img`.) | `Verified` (Host and linked firmware suites, native and ARM64 QEMU guard tests, release checks and archive validation. Archived runs separately covered native Debian assembly and read-only loop checks.) | `Verified` (Two offline builds of `df36d9a4c32a` matched, including the public bundle. The earlier native root filesystem check covered 165 packages.) | `Partial` (BootROM RAM and read-only audit results are in section 3.8. The later wired RAM trial, `p2` and `p4` readbacks, 200-module exchange, 83/83 loaded IDs and automatic MMC fallback after 16.841 s without AC passed. Physical idle USB rescue passed twice on the section 3.9 release. The paired kernel and HDMI module passed direct readback and a 12.725 s AC cycle. USB-triggered flashing and rollback remain separate.) | Of 48 applicable board entries, 24 are Verified, 22 are Partial and two are Fixture-Blocked (#07 and #23). The remaining three are two Unwired (#48 and #49) and one Non-HW (#50). | [Field tests](#310-handset-projector-and-usb-tests-on-2026-12-29), [USB-first run](#39-usb-first-deployment-and-hardware-regression), [Full-stack run](#38-full-stack-live-verification), [Installed release](#37-installed-display-and-gpu-modules), [Boot and subsystem results](#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29), [4K projector results](#34-cm311-5-live-4k-hdmi-acceptance-on-2026-12-28), [headless results](#33-cm311-5-live-regression-on-2026-12-28), [migration and rescue](../../../cmcc/cm311-5-mv033v02/docs/migration.md), archived stage 1 records `34` and `38–41` |

---

## 5. Acceptance sequence and remaining fixtures

This is a coverage map. For a regression, identify the changed path,
the prior build, the physical stimulus and the recorded result. Reuse
applicable evidence. A different peer or display extends the matrix.
Keep a timeout or failed attempt distinct from a successful retry and
from the number of payloads verified. A partial entry can include
completed subtests. Reopen only the affected subtest when a change,
contradictory observation or specific coverage gap warrants it.

Use the five axes in section 4 to interpret each run. The step numbers
below match the archived reports. A step can include both completed
measurements and a physical check that still needs a fixture.

### Stage 1. Host and on-board tests

| Step | Entries | Check |
| --- | --- | --- |
| 1 | `#34` | Separate tiled repair, forced-linear intra output and rejection of linear prediction references. |
| 2 | `#33` | Compare intact and concealed regions, both 10-bit planes and error flags. |
| 3 | `#31–32` | Verify reference reuse, field order, drain, extended codecs, pixel formats and HFBC. |
| 4 | `#27–28` | Exercise composition, chroma byte order, clipped layers and negative bounds. |
| 5 | `#26`, `#29–30` | Check TDE, HWC, multipass composition, compression and release of imported buffers. |
| 6 | `#36–37` | Compare ZME limits, MCDI, field cadence and image quality. |
| 7 | `#40–41` | Decode encoded frames and compare rate-control decisions, retries and restart. |
| 8 | `#35` | Check SCD, then decode again after controlled fault recovery. |
| 9 | `#42` | Record translation, bypass and fault coverage for each engine. |
| 10 | `#03`, `#06`, `#16–17`, `#25`, `#38–39` | Check high memory, clocks, hardware acceleration, still images and buffer lifetimes. |
| 11 | `#21–22` | Sample PQ, histogram and writeback output independently for G0 and V0. |
| 12 | `#43–46` | Test shared queues, forced termination, 600 s of concurrent load and S3 recovery. |
| 13 | `#51` | Pin the reviewed source, build offline and verify the release and the recovery artifacts. |

### Stage 2. Boot, power and physical fixtures

| Step | Entries | Check |
| --- | --- | --- |
| 14 | `#01–05`, `#51` | Record cold boot and recovery separately. Test offline `dist/rescue.img` as `CM311RSC.IMG` on FAT32 without triggers first. The installed environment fell back to eMMC without USB storage. Two idle USB boots passed on the earlier release. Guarded USB updates and paired kernel/module rollback have no live result. Record 40 covers an earlier bootloader rollback. |
| 15 | `#10` | Keep the architectural timer primary during the separate SP804 tests. |
| 16 | `#18–24`, `#30`, `#45` | The projector passed HPD, four CEC keys and visual inspection of fixed markers. The corrected test tone passed numerical and listening checks. Color accuracy requires measurement. DDC recovery, composite video, VBI, analog audio and bitstream playback need their own fixtures. |
| 17 | `#08–09`, `#11–12`, `#46` | Separate RTC wake, watchdog reset and S5. Handset S3 and S5, CEC Power On in S3 and S5, and playback selection in S3 have physical results. Keep GPIO stimulus tests separate. |
| 18 | `#13–15` | Retain the verified Ethernet speed, wake and TX accounting results. Repeat low/full-speed companion wake and test role switching under controlled VBUS. The IRQ helper and the later UART2 flow-control update each passed a cold start. |
| 19 | `#06–07` | A thermal fixture is required for LPDDR4 cold compensation, IPA, refresh doubling and recovery thresholds. |

### Stage 3. HDMI HDCP 2.2 receiver matrix

20. **`#47`.** Record the `gk6323-hdcp22-mcu-8051.bin` MCU firmware version (`0.26.4.18`), direct sink or repeater topology, requested content
    type (`Type 0` / `Type 1`), `Content Protection` state transitions across S3 wake, SRM handling and teardown recovery. [Section 3.8](#38-full-stack-live-verification) covers direct-sink SRM enforcement. [Section 3.9](#39-usb-first-deployment-and-hardware-regression) adds Gen-2 SRM replacement and automatic S3 recovery. Repeaters still need a fixture. Keep per-unit `MAC`/`SERIAL` device identities, local SSH keys, user SRM overrides and full factory backups outside the repository.

---

## 6. Independent rebuild gates and archived stage records

Keep the factory and pre-flash backups and an independent restore route. For each release, document these four gates in order.
1. **Source and input isolation.** Disable networking, hide factory backups and use the pinned sources, in-tree microcode, toolchain and verified Debian packages. Public builds need no device profile or SSH key. Provision private `p3` and Debian `p5` separately.
2. **Unified build and verification.** For `BOARD=cm311-5-mv033v02`, run `make uboot` before `make release && make verify && make bundle`. Run `make check` and the linked tests. Retain exit codes, `uboot/bootloader.img`, `dist/provenance.json`, `bundles/<board>-<rev>.tar.zst` and their SHA-256 digests. Compare two independent clean builds.
3. **Cold boot and rescue evidence.** First verify UART recovery and physical RAM rescue on the board with the rebuilt artifacts, then verify AC cold boot and eMMC rollback.
4. **Per-entry closure.** Archive and compare on-board output for every applicable entry in section 4 (`#01`–`#47`, `#51`). Record unavailable fixtures, unpopulated or unwired hardware and opaque microcode boundaries separately.

### Index of key archived offline rebuild and board verification evidence

The [earlier installation](#37-installed-display-and-gpu-modules)
has separate offline source, build, rescue and native package records.
Its board logs include module and kernel readbacks, the first-frame
writeback test, decoder and field traces, DMA allocation and release
counts, on-board recovery and return to the daily system. The RAM-only
Ethernet trial has separate source and checksums. The
[full-stack run](#38-full-stack-live-verification) records the corrected
installed kernel, bootloader readback, wired RAM audit, cold boot and
peripheral results. Keep per-unit `MAC`/`SERIAL` device profiles,
local SSH access keys, deployable images and raw logs outside Git.

The earlier stage 1 archive contains the isolated build manifests, the
189-module deployment, the 124-case media baseline and the board logs cited
by number in section 4. Records `34` and `38–41` cover boot, read-only RAM
rescue, BootROM recovery, rollback and standalone eMMC deployment. These
archives stay outside Git. For the supported rescue procedure see the
[migration guide](../../../cmcc/cm311-5-mv033v02/docs/migration.md).
