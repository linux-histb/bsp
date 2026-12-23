# GK6323V100C Media Engines RE Parity Audit: JPGD, PNG, VENC/VEDU (V500)

- **Target SoC / Board**: Goke GK6323V100C (`SYS_CTRL+0xee0 == 0xc3010200`, `PERI_CTRL+0x840[20:16] == 26`) — CM311-5 (`gk6323v100c-cm311-5.dts`)
- **Reference Binaries Audited**:
  - Retail CM311-5 kernel (`stock`, load base `0xa0008000`) & `stock.sym`
  - Reference 802 Android kernel (`android`, load base `0xc0008000`) & `android.sym`
  - Userspace JPEG HAL `vendor802.img.dir/lib/libgk_jpeg.so` (Thumb-2) & `libgk_msp.so`
  - Factory bootloader `fastboot.arm` / `fastboot.ub`
- **Linux 6.18 Sources Audited (Read-Only)**:
  - `arch/arm64/boot/dts/goke/gk6323v100c.dtsi` & `gk6323v100c-cm311-5.dts`
  - `drivers/clk/hisilicon/crg-hi3798mv310.c`
  - `drivers/media/platform/hisilicon/histb-jpgd.c`, `histb-jpgd-jpeg.h`
  - `drivers/media/platform/hisilicon/histb-png.c`
  - `drivers/media/platform/hisilicon/histb-venc-core.c`, `histb-venc-v500.c`, `histb-venc-v500-syntax.c`, `histb-media-smmu.c`

---

## 1. Executive Summary & Priority Triage

| ID | Engine | Severity | Issue Summary | Primary Source Location |
|---|---|---|---|---|
| **VENC-P0-1** | VENC | **P0** | `VEDU_VCPI_MODE` (`0x001c`) omits mandatory bits `[29:28] = 3` (`0x30000000`) set unconditionally by `802` `cfg_vcpi_mode` | `histb-venc-v500.c:473-490` |
| **VENC-P0-2** | VENC | **P0** | S3 suspend race: `histb_venc_suspend()` lacks `synchronize_irq()` + `cancel_delayed_work_sync(&venc->watchdog_work)` before `pm_runtime_force_suspend()` | `histb-venc-core.c:3083-3094` |
| **PNG-P0-1** | PNG | **P0 (VERIFIED ON SILICON)** | Live GK6323V100C silicon test with RGB `tRNS=(0x11,0x22,0x33)` confirmed `(0x11,0x22,0x33)->A=0x00` and `(0x22,0x11,0x33)->A=0xff`: `trns_red_low = true` (`green<<16 \| red`) is bit-exact on GK6323 hardware | `histb-png.c:405-408, 991` |
| **JPGD-P1-1** | JPGD | **P1** | GK6323 rejects SOF1 (`0xc1`, extended sequential 8-bit Huffman) because `extended_sequential` is only enabled for `hi3798cv200-jpgd` | `histb-jpgd.c:1032-1035` |
| **PNG-P1-1** | PNG | **P1** | GK6323 rejects 1/2/4-bit grayscale & 16-bit PNGs (and halves filter buf) because `png->cv200` excludes `gk6323v100c-png` despite full HW support in `stock`/`802` | `histb-png.c:257, 956, 1005` |
| **VENC-P1-1** | VENC | **P1** | `histb-venc-v500.c` inherits MV310 tuning: 3 word diffs in `v500_defaults`, 5 word diffs in HEVC protocol defaults, and broken AVBR HEVC P-frame lambda path (writes MMIO instead of DDR-cfg `image[0xad..0xfc]`) | `histb-venc-v500.c:236-352, 434-438, 783-795` |
| **JPGD-P1-2 / PNG-P1-2** | JPGD / PNG | **P1** | Permanent idle clock leak (`pm_runtime_get_noresume()` held from `probe` to `remove`); `runtime_suspend` error paths leak disabled IRQ depth; `png_decode` fatal reset path omits `smmu_reset` assert | `histb-jpgd.c:955-961, 1127`; `histb-png.c:471-475, 914-924, 1058` |
| **VENC-P1-2** | VENC | **P1** | `histb_v500_configure()` transiently writes `INT_MASK = 0xcf` (enabling EOS bit 1) and `SMMU_SCR = 0x30008` (non-bypass with TTBR=0) before caller overwrites both | `histb-venc-v500.c:425, 892-905` |
| **VENC-P1-3** | VENC | **P1** | `histb_venc_irq_thread()` uses CV200 `BIT(1)` (`HISTB_VENC_INT_BUF_FULL`) for V500 RC frame-drop accounting instead of V500 `BIT(2)` | `histb-venc-core.c:135, 1299-1301` |
| **JPGD-P2-1** | JPGD | **P2** | Missing HW features: 1/2, 1/4, 1/8 downscale (`REG_SCALE 0x40`), native 4:2:2V / 4:4:4 (`NV42`) output (`OUTTYPE=0`), low-delay slice mode (`0x138`/`0x13c`), luma sum (`0x118`) | `histb-jpgd.c:105-110, 449-457` |
| **PNG-P2-1** | PNG | **P2** | Missing HW transforms: `BGR` (`BIT(5)`), `SWAP_ALPHA` (`BIT(6)`), `STRIP_ALPHA` (`BIT(4)`), RGB565/ARGB4444/ARGB1555 (`BIT(9)+bits[21:19]`); no CLUT (`color==3`) TDE/SW path | `histb-png.c:257, 309-325` |
| **VENC-P2-1** | VENC | **P2** | V500 backend disables silicon-supported features: packed YUV 4:2:2 (`YUYV`/`UYVY`/`YVYU`) & planar 4:2:0 (`YUV420`), multi-slice (`image[2]`), 8-region ROI, cyclic intra-refresh, AVBR, HEVC VUI timing | `histb-venc-core.c:3120-3131`; `histb-venc-v500-syntax.c:179` |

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
| **JPGD** | `0xf8c40000` (`stock` `0x560fe0`: `0x6f0`; DTSI `0x10000`; drv min `0x6c0`) | `0xf8c4f000` (`0x364`) | `129` -> SPI `97` -> DTSI `97` (`gk6323v100c.dtsi:801`) | `0x7c` (clk bit 0, rst bit 4) | `0x334` (clk bit 0, rst bit 4) | Fixed gate (no mux) |
| **PNG** | `0xf8c70000` (`stock` `0x6116ac`: `0x120`; DTSI `0x10000`; drv min `0x120`) | `0xf8c7f000` (`0x364`) | `128` -> SPI `96` -> DTSI `96` (`gk6323v100c.dtsi:813`) | `0x84` (clk bit 0, rst bit 4) | `0x348` (clk bit 0, rst bit 4) | Fixed gate (no mux) |
| **VENC (V500)** | `0xf8c80000` (`802` `0x90abdc`: `0xf700` incl. SMMU; DTSI `0x10000`) | `0xf8c8f000` (`+0xf000`) | `133` -> SPI `101` -> DTSI `101` (`gk6323v100c.dtsi:825`) | `0x8c` (core bit 0, AXI bit 1, rst bit 4, mux bit 8) | `0x32c` (clk bit 0, rst bit 4) | `0x8c[8]=0` -> **240 MHz** (`802` `0x90d5fc` writes `0x8c=3`; DTSI:831 assigns `240000000`) |

