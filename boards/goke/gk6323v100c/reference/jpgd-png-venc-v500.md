# GK6323V100C Media Engines RE Parity Audit: JPGD, PNG, VENC/VEDU (V500)

- **Target SoC / Board**: Goke GK6323V100C (`SYS_CTRL+0xee0 == 0xc3010200`, `PERI_CTRL+0x840[20:16] == 26`) — CM311-5 (`gk6323v100c-cm311-5.dts`)
- **Reference Binaries Audited**:
  - Retail CM311-5 kernel (`stock`, load base `0xa0008000`) & `stock.sym`
  - Reference 802 Android kernel (`android`, load base `0xc0008000`) & `android.sym`
  - Retail vendor image inodes 513 (`libgk_jpeg.so`), 515 (`libgk_msp.so`) and 488 (`libOMX.goke.video.encoder.so`), each byte-identical to the corresponding Ref802 library
  - Factory bootloader `fastboot.arm` / `fastboot.ub`
- **Linux 6.18 Sources Audited (Read-Only)**:
  - `arch/arm64/boot/dts/goke/gk6323v100c.dtsi` & `gk6323v100c-cm311-5.dts`
  - `drivers/clk/hisilicon/crg-hi3798mv310.c`
  - `drivers/media/platform/hisilicon/histb-jpgd.c`, `histb-jpgd-jpeg.h`
  - `drivers/media/platform/hisilicon/histb-png-{core,v4l2}.c`
  - `drivers/media/platform/hisilicon/histb-venc-core.c`, `histb-venc-v500.c`, `histb-venc-v500-syntax.c`, `histb-media-smmu.c`

---

## 1. Executive Summary & Priority Triage

