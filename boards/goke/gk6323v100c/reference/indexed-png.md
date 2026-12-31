# GK6323 indexed PNG hardware path

Observed in retail stock and reference 802. Code addresses are byte offsets
relative to the decompressed kernel image.

## PNG stage

The indexed input is PNG color type 3 with bit depth 1, 2, 4, or 8. Factory
parameter validation accepts exactly those depths and a nonzero 16-byte
destination stride and address alignment of 16. The filter row is
`ALIGN(DIV_ROUND_UP(width * depth, 8), 16)`. Factory
`png_hal_set_img_info` uses the native depth and color type. It clears the
interlace bit. The PNG block unfilters the index stream. It receives no palette
address and does not expand the indices to RGB.

Factory userspace has a PACKSWAP option which requests transform bit 0 for the
packed-pixel order. Stock/802 do not force it in `png_start_decode`. The first sample in a standard PNG scanline is in the high bits. On CM311-5,
bit 0 clear reversed the 4-bit pixel pairs. Setting PNG_TRANSFORM[0] gave
the correct output at all three sub-byte depths. The 8-bit case leaves
the bit clear.

The wrapper uses one caller-supplied target address and stride. The PNG
destination surface and later TDE foreground and destination surfaces use that
same address and stride. Thus the factory expands in place into a buffer sized
for the final output. Separate index and RGB allocations are a safer Linux
design that avoids imposing assumptions about overlap or scan direction.
The independent index surface needs a stride of at least the aligned filter
row size. Verify the independent stride in hardware before publishing support.

Stock evidence is in `png_start_decode` at `0x60f920..0x60f9e0` for alignment
and `0x60fc24..0x60fcb0` for depth. Hardware programming of the PNG target follows
at `0x60ffbc..0x60ffd0`. The early checks and MMIO sequence match 802. Successful
synchronous completion enters color expansion when the instance state is 2,
color type is 3, and the vendor API transform argument has bit 9 set.
Stock checks this at `0x6101cc..0x610224` and reference 802 at
`0x8ae9c0..0x8ae9d0`. API bit 9 is CLUT-to-RGB, while register
`PNG_TRANSFORM[9]` is the distinct packed RGB conversion.

## Palette and alpha

Public HiSTB SDK `png_accelerate.c` at lines 290-362 allocates 256 entries
of four bytes with 16-byte alignment and populates the valid PNG PLTE
entries. Each 32-bit palette word is `A << 24 | R << 16 | G << 8 | B`.
On the little-endian bus that is byte order B, G, R, A. Use the corresponding
tRNS byte if one exists, and `0xff` for an entry beyond the supplied tRNS
array or when there is no tRNS chunk. The vendor marks palette alpha valid if
a tRNS array exists or the caller requests add-alpha. Kernel PNG
`png_osi_clut_to_rgb` passes equal full-frame source and destination rectangles
and sets the source alpha-max-255 flag. Copying the completed table into a
coherent buffer or syncing it before TDE execution is required. A Linux
implementation should initialize all palette words per frame, including those
outside PLTE, and define how it handles PNG indices that refer outside PLTE.

Source evidence at immutable public SDK revision 12aa0504880d518a9fa15800d4f7a305a1f94dc6:
- https://github.com/glinuz/hi3798mv100/blob/12aa0504880d518a9fa15800d4f7a305a1f94dc6/HiSTBLinuxV100R005C00SPC041B020/source/msp/api/png/png_hard_v2/png_accelerate.c#L290
- https://github.com/glinuz/hi3798mv100/blob/12aa0504880d518a9fa15800d4f7a305a1f94dc6/HiSTBLinuxV100R005C00SPC041B020/source/msp/drv/png/src/png_osi.c#L919

Stock `0x60e834..0x60e898` and 802 `0x8ad5d4..0x8ad63c` form the
foreground surface from the PNG address, stride, width, height and palette
address, then copy it to initialize the destination surface.

## TDE stage

`png_osi_get_gfx2d_func` acquires the module 0x30 export interface (stock
`0x60e9c4`, 802 `0x8ad79c`). Only TDE kernel operations submit the job.
`png_gfx2d_blit` (stock `0x60e38c`, 802 `0x8ad158`) opens the engine,
begins a job, blits using a null background, and calls synchronous end-job
with timeout 100. The stock handoff is at `0x60e668..0x60e6f8`. It requests
cancel on TDE error and closes the engine.