### 2.3 CRG S3 Syscore & DMA / CMA Interaction — VERIFIED CLEAN
- `crg-hi3798mv310.c:1061-1067` saves and restores all 6 CRG registers (`0x7c, 0x84, 0x8c, 0x32c, 0x334, 0x348`) in `gk6323_crg_pm_regs[]` during `gk6323_crg_syscore_suspend/resume`. In particular, VENC `0x8c` bit 8 (240 MHz mux) is preserved across S3 without requiring `clk_set_rate()` in `histb_venc_resume()`.
- `gk6323v100c-cm311-5.dts:42-45, 88-93` exposes 2 GiB RAM (`0x0..0x80000000`, strictly 32-bit) and sets `media_smmu_mem` (`0x28000000..0x3fffffff`, 384 MiB) as `linux,cma-default`. All three drivers use `vb2_dma_contig` / `dma_alloc_coherent` with `DMA_BIT_MASK(32)` and physical SMMU bypass (`histb-media-smmu.c` is unused on GK6323, which only runs on CV200). `&venc` explicitly binds `memory-region = <&media_smmu_mem>`, and `&jpgd`/`&png` inherit the default CMA pool.
- `fastboot.arm` (`0x86720..0x869e8`) never maps or writes `0xf8c4f000`, relying solely on `SMMU_SCR.glb_bypass = 1` reset default plus `JPGD_MMU_BYPASS (0x134) = 0x1ff` after CRG `0x334` reset deassert. This confirms physical bypass works cleanly without touching `0xf8c4f000` / `0xf8c7f000` after SMMU reset deassert.

---

## 3. Block-by-Block Parity Audit

---

### 3.1 JPGD (`0xf8c40000`) — `stock` + `802` + `libgk_jpeg.so` + `fastboot` vs `histb-jpgd.c`