| ID | Engine | Severity | Issue Summary | Primary Source Location |
|---|---|---|---|---|
| **VENC-P0-1** | VENC | **P0 (Fixed)** | Historical audit finding: `VEDU_VCPI_MODE` (`0x001c`) now unconditionally sets bits `[29:28] = 3` (`0x30000000`) matching Ref802 `cfg_vcpi_mode` | `histb-venc-v500.c` (`cfg_vcpi_mode` path) |
| **VENC-P0-2** | VENC | **P0 (Fixed)** | Historical audit finding: `histb_venc_suspend()` now calls `synchronize_irq()` + `cancel_delayed_work_sync(&venc->watchdog_work)` before `pm_runtime_force_suspend()` | `histb-venc-core.c` (`histb_venc_suspend`) |
| **PNG-P0-1** | PNG | **P0 (VERIFIED ON SILICON)** | Live GK6323V100C silicon test with RGB `tRNS=(0x11,0x22,0x33)` confirmed `(0x11,0x22,0x33)->A=0x00` and `(0x22,0x11,0x33)->A=0xff`: `trns_red_low = true` (`green<<16 \| red`) is bit-exact on GK6323 hardware | `histb-png-{core,v4l2}.c` (`trns_red_low`) |
| **JPGD-P1-1** | JPGD | **P1 (Fixed)** | Historical audit finding: `extended_sequential` is now enabled for `goke,gk6323v100c-jpgd` so SOF1 (`0xc1`) extended sequential 8-bit Huffman JPEGs decode natively | `histb-jpgd.c` (`histb_jpgd_probe`) |
| **PNG-P1-1** | PNG | **P1 (Fixed)** | Historical audit finding: GK6323 now enables 1/2/4-bit grayscale, 16-to-8 depth stripping, and `PNG_FILTER_SIZE(2)` (64 KiB) matching `stock`/`802` | `histb-png-{core,v4l2}.c` (`png_parse`, `histb_png_probe`) |
| **VENC-P1-1** | VENC | **P1 (Fixed)** | Historical audit finding: `histb-venc-v500.c` now applies GK6323 Ref802 `v500_defaults`/HEVC protocol tuning and writes AVBR HEVC P-frame lambdas into DDR-cfg `image[0xad..0xfc]` | `histb-venc-v500.c` |
| **JPGD-P1-2 / PNG-P1-2** | JPGD / PNG | **P1 (Fixed)** | Both drivers keep the IRQ disabled after a suspend drain or reset failure. Successful restart re-enables it. PNG also asserts `smmu_reset` on fatal reset. | `histb-jpgd.c`, `histb-png-{core,v4l2}.c` |
| **VENC-P1-2** | VENC | **P1 (Fixed)** | Historical snapshot: `histb_v500_configure()` now directly writes `0x30001` (`glb_bypass=1`) and masks/clears `0xf` on `+0xf010/+0xf01c/+0xf020/+0xf02c` when `!config->smmu.ns_table` | `histb-venc-v500.c` (`v500_cfg_smmu()`, `histb_v500_bypass()`) |
| **VENC-P1-3** | VENC | **P1 (Fixed)** | Historical snapshot: V500 `BIT(2)` buffer-full IRQ accounting and active AVBR same-frame overflow recode are now integrated | `histb-venc-core.c` |
| **JPGD-P2-1** | JPGD | **P2 (Implemented)** | Downscaling, `NV42` and opt-in `GK4V` passed board tests. GK6323 reports luma and native line events on request. | [Programming and buffer contract](#314-gk6323-downscale-programming-and-buffer-contract) |
| **PNG-P2-1** | PNG | **P2 (Closed)** | All 11 non-indexed and all 11 indexed (`MMAP` capture, tiled TDE output) output formats are implemented and live-verified | [PNG transforms](#324-gk6323-png-output-transform-and-live-verification) and [indexed PNG](indexed-png.md) |
| **VENC-P2-1** | VENC | **P2 (Partial)** | Packed and planar input, four-slot H.264/HEVC row splitting and AVBR/CBR retries passed. Eight regions and cyclic refresh passed. HEVC supports one B picture with a CPU-built predictor. H.264 uses I/P. | [V500 input](#334-gk6323-v500-packed-and-planar-input) and [row splitting](#335-gk6323-v500-row-splitting) |

---

## 2. Silicon Existence, OTP/SKU Gating, MMIO, IRQ & CRG Matrix

### 2.1 OTP / SKU Gating Audit — VERIFIED CLEAN
- **No OTP fuse or SKU bit gates JPGD, PNG, or VENC/VEDU on GK6323V100C.**
  - Disassembly of `stock` and `android` (`802`) confirms `drv_sys_get_otp_base_ptr` is called exclusively by `drv_sys_get_die_id*`, `drv_sys_get_advca_support`, and `drv_sys_get_cpu_secure_mode`.
  - `g_video_codec` initializes to `0x7ff` in both kernels and is only queried by `vdec_set_attr` in `802` (never by JPGD, PNG, or VENC).
  - Retail `stock` builds JPGD and PNG into the kernel and simply omits building the VENC module (`stock-vendor.img.dir/ueventd.rc` still declares `/dev/gk_venc`, `/dev/gk_png`, `/dev/jpeg`, `/dev/gk_jpeg`, `/dev/gk_jpge`), while `802` (`android`) builds all three engines including the complete V500 VENC driver.

### 2.2 Hardware Resource Verification Table — VERIFIED CLEAN

| Engine | MMIO Base / Size (Ref vs DTSI) | SMMU Base | IRQ (Ref -> GIC SPI -> DTSI) | Core CRG (`0xf8a22000+`) | SMMU CRG (`0xf8a22000+`) | Clock Rate / Mux |
|---|---|---|---|---|---|---|
| **JPGD** | `0xf8c40000` (`stock` `0x560fe0`: `0x6f0`; DTSI `0x10000`; drv min `0x6c0` CV200/MV310, `0xf030` GK6323 incl. SMMU) | `0xf8c4f000` (`0x364`) | `129` -> SPI `97` -> DTSI `97` (`gk6323v100c.dtsi:813`) | `0x7c` (clk bit 0, rst bit 4) | `0x334` (clk bit 0, rst bit 4) | Fixed gate (no mux) |
| **PNG** | `0xf8c70000` (`stock` `0x6116ac`: `0x120`; DTSI `0x10000`; drv min `0x120` CV200/MV310, `0xf030` GK6323 incl. SMMU) | `0xf8c7f000` (`0x364`) | `128` -> SPI `96` -> DTSI `96` (`gk6323v100c.dtsi:825`) | `0x84` (clk bit 0, rst bit 4) | `0x348` (clk bit 0, rst bit 4) | Fixed gate (no mux) |
| **VENC (V500)** | `0xf8c80000` (`802` `0x90abdc`: `0xf700` incl. SMMU; DTSI `0x10000`) | `0xf8c8f000` (`+0xf000`) | `133` -> SPI `101` -> DTSI `101` (`gk6323v100c.dtsi:837`) | `0x8c` (core bit 0, AXI bit 1, rst bit 4, mux bit 8) | `0x32c` (clk bit 0, rst bit 4) | `0x8c[8]=0` -> **240 MHz** (`802` `0x90d5fc` writes `0x8c=3`; DTSI:843 assigns `240000000`) |

### 2.3 CRG S3 Syscore & DMA / CMA Interaction — VERIFIED CLEAN
- `crg-hi3798mv310.c` saves and restores all six relevant CRG registers (`0x7c, 0x84, 0x8c, 0x32c, 0x334, 0x348`) through `gk6323_crg_pm_regs[]`. This preserves VENC `0x8c` bit 8 (240 MHz mux) across S3.
- `gk6323v100c-cm311-5.dts` exposes 2 GiB of RAM at `[0, 0x80000000)`. Its 384 MiB `media_smmu_mem` region at `[0x28000000, 0x40000000)` is the default CMA pool. JPGD and PNG inherit it. VENC shares the [reserved-memory lifetime helpers](media-vdec-vpss-dmx-crypto.md#linux-media-memory-and-device-lifetime) with VDEC and VPSS. JPGD, PNG and VENC set 32-bit DMA masks and explicitly bypass their local SMMUs on GK6323.
- `histb-venc-mem.h` keeps a V4L2 device reference for each driver-allocated coherent plane. The queue, MMAP mappings and exported DMA buffers share its lifetime, so the allocation can outlive device unbind. JPGD, PNG and VENC pair `clk_bulk_get()` and `clk_bulk_put()` with their device state and use the shared VB2 unregister helper.
- `fastboot.arm` (`0x86720..0x869e8`) never maps or writes `0xf8c4f000`, relying solely on `SMMU_SCR.glb_bypass = 1` reset default plus `JPGD_MMU_BYPASS (0x134) = 0x1ff` after CRG `0x334` reset deassert. Unified Linux `histb-jpgd.c` and `histb-png-{core,v4l2}.c` on GK6323 additionally require the full `>= 0xf030` MMIO window and explicitly write `+0xf020/+0xf02c = 0xf` and `+0xf000 = 1` on resume/reset so SMMU bypass and fault-IRQ masking are enforced deterministically.

---

## 3. Block-by-Block Parity Audit

---

### 3.1 JPGD (`0xf8c40000`) — `stock` + `802` + `libgk_jpeg.so` + `fastboot` vs `histb-jpgd.c`

#### 3.1.1 Reference Behavior Summary
- **Kernel HAL (`stock` `0x55fab0..0x5626c0`; `802` `0x5f1298..0x5f2cc4`, identical register semantics)**:
  - `JPEG_DRV_K_ModInit` (`stock` `0x560fa8`): maps `0xf8c40000` (size `0x6f0`) and SMMU `0xf8c4f000` (size `0x364`), requests IRQ `129` (SPI 97).
  - `DRV_JPEG_OnClock` (`stock` `0x56232c`): sets `CRG+0x334[0]=1` (SMMU clk), polls `CRG+0x7c[0]` up to 10x, sets `CRG+0x7c[0]=1` (core clk), polls up to 10x.
  - `DRV_JPEG_CancelReset` (`stock` `0x561434`): verifies `CRG+0x7c[0]==1`, clears `CRG+0x334[4]=0` (SMMU reset deassert), clears `CRG+0x7c[4]=0` (core reset deassert), `dsb sy`, delays `1 us` (`arm_delay_ops.const_udelay(0x0020c49b)`, i.e. `udelay(1)` with `UDELAY_MULT = 0x0020c49b` at `HZ=1000`), initializes `0xf8c4f000` SMMU (glb_bypass=0, int_en=1, TTBR `0x208/0x20c`, err `0x304/0x308`), then calls `DRV_JPEG_SetIntMask(0x20)` (masks only bit 5 low-delay IRQ).
  - `DRV_JPEG_ResetReg` (`stock` `0x5616c8`): ensures `CRG+0x7c[0]=1`, sets `CRG+0x7c[4]=1` (assert core reset), **`dsb sy`**, then **while reset is asserted** polls `REG_START (0x0000)` bit 1 (`tst r3, #2`) until clear with `sched_clock() / 1_000_000` (~1-2 ms timeout, `1 us` delay per poll via `const_udelay(0x0020c49b)`), then restores original `CRG+0x7c[0]`.
  - `DRV_JPEG_OffClock` (`stock` `0x561934`): clears `CRG+0x7c[0]=0`.
  - `DRV_JPEG_IsrFunction` (`stock` `0x560c60`): reads/clears `0x100`, classifies bit 0=FINISH, bit 1=ERROR, bit 2=CONTINUE, bit 5=LOWDELAY, bit 6=STREAM_ERR; also checks SMMU fault status (`0xf8c4f000 + 0x18/0x28`).
  - `JPGE_DRV_Suspend` (`stock` `0x56226c`) / `JPGE_DRV_Resume` (`stock` `0x562604`): Suspend calls `DRV_JPEG_ResetReg` -> `DRV_JPEG_OffClock`; Resume calls `DRV_JPEG_OnClock` -> `DRV_JPEG_CancelReset`.
- **Userspace HAL (`libgk_jpeg.so` `MPI_JPEG_ParseHeader` `0x3784`, `MPI_JPEG_StartDecompress` `0x33f0`) & Factory Bootloader (`fastboot.arm` `0x86720..0x87694`)**:
  - Accepted SOF markers: **both `0xc0` (SOF0 baseline) and `0xc1` (SOF1 extended sequential)** (`libgk_jpeg.so` `0x3ab4`; `fastboot.arm` `0x86ff4`). Rejects `0xc2..0xcf` except `0xc4`/`0xcc` (`0x39e6..0x39f8`, bitmask `0x3bfb`).
  - Max dimensions: **`8095 x 8095`** (`libgk_jpeg.so` `0x3d9a..0x3dac`: `(width >> 5) <= 0xfc` && `height < 0x1fa0`; `fastboot.arm` `0x87468..0x87480`: `cmp #8095; bhi`).
  - Registers programmed: `QUANT (0x200..0x2fc)`, `HDCTABLE (0x300..0x32c)`, `HACMINTABLE (0x340..0x35c)`, `HACBASETABLE (0x360..0x37c)`, `HACSYMTABLE (0x400..0x6bc)`, `PICTYPE (0x14)`, `SCALE (0x40 = 0x3c | scale)`, `PICSIZE (0x10)`, `STRIDE (0x0c)`, `SAMPLINGFACTOR (0x124)`, `DRI (0x128)`, `MMU_BYPASS (0x134 = 0x1ff in fastboot, 0 in SMMU libgk_jpeg)`, `YSTADDR (0x30)`, `UVSTADDR (0x34)`, `OUTTYPE (0x44 = 4 for force-420)`, `LUPIXSUM (0x118 = 0x80000000 optional)`, `LOWDELAY (0x138=8, 0x13c=phy optional)`, `STADDR (0x20)`, `ENDADDR (0x24)`, `ERR_STREAM_EN (0x154 = 0)`, `STADD (0x28)`, `ENDADD (0x2c)`, `RESUME (0x04 = 2)`, `START (0x00 = 1 or 9)`.
  - Verified **no accesses in `0x6c0..0x6ef`** anywhere in `stock`, `802`, `fastboot.arm`, or `libgk_jpeg.so`.
  - Confirmed `JPEG_SetCropRect` and RGB CSC output (`RGB888`, `RGB565`, `ARGB8888`, `ARGB1555`) are executed in **`/dev/gk_tde` (GFX2D/TDE)** via `JPEG_HAL_OpenGfx2dDev` (`libgk_jpeg.so` `0x1524`), NOT in JPGD hardware.

#### 3.1.2 Verified-Clean Items in `histb-jpgd.c`
- `HISTB_JPGD_MAX_DIMENSION = 8095` (`histb-jpgd.c`) matches `libgk_jpeg.so` and `fastboot.arm` (`<= 8095`).
- All register offsets (`0x000..0x6bc`, `0x154 = 0`, `0x134 = 0x1ff`, `INTMASK = 0x20`, `RESUME = 2`, `START = 1`) match `fastboot.arm` / `libgk_jpeg.so`.
- GK6323 128-byte stream staging prefix & guard (`histb-jpgd.c`) matches `fastboot.arm` `0x86aa4..0x86ac0` (`(phy + 127) & ~127 - 128` ring start, `(phy + len + 127) & ~127` ring end).
- GK6323 post-job reset-while-polling-`REG_START[1]` drain (`histb-jpgd.c`) matches `stock` `DRV_JPEG_ResetReg` (`0x5617d8..0x5618a4`).
- `histb_jpgd_suspend()` (`histb-jpgd.c`) properly takes `dev_mutex`, calls `v4l2_m2m_suspend()`, `synchronize_irq()`, `cancel_delayed_work_sync(&watchdog_work)`, `flush_workqueue()`, then `pm_runtime_force_suspend()`.

#### 3.1.3 Bugs & Parity Gaps in `histb-jpgd.c`

1. **[JPGD-P1-1 — Resolved] SOF1 (`0xc1`) Extended Sequential JPEGs Enabled on GK6323**
   - **Resolution**: Unified `histb-jpgd.c` enables `jpgd->extended_sequential` for `"goke,gk6323v100c-jpgd"` as well as `"hisilicon,hi3798cv200-jpgd"`, matching `libgk_jpeg.so` (`0x3ab4`) and `fastboot.arm` (`0x86ff4`).

2. **[JPGD-P1-2 — Resolved] Autosuspend Runtime PM & `runtime_suspend` Error Unwind**
   - **Runtime PM.** JPGD uses autosuspend around active streaming and jobs. Under `launch_lock` the driver disables the IRQ with `disable_irq_nosync()` and drains the engine. A drain or SMMU reset failure powers it off. After releasing the lock, `histb_jpgd_runtime_suspend()` calls `synchronize_irq()` and returns `-EBUSY` on failure. The IRQ stays disabled during quarantine and drain retries. Only a successful `histb_jpgd_restart()` enables it again.

3. **[JPGD-P2-1 — Implemented] Downscale, Native 4:2:2V / 4:4:4, Low-Delay, and Luma Sum**
   - Unified `histb-jpgd.c` implements 1:1/1:2/1:4/1:8 discrete scaling, native `NV42` 4:4:4 (`OUTTYPE=0`, `PICTYPE=6`), and opt-in `diag_422v=1` `'GK4V'` native vertical 4:2:2 (`PICTYPE=5`, twice luma stride and half luma row count, matching `GetJpegInfo` type `0x13`, `0x5288..0x52b2`), all live-verified on CM311-5.
   - The factory uses `OUTTYPE=0` for native 4:4:4 (`PICTYPE=6` for SOF factors `0x11/0x11/0x11`). `MPI_JPEG_GetJpegInfo` type `0x14` takes `0x52b4` -> `0x5306..0x530e`, doubling the chroma stride and keeping the luma row count. The factory `JPEG_DEC_SaveYuvSp` takes odd chroma bytes for the first planar plane (`0x2152..0x216c`) and even bytes for the second (`0x2184..0x219c`). Its sidecar labels this format `YUV444` (type `0x14`, dispatch `0x21b6` -> `0x2438`, string at `0x798c`), consistent with CrCb pairs. A non-neutral chroma fixture on CM311-5 confirmed the byte order directly.
   - For luma sum, `MPI_JPEG_StartDecompress` `0x3670..0x367c` writes `BIT(31)` to `+0x118` when its statistics option is enabled. The driver samples the result for a subscribed file handle.
     A RAM-only diagnostic on CM311-5 sampled the registers on FINISH,
     before interrupt acknowledgement and engine reset. For full-size
     baseline 4:2:0 input with complete MCUs, `+0x114` held the low 32
     bits of the decoded luma sum. At 256×192, changing only the luma DC
     quantizer moved the sum from 6,881,280 to 7,065,600. At 640×480 it
     was 43,008,000. At 7680×4320, `+0x114` read `0x8db48000` and
     `+0x118` read `0x80000001`. Bit 0 of the latter supplied the carry,
     giving 6,672,384,000. All four results matched the captured Y plane
     and independent decoding. A 7680×6144 pattern produced 9,558,097,920, confirming
     bit 1 of the high word. The accumulator includes complete MCUs,
     including the right and bottom padding, after scaling. At 641×479
     with 4:2:0 sampling the rectangle was 656×480 at full size and
     328×240 at half size. A visible-only sum would be incorrect.
   - The retail `libgk_msp.so` passes physical and virtual line-information
     addresses to `GK_JPEG_SetLowDelayInf` at `0xb4dee..0xb4e00`.
     `MPI_JPEG_SetLowDelayInf` at `0x4ee0..0x4f32` requires both.
     `MPI_JPEG_StartDecompress` writes the physical address to `+0x13c`,
     sets `+0x138` to 8 and selects `START=9`. The error path writes
     two words at offsets 0 and 16 through the virtual address.
     The retail kernel handles interrupt bit 5 at `0x560d64`, masks it
     by default and returns zero from `JPEG_OSR_LowdelayLineInfo`
     (`0x5613fc`). On this board the DMA target holds two 16-byte
     records, each with four copies of a row count. At 3840×2160 the
     first threshold interrupt reported 128 luma and 64 chroma lines.
     Full-size native output (`OUTTYPE=0`) updates the records. Forced
     chroma conversion (`OUTTYPE=4`) and downscaling did not.
   - `V4L2_EVENT_HISTB_JPGD_LINES` reports progress without retiring
     CAPTURE or cancelling the watchdog. `V4L2_EVENT_HISTB_JPGD_LUMA`
     carries the sum only after a successful job. The two subscriptions
     are independent. The records live past both stream guards and share
     the staging allocation's DMA lifetime. See the kernel header
     `include/uapi/linux/histb-jpgd.h` and
     `Documentation/userspace-api/media/drivers/histb-jpgd.rst`.
   - GK6323 CAPTURE retains owned MMAP buffers and EXPBUF support so the driver can keep a DMA allocation alive if reset fails.

#### 3.1.4 GK6323 Downscale Programming and Buffer Contract

`libgk_jpeg.so` from ref802 gives a bounded discrete scale selector. `MPI_JPEG_GetJpegInfo` uses the original JPEG dimensions and the following branches. `MPI_JPEG_StartDecompress` `0x3518..0x3522` ORs the selector with `0x3c` and writes `JPGD+0x40` for each job.

| Scale | Selector | Register `+0x40` | Nominal dimensions | GetJpegInfo branch |
| --- | ---: | ---: | --- | --- |
| 1:1 | 0 | `0x3c` | Original width and height | `0x54a0..0x54b2` |
| 1:2 | 1 | `0x3d` | Round each dimension up after dividing by 2 | `0x52d4..0x5304` |
| 1:4 | 2 | `0x3e` | Round each dimension up after dividing by 4 | `0x50e2..0x5116` |
| 1:8 | 3 | `0x3f` | Round each dimension up after dividing by 8 | `0x50ae..0x5116` |

The HAL also uses an internal selector 4 in other ratio branches. The shown register write already has bit 2 set in `0x3c`. There is no demonstrated fourth hardware downscale in this sequence.

- `PICSIZE (+0x10)` keeps the source MCU grid. Compute its two fields from the original JPEG width/height and component sampling factors, as in `GetJpegInfo` `0x51ca..0x5222`, `0x536c..0x537e`. Use post-scale geometry for destination strides and plane addresses. The separate luma and chroma strides from `GetJpegInfo` are packed into `STRIDE (+0x0c) = y_stride | (uv_stride << 16)` by `StartDecompress` at `0x3538..0x3548`. The same routine writes the destination plane addresses to `+0x30` and `+0x34` at `0x3648..0x365c`.
- Unified `histb-jpgd.c` selects a ratio from the parsed JPEG header and the accepted CAPTURE `VIDIOC_S_FMT`. For `NV21`, `NV61` and `NV42`, round the nominal scaled width up to an even number. `GREY` keeps its nominal width. CAPTURE height rounds up to 16 rows, and the luma stride rounds up to 64 bytes. The chroma plane begins at `stride * padded height`. With `Y = stride * padded height`, allocate `Y * 3/2` bytes for NV21, `Y * 2` for NV61, `Y * 3` for NV42, and `Y` for GREY. These are the Linux queue's existing alignment rules, which also apply when scaling is enabled.
- If two scale choices produce identical padded CAPTURE dimensions, use the smaller divisor. The driver rejects unmatched dimensions and keeps the existing 1:1 behavior on other compatibles. It programs the scale separately for every job, including full-size frames after a scaled frame.

For native NV42, accept only a 4:4:4 JPEG source. Write `PICTYPE=6`, `OUTTYPE=0` and `STRIDE = y_stride | ((2 * y_stride) << 16)`. Write `YSTADDR` at the buffer start and `UVSTADDR` after the padded luma plane. Store each CrCb pair in one chroma pixel slot at the same x/y as its luma pixel. The configured width limit keeps both strides within their 16-bit fields.

**CM311-5 live result.** Verified on CM311-5 across all 32 combinations of two source sizes (640x480 and 641x479), four CAPTURE formats (NV21, NV61, GREY, NV42), and four divisors (1, 2, 4, 8) (originally validated via standalone module load and subsequently merged into the unified Linux 6.18 tree in `cm311-5-parity.md #38/#51`). Every visible Y sample and every visible CrCb pair matched the fixture. The byte count matched `sizeimage` and the guard pattern beyond `sizeimage` stayed intact in every case. A 4:2:0 JPEG requested as NV42 and a mixed-axis scaling request each returned a buffer error while leaving the guard intact. After runtime autosuspend, the next 1:8 NV42 frame and the following 1:1 NV21 frame both passed.

To reproduce the test, generate 8-bit, single-scan, baseline JPEGs with DC-only blocks and an all-ones quantization table. Use Y factors `0x22` for the NV21 source, `0x21` for NV61 and `0x11` for NV42 and GREY. All color inputs use Cb and Cr factors of `0x11`. Use four rectangular regions separated at source x=320 and y=240, with the following exact decoded samples. GREY uses the same Y values.

| Region | Y | Cb | Cr |
| --- | ---: | ---: | ---: |
| Top left | 72 | 64 | 192 |
| Top right | 120 | 144 | 88 |
| Bottom left | 160 | 104 | 160 |
| Bottom right | 208 | 192 | 72 |

Set OUTPUT to JPEG with the source dimensions. Set CAPTURE to the desired format and nominal scaled size. For the odd color source, the padded CAPTURE sizes are 642x480, 322x240, 162x128 and 82x64 in divisor order. The strides are 704, 384, 192 and 128 bytes. For GREY the same padded heights apply, with widths 641, 321, 161 and 81. Use MMAP and allocate the CAPTURE buffer through `VIDIOC_CREATE_BUFS` with the negotiated format and a `sizeimage` override of at least the unscaled payload or the scaled payload plus 65536, whichever is larger. Confirm `VIDIOC_G_FMT` still reports the negotiated scaled layout. Fill the extra bytes with a known pattern, decode, and compare it with the tail after the returned `bytesused`. Compare every sample inside the nominal dimensions and account for the padded row strides. For the odd NV42 1:8 case, the stride is 128, chroma stride 256, chroma offset 8192, and `bytesused` 24576. At x=0, y=0 the chroma bytes must be 192 then 64.

---

### 3.2 PNG (`0xf8c70000`) — `stock` + `802` vs `histb-png-{core,v4l2}.c`

#### 3.2.1 Reference Behavior Summary
- **Kernel HAL (`stock` `0x60d0d0..0x61299c`; `802` `0x8ac900..0x8b16a0`, functionally identical across every HAL function)**:
  - `png_hal_init` (`stock` `0x61168c`): maps `0xf8c70000` (`0x120`) and SMMU `0xf8c7f000` (`0x364`), IRQ `128` (SPI 96), calls `png_set_clock(0)`.
  - `png_hal_set_smmu_clock(1)` (`stock` `0x611098`): sets `CRG+0x348[0]=1`, polls bit 0 up to 10x, clears `CRG+0x348[4]=0`. (Note: `png_hal_set_smmu_clock(0)` does not gate `0x348`.)
  - `png_set_clock(1)` (`stock` `0x61118c`): enables SMMU clk (`png_hal_set_smmu_clock(1)` first, deasserting `CRG+0x348[4]=0`), sets `CRG+0x84[0]=1`, polls bit 0 up to 10x, asserts `CRG+0x84[4]=1`, polls `PNG_RESET_BUSY (0x110)` bit 0 == 0 up to 20 ms (`sched_clock()/1e6`, `cmp r0, #19; bls`) while SMMU reset is deasserted, deasserts `CRG+0x84[4]=0`, delays `1 us` (`const_udelay(0x0020c49b)` = `udelay(1)`), initializes `0xf8c7f000` SMMU.
  - `png_set_clock(0)` (`stock` `0x6114c0`): asserts `CRG+0x84[4]=1`, if clk was on polls `0x110[0]==0` up to 20 ms, then gates `CRG+0x84[0]=0`. Called automatically in `png_osi_int_handle` (`0x6103dc`) upon `PNG_INT_DONE` completion (while `PNG_INT_ERROR` skips `0x6103dc` and wakes waiters directly at `0x6103e0`, leaving PNG clocked until next `png_hal_open`/suspend; unified `histb-png-{core,v4l2}.c` supersedes this by resetting after every job and gating clocks via runtime autosuspend on both completion and error).
  - `png_hal_open` (`stock` `0x611a6c`): `png_set_clock(1)` -> `png_hal_reset` -> `PNG_RDC_START (0x80)` -> `PNG_AXI (0x90) = 0x20441` -> `PNG_TIMEOUT (0x94) = 0x80008` -> `PNG_INT_MASK (0x104) = 0xffffffff` -> `PNG_ERROR_MODE (0x108) = 0xffff0000` -> `GFX_InitSmmu`.
  - `png_start_decode` (`stock` `0x60f828..0x6102e0`) supported image types & bit depths:
    - Gray (`color=0`): 1, 2, 4, 8, 16-bit (`0x60fa4c`: bitmask `0x00010116`)
    - RGB (`color=2`): 8, 16-bit (`0x60fba4`: `(depth-8) & ~8 == 0`)
    - CLUT (`color=3`): 1, 2, 4, 8-bit (`0x60fc24`), converted to RGB post-decode via `png_osi_clut_to_rgb` (`0x60e784`) -> **`png_gfx2d_blit` (TDE/GFX2D)**
    - AGray (`color=4`): 8, 16-bit (`0x60fcb4`)
    - RGBA (`color=6`): 8, 16-bit (`0x60fd34`)
    - Interlacing: `png_hal_set_img_info` (`0x61185c`) unconditionally clears `PNG_TYPE (0x10)` bit 16 (`bfc r2, #16, #1`); `png_hal_start_decode` (`0x612044`) clears bit 17 (`fun_sel = 0`).
  - `png_hal_set_transform` (`stock` `0x611884`; `802` `0x8b05f8` — identical):
    - `PNG_TRANSFORM (0x14)` bits: `0`=GRAY_MSB_FIRST, `1`=GRAY_EXPAND (+bit `16` replicate), `2`=GRAY_TO_RGB, `3`=ADD_ALPHA (+bit `18` use tRNS), `4`=STRIP_ALPHA, `5`=BGR, `6`=SWAP_ALPHA, `8`=STRIP_16 (+bit `17` strip mode), `9`=8TO4 (+bits `[21:19]` out fmt: ARGB4444/ARGB1555/RGB565/RGB555/RGB444). No pre-multiply bit exists in PNG HW.
    - `PNG_TRANS_COLOR0 (0x78)`: `([stTransform+16] << 16) | [stTransform+18]` (`0x611938..0x611948`).
    - `PNG_TRANS_COLOR1 (0x7c)`: `([stTransform+38] << 16) | [stTransform+20]` (`0x611928..0x61193c`).
  - `png_hal_set_tgt` (`stock` `0x611d60`): writes `PNG_TARGET_START (0x4c)` and `PNG_STRIDE (0x08)`, clears `PNG_BYPASS (0x98)` bit 5 (SMMU mode). Never writes `0x50` (`PNG_TARGET_END`).
  - `drv_png_dev_suspend` (`stock` `0x6107e8`) / `drv_png_dev_resume` (`stock` `0x61074c`): Suspend waits for active decode via `png_wait_decode_finish`, calls `png_set_clock(0)`; Resume (if open) calls `png_set_clock(1)`, restores RDC, AXI/timeout, `INT_MASK=0xffffffff`, `ERROR_MODE=0xffff0000`.

#### 3.2.2 Verified-Clean Items in `histb-png-{core,v4l2}.c`
- Core registers and constants match `stock`/`802`: `PNG_AXI=0x20441`, `PNG_TIMEOUT=0x80008`, `PNG_ERROR_MODE=0xffff0000`, `PNG_INT_MASK=0xffffffff`, `PNG_BYPASS=0x3f` (all 6 channels physical bypass), `PNG_RESET_BUSY=0x110[0]` (20 ms poll), `PNG_MAX_DIM=8191` (13-bit width/height fields in `0x0c`), 16-byte stride/target alignment, 32 KiB RDC dictionary, 256 KiB segment feeding & `PNG_RESUME`.
- `png_suspend()` (`histb-png-core.c`) cleanly takes `png->mutex`, calls `v4l2_m2m_suspend()`, `flush_workqueue()`, `synchronize_irq()`, then `pm_runtime_force_suspend()`.
- `png_decode()` resets the engine after every job and restores full register state before every job, so S3 resume cleanly restores operation.

#### 3.2.3 Bugs & Parity Gaps in `histb-png-{core,v4l2}.c`

1. **[PNG-P0-1] Transparency key component order verified on GK6323**
   - Factory `png_hal_set_transform` at `0x611928..0x611948` (stock) and `0x8b064c..0x8b0674` (ref802) places two struct halfwords in `PNG_TRANS_COLOR0`. The struct field names alone did not establish the hardware comparator order.
   - The asymmetric RGB key test on CM311-5 used `tRNS = (0x11, 0x22, 0x33)`. The matching pixel got alpha zero. The channel-swapped sample `(0x22, 0x11, 0x33)` stayed opaque. Keep red in the low halfword and green in the high halfword at `PNG_TRANS_COLOR0 (+0x78)`.

2. **[PNG-P1-1 — Resolved] 1/2/4-bit Grayscale, 16-bit Strip & 64 KiB Filter Buffer Enabled on GK6323**
   - **Resolution**: Unified `histb-png-{core,v4l2}.c` enables depth-transform support (`PNG_GRAY_MSB_FIRST`, `PNG_GRAY_EXPAND | PNG_GRAY_REPLICATE`, `PNG_STRIP_16`) and allocates `PNG_FILTER_SIZE(2)` (64 KiB) for `"goke,gk6323v100c-png"` matching `stock` (`0x60fa40..0x60fda4`) and `802`.

3. **[PNG-P1-2 — Resolved] Autosuspend Runtime PM, Balanced `runtime_suspend` IRQ & Fatal Reset `smmu_reset`**
   - **Runtime PM.** `png_runtime_suspend()` returns `-EBUSY` immediately for `PNG_HW_DMA_RUNNING` without changing the IRQ. From `PNG_HW_READY` it disables and synchronizes the IRQ with `disable_irq()` under `hw_lock` before draining. A drain or SMMU reset failure powers off the engine and returns `-EBUSY`. The IRQ remains disabled during quarantine and `PNG_HW_DMA_STUCK` drain retries. Only successful power-up in `png_restart()` re-enables it. Fatal `PNG_RESET_BUSY` recovery asserts both resets before gating clocks and retains DMA storage until a confirmed stop.

4. **[PNG-P2-1 — Closed] HW Output Transforms & Indexed (CLUT) PNGs**
   - All 11 output formats accept both non-indexed and indexed images up to 8191 per axis. For indexed images, `png_decode_indexed()` passes the selected FourCC to `gk_tde_blit_indexed()`. See [indexed-png.md](indexed-png.md) for the tile and DMA limits.
   - Adam7 interlacing and alpha pre-multiplication are confirmed **not** hardware PNG features in `stock`/`802`.
   - `PNG_TARGET_END (0x50)` is programmed to `base + stride * height - 1` (`stock` `png_hal_set_tgt` `0x611de8` omits writing it; hardware accepts it cleanly across all live-verified formats).

#### 3.2.4 GK6323 PNG output transform and live verification

Stock `png_hal_set_transform` at `0x611884` and ref802 at `0x8b05f8` use bit 4 of `PNG_TRANSFORM (+0x14)` to strip source alpha, bit 5 to reorder the colors, and bit 6 to move alpha. The non-packed mode selects the following memory orders.

| Output bytes in increasing address order | V4L2 format | Reorder bits |
| --- | --- | --- |
| R, G, B, A | `RGBA32` | none |
| B, G, R, A | `ABGR32` | 5 |
| A, R, G, B | `ARGB32` | 6 |
| A, B, G, R | `BGRA32` | 5 and 6 |
| R, G, B | `RGB24` | none |
| B, G, R | `BGR24` | 5 |

The vendor `hi_png_type.h` and `png_accelerate.c` give packed selectors 0 through 4. Set bit 9 and place the selector in [21:19]. On GK6323, this stage needs the RGBA intermediate even for RGB-only packed output. Retain existing alpha or set bit 3 to add it for a source without alpha. Setting bit 4 for a packed RGB565 output caused a buffer error on the board. With valid RGBA input and bit 5 clear, the packer put blue in the high color field. Set bit 5 as well as bit 9 to produce the named RGB layouts. The selector definitions are in `glinuz/hi3798mv100` revision `12aa0504880d518a9fa15800d4f7a305a1f94dc6`, `HiSTBLinuxV100R005C00SPC041B020/source/msp/api/png/png_hard_v2/hi_png_type.h`.

| Selector | V4L2 format | Little-endian word from most to least significant field |
| ---: | --- | --- |
| 0 | `ARGB444` | A4, R4, G4, B4 |
| 1 | `ARGB555` | A1, R5, G5, B5 |
| 2 | `RGB565` | R5, G6, B5 |
| 3 | `XRGB555` | X1, R5, G5, B5 |
| 4 | `XRGB444` | X4, R4, G4, B4 |

The row stride is `ALIGN(width * bytes_per_pixel, 16)`, with 4, 3 or 2 bytes per pixel. Program target end at `base + stride * height - 1`. Packed component bits are taken from the most significant bits of the decoded 8-bit channel. The other depth transformations and the target reset sequence still apply.

The CM311-5 run verified all 11 formats on six 7x3, non-interlaced fixtures (RGBA8, RGB8, RGB8 with tRNS, gray-alpha8, gray8, and RGBA16). All 66 combinations matched the reference on every visible channel. For the X formats the unused top bits were masked. All guards past `sizeimage` remained intact. To repeat, include unequal R and B and alpha on both sides of 0x80. For example, pixel `(0xf7, 0x48, 0x17, 0x86)` must yield the RGB565 word `0xf242` and ARGB4444 word `0x8f41`. For 16-bit source samples vary the low bytes and compare with the high bytes after depth stripping. Use CAPTURE MMAP with an additional 64 KiB guard allocation, query `bytesused`, and compare the defined bits in every visible pixel and the complete guard. All 11 non-indexed output formats (plus all 11 indexed output formats in [indexed-png.md](indexed-png.md)) are merged and enabled on GK6323 in the unified Linux 6.18 tree (`cm311-5-parity.md #39/#51`).

Indexed PNG uses both engines. See [the indexed PNG register and test contract](indexed-png.md).

---

### 3.3 VENC / VEDU V500 (`0xf8c80000`) — `802` vs `histb-venc-core.c` / `histb-venc-v500.c` / `histb-venc-v500-syntax.c`

#### 3.3.1 Reference Behavior Summary (`802` `android`)
- **Hardware Version & Capabilities (`venc_drv_get_capability` `0x8f96dc`, `check_config` `0x8f65b8`)**:
  - **HiVEDU V500** supporting **H.264/AVC** (`type=4`, Baseline/Main/High profiles; rejects Extended `profile=2`) and **H.265/HEVC** (`type=36`, Main profile). The reference driver exposes no JPEG/MJPEG encoding mode.
  - Resolution: **256x128 min** to **1920x1088 max**, up to **60 fps**, bitrate **32 kbps – 50 Mbps**, 16 concurrent channels.
- **CRG & Reset Sequence (`drv_venc_pdt_open_hardware` `0x90d5fc`, `drv_venc_pdt_reset_hardware` `0x90d578`, `drv_venc_pdt_close_hardware` `0x90d524`)**:
  - Open: `CRG+0x32c = 1` (SMMU clk), `CRG+0x8c = 0` then `CRG+0x8c = 3` (core clk bit 0 + AXI clk bit 1 + mux bit 8 = 0 -> **240 MHz**).
  - Reset: pulse `CRG+0x32c[4]` (5 us assert, 10 us post-deassert), then pulse `CRG+0x8c[4]` (5 us assert, 10 us post-deassert).
  - Close: `CRG+0x32c = 0`, `CRG+0x8c = 0`.
- **Frame Programming (`drv_venc_hal_ddrcfg_reg` `0x90b290..0x90cd60` & helpers)**:
  - Automated symbolic comparison of all 190 `image[]` stores and all direct MMIO stores in `drv_venc_hal_ddrcfg_reg` against `histb-venc-v500.c` verified **exact structural parity** for `image[0x00..0x170]`, `g_h264_lambda_ssd/sad`, `g_h265_lambda_ssd/sad`, `drv_venc_hal_set_tunl_read_intvl`, `drv_venc_hal_set_mode_by_profile`, `reg_constraint_for176x144`, `cfg_sw_l0_size`, `cfg_str_fmt`, `ddrcfg_cabac_slcher_part2_seg*`, `venc_hal_cfg_smmu_reg`, and `drv_venc_hal_read_reg` (`0x3004`, `0x31c0/31c4`, `0x37c0/37c8/37cc`, `0x3840`, `0x3844..0x38c0`, `0x3ac4/3ac8/3acc/3ae4/3ae8`), **EXCEPT for the specific GK6323 divergences listed below**.
- **S3 PM (`venc_drv_suspend` `0x8f99a8`, `venc_drv_resume` `0x8f9bb0`, `venc_drv_efl_suspend_vedu` `0x901d70`, `venc_drv_efl_resume_vedu` `0x901ed4`)**:
  - Suspend stops all active channels (`venc_drv_stop_receive_pic`), calls `venc_drv_efl_suspend_vedu` -> disables interrupts, closes VEDU hardware (`0x32c=0, 0x8c=0`).
  - Resume re-opens hardware (`drv_venc_board_init` -> open + reset), refreshes SMMU page table addresses, restarts previously running channels.

#### 3.3.2 Verified-Clean Items in `histb-venc-core.c` / `histb-venc-v500.c` / `histb-venc-v500-syntax.c`
- MMIO base (`0xf8c80000`, `0x10000`), IRQ (SPI `101`), CRG clocks (`core`, `axi`, `smmu`), resets (`core` `0x8c:4`, `smmu` `0x32c:4`), and DTSI `assigned-clock-rates = <240000000>` (`0x8c[8]=0`) match `802`.
- `histb_venc_runtime_resume()` and `histb_venc_reset_engine()` (`histb-venc-core.c`) match `802`'s SMMU-before-core reset deassert ordering and 5 us / 10 us delays.
- `histb_venc_complete_v500()` (`histb-venc-core.c`) and `histb_venc_collect_v500()` (`histb-venc-stream.c`) use the `802` readback and stream layout (`drv_venc_hal_read_reg` at `0x90a7ec`), with the GK6323 H.264 activity correction in section 3.3.3.
- `g_h264LambdaSsd/Sad` and `g_h265LambdaSad` tables (`histb-venc-v500.c`) are 100% bit-identical to `802`.
- `histb_venc_v500_hevc_parameter_sets()` / `histb_venc_v500_hevc_slice()` / `histb_venc_v500_h264_slice()` (`histb-venc-v500-syntax.c`) match `802` `h265e_make_vps`/`sps`/`pps`/`slice_head` and `h264e_make_slc_hdr`. Linux replaces the invalid `802` HEVC level value `0` with `153` (level 5.1) or `156` (level 5.2) according to bitrate.
- `histb_venc_probe()` uses `pm_runtime_use_autosuspend` (1000 ms delay) and `pm_runtime_set_suspended()` — VENC clocks are properly gated when idle (matching JPGD and PNG, which likewise use 1000 ms autosuspend runtime PM).

#### 3.3.3 Bugs & Parity Gaps in `histb-venc-*`

1. **[VENC-P0-1 — Resolved] `VEDU_VCPI_MODE` (`regs + 0x001c`) Bits `[29:28] = 3` (`0x30000000`)**
   - **Resolution**: Unified `histb-venc-v500.c` sets `0x30000000` in `VEDU_VCPI_MODE` matching Ref802 `cfg_vcpi_mode` (`0x90d3c0..0x90d47c`).

2. **[VENC-P0-2 — Resolved] S3 Suspend Serialization Against `watchdog_work` and IRQ Thread**
   - **Resolution**: Unified `histb_venc_suspend()` (`histb-venc-core.c`) executes `v4l2_m2m_suspend()` -> `synchronize_irq(venc->irq)` -> `cancel_delayed_work_sync(&venc->watchdog_work)` -> `pm_runtime_force_suspend(dev)` (with rollback on error). On resume a failed `pm_runtime_force_resume()` marks streaming queues in error. Dispatch resumes, but jobs cannot run until the clocks recover.

3. **[VENC-P1-1 — Resolved] GK6323 Ref802 Tuning Tables & AVBR HEVC P-Frame DDR-Cfg Lambda Path**
   - **Resolution**: Unified `histb-venc-v500.c` applies Ref802 GK6323 `v500_defaults` (`0x263=1, 0x3c9=0`) and HEVC protocol defaults (`0xc9=0, 0xcb=4, 0xcd=45, 0xce=255, 0xcf=255`), and populates `image[0xad..0xfc]` in DDR-config memory using Ref802's QP-dependent offset (`0x90c654..0x90c718`).

4. **[VENC-P1-2 — Resolved] Bypass `SMMU_SCR = 0x30001` & Masked Fault Lines in `histb_v500_configure()`**
   - **Resolution**: `v500_cfg_smmu()` (called by `histb_v500_configure()`) and `histb_v500_bypass()` in `histb-venc-v500.c` directly write `0x30001` (`glb_bypass=1, int_en=0`) to `+0xf000` and mask/clear `0xf` on `+0xf010/+0xf01c/+0xf020/+0xf02c` whenever `!config->smmu.ns_table` (GK6323 physical bypass).

5. **[VENC-P1-3 — Resolved] V500 Buffer-Full IRQ Bit (`BIT(2)`) in RC Frame-Drop Accounting & Recode**
   - **Resolution**: Unified `histb-venc-core.c` defines `.int_drop_mask` per backend (`BIT(1) | HISTB_VENC_INT_BITS_OVERFLOW` on CV200, `BIT(2) | HISTB_VENC_INT_BITS_OVERFLOW` on V500) so `histb_venc_irq_thread()` accounts for V500 `BIT(2)` buffer-full and triggers same-frame AVBR overflow recode on `status & (BIT(2) | BIT(3))`.

6. **[VENC-P2-1 — Partial] V500 Supported Controls and Rate-Control Boundaries**
   - **Capabilities**: Packed 4:2:2 (`YUYV/UYVY/YVYU`), planar 4:2:0 (`YUV420/YVU420`), 4-slot H.264/HEVC `MAX_MB` row splitting, and active Ref802 AVBR (`avbr_active=true`) with same-frame hardware overflow recode (`status & (BIT(2)|BIT(3))`) passed the earlier CM311-5 hardware run.
   - **Control limits.** The retail OMX AVC setter tests `nBFrames`
     at `0x4796` and rejects a nonzero value before hardware submission.
     This establishes the front-end policy only.
     The Ref802 ISR at `0x9014e4..0x901598` describes interrupt
     handling. On GK6323 the command list places regions before
     `image[0x53]`, where motion tuning starts. Both codecs passed
     [region and refresh checks](#336-gk6323-v500-regions-and-refresh).
     See the [B-picture tests](#337-gk6323-v500-b-picture-tests)
     for the limit on reference selection.
   - **H.264 activity.** The Ref802 path at `0x90aac8..0x90aaf8` adds
     `0x3acc` to the intra count. On this chip it changed between two reads
     after DONE, making a 3,600-macroblock picture appear to exceed its
     size. In 87 decoded 720p frames, `(0x3ac8 + 0x3ae8) / 4` counted
     Intra NxN and `0x3ae4 / 4` counted Intra16x16. Both matched FFmpeg
     for every picture across 313,200 macroblocks. The 36 IPCM blocks
     in one test frame are separate. Feedback and trace reports use the
     same counters. The frame-size check stays active.
   - **CBR.** GK6323 uses the shared GOP budget in `histb-venc-rc.c`
     and the V500 thresholds in `vedu_drv_rc_is_need_recoding`
     (`0x91484c`) and `vedu_drv_rc_start_qp_change` (`0x914938`).
     The first completed attempt can be retried above 1.5 times the
     I-picture budget or twice the P-picture budget. An overflow uses
     the list-buffer estimate. All retries share one deadline, three
     retry slots, one QP range and one pair of queued buffers.
     The reference indices and sequence advance once per picture.
     Only the last accepted attempt commits to rate history.
     Fixed QP stays fixed, and AVBR retains overflow-only retries.
   - **AVBR picture QP.** Active AVBR always honors the current V4L2
     `MIN_QP`/`MAX_QP` controls for H.264 and HEVC. Both codecs default to
     `10..51` on open and accept any bounds within `0..51` with `min <= max`.
     The stock Ref802 window was `20/24/26..48`. Linux uses those bounds
     only when userspace selects them through V4L2. Changing the bounds
     preserves mid-GOP history and same-frame retries. Before `open_set_qp()`
     and `open_set_target()`, `histb-venc-avbr-policy.c` writes the bounds to
     RC offsets `0x004/0x008`, adding two for HEVC I-frames only (up to 53).
     `picture_qp()` removes the bias and clamps the result to the active
     picture range on both the first attempt and retries.
   - **Frame rate.** Active AVBR budgets bits at an integer `1..60 fps`
     using `DIV_ROUND_CLOSEST(fps_num, fps_den)`, matching Ref802
     `venc_drv_efl_rc_attr_init` at `0x8ff5ac`. H.264 SPS/VUI retains exact
     fractional timing. HEVC VPS/SPS follow Ref802 with
     `vps_timing_info_present_flag = 0` and `vui_parameters_present_flag = 0`.
   - **AVBR arithmetic.** `histb-venc-avbr-model.h` uses 64-bit intermediates
     for bitrate scaling, GOP and weighted frame budgets, feedback and
     retry estimates. Scaled GOP and target bit counts saturate when narrowed
     to 32 bits. `list_retry_base()` multiplies target bits by 20 for four
     slots or 15 for one in 64 bits, converts to bytes, rounds up to a
     64-byte boundary and saturates at `U32_MAX`. Up to three overflow retries
     use multipliers `3/4/5` and advance the threshold with
     `(88ULL * threshold) >> 6`. The former `U32_MAX / 88` cutoff is gone.
     The model still stops on a stalled threshold or unchanged QP.
   - **V500 target fields.** `histb-venc-v500.c` saturates the target per
     H.264 16x16 macroblock or HEVC 32x32 CTU at 20 bits (`0xfffff` at
     `regs + 4 * 0x93`). It caps the per-row target at 25 bits
     (`0x1ffffff`) before shifting it left by six into `image[0x9d]`.

**720p CBR on CM311-5.** At 35 Mbit/s the previous driver rejected
four H.264 pictures with DONE status and lost the first HEVC picture
to buffer overflow. With the activity fix all four H.264 pictures
decoded. HEVC recovered the same IDR at QP 13 after QP 7 filled the
buffer. A full-range noise fixture used all three HEVC retries
(7, 13, 20, 28). Both codecs re-encoded an oversized P picture with
either one slot or four row slices. In the 75-frame moving scene
at 25 fps and a 2 Mbit/s target the rates remained 1,897.1 kbit/s for
H.264 and 1,848.3 kbit/s for HEVC. These measurements cover those
sequences. The [host test](../../../../tests/test_venc.py) checks
the counter selection, QP limits, retry thresholds and RC token.

The HEVC VPS and SPS use Main tier level 5.1 through 40,000,000 bit/s
and level 5.2 above that threshold. The syntax writer rejects rates above
60,000,000 bit/s. The V4L2 bitrate control has its own lower ceiling of
`50 * 1024 * 1024` bit/s. The 12-group V500 hardware suite decoded 239/239 frames
and exercised AVBR retries, rate-control changes, DMA-BUF import and abrupt
close. See rows #40 and #41 in [the board ledger](cm311-5-parity.md).
Shutdown during an active encode still needs a hardware test.

A separate CM311-5 probe on 2026-12-29 kept the V500 command page physical
and translated source, reconstruction and bitstream addresses through
the V500 SMMU. Buffer IOVAs started at or above `0x80100000`. For both
H.264 and HEVC, one 128×128 IDR and one P frame decoded to the exact
detiled reconstructions (98,304 bytes total). The probe reset the core
and SMMU between launches and reapplied translations while retaining the
reference buffers. Its earlier run without reset reported invalid length
and tail values on the second launch.

A later probe followed the production register read and IRQ acknowledge
order. Each IDR/P pair ran without an intervening reset. The 262-byte
H.264 and 612-byte HEVC streams matched the reset run byte for byte.

A follow-up isolated the polling probe's second-frame failure. The old
sequence saw DONE but read 1 for both length and tail. Changing feedback
reads or interrupt acknowledgement alone left the failure in place.
Reading V500 command address `+0x118` once after SMMU setup and before
clearing interrupts and writing START restored both P frames. H.264
returned `0x80/0x8001000a` and HEVC returned `0xc0/0x80010004`.
All 524,288 snapshot bytes matched the previous continuous run.
The production driver uses a threaded IRQ and checks the final slot.

In a separate IDR test the command register pointed to physical page A.
The page table mapped that address to page B. Both commands were valid
and differed only in their output addresses. Only A's buffer received
the stream. The probe restored `SMMU_SCR = 0x30001` for physical bypass.

#### 3.3.4 GK6323 V500 packed and planar input

The ref802 kernel's `cfg_str_fmt` at `0x90d2e8` places the storage mode in bits [9:6] and the package selector in [23:16]. The encoder converts `store=1` to mode 6 and `store=2` to mode 3 (`0x90d370..0x90d390`). Direct mode writes `VEDU+0x11c`. The DDR configuration writes `image[0x3b]`. Both retain the tuning flag at bit 14.

| V4L2 OUTPUT format | Storage mode | Package or order | DMA buffer layout |
| --- | ---: | --- | --- |
| YUYV | 6 | `0xd8` | Y0/Cb/Y1/Cr byte groups |
| UYVY | 6 | `0x8d` | Cb/Y0/Cr/Y1 byte groups |
| YVYU | 6 | `0x78` | Y0/Cr/Y1/Cb byte groups |
| VYUY | 6 | `0x2d` | Cr/Y0/Cb/Y1 byte groups |
| YU12 (`YUV420`) | 3 | Y, Cb, Cr | One buffer with three contiguous regions |
| YV12 (`YVU420`) | 3 | Y, Cr, Cb | One buffer with three contiguous regions |

Each two-bit pair in the selector gives the byte position for one
sample in the order Y0, Y1, Cb, Cr from the least significant pair.
For VYUY the positions are 1, 3, 2, 0. With alternating adjacent luma
values, VYUY matched the NV12 reference byte for byte over three H.264
and three HEVC frames. Independent decoding of the two streams recovered
the component order. GK6323 appends VYUY at OUTPUT index 9. The CV200
and standard MV310 lists retain seven and four formats respectively.

For packed input, align the byte stride to 16, at least twice the pixel width. Set the Y address to the packed buffer and leave the chroma addresses and stride zero. For planar input, align the luma stride to 32 bytes so the half-stride chroma rows remain aligned. Each chroma plane has half the frame height. Program Cb and Cr addresses in their corresponding slots for either plane order. Linux validates the whole single-plane allocation before launch and keeps existing semiplanar inputs supported.

The ref802 DDR sequence at `0x90b8bc..0x90b8e4` programs the Y, Cb and Cr addresses in `image[0x1a..0x1c]` and the stride pair in `image[0x1f]` as `y_stride << 16 | chroma_stride`.

On CM311-5 the test module encoded three constant frames per case at 320x240 with frame rate control disabled. Use quadrants split at x=160 and y=128 with Y/Cb/Cr values (64,66,188), (100,156,91), (144,98,164), and (196,183,72). The five added input modes produced the same Annex-B bytes as NV12 for each of H.264 and HEVC, for 12 cases including the two baselines. The reference streams decoded and the interior luma/chroma values matched within three sample levels. Earlier acceptance also covered `avbr_active` toggling and S3. The [board ledger](cm311-5-parity.md) records the subsequent 12-group V500 run under `#40–41`.

#### 3.3.5 GK6323 V500 row splitting

Ref802 `drv_venc_hal_ddrcfg_reg` (`0x90b500..0x90b520`) packs
`split_enable << 17 | BIT(16) | (rows - 1)` into `image[2]`.
The normal `list_buf_get_write_buf` path (`0x90ed10..0x90ee64`)
supplies four separately aligned output slots for row splitting and one
for single-slice encoding. For each slot the byte count is
`(readl(0x3844+8*i) & GENMASK(28,0)) - (readl(0x3848+8*i) & 0x7f)`,
with the frame-end flag at bit 31 of the second word. Ref802 reads the
pairs at `0x90a858..0x90aa94`. Keep the slice-done IRQ masked for frame
completion. Validate every used slot and the final flag before compacting
bytes. Strip per-slot padding and prepend parameter sets once to the frame.

The V4L2 MAX_MB control uses codec-native blocks. Divide its value by
the number of blocks per row, using 16x16 blocks for H.264 and 32x32 CTUs
for HEVC. Reject a limit below one row or requiring more than four slots.
A limit covering the whole frame uses one slot. Ref802
`list_buf_cal_slc_size` (`0x90fb64`) selects 32-pixel HEVC rows.
Its HEVC template (`0x903eb8..0x904048`) leaves the first-segment
flag and CTB address to the engine, and the PPS elects independent slices
(`0x90485c`). The in-tree Wave5 driver also uses MAX_MB for native CTUs.

For a 320x240 source, H.264 limits 80 and 100 gave first macroblocks
0/80/160/240 and 0/100/200, checked across three frames per mode. NV12
and YUYV produced identical four-slice bytes. HEVC limits 20 and 30 gave
CTB addresses 0/20/40/60 and 0/30/60 across three frames per mode.
All streams decoded with FFmpeg. The single-slot baselines matched the
previous outputs. The driver rejected excess slots at STREAMON.

#### 3.3.6 Separate slice delivery

The 802 interrupt path at `0x9014e4` publishes a slice before completing
the picture. On GK6323 enabling just `INT_MASK[1]` produced only DONE.
Setting `VCPI_MODE[5]` at `+0x1c` as well produced three `0x2` interrupts
and a final `0x3` on a four-slice picture. The length table acquired one
new entry per interrupt. The ready V4L2 input keeps the separate producer
tunnel off at `image[0x78][28]`.

`V4L2_CID_HISTB_VENC_SLICE_OUTPUT` defaults to zero. With MAX_MB it
selects two to four independently queued destinations. The driver holds
the source, watchdog and frame-level rate control through DONE. It
acknowledges early completions, returns each completed slice in place and
handles coalesced completions on DONE. Plane zero's `data_offset` skips
reserved headroom. IDR parameter sets precede only the first slice.
The capture sequence advances per slice, the source sequence per picture.
A shared timestamp identifies the picture. Separate output precludes
same-picture retries. Frame mode keeps both CBR and AVBR retry paths.
See `Documentation/userspace-api/media/drivers/histb-venc.rst` in Linux.

With the RAM-loaded driver both codecs delivered 128 slices across
40 pictures, including fixed QP, CBR and VBR. Each first slice reached
userspace before the OUTPUT buffer. All pictures decoded with strict
FFmpeg error handling. For 1080p two-slice output, median first-to-last
time was 9.62 ms for H.264 and 10.09 ms for HEVC. Four DMA-BUF
destinations reproduced the first three MMAP frames byte for byte.
Stopping after slice one and restarting returned a fresh IDR. The
whole-picture control retained one hardware retry per codec and matched
the reference bytes. [Host tests](../../../../tests/venc_stream.c)
exercise geometry, length bounds, padding and the final flag.

#### 3.3.6 GK6323 V500 regions and refresh

The list uses word indices relative to the start of the picture image.
Both controls are optional and fixed while CAPTURE streams. V4L2 setup
checks the grid against the active crop again at STREAMON.

| Words | Meaning |
| --- | --- |
| `0x40` | Bit 24 with a nonempty eight-bit region mask in bits 7..0 |
| `0x41..0x42` | Four byte lanes per word. Each low seven-bit field is a signed QP offset. |
| `0x43..0x4a` | Width in the low half, height in the high half |
| `0x4b..0x52` | Horizontal origin in the low half, vertical origin in the high half |
| `0x91..0x92` | Raster start and count of units forced intra on this P picture |

Region coordinates use 16×16 blocks for both codecs. Eight disjoint
records accept offsets of −30..−1 or 1..30. A zeroed entry stays
inactive. Opposite offsets on entries 0 and 7 reversed the decoded
error gradient in fixed-QP and CBR runs. At 640×384 the eight-record
test covered odd and even origins and four slices. All 7,680 H.264
macroblocks matched the requested QP. Of 30,720 HEVC samples on an
8×8 grid, all 30,676 with a coded group delta matched. At 44 positions
the decoder had to infer QP before any residual was coded in the group.
Eight inferred values differed. Median decoded error increased with QP
across all eight regions and the background in each active case.

Refresh counts H.264 macroblocks or 32×32 HEVC coding tree units.
A nonzero `INTRA_REFRESH_PERIOD` divides the grid into contiguous
ranges spanning that many P pictures. Otherwise H.264 can use
`CYCLIC_INTRA_REFRESH_MB` with a shorter final range. The first P
after IDR has index one. Retries and slices keep the same index.
With B pictures enabled, the driver counts reference pictures instead
of using display POC. A non-reference B never consumes a refresh range.
Eleven V4L2 trials on static input covered 70 pictures, including
periods 1, 4 and 7, a 173-block count, a forced IDR and a combined
ROI and four-slice run. Independent decoding matched every expected
location across 37,440 macroblocks and 7,440 coding tree units.

With HEVC reordering, a four-picture period on a static 640×384 input
exposed repeated ranges. POCs 2, 4, 6 and 8 covered only 120 of 240
units on P pictures. Counting anchors covered all 240 once. A second
sequence checked a seven-picture period across a forced IDR. The two
static sequences covered 7,680 positions. Including a 720p AVBR run
with ROI and slices, VDH and software decoding matched on all 41
pictures.
See [the host cases](../../../../tests/venc_stream.c) and Linux
`Documentation/userspace-api/media/drivers/histb-venc.rst`.

#### 3.3.7 GK6323 V500 B-picture tests

**Reference fetch.** On MV033V02 the frame selector at `+0x1c[11:10]`,
the reference count at bit 14, the two search windows and the picture
order values read back correctly. All 21 words `image[0x26..0x3a]`
matched their registers. Separate test mappings recorded reads of the
first reference surface and its motion data only. Changing the second
surface left the HEVC stream identical.

At 352×288 the V500 command words `0x8b..0x96` matched all 12 live
registers at `0x644..0x670` for five H.264 and five HEVC pictures.
The first four words held the search window sizes. Registers `0x65c`
and `0x660` held the cyclic refresh start and count. They followed
99 macroblocks per P picture for H.264 and 24, 25, 25, 25 coding tree
units for HEVC. A second independent window bank has not been
demonstrated on this part. The two frame addresses alone do not
establish bidirectional motion search.

H.264 returned `0x40` (timeout) and no stream even when only the first
or last of 960 macroblocks could use inter prediction. Forcing every
block intra worked. Providing an exact midpoint also failed to produce
an inter B picture. H.264 therefore retains I/P.

**HEVC prediction.** Set `V4L2_CID_MPEG_VIDEO_B_FRAMES` to one before
STREAMON to enable a non-reference B picture between anchors. The CPU
forms the rounded average of the two tiled reconstructions, exactly the
predictor for zero-vector bidirectional merge and skip. Using either
anchor alone failed the reconstruction check. V500 performs block
selection, residual coding, reconstruction and bitstream output.

One cached DMA allocation holds both anchors and their midpoint. Transfer
ownership to the device before the first IDR and after CPU access. Compute
the predictor once because B output reuses the older anchor. Only I and
P advance the reference and motion rings. The command and motion buffers
stay coherent. Averaging a 640×384 picture took about 13.7 ms on coherent
memory and about 0.6 ms with cached surfaces and DMA synchronization.

The SPS allows one reordered picture. For display positions 0 to 4 the
encoder returns I0, P2, B1, P4, B3 with the original timestamps. B frames
use `TRAIL_N` and reference the preceding and following picture. A forced
IDR or drain closes a pair without crossing the boundary. A lone input on
STOP becomes P. Separate slice delivery is incompatible with replacing
the whole picture before publication.

Some explicit B vectors lacked the required `inter_pred_idc`. Before
delivery the driver checks the selected fine-motion counts at `0x3ad4`,
`0x3af4` and `0x3b10`. On a nonzero count it re-encodes the B picture
using intra blocks and restricts subsequent merge candidates to 32×32
until the next IDR. [Host tests](../../../../tests/venc_bframe.c) check
all byte pairs, anchor rotation, the retry and actual slice words.

**Board results.** Independent decoding matched the reconstructed Y and
UV checksums and the on-board VDH across 77 pictures at 320×192, 640×384,
1280×720 and 1920×1080. Of 27 B pictures, 23 used both references and
four used only intra blocks. All 64,418 skip and 37,351 other merge units
used the adjacent POCs with zero vectors. The tests covered fixed QP,
CBR, AVBR, forced IDR, a bitrate change, STOP, ROI, cyclic refresh and
row slices. Sixteen default I/P pictures retained their previous bytes.

At 1080p and equal QP, the 91-frame textured fade shrank from 6,050,501
to 4,101,494 bytes at about 33 frames/s. The 31-frame pan at 15 pixels
per frame grew from 5,518,726 to 8,068,708 bytes. On that pan limiting
merge sizes after the first retry reduced retries from 15 to one and
raised B-mode throughput from 20.36 to 24.74 frames/s. I/P reached
29.67 frames/s. These measurements apply to the two generated sequences.

---

## 4. Unified Implementation Status & Architectural Boundaries

See the [CM311-5 ledger](cm311-5-parity.md) for measured results by build and release.

- **JPGD** supports `SOF0` and `SOF1`, scale factors of 1, 1/2, 1/4 and 1/8, and `NV21`, `NV61`, `GREY` and `NV42` output. Native vertical 4:2:2 (`GK4V`) requires `diag_422v=1`. The MMAP-only CAPTURE queue exports via `VIDIOC_EXPBUF` and retains buffers after an unconfirmed reset. GK6323 supports native line notifications (`0x138/0x13c`) and per-frame luma statistics (`0x114/0x118`).
- **VENC V500** supports packed and planar input, four-slot row splitting, active AVBR, same-frame overflow retries, live QP bounds and rate-control state reset on `CBR↔VBR` changes. The physical bypass settings are `+0xf000 = 0x30001` and `+0xf010/+0xf020 = 0xf`. GK6323 also supports eight regions and cyclic intra refresh. H.264 uses I/P. HEVC can also use [zero-motion B pictures](#337-gk6323-v500-b-picture-tests).
- **PNG** accepts dimensions up to 8191 per axis. TDE expands indexed rows into all 11 negotiated formats in bounded bands. The MMAP-only CAPTURE queue exports via `VIDIOC_EXPBUF`. A `PNG_RESET_BUSY` timeout pins `active_capture` and the coherent segment, dictionary, filter and index buffers until reset is confirmed.