| PNG depth | Vendor TDE foreground enum | TDE HW format |
| --- | ---: | ---: |
| 1 | 25 | 16 |
| 2 | 26 | 17 |
| 4 | 27 | 18 |
| 8 | 28 | 19 |

The source format table is used at stock `0x60e85c..0x60e88c` with default
enum 28 after depth 4, while input validation rules out invalid values.
`g_en_tde_common_drv_color_fmt` is identical in the relevant entries at
stock `0x165392c` and 802 `0x16595b0`. Program those IDs in
`SRC2 + 0x00[5:0]`. `tde_hal_set_src2` (stock `0x54bf40`, 802
`0x5dc574`) programs its address at descriptor `+0x44`, stride at
`+0x4c`, and visible dimensions minus one at `+0x54`.
`+0x40 BIT(18)` is the active-low source alpha-range flag (`0` = `0..255`, `1` = `0..128`; `tde_hal_set_src2` at stock `0x54c02c` clears `BIT(18) = 0`).

The palette base is descriptor `+0x4a0`, and the CLUT mode is descriptor
`+0x40 BIT(14)` (byte `+0x41` bit 6). Helpers are stock
`tde_hal_node_set_clut_opt@0x54d898` and 802 `0x5ddda8`. Palette address
alignment of four bytes is checked at stock `0x5595b4` before invoking the
setter at `0x55961c`. For CLUT-to-RGB, the format categories are class 1
to class 0 (`0x5511c8`), transition code 2 (`0x551260`), then table result
0 (`0x559598`), so the CLUT mode bit is clear. The public SDK sets palette
reload at its API layer. The cited bit reflects the transition mode and
does not independently establish a hardware reload trigger. Test two
consecutive jobs with different palettes and identical indices.

The destination enum lookup index is
`selector * 8 | bgr * 4 | swap_alpha * 2 | strip_alpha`. The strip term is true when requested or when the palette
has no alpha. Packed selectors are 0-4 (ARGB4444, ARGB1555, RGB565, RGB555,
RGB444). Unpacked uses selector 5. The lookup is identical in stock
`g_clut_to_rgb_table@0x98be50` and 802 `0xfbdd40`.

| Selector | Destination vendor enums for subindices 0-7 |
| --- | --- |
| 0 | 9, 7, 11, 7, 8, 6, 10, 6 |
| 1 | 13, 7, 15, 7, 12, 6, 14, 6 |
| 2 | 5, 7, 5, 7, 4, 6, 4, 6 |
| 3 | 3, 7, 3, 7, 2, 6, 2, 6 |
| 4 | 1, 7, 1, 7, 0, 6, 0, 6 |
| 5-7 | 21, 7, 23, 7, 20, 6, 22, 6 |

Stock indices are computed at `0x60e8b8..0x60e94c` and 802 at
`0x8ad654..0x8ad6a0`. Some combinations of strip and packed options
select 24-bit outputs. The GK6323 decoder sends all 11 CAPTURE formats
to the blitter. It uses the same destination control words as RGB blits.

## Integration and acceptance

`histb-png-core.c` pins `gk_tde_blit_indexed()` for indexed jobs.
`gk-tde-clut.c` owns the palette, index and packed output DMA addresses.
For RGB565 the driver masks palette entries with `0xfff8fcf8`, for
RGB555 with `0xfff8f8f8` and for RGB444 with `0xfff0f0f0`. This keeps
PNG high-bit truncation when the TDE destination rounds RGB. The alpha
cutoff for ARGB1555 is 128. Each image supplies a fresh palette.
The driver checks indices against short palettes before submitting TDE.

The PNG dimension limit is 8191 per axis. A TDE tile can cover at most
4096 columns and 4096 rows. The row count is also capped at
`floor(16 MiB / (index_stride + pixel_stride))`. Each tile retains the
full row pitches. Column 4096 starts on a byte boundary at all four
depths. A band shares the private allocation across horizontal tiles.

Baseline live hardware acceptance (`22-jpgd-png-multicipher.log` and
`25-cross-block-scheduling.log`) validated exact packed indices with widths
crossing byte and 16-byte row boundaries at all four depths, comparing output
colors and alpha to an independent decoder (including nontrivial order,
partially populated tRNS, alpha 0 and 255, output rows with extra pitch, reuse
with two different palettes and identical indices, output length, bounds,
malformed PLTE/tRNS rejection, DMA buffer lifetime and simultaneous TDE and PNG
sessions). The [board ledger](cm311-5-parity.md) records subsequent
buffer lifetime and TDE reset checks in `#39` and `#43`.