#### 3.1.1 Reference Behavior Summary
- **Kernel HAL (`stock` `0x55fab0..0x5626c0`; `802` `0x5f1298..0x5f2cc4`, identical register semantics)**:
  - `JPEG_DRV_K_ModInit` (`stock` `0x560fa8`): maps `0xf8c40000` (size `0x6f0`) and SMMU `0xf8c4f000` (size `0x364`), requests IRQ `129` (SPI 97).
  - `DRV_JPEG_OnClock` (`stock` `0x56232c`): sets `CRG+0x334[0]=1` (SMMU clk), polls `CRG+0x7c[0]` up to 10x, sets `CRG+0x7c[0]=1` (core clk), polls up to 10x.
  - `DRV_JPEG_CancelReset` (`stock` `0x561434`): verifies `CRG+0x7c[0]==1`, clears `CRG+0x334[4]=0` (SMMU reset deassert), clears `CRG+0x7c[4]=0` (core reset deassert), `dsb sy`, delays ~500 us (`arm_delay_ops.const_udelay(0x20c49b)`), initializes `0xf8c4f000` SMMU (glb_bypass=0, int_en=1, TTBR `0x208/0x20c`, err `0x304/0x308`), then calls `DRV_JPEG_SetIntMask(0x20)` (masks only bit 5 low-delay IRQ).
  - `DRV_JPEG_ResetReg` (`stock` `0x5616c8`): ensures `CRG+0x7c[0]=1`, sets `CRG+0x7c[4]=1` (assert core reset), **`dsb sy`**, then **while reset is asserted** polls `REG_START (0x0000)` bit 1 (`tst r3, #2`) until clear with `sched_clock() / 1_000_000` (~1-2 ms timeout, ~500 us delay per poll), then restores original `CRG+0x7c[0]`.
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
- `HISTB_JPGD_MAX_DIMENSION = 8095` (`histb-jpgd.c:77`) matches `libgk_jpeg.so` and `fastboot.arm` (`<= 8095`).
- All register offsets (`0x000..0x6bc`, `0x154 = 0`, `0x134 = 0x1ff`, `INTMASK = 0x20`, `RESUME = 2`, `START = 1`) match `fastboot.arm` / `libgk_jpeg.so`.
- GK6323 128-byte stream staging prefix & guard (`histb-jpgd.c:354-396`) matches `fastboot.arm` `0x86aa4..0x86ac0` (`(phy + 127) & ~127 - 128` ring start, `(phy + len + 127) & ~127` ring end).
- GK6323 post-job reset-while-polling-`REG_START[1]` drain (`histb-jpgd.c:177-212, 308`) matches `stock` `DRV_JPEG_ResetReg` (`0x5617d8..0x5618a4`).
- `histb_jpgd_suspend()` (`histb-jpgd.c:965-977`) properly takes `dev_mutex`, calls `v4l2_m2m_suspend()`, `synchronize_irq()`, `cancel_delayed_work_sync(&watchdog_work)`, `flush_workqueue()`, then `pm_runtime_force_suspend()`.

#### 3.1.3 Bugs & Parity Gaps in `histb-jpgd.c`

1. **[JPGD-P1-1] SOF1 (`0xc1`) Extended Sequential JPEGs Rejected on GK6323**
   - **Location**: `histb-jpgd.c:1032-1035` (`histb_jpgd_probe`) and `histb-jpgd-jpeg.h:183-187`.
   - **Mismatch**: `jpgd->extended_sequential = of_device_is_compatible(pdev->dev.of_node, "hisilicon,hi3798cv200-jpgd");` leaves `extended_sequential = false` on `"goke,gk6323v100c-jpgd"`, returning `-EOPNOTSUPP` for every `0xc1` JPEG. Both `libgk_jpeg.so` (`0x3ab4`) and `fastboot.arm` (`0x86ff4`) accept `0xc1` on GK6323 via the identical 8-bit sequential hardware path.
   - **Fix Spec**:
     ```c
     jpgd->gk6323 = of_device_is_compatible(pdev->dev.of_node,
                                            "goke,gk6323v100c-jpgd");
     jpgd->extended_sequential = jpgd->gk6323 ||
             of_device_is_compatible(pdev->dev.of_node,
                                     "hisilicon,hi3798cv200-jpgd");
     ```

2. **[JPGD-P1-2] Idle Clock Leak & Broken `runtime_suspend` Error Unwind**
   - **Location**: `histb-jpgd.c:1126-1128` (`histb_jpgd_probe`), `histb-jpgd.c:949-963` (`histb_jpgd_runtime_suspend`).
   - **Mismatch**:
     - `probe()` calls `pm_runtime_get_noresume(&pdev->dev)` and never releases it until `remove()`, keeping `CRG 0x7c` and `0x334` clocked continuously whenever the system is awake (unlike `stock` `DRV_JPEG_OffClock` when idle).
     - `histb_jpgd_runtime_suspend()` calls `disable_irq(jpgd->irq)` at line 955; if `reset_control_assert(core_reset)` (line 958) or `reset_control_assert(smmu_reset)` (line 961) fails, it returns `ret` without calling `enable_irq(jpgd->irq)`, permanently unbalancing the IRQ disable depth.
   - **Fix Spec**: Use autosuspend runtime PM acquired in `start_streaming`/`stop_streaming` (or per-job in `device_run`/completion) with `pm_runtime_set_suspended()` at probe, and restore `enable_irq(jpgd->irq)` on any error return in `histb_jpgd_runtime_suspend()`.

3. **[JPGD-P2-1] Unexposed Hardware Features (Downscale, Native 4:2:2V / 4:4:4, Low-Delay, Luma Sum)**
   - **Location**: `histb-jpgd.c:105-110, 449-457, 686-702`.
   - **Gaps vs `libgk_jpeg.so`**:
     - `REG_SCALE (0x40)` is hardcoded to `0x3c` (1:1); hardware supports `0x3c | {0,1,2,3}` for 1/1, 1/2, 1/4, 1/8 downscaling (`libgk_jpeg.so` `0x3518..0x3522`).
     - Only `NV21` (`OUTTYPE=4`), `NV61` (4:2:2H only), and `GREY` (4:0:0) are exposed; hardware natively outputs 4:2:2V (`PICTYPE=5`) and 4:4:4 (`PICTYPE=6`, `V4L2_PIX_FMT_NV42`) when `OUTTYPE=0` with `uv_stride = 2 * y_stride` (`MPI_JPEG_GetJpegInfo` `0x5028`).
     - Low-delay slice mode (`0x138 = 8`, `0x13c`, `START = 9`) and luminance sum (`0x118 = 0x80000000`) are not exposed.
     - Note: GK6323 CAPTURE restricts `io_modes = VB2_MMAP` (`histb-jpgd.c:786`, no `VB2_DMABUF` import, EXPBUF still works) as an intentional DMA-quarantine safeguard.

---

### 3.2 PNG (`0xf8c70000`) — `stock` + `802` vs `histb-png.c`

#### 3.2.1 Reference Behavior Summary
- **Kernel HAL (`stock` `0x60d0d0..0x61299c`; `802` `0x8ac900..0x8b16a0`, functionally identical across every HAL function)**:
  - `png_hal_init` (`stock` `0x61168c`): maps `0xf8c70000` (`0x120`) and SMMU `0xf8c7f000` (`0x364`), IRQ `128` (SPI 96), calls `png_set_clock(0)`.
  - `png_hal_set_smmu_clock(1)` (`stock` `0x611098`): sets `CRG+0x348[0]=1`, polls bit 0 up to 10x, clears `CRG+0x348[4]=0`. (Note: `png_hal_set_smmu_clock(0)` does not gate `0x348`.)
  - `png_set_clock(1)` (`stock` `0x61118c`): enables SMMU clk, sets `CRG+0x84[0]=1`, polls bit 0 up to 10x, asserts `CRG+0x84[4]=1`, polls `PNG_RESET_BUSY (0x110)` bit 0 == 0 up to 20 ms (`sched_clock()/1e6`, `cmp r0, #19; bls`), deasserts `CRG+0x84[4]=0`, delays ~500 us (`const_udelay(0x20c49b)`), initializes `0xf8c7f000` SMMU.
  - `png_set_clock(0)` (`stock` `0x6114c0`): asserts `CRG+0x84[4]=1`, if clk was on polls `0x110[0]==0` up to 20 ms, then gates `CRG+0x84[0]=0`. Called automatically in `png_osi_int_handle` (`0x6103dc`) upon decode completion/error!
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

#### 3.2.2 Verified-Clean Items in `histb-png.c`
- Core registers and constants match `stock`/`802`: `PNG_AXI=0x20441`, `PNG_TIMEOUT=0x80008`, `PNG_ERROR_MODE=0xffff0000`, `PNG_INT_MASK=0xffffffff`, `PNG_BYPASS=0x3f` (all 6 channels physical bypass), `PNG_RESET_BUSY=0x110[0]` (20 ms poll), `PNG_MAX_DIM=8191` (13-bit width/height fields in `0x0c`), 16-byte stride/target alignment, 32 KiB RDC dictionary, 256 KiB segment feeding & `PNG_RESUME`.
- `png_suspend()` (`histb-png.c:927-940`) cleanly takes `png->mutex`, calls `v4l2_m2m_suspend()`, `flush_workqueue()`, `synchronize_irq()`, then `pm_runtime_force_suspend()`.
- `png_decode()` resets the engine after every job and restores full register state before every job, so S3 resume cleanly restores operation.