### Shared engine scheduling and DMA plan

The current TDE V4L2 queue already serializes M2M work through its ordered
workqueue. Its video mutex also protects STREAMOFF and unbind, which wait for
work to complete. An engine caller must not acquire that mutex in the worker
path. In `gk-tde-core.c`, `tde_hw_get()` calls `pm_runtime_resume_and_get()`
before locking `tde->hw_lock`. Both `tde_runtime_resume()` and
`tde_runtime_suspend()` take that mutex, so a PM transition while holding it
could deadlock. The mutex protects descriptor construction through IRQ
completion. `tde_hw_put()` unlocks it before calling
`pm_runtime_mark_last_busy()` and `pm_runtime_put_autosuspend()`.

System suspend drains M2M work and calls `pm_runtime_force_suspend()` before
taking `hw_lock` to mark the engine suspended. New submissions are rejected
until resume. If the PM transition fails, the driver restarts the M2M queue.
Unbind sets the cancellation flag and wakes the IRQ wait before it drains.

`tde_get_engine()` requires exactly one available TDE sibling under the
consumer's SoC node. `gk_tde_blit_indexed()` holds the supplier device
reference, locks the device, checks the bound driver and driver data and
keeps the device locked through the job. It drops the runtime PM reference
before unlocking the device and releasing the supplier reference.

The interface passes geometry, FourCC and CPU pointers. TDE stages a
1 KiB palette and one band of index rows in its private DMA buffer.
Both row strides are multiples of 16 bytes. For each tile the driver
waits up to 500 ms for the IRQ and 100 ms for `BUSY[0]` to clear. It
checks late errors and the 64 KiB guard before copying the packed band
to CAPTURE. This removes the full-image RGBA temporary and CPU pixel
packing. The copies between independently owned buffers remain.

On cancellation or timeout, `tde_reset()` asserts both resets, waits up to
100 ms for `CRG+0x174[5]`, then writes `0xffffffff` to `0xf8c10000` and
polls for zero for up to 10 ms. Unconfirmed DMA remains in
`TDE_HW_DMA_STUCK` and pins the engine's storage. A successful reset
releases quarantined direct-DMA buffers and sets `TDE_HW_UNINIT`.
Runtime suspend returns `-EBUSY` on reset failure and leaves clocks on.
Runtime resume enables clocks. The next submitter retries initialization
under `hw_lock`.

## CM311-5 implementation and verification

Use 19x3 indexed PNGs at 1, 2, 4 and 8 bits. Include asymmetric sub-byte
indices, partial `tRNS`, opaque pixels, a changed palette over the same
indices, and illegal indices outside `PLTE`. Compare every visible output
byte against an independent reference across all 11 CAPTURE pixel formats,
and check the 64 KiB guard after the application CAPTURE layout. All 11 indexed output formats (`RGBA32/ABGR32/ARGB32/BGRA32/RGB24/BGR24/ARGB444/XRGB444/ARGB555/XRGB555/RGB565`)
across 1/2/4/8-bit palettes matched the baseline and the 44-case repeat on
Linux `771fd7ba`. The latter run also verified `V4L2_BUF_FLAG_MAPPED` transitions
and the immediate drop from four internal DMA-BUF objects to two and then
zero on buffer replacement and release.

A subsequent RAM trial of the direct targets compared all 44 combinations
at 273×11 and verified an identical index stream with two palettes.
An out-of-range index returned an error before TDE, followed by a good
frame on the same queue. All 64 KiB guards were intact.

| Indexed PNG | Depth | CAPTURE | TDE completions |
| --- | --- | --- | --- |
| 4097×1 | 8 | RGBA32 | 2 |
| 8191×7 | 1 | BGR24 | 2 |
| 4109×23 | 2 | ARGB444 | 2 |
| 8190×5 | 4 | RGB565 | 2 |
| 67×4097 | 4 | ARGB555 | 2 |
| 37×8191 | 8 | ARGB32 | 2 |
| 5101×953 | 8 | RGBA32 | 4 |

All visible samples matched. The last case generated 19 PNG interrupts
and crossed both tile and band boundaries. The largest tested width and
height occurred on separate images. Allocation still depends on memory.

CAPTURE uses `VB2_MMAP` throughout. `VIDIOC_EXPBUF` shares completed
images. The driver can retain the underlying pages across a failed reset.