#### 3.2.3 Bugs & Parity Gaps in `histb-png.c`

1. **[PNG-P0-1] Potential `PNG_TRANS_COLOR0` (`0x78`) Red/Green Halfword Inversion on GK6323 (REQUIRES SILICON CHECK)**
   - **Location**: `histb-png.c:326-328, 957-958`.
   - **Mismatch**:
     - `histb-png.c:957-958` sets `png->trns_red_low = true` for `"goke,gk6323v100c-png"`, causing `histb-png.c:327-328` to write **`(im->green << 16) | im->red`** into `PNG_TRANS_COLOR0 (0x78)` for RGB (`color == 2`) images with a `tRNS` chunk.
     - Both `stock` (`0x611928..0x611948`) and `802` (`0x8b064c..0x8b0674`) `png_hal_set_transform` write **`(sKey[0] << 16) | sKey[1]`** to `0x78` and **`(filler << 16) | sKey[2]`** to `0x7c`.
     - `stock` `png_start_decode` (`0x60ff3c..0x60ff9c`) confirms `sKey[2]` is Blue/Gray (copied to `sKey[0]` and `sKey[1]` for gray), and `png_read_proc` (`0x60d2cc..0x60d2e4`) prints `transcolor: 0x%x%x%x` in order `(sKey[0], sKey[1], sKey[2])`.
     - Under standard HiSilicon `HI_PNG_COLORKEY_S { u16Red; u16Green; u16Blue; }`, `stock` therefore writes **`(Red << 16) | Green`** to `0x78` (the opposite of `trns_red_low = true`). However, because no userspace `/dev/gk_png` caller binary exists in the extracted vendor/system images to independently confirm `HI_PNG_COLORKEY_S` field order, and `histb-png.c:326` explicitly asserts CV200 & GK6323 compare red in the low halfword, this **must be verified on GK6323 hardware**.
   - **Verification & Fix Spec**: Decode a synthetic 8-bit RGB PNG with `tRNS = (R=255, G=0, B=0)` containing one `(255,0,0)` pixel and one `(0,255,0)` pixel. If `(0,255,0)` gets `A=0` instead of `(255,0,0)`, change `histb-png.c:957-958` to `png->trns_red_low = png->cv200;` (removing GK6323 from `trns_red_low`).

2. **[PNG-P1-1] GK6323 Artificially Blocks 1/2/4-bit Grayscale and 16-bit PNGs**
   - **Location**: `histb-png.c:257, 956, 1005`.
   - **Mismatch**: `png->cv200 = of_device_is_compatible(..., "hisilicon,hi3798cv200-png")` is `false` on GK6323, causing `png_parse()` (`257`) to return `-EOPNOTSUPP` for all `depth != 8` PNGs and `probe()` (`1005`) to allocate only `PNG_FILTER_SIZE(1)` (32 KiB) instead of `PNG_FILTER_SIZE(2)` (64 KiB). Both `stock` (`0x60fa40..0x60fda4`) and `802` GK6323 drivers explicitly support 1/2/4/8/16-bit gray and 8/16-bit RGB/AGray/RGBA using the exact same `PNG_GRAY_MSB_FIRST`, `PNG_GRAY_EXPAND | PNG_GRAY_REPLICATE`, and `PNG_STRIP_16` bits already implemented in `histb-png.c:315-324`.
   - **Fix Spec**: Enable depth-transform support (and `PNG_FILTER_SIZE(2)`) for `"goke,gk6323v100c-png"` as well as `"hisilicon,hi3798cv200-png"`.

3. **[PNG-P1-2] Idle Clock Leak, `runtime_suspend` IRQ Imbalance & Missing `smmu_reset` in Fatal Error Path**
   - **Location**: `histb-png.c:471-475, 914-924, 1057-1059`.
   - **Mismatch**:
     - `histb_png_probe:1058` holds `pm_runtime_get_noresume(dev)` permanently until `remove()`, keeping `CRG 0x84` and `0x348` clocked while idle (unlike `stock` `png_osi_int_handle:0x6103dc` -> `png_set_clock(0)`).
     - `png_runtime_suspend:914-924` calls `disable_irq(png->irq)` before asserting resets / polling `PNG_RESET_BUSY`; any error return leaves IRQ disabled.
     - `png_decode:471-475` disables IRQ and gates clocks on `PNG_RESET_BUSY` timeout without asserting `png->smmu_reset`.
   - **Fix Spec**: Gate runtime PM around streaming/jobs with autosuspend, call `enable_irq(png->irq)` on failure in `png_runtime_suspend()`, and assert `png->smmu_reset` before gating clocks in `png_decode()`'s fatal reset failure path.

4. **[PNG-P2-1] Unexposed HW Transforms & Indexed (CLUT) PNGs**
   - **Location**: `histb-png.c:257, 309-325, 334, 650-680`.
   - **Gaps**:
     - Hardware supports `BGR` (`BIT(5)`), `SWAP_ALPHA` (`BIT(6)`), `STRIP_ALPHA` (`BIT(4)`), and 16-bit formats (`BIT(9)` + `bits[21:19]` for ARGB4444/ARGB1555/RGB565/RGB555/RGB444), while `histb-png.c` only exposes `RGBA32`.
     - Indexed `color == 3` PNGs are rejected (`-EOPNOTSUPP`); `stock` decodes the index buffer in PNG HW and converts CLUT->RGB in TDE/GFX2D (`png_osi_clut_to_rgb` `0x60e784`).
     - Adam7 interlacing and alpha pre-multiplication are confirmed **not** hardware PNG features in `stock`/`802`.
     - Minor: `histb-png.c:334` writes `PNG_TARGET_END (0x50)`, which `stock` `png_hal_set_tgt` (`0x611de8`) never writes (no observed ill effect, but unnecessary per `stock`).

---

### 3.3 VENC / VEDU V500 (`0xf8c80000`) — `802` vs `histb-venc-core.c` / `histb-venc-v500.c` / `histb-venc-v500-syntax.c`

#### 3.3.1 Reference Behavior Summary (`802` `android`)
- **Hardware Version & Capabilities (`venc_drv_get_capability` `0x8f96dc`, `check_config` `0x8f65b8`)**:
  - **HiVEDU V500** supporting **H.264/AVC** (`type=4`, Baseline/Main/High profiles; rejects Extended `profile=2`) and **H.265/HEVC** (`type=36`, Main profile). **No JPEG/MJPEG hardware encode.**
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
- `histb_venc_runtime_resume()` (`3030-3063`) and `histb_venc_reset_engine()` (`844-882`) match `802`'s SMMU-before-core reset deassert ordering and 5 us / 10 us delays.
- `histb_venc_complete_v500()` (`1176-1204`) and `histb_venc_collect_stream_cpu()` (`1004-1039`) match every readback register offset and bitfield width in `802` `drv_venc_hal_read_reg` (`0x90a7ec`).
- `g_h264LambdaSsd/Sad` and `g_h265LambdaSsd/Sad` tables (`histb-venc-v500.c:356-399`) are 100% bit-identical to `802`.
- `histb_venc_v500_hevc_parameter_sets()` / `histb_venc_v500_hevc_slice()` / `histb_venc_v500_h264_slice()` (`histb-venc-v500-syntax.c`) match `802` `h265e_make_vps`/`sps`/`pps`/`slice_head` and `h264e_make_slc_hdr` (and properly emit valid HEVC Level 5.1 = `153` instead of `802`'s invalid `0`).
- `histb_venc_probe()` uses `pm_runtime_use_autosuspend` (1000 ms delay) and `pm_runtime_set_suspended()` — VENC clocks are properly gated when idle (unlike JPGD and PNG).

#### 3.3.3 Bugs & Parity Gaps in `histb-venc-*`

1. **[VENC-P0-1] `VEDU_VCPI_MODE` (`regs + 0x001c`) Missing Mandatory `0x30000000` (Bits `[29:28] = 3`)**
   - **Location**: `histb-venc-v500.c:473-490`.
   - **Mismatch**:
     - `802` `cfg_vcpi_mode` (`0x90d3c0..0x90d47c`) computes:
       ```asm
       90d3c0 ldr r3, [r4, #2656]     ; tune[0xf84]
       90d3c8 lsl r3, r3, #31         ; bit 31
       90d3d0 orr r3, r3, #805306368  ; 0x30000000 -> bits [29:28] = 0b11 !
       ```
     - `histb-venc-v500.c:473-489` (recovered from MV310) omits `0x30000000`, writing `0b00` to bits `[29:28]` of `VEDU_VCPI_MODE` (`0x1c`) on every frame for both H.264 and HEVC!
   - **Fix Spec**: Set `value = (V500_TUNE(tune, 0xf84) << 0x1f) | 0x30000000;` (at minimum on `goke,gk6323v100c-venc`, or unconditionally if compatible with MV310 V500).

2. **[VENC-P0-2] S3 Suspend Race Against `watchdog_work` and IRQ Thread**
   - **Location**: `histb-venc-core.c:3083-3094` (`histb_venc_suspend`), `histb-venc-core.c:1272` (`histb_venc_irq_thread`).
   - **Mismatch**:
     - `histb_venc_irq_thread()` calls non-synchronous `cancel_delayed_work(&venc->watchdog_work)` before calling `v4l2_m2m_buf_done_and_job_finish()`.
     - `histb_venc_suspend()` calls `v4l2_m2m_suspend()` then immediately `pm_runtime_force_suspend()`, **without** `synchronize_irq(venc->irq)` or `cancel_delayed_work_sync(&venc->watchdog_work)`.
     - If `histb_venc_watchdog()` is already running on another CPU when `v4l2_m2m_suspend()` unblocks, `histb_venc_runtime_suspend()` (which does not take `launch_lock`) can gate clocks and assert reset concurrently while `histb_venc_watchdog()` executes `histb_venc_reset_engine()` (MMIO writes + clock/reset manipulation). Note that `histb_venc_remove()` (`3264-3265`) already has the exact two missing calls!
   - **Fix Spec**:
     ```c
     v4l2_m2m_suspend(venc->m2m_dev);
     synchronize_irq(venc->irq);
     cancel_delayed_work_sync(&venc->watchdog_work);
     ret = pm_runtime_force_suspend(dev);
     ```

3. **[VENC-P1-1] GK6323 vs MV310 Tuning Table Divergences + Broken AVBR Lambda Path**
   - **Location**: `histb-venc-v500.c:236-352` (`v500_defaults`), `histb-venc-v500.c:434-438` (HEVC protocol defaults), `histb-venc-v500.c:783-795` (AVBR lambda loop).
   - **Exact Diffs vs `802`**:
     - `v500_defaults` (`drv_venc_hal_init` `0x90ab58`):
       - `[0x00a]` (byte `0x028`): Linux=`0`, `802`=`1` (overwritten by `config` copy)
       - `[0x263]` (byte `0x98c`, drives `image[3]` bit 19): Linux=`0`, `802`=`1`
       - `[0x3c9]` (byte `0xf24`, drives `image[9]` bit 1): Linux=`1`, `802`=`0`
     - HEVC protocol defaults (`drv_venc_hal_set_default_attr_by_protocol_normal` `0x90ce54..0x90cf24`):
       - `tune[0xc9]`: Linux=`3`, `802`=`0`
       - `tune[0xcb]`: Linux=`5`, `802`=`4`
       - `tune[0xcd]`: Linux=`10`, `802`=`45`
       - `tune[0xce]`: Linux=`15`, `802`=`255`
       - `tune[0xcf]`: Linux=`20`, `802`=`255`
     - **AVBR HEVC P-frame Lambda Bug (`histb-venc-v500.c:783-795` vs `802` `0x90c654..0x90c718`)**:
       - `histb-venc-v500.c` writes directly to MMIO `regs + 4*(index + 0x251)` / `regs + 4*(index + 0x279)` with hardcoded offset `+3`, leaving `image[0xad..0xfc]` zeroed so DDR-config DMA overwrites the lambda registers with zeros on `START`!
       - `802` computes `offset` (`1`, `2`, or `3`) dynamically from `qp` and `min_qp` (`0x90c660..0x90c6a4`) and writes `g_h265_lambda_ssd[index + offset]` and `g_h265_lambda_sad[index + offset]` into **`image[0xad..0xd4]`** and **`image[0xd5..0xfc]`** (`[r5, #692..#1008]`).
   - **Fix Spec**: Add a `gk6323` variant flag to `struct histb_venc_backend` / `histb_v500_configure()` (or `goke,gk6323v100c-venc` match data) applying `802`'s exact `v500_defaults` (`0x263=1, 0x3c9=0`) and HEVC protocol defaults (`0xc9=0, 0xcb=4, 0xcd=45, 0xce=255, 0xcf=255`), and rewrite the AVBR HEVC P-frame branch to populate `image[0xad..0xfc]` using `802`'s QP-dependent offset.

4. **[VENC-P1-2] Transient `INT_MASK = 0xcf` and Non-Bypass `SMMU_SCR = 0x30008` Writes Inside `histb_v500_configure()`**
   - **Location**: `histb-venc-v500.c:425, 892-905`; `histb-venc-core.c:1461-1463, 1882`.
   - **Mismatch**: `histb_v500_configure()` writes `0xcf` to `regs + 0` (vs `802` `0x90b374..0x90b3b4`: `0xcd | ((low_delay & 1) << 1)`) and writes `0x30008` (`glb_bypass=0, int_en=1`) to `regs + 0xf000` with zeroed TTBR (`0xf208/0xf20c`), relying on `histb_v500_bypass()` and `histb_venc_device_run:1882` to overwrite both immediately afterwards.
   - **Fix Spec**: Write `0xcd | ((config->control.low_delay & 1) << 1)` (or remove `INT_MASK` write from `histb_v500_configure()` since `device_run()` owns it) and write `0x30001` directly to `regs + 0xf000` when `!config->smmu.ns_table`.

5. **[VENC-P1-3] V500 Buffer-Full IRQ Bit Mismatch in RC Frame-Drop Accounting**
   - **Location**: `histb-venc-core.c:135, 1299-1301`.
   - **Mismatch**: `histb_venc_irq_thread()` passes `dropped = !!(status & (BIT(1) | BIT(3)))` to `histb_venc_cancel_rc()`. On V500 (`802` `drv_venc_hal_read_reg` `0x90a814..0x90a84c`), `BIT(1)` is EOS (masked off in `0xcd`) and **`BIT(2)`** is buffer-full! So a V500 buffer-full fault fails to register as a dropped frame in RC.
   - **Fix Spec**: Add `.int_drop_mask` to `struct histb_venc_backend` (`BIT(1) | BIT(3)` for CV200, `BIT(2) | BIT(3)` for V500).

6. **[VENC-P2-1] Unexposed V500 Silicon Capabilities**
   - **Location**: `histb-venc-core.c:3120-3131` (`histb_venc_v500_backend`), `histb-venc-v500-syntax.c:179`.
   - **Gaps vs `802`**:
     - **Packed YUV 4:2:2 & Planar YUV 4:2:0**: `histb_venc_v500_backend` sets `.packed_yuv = false`, yet `802` `cfg_str_fmt` (`0x90d2e8`), `g_venc_format_table` (`0xfc15c4`, 17 formats), AND `histb-venc-v500.c:559-578` all support packed 4:2:2 (`store=1 -> 6`: YUYV/UYVY/YVYU) and planar 4:2:0 (`store=2 -> 3`: YUV420/YVU420).
     - **Multi-slice, ROI (8 regions), Cyclic Intra-Refresh**: All disabled (`false`) in `histb_venc_v500_backend` despite hardware registers present in `image[2]` (slice split), `image[0x7a..0x99]`/`image[0x10b..0x10f]` (ROI), and 16-entry slice length readback (`0x3844..0x38c0` in `802` `drv_venc_hal_read_reg`).
     - **AVBR Rate Control & HEVC VUI Timing**: `802` supports AVBR (`vedu_drv_rc_*_avbr`); Linux supports CQP/CBR/VBR only. `histb-venc-v500-syntax.c:179` sets `vui_parameters_present_flag = 0` for HEVC (no frame-rate timing / SAR / full-range VUI, unlike H.264 SPS).
     - **Confirmed NOT a gap**: No JPEG/MJPEG encode exists in V500 silicon (`802` `venc_drv_get_capability` `0x8f96dc` only advertises H.264 + H.265).

---

## 4. Recommended Fix Order

1. **Immediate Silicon Validation (1 test on CM311-5)**: Test RGB8 `tRNS = (255, 0, 0)` on `/dev/video*` (`histb-png`) to settle **PNG-P0-1** (`trns_red_low` on GK6323) conclusively.
2. **P0 Fixes**:
   - **VENC-P0-1**: Add `| 0x30000000` to `VEDU_VCPI_MODE` (`regs + 0x1c`) in `histb-venc-v500.c:474`.
   - **VENC-P0-2**: Add `synchronize_irq(venc->irq); cancel_delayed_work_sync(&venc->watchdog_work);` to `histb_venc_suspend()` (`histb-venc-core.c:3088`).
3. **P1 Fixes**:
   - **JPGD-P1-1**: Enable `extended_sequential` for `goke,gk6323v100c-jpgd`.
   - **PNG-P1-1**: Enable 1/2/4/16-bit depth transforms and `PNG_FILTER_SIZE(2)` for `goke,gk6323v100c-png`.
   - **VENC-P1-1 / P1-2 / P1-3**: Apply GK6323 `802` `v500_defaults` + HEVC tuning + AVBR `image[]` lambda fix, eliminate transient `0xcf`/`0x30008` writes, and use `BIT(2) | BIT(3)` for V500 RC drop accounting.
   - **JPGD-P1-2 / PNG-P1-2**: Convert JPGD and PNG from always-on `pm_runtime_get_noresume()` to streaming/job-scoped runtime PM with autosuspend, and fix `runtime_suspend` IRQ unwind + `png_decode` `smmu_reset`.
4. **P2 Feature Parity** (optional follow-ups): V500 packed YUV / planar 4:2:0 / multi-slice / ROI / HEVC VUI, JPGD 1/2–1/8 downscale & NV42, PNG BGR/ARGB/RGB565 transforms.
