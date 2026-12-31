# GK6323V100C register and DMA reference

This reference records the fields recovered for this series. It is incomplete. A firmware instruction establishes a write or a read. It cannot establish an undocumented reset value, ownership at boot, or successful operation on a particular CM311-5.

## Evidence and addressing

Both images are little-endian ARM kernels. Offsets in this document are file offsets unless identified as MMIO or a register displacement. Adding 0xa0008000 to the stock file offset or 0xc0008000 to the 802 offset recovers the corresponding linked virtual address. Stock has 69,341 relative kallsyms entries at 0x9a60a0, count at 0x9e9c30 and tokens at 0xaba760. The 802 image has 114,930 entries at 0x101ae40, count at 0x108b220 and tokens at 0x11de520.

[Factory symbol index](factory-symbols.tsv) gives 438 selected symbol pairs. A dash means the extractor did not find that exact name. [VPSS fields](vpss-fields.tsv) contains the displacements and bit positions of 230 recovered setters. For indexed setters the byte displacement is the offset plus four times the word index passed by the caller. Several indexed writes refer to a command image in memory. They must not be treated as a list of safe, direct MMIO writes.

The factory device trees use GIC SPI numbers with level-high trigger. The 4.9 code sometimes uses Linux interrupt numbers, which are 32 higher in these images.

|Function|Window|SPI|Evidence|
|---|---|---|---|
|Multicipher|0xf9a00000, length 0x4000|75 normal, 126 secure|Two arrays of hardware descriptions|
|SM2|0xf9a38000, length 0x1000|157|Secure array slot 6 and SM2 HAL|
|PAST-C|Unresolved|150|Both virtdev name lists only|
|JPEG decoder|0xf8c40000|97|JPEG HAL and existing GK driver|
|JPGE|Unresolved|102|Name list, device label, userspace stream helpers|
|VDH|0xf8c30000, wrapper 0xf8c3a000, SMMU 0xf8c3d000|137 PXP, 149 MMU|Decoder HAL and existing driver|
|MDMA0|0xf8c3a600 within VDH wrapper|95|802 mdma_hal_open and mdma_hal_init_irq|
|VPSS|0xf8cb0000, driver length 0xf540|93|Stock base literals and 802 VPSS setters|
|DMX|0xf9c00000, length 0x10000|82|802 DMX_OsiInit at 0x87bca8|

## Linux media memory and device lifetime

The CM311-5 device tree assigns `gk-vdec`, `histb-vpss` and
`histb-venc` to the same reusable 384 MiB CMA region at
`[0x28000000, 0x40000000)`. The region is also the default CMA pool.
`histb_media_rmem_get()` and `histb_media_rmem_put()` in
`histb-media-smmu.{c,h}` count OF reserved-memory assignments **per device**.
An old file, mapping or exported buffer can outlive unbind and overlap a
new binding. Only the final put releases the assignment. A missing
`memory-region` returns `NULL` and permits default allocation. Other
attachment failures propagate to probe. Pool membership is independent of
address translation. VDEC uses its own page table, VPSS uses the media SMMU
and GK6323 VENC uses physical bypass.

All six memory-to-memory drivers use `histb-vb2-isolated.h` to report queue
errors across open file handles. `histb_vb2_m2m_error_queues()` marks both
queues, while `histb_vb2_m2m_error_streaming_queues()` limits resume failure
handling to streaming queues. TDE, PNG, JPGD and VENC use
`histb_vb2_m2m_unregister()` to unregister the video node before reporting
queue errors. VDEC and VPSS also disconnect the V4L2 device between those
steps. Those four users of the unregister helper pair `clk_bulk_get()` with
`clk_bulk_put()` on probe unwind or final device release. Their clock arrays
are embedded in the driver's allocation, so deferred devres cleanup would
risk accessing the array after it was freed.

In `v4l2-mem2mem.c`, a job that completes inside `device_run()` retains its
scheduler slot until the callback returns. Suspend waits on the device's
idle queue for both dispatch and execution to finish. Poll registers the
source and destination completion queues even for a `POLLPRI`-only waiter.
Queue errors wake those waiters on unregister, and an unregistered node
reports `POLLERR | POLLHUP | POLLPRI`. A blocking event dequeue can also
exit on unregister. The [subsystem tests](cm311-5-parity.md#35-cm311-5-subsystem-tests-and-cold-boot-on-2026-12-29)
covered DMA-BUF lifetimes and abrupt close. Holding open video handles and
exported buffers across driver unbind remains a separate regression case.

## Multicipher

The stock hardware table starts at 0x1653c08. The non-secure table starts at 0x1653d98, exactly ten 40-byte entries later. In 802 the corresponding offsets are 0x16598e4 and 0x1659a74. Fields are name pointer +0, flags +4, physical base +8, length +12, CRG address +16, gate/reset/IRQ bytes +20/+21/+22, version register +24 and expected value +28. The final two words hold runtime mappings. The two images agree on these static values.

|Absolute slot|Name|Flags|SPI|Version offset|Table value|
|---|---|---|---|---|---|
|0|cipher|0x3f|126|0x308|0x20170928|
|2|cipher|0x24|126|0|0|
|10|multicipher|0x3c|75|0x308|0x20170928|
|12|multicipher|0x34|75|0x308|0x20161031|

All four rows share CRG 0xf8a223c0, gate bit 0 and reset bit 4. Stock module_enable tests flags 1 and 0 for gate and reset access respectively. Slots 10 and 12 lack those flags. On CM311-5 MV033V02 (`CA:0, TEE:0`, verified no secure TEE), `&multicipher` is enabled (`status = "okay"`) in `gk6323v100c-cm311-5.dts` and managed exclusively by `gk6323-multicipher-{core,symc,hash}.c`. The driver validates the cipher revision (`0x20170928`), checks firmware non-occupancy before pulsing the shared reset, assigns channels 1..7 to normal world (`0x304/0x3a4/0x3a8`), and submits on channel 1 of each engine. The secondary hash table value is preserved here as a separate observation.

Linux binds each registered algorithm to the device that registered it.
Workers hold `op_rwsem` for reading during hardware operations and may take
`mc_lock` inside it. Removal unregisters the algorithms, closes submission
and drains the worker without either lock before clearing the binding.
Shutdown waits for active DMA under the write lock before stopping hardware
and gating the clock. Suspend stops the engine and synchronizes the IRQ
before reset if MMIO is live. Failed clock or hardware restoration leaves
the device faulted so restarted workers report an error without accessing
an unpowered engine.

### Symmetric engine

|Offset from 0xf9a00000|Use|
|---|---|
|0x100 + 32c + 4i|Eight key words, i = 0..7, little-endian byte stream. Channel 1 starts at 0x120.|
|0x290|Key bank selector written before the key, bank 0 for single-key operations.|
|0x304, 0x3a4, 0x3a8|The secure helper changes bit c in each low byte. Hash attribution uses bit 16+c at 0x304.|
|0x308|Revision readback.|
|0x320|Shared error indications. The new driver treats any nonzero read as a fault.|
|0x390, 0x394|Channel claim and competing occupancy. Factory checks both, sets bit c at 0x390 and checks 0x394 again.|
|0x404, 0x408, 0x40c|Masked status, interrupt enable and raw/acknowledge. Output completion uses bit 8+c. Non-secure global enable uses bit 31.|
|0x410, 0x414|Read and write translation controls. Fields [6:0] and [22:16] are indexed by c-1.|
|0x440, 0x444|Normal and secure translation table addresses selected by crypto_is_sec_cpu.|
|B + 0x00|B = 0x400 + 0x80c. Mode [3:1], algorithm [6:4], direction [7], data width [9:8], key size [11:10], key source [14], further selector [19:18].|
|B + 0x04, +0x08, +0x60|Input ring control, low address, high address.|
|B + 0x30, +0x34, +0x70|Output ring control, low address, high address.|
|B + 0x78|Key slot selector. The factory recovery routine sets this to c.|

The 0xfe channel mask in drv_symc_entry_init and drv_symc_alloc_chn admits channels 1 through 7. Ownership is dynamic. Channel 0 is excluded from descriptor allocation. The silicon capability bytes are `1f ef 81 19` (`0x1981ef1f` SYMC, `0x3f` HASH). Unified `gk6323-multicipher-{core,symc,hash}.c` registers 18 Linux Crypto API algorithms in the board configuration — 12 skciphers (`ecb/cbc/ctr/cfb/ofb(aes)`, `ecb/cbc/ctr(sm4)`, `ecb/cbc/cfb/ofb(des3_ede)`) and 6 hashes (`sha1`, `sha224`, `sha256`, `sha384`, `sha512`, `sm3`), all live-verified on CM311-5 against kernel software fallbacks. The optional single-DES algorithms require `CONFIG_CRYPTO_USER_API_ENABLE_OBSOLETE`. The copy engine is a DMAengine provider. The driver does not register SM4 CFB/OFB or hardware HMAC.

The factory allocates two 4096-byte regions per symmetric channel. The hardware ring modulus is **127**. The 128th physical slot is unused. The word fields are depth [30:24], producer [22:16], consumer [14:8] and interrupt threshold [6:0]. In the hash path the corresponding fields are eight bits wide, with the same numeric depth. The driver posts one descriptor at a time, arms output first, uses a DMA write barrier before the doorbells and waits for completion before reading results. It uses separate coherent 4 KiB input and output bounce buffers, a 32-bit DMA mask, and a strict `< 2 GiB` (`SZ_2G`) physical DMA address bound check on both bounce buffers and descriptor rings.

|Byte offset|Symmetric input, 32 bytes|Symmetric output, 32 bytes|Hash input, 16 bytes|
|---|---|---|---|
|0x00|Usage bits above bit 7, first/IV-load bit 8, last bit 9|Last bit 9|First and last bits 8 and 9|
|0x04|Address high|Address low|Address low|
|0x08|Address low|Byte length|Byte length|
|0x0c|Byte length|Zero|Address high|
|0x10|IV bytes 0..3|Address high|Outside descriptor|
|0x14..0x1f|IV bytes 4..15|Zero|Outside descriptor|

Input and output address word order differs. The input builder saves ARM r2 at +8, r3 at +4 and its first stacked argument at +12. Output saves r2 at +4, r3 at +16 and length at +8. The stock drv_symc_get_iv loop at 0x566064 computes 16c + 4i for four readback words. The Linux driver instead updates IV state in software for all chained modes: CBC from the last ciphertext block, CFB from the last ciphertext block (`dma->src`/`dma->dst`), OFB from the last keystream block (`dma->src ^ dma->dst`), and CTR by advancing the 128-bit big-endian counter for each block consumed.

**Translation boundary.** The factory writes low seven bits set and high seven clear to 0x410/0x414, and low bit set and high bit clear to 0x810, then installs a page table. Live GK6323V100C silicon verification confirmed that clearing channel 1's SMMU enable bits (`BIT(0) | BIT(16)` on `0x410`/`0x414` and `0x810`) runs physical DMA bypass cleanly without a Multicipher page table; `gk6323-multicipher-{core,symc,hash}.c` checks readback of the cleared bits and runs a probe-time DMA known-answer self-test before registering algorithms. Only enable on boards with exclusive normal-world ownership (`CA:0, TEE:0`).

### Hash engine

The hardware hash path selects only channel 1. Stock hash_enrty_init at 0x568678 uses value 1 for a normal CPU and 2 for a secure CPU in the two-bit ownership field at 0x3a0 [3:2]. The 16 indexed state words are at 0x348 data and 0x34c index. Control `[3:1]` selects all 6 supported algorithms (`0=SHA-1`, `1=SHA-224`, `2=SHA-256`, `3=SHA-384`, `4=SHA-512`, `5=SM3`), returning 20, 28, 32, 48, 64, or 32 digest bytes respectively. Bit 5 is cleared. The initial SHA-256 H0 register value is 0x67e6096a. The 16-word state is reloaded around each request so streams can interleave.

|Offset|Use|
|---|---|
|0x804, 0x808, 0x80c|Status, enable, raw/acknowledge. Channel 1 completion is bit 19. Factory enables both global bits, Linux requests only the normal side.|
|0x810|Hash translation control.|
|0x880, 0x884, 0x888, 0x8a0|Channel 1 control, queue word, descriptor address low, descriptor address high.|

Hash blocks are 64 bytes with a big-endian 64-bit bit-length trailer for SHA-1/SHA-224/SHA-256/SM3, and 128 bytes with a big-endian 128-bit bit-length trailer for SHA-384/SHA-512 (matching stock `cryp_hash_finish @ 0x5706f4` and `mc_pad()` in `gk6323-multicipher-{core,symc,hash}.c`). Finalization appends `0x80`, zero padding, and the length trailer, producing one or two final blocks. The streaming tests cover split updates, saved/restored state, and both padding cases.

### Other crypto functions

SM2 has a separate gate and reset at 0xf8a80060 bits 12 and 9, version +0x88 value 9, secure table flags 0x2f and a stock ISR at 0x569fb4. This is a distinct block. No normal-world ownership was established. PAST-C has no matched controller symbol or confirmed base here. No node is created for either block.

## JPEG encoder audit

The CV200 encoder driver uses a separate PICFG (+0x10), start (+0x1c), Y/C/V and stride (+0x30..0x3c), output ring (+0x40..0x4c) and quantizer (+0x1000) register layout. Its DT describes 0xf8c90000, CRG +0x90 bit 4 for reset and SPI 102. These are comparison values only.

The two stock functions named JPGE_DRV_Suspend (0x56226c) and JPGE_DRV_Resume (0x562604) call DRV_JPEG_ResetReg/OffClock and DRV_JPEG_OnClock/CancelReset. The called paths use CRG +0x7c, which belongs to JPGD. The 802 equivalents at 0x5f2948 and 0x5f2ca4 call the same decoder functions. A literal and ARM MOVT scan found no direct 0xf8c90000 base or 0xf8c9 high half in either kernel. These searches cannot exclude computed addresses. The reference vendor module directory contains USB/SDIO/Wi-Fi modules. libgk_jpeg.so exports decoder operations. libgk_msp.so has JPGE stream helpers. The eMMC image includes a /dev/gk_jpge policy label near byte 352206608. None identifies an encoder start, SMMU or clock sequence. No inferred encoder registers are written by the patches.

## VDH and its picture DMA engine

### VDH programming model

|Space|Offset|Meaning|
|---|---|---|
|Core|0x08, 0x14|Configuration and secondary configuration|
|Core|0x24, 0x28, 0x2c|BSP clear, mask, current slot|
|Core|0x30, 0x34, 0x38, 0x40|PXP status, clear, mask, report count. Status contains ID [15:0], done 17, error 18, partial 19 and slot [26:24].|
|Core|0x100 + 32s|Per-slot BSP start +0, configuration +4, message pointer +8 in 16-byte units, PXP start +0x10. Configuration includes ID [27:12], cancel 28 and acknowledge [30:29].|
|Wrapper|0x04, 0x0c, 0x14|Clock, reset request and acknowledge. VDH reset is bit 1. Clock source is CRG +0x78.|
|Wrapper|0x600, 0x680, 0x700|MDMA0, second MDMA bank and VC-1 bit-plane decoder|
|SMMU|0x00, 0x20, 0x24, 0x28, 0x2c|Translation control, interrupt mask, raw status (`SMMU_INTRAW_NS`), masked status (`SMMU_INTSTAT_NS`), and clear. Low four bits report faults.|
|SMMU|0x20c, 0x304, 0x308, 0x340, 0x360|Table root, read sink, write sink, write fault and read fault addresses|

In the existing Linux decoder a coherent DOWN arena is 0x3dc00 bytes. CORE starts at +0x100, PIC at +0x800, slices at +0xe00, reports at +0x32e80 and tile positions at +0x33b00. PUB +0x0c bit 28 is low_delay_en, bit 29 selects linear output, and bit 30 selects HFBC. PUB +0x20 is `tunnel_line_num` (default 1 in factory `vctrl_init_dflt`/`dec_hal_calc_mem_param`, not a chroma-order switch; live GK6323V100C silicon always writes NV21 `[V,U]` in both linear and tiled modes, and SKU 24 silicon decodes VP9 Profile 0 bit-exact despite the factory software OTP gate), +0x24 is current Y in 16-byte units, +0x28 is byte pitch, +0x30 is C displacement, +0x34 is header size, +0x38/+0x3c/+0x40 define the two-bit extension and +0x50 gives the end in 16-byte units. CORE +0x500/+0x540/+0x580 hold reference addresses, +0x5c0 padding values, +0x5cc dimensions, +0x5d8 chroma offsets, +0x5e4 gaps, +0x5f0 two-bit C offsets, +0x5fc and +0x608 strides. Current end, gap, low-plane base and padding are at +0x614/+0x618/+0x61c/+0x620.

### 720p and Main 10

The decisive paths in 802 are pdt_get_slot_wh 0x773480, pdt_get_dec_size 0x7735f4, dec_hal_calc_mem_param 0x6aea3c, dec_hal_calc_dec_mem_param 0x6ae8ec, dec_hal_write_pub_msg 0x6ae09c, hal_h265_write_msg 0x6f9374 and hal_vp9_write_msg 0x703ea8. The factory uses separate values for allocated height, active image height and per-reference padding.

* For an already 256-byte-aligned width, pitch equals width. Otherwise clear the low eight bits and add 512 when bit 8 is set or 256 when it is clear.
* For the uncompressed cases implemented here, reserve pitch × ALIGN(height,64) × 3/2 + 1024 bytes. For a 10-bit slot add one quarter of that total. The high eight bits use 64×16 Y and 64×8 C tiles. The low two bits use a pitch divided by four and 64×2 groups.
* Linear chroma normally starts at pitch × even height. For HEVC, VDH writes the full last CTU row before linear chroma. Use `gk_hevc_recon_height()` for the internal height and the field gap, leaving the SPS and the active rectangle intact. Tiled chroma uses the 64-row boundary, plus the HFBC header where applicable.
* VP9 CORE +0x5c0..+0x5c8 and +0x620 use (ALIGN(h,8) − ALIGN(h,2)) << 16 in linear mode. The 802 producer is at 0x6fe5cc and 0x6fe978, with consumers at 0x7040ec and 0x704328. Reference gaps use the current pitch at 0x70426c..0x7042c8. HEVC takes the bottom conformance-window contribution at 0x6f948c and 0x6f9548. The stateless HEVC SPS control does not carry this crop value directly.
* At 1280×720 the pitch is 1280. With HEVC CTUs of 16, 32 and 64, linear chroma starts at byte 921600, 942080 and 983040 respectively. Tiled height is 768 and the uncompressed 8-bit slot occupies 1475584 bytes. The 720-row VP9 picture needs no additional padding to an 8-row boundary.

### Reference frame layout

On GK6323V100C, PUB +0x0c bit 29 writes a correct linear intra picture but
inter prediction reads the wrong rows. In a 256×256 AVS2 probe with row and
column markers in the reference, the first luma samples of rows 96 and 97
read offsets `0x6000` and `0x6040`. A 256-byte raster pitch requires
`0x6000` and `0x6100`. Setting bit 14, filling unused reference slots or
supplying low-plane strides did not correct the addressing.

Use tiled reconstruction by default, with HFBC when eligible. VPSS produces
linear NV12/NV21 CAPTURE buffers with a 64-byte aligned pitch. The
`force_linear=1` override is for stateless intra-only diagnostics. AVS2 and
H.264 MVC always bypass it. The decoder rejects a linear prediction reference.
Direct NV21 DMA requires matching pitch, plane offsets and dimensions. When
a partial HEVC CTU increases the reconstruction height, VDH writes an internal
linear surface. The decoder copies the visible rows to CAPTURE and swaps
chroma bytes for NV12. On 1280×720 CTU32 material, using 720 instead of 736
rows for the internal Y plane corrupted the first 16 rows of chroma.

On CM311-5 the textured 8-bit xavs2 I/F pair
(SHA-256 `205172e0 2f4cfc54 25778828 0c0ad56e 4e632850 17442108 4f4b8d7f 63517005`)
matched both 98,304-byte NV12 reference frames for all combinations of
`force_linear=-1/0/1`, `hfbc=-1/1` and STOP or zero-byte drain. With linear
reconstruction the F picture previously differed in about 64,000 bytes.
Textured H.264, HEVC, VP8, VP9, AVS and MPEG-2 inter pictures also failed
with linear references and matched with tiled references. The MPEG-2 test
compared luma at eight widths from 256 to 1920 pixels.

### Codec coverage

|Format|802 public-message writer|Linux status|
|---|---|---|
|H.264|0x6db9a0|Stateless H.264 slices|
|HEVC|0x6f8264|Stateless 4:2:0, 8/10 bit|
|VP9|0x6ff2dc|Stateless profile 0 8-bit and profile 2 10-bit|
|AVS2|0x70d970|Stateful 8/10 bit|
|MPEG-1/2|0x7142e4 MPEG-2 family|Separate MPEG-1 stream and MPEG-2 slice paths in Linux|
|MPEG-4 Part 2|0x71e5c4|Stateful, plus limited MDMA repeats|
|AVS|0x727828|AVS slices|
|VC-1|0x733620|Annex G/L and wrapper BPD|
|VP6|0x73aee0|VP6, VP6F, and VP6A|
|VP8|0x740bbc|Stateless VP8 frames|

The 802 image also contains MVC parsing and picture preparation (`dps_mvc_make_dps_pic` at `0x75a63c`), which unified `gk-vdec-h264.c` implements via `V4L2_PIX_FMT_H264_MVC` + NAL-20 inter-view decode (live-verified on CM311-5). No dedicated H.263 or RealVideo VDH message writer was identified; H.263 occurs in OMX userspace. These observations do not establish hardware exclusion or exhaustive codec validation.

#### CAPTURE negotiation and drain

For stateless decode, `gk_vdec_fill_cap_fmt()` derives CAPTURE dimensions
from the coded OUTPUT size, aligns H.264 and MVC to macroblocks and clamps
width to 64..4096 and height to 64..2304. HEVC SPS and VP9 frame controls
select the bit depth. Eight-bit input hides `P010` and `HISTB_TILED_10`
from enumeration and normalizes a ten-bit request to `NV12`. Ten-bit HEVC
and VP9 can still present `NV12` or `NV21`. A change to eight bits that
would invalidate a busy ten-bit CAPTURE queue returns `-EBUSY`.

Stateful OUTPUT sets `allow_zero_bytesused` so an empty buffer can signal
end of stream. `V4L2_DEC_CMD_STOP` snapshots the last queued OUTPUT buffer.
An implicit end, including VC-1 Annex G `00 00 01 0a`, starts the same drain
at the current buffer. After display reordering, the last picture or an
empty CAPTURE buffer carries `V4L2_BUF_FLAG_LAST` and the decoder publishes
`V4L2_EVENT_EOS`. A dynamic resolution change (DRC) has its own LAST
boundary. On `V4L2_DEC_CMD_START` or an OUTPUT seek, the driver checks the
published layout, minimum buffer count and every plane's capacity against
`sizeimage` before reusing streaming CAPTURE. START returns `-EBUSY` if
the buffers cannot be reused. A seek invalidates the stale configuration
so the decoder can report the format again.

AVS2 field-coded streams advertise `V4L2_FIELD_ALTERNATE`. CAPTURE reports
`V4L2_FIELD_TOP` or `V4L2_FIELD_BOTTOM`, and successive opposite fields in
display order share one frame sequence number. Interlaced frame pictures
report `V4L2_FIELD_INTERLACED_TB` or `V4L2_FIELD_INTERLACED_BT` according
to field order. Progressive pictures report `V4L2_FIELD_NONE`.

#### Stateless sequence parameters

V4L2 clients can queue several pictures before the first picture runs.
The GK6323 worker resolves unchanged H.264 and HEVC sequence parameters
in decode order, using the active decoder context and the request's own
control snapshot. OUTPUT stream start clears the sequence state. Without
a usable sequence the worker fails before launching the hardware.
Explicit sequence changes take precedence.

Each H.264 picture starts with a PPS and decode parameters. A continuation
may reuse them when the CAPTURE buffer is still held for the same timestamp.
The worker rechecks the prediction weights required by the effective PPS.
An HEVC frame always carries its own PPS, decode parameters and slices.
With an inherited SPS the scaling-list flag still requires a matrix.
The number of entry point offsets must match the sum over the slices.

GStreamer 1.26.2 submits a new SPS at a sequence boundary. See the
[H.264 request construction](https://github.com/GStreamer/gstreamer/blob/1.26.2/subprojects/gst-plugins-bad/sys/v4l2codecs/gstv4l2codech264dec.c#L1261-L1306)
and [HEVC request construction](https://github.com/GStreamer/gstreamer/blob/1.26.2/subprojects/gst-plugins-bad/sys/v4l2codecs/gstv4l2codech265dec.c#L1412-L1458).
The [live tests](cm311-5-parity.md#313-live-tv-and-decoder-parameter-lifetime)
distinguish matching decoded pixels from sustained presentation.

#### Stateless reference scheduling, VP9 8-slot DPB, VP8 0-PTS & VC-1 presentation contracts
- **FIFO `CAPTURE` reference lookup and invalid surface reuse (`gk-vdec-mem.c`)**: `gk_vdec_find_ref_by_ts()` scans all `CAPTURE` buffers (including `ACTIVE`/`QUEUED` buffers re-queued in FIFO order per V4L2 stateless decoder rules) requiring `vb->copied_timestamp`, `recon_valid`, and non-zero monotonic `decode_gen`, returning the highest `decode_gen` match so pre-seek buffers at lower indices never shadow post-seek frames reusing a timestamp. Reclaim only invalid surfaces outside the APC, excluding the target, held buffers and pending pictures. A valid reconstruction or nonzero `decode_gen` can still identify a live open-GOP anchor even outside the APC. Allocation may fail with `-ENOMEM` instead of evicting that reference. All six stateless codecs (`h264`, `hevc`, `vp9`, `vp8`, `mpeg2`, `avs`) complete reference/layout/bitstream/slice/tile validation before mutating `ctx->apc[]` or allocating/reclaiming destination surfaces.
- **VP8 0-PTS reference resolution & state guards (`gk-vdec-vp8.c`)**: `gk_vp8_resolve_ref()` resolves `timestamp == 0` normally via `gk_vdec_find_ref_by_ts()` (supporting 0-based PTS streams where the keyframe carries timestamp `0`), rejects non-keyframe inter-frames with `-EINVAL` while `!ctx->vp8_have_state`, and clears VP8 `CAPTURE` surface validity/generation in `gk_vdec_vp8_reset_state()` on stream stop/reset.
- **VP9 global layout homogeneity & `INTRA_ONLY` inheritance (`gk-vdec-vp9.c`)**: because `PUB+0x0c` exposes single global `linear_en` (`BIT(29)`) and `hfbc_en` (`BIT(30)`) flags across the current picture and all active references, inter-frames with heterogeneous reference layouts are rejected (`-EINVAL`), and `INTRA_ONLY` inherits the active GOP's `vp9_gop_hfbc`/`vp9_gop_linear` layout when VPSS/VDH-compatible so subsequent inter-frames stay homogeneous.
- **VP9 8-slot DPB tracking, 4-bit `fs_id` (`pic[1][19:8]`), and `uncompressed_header_size == 0` fallback (`gk-vdec-vp9.c`)**: `gk_vp9_parse_refresh_flags()` parses VP9 Section 6.2 / 6.2.2 `uncompressed_header()` (Profile 0 8-bit and Profile 2 10-bit) for `refresh_frame_flags` to maintain transactional `ctx->vp9_dpb[8]`, pin all `<= 8` live DPB slots + `refs[0..2]` in `ctx->apc[]`, and assign conflict-free 4-bit hardware `fs_id` values (`0..14`, guaranteeing `>= 3` free IDs across up to 32 `CAPTURE` buffers). Because mainline Linux 6.18 `struct v4l2_ctrl_vp9_frame` has no `refresh_frame_flags` field, synthetic clients stripping the uncompressed header (`uncompressed_header_size == 0`) degrade gracefully for active `refs[0..2]` and `<= 14` `CAPTURE` buffers, but cannot track post-`KEY_FRAME` 8-slot DPB refreshes or evictions.
- **VC-1 Annex L `MULTIRES`/`RESPIC` scaling & Annex G `DISPLAY_EXT` cropping (`gk-vdec-vc1.c`, `gk-vdec-mem.c`, `gk-vdec-stateful.c`)**:
  - **Annex L `RESPIC`** (`ref802` `vc1_set_cur_pic_resolution @ 0xc0731588`): VDH/BPD/MDMA0 repair use the per-picture macroblock-aligned dimensions (`mb_w*16 × mb_h*16`) inside container-pitched tiled DPB slots (`ALIGN(w,16)×ALIGN(h,16)`), rejecting cross-`res_pic` P/B inter-frames (`-EINVAL`) and mismatched-`res_pic` repair references. At presentation (`gk_vc1_emit_one()`), unpadded active sample bounds (`src_w = (res_pic & 1) ? ((disp_w + 1) >> 1) : disp_w`, `src_h = (res_pic & 2) ? ((disp_h + 1) >> 1) : disp_h`, clamped to `s->coded_width`/`s->coded_height`) are passed to `gk_vdec_present_frame_rect(..., scale=true)`: this invokes `gk_vdec_vpss_detile(..., input_crop_top_left=false)` for VPSS hardware ZME upscaling when VPSS alignment (`(iw|ow)&3 == 0`, `(ih|oh)&1 == 0`) holds, and transparently falls back to CPU detile + in-place backward nearest-neighbor upscaling (`gk_vdec_scale_plane_nearest()`, requiring `src_w <= copy_w && src_h <= copy_h`) otherwise, preventing macroblock-padding rows from distorting scaled output.
  - **Annex G `DISPLAY_EXT`**: DPB slots keep full aligned coded grids (`ALIGN(coded_w,16)×ALIGN(coded_h,16)`) in `s->fb.width`/`s->fb.height` so MDMA0 skipped P-frame copies preserve macroblock borders, mid-stream `DISPLAY_EXT` changes drain pending display frames (`-EAGAIN`) before `gk_vc1_set_geometry()` emits `V4L2_EVENT_SOURCE_CHANGE`, and `gk_vc1_emit_one()` crops to `disp_w × disp_h` via `gk_vdec_present_frame_rect(..., scale=false)` (`input_crop_top_left=true`).

### MDMA0

802 mdma_hal_open at 0x6af644 chooses 0xf8c3a600 for engine ID 2, otherwise 0xf8c3a680. The respective factory Linux IRQ numbers 127 and 137 translate to SPIs 95 and 105. The first is also called vdec_vdh in virtdev. The decoder uses PXP SPI 137 separately. The second bank is untouched. The wrapper is already mapped by the decoder, so SPI 95 is an optional third interrupt on that node. A separate platform driver would overlap the same MMIO region.

|MDMA0 offset|Use|
|---|---|
|0x00|Start by writing 0 then 1|
|0x04|Message DMA address shifted right four|
|0x08|Two mode bits from the decoder context. The uncompressed normal-world path writes 1.|
|0x0c|16-bit job tag written and read back for interrupt matching|
|0x10|Cancel request, write 1|
|0x14|Interrupt mask, zero at launch|
|0x18|Clear done by writing 1|
|0x1c|Bit 0 done, bit 16 cancel acknowledge|

The 802 write routine is at 0x6b03a4, start at 0x6b04c4, cancel at 0x6b0540, status branch at 0x6ae688 and clear at 0x6ae8c8. In the general 12-word repair message header (`802` `mdma_repair_hal_write_msg @ 0x6afe68`, implemented by `gk_vdec_mdma_write_hdr()` in `gk-vdec-mdma.c`), words `0..3` carry source Y/C and destination Y/C addresses in 16-byte units, words `4` and `11` hold byte `pitch`, word `5` holds HFBC `head_y_size`, word `6` packs `(units_w - 1)` in `[10:0]` and `(units_h - 1)` in `[26:16]`, word `7` packs `(num_ranges - 1)` in `[18:0]`, `hfbc` `BIT(19)`, `pic_struct` in `[21:20]` and `[23:22]`, `log2_unit` in `[25:24]`, `bit_depth` in `[29:26]` (`8` sets `BIT(29)`, `10` sets `0xa << 26`), and `linear` `BIT(30)`, word `8` holds `stride_2b` (low 2-bit plane byte stride), word `9` holds `offset_2b` (byte offset from buffer base to the low 2-bit luma plane, distinct from word `10`), and word `10` holds `y_bytes_2b` (low 2-bit luma plane byte size), followed by `num_ranges` start/end coordinate pairs at words `12 + 2*r .. 13 + 2*r` (so the single-range 14-word uncompressed 8-bit MPEG-4 repeat message at `0x71fbf8` zeroes words `5`, `8..10`, and `12`, and repeats `(mb_w - 1) | ((mb_h - 1) << 16)` in words `6` and `13`; the parser at `0x71d76c` rounds dimensions to 16 pixels). Unified `gk-vdec` now implements H.264 MVC (`gk-vdec-h264.c`), VP9, VP6/F/A, VC-1 Annex G/L (with hardware BPD `0xf8c3a700`), AVS/AVS2, SCD (`0xf8c39c00`), and MDMA0 tiled/HEVC/MBAFF/10-bit repair (with CPU row repair for uncompressed linear frames due to the GK6323 MDMA0 `d7 BIT(30)=1` linear write erratum), backed by a full `SZ_4M` 1-level SMMU page table (`SCR = 0x30008`).

## VPSS

The 802 conversion table at file offset 0xfb51b4 contains 25 pairs. cbb_frame_fmt_trans (0x821ea4) feeds cbb_rfrm_pixel_fmt_map (0x821f5c) and cbb_wfrm_pixel_fmt_map (0x822000). IDs 63/64 map to code 0. IDs 66..69 map to 1. The name array at 0x16703f8 includes NV12/NV21 and NV16/NV61. Both channel format fields are four bits. The writer checks codes 0 and 1. Unified `histb-vpss` (`histb-vpss-{core,tables,gk6323,mcdi,m2m}.c`) supports linear NV12/NV21/NV16/NV61 and packed YUYV/YVYU/UYVY/VYUY input via V4L2 M2M (`RCH_TYPE=2 PACKAGE`, `RCH_ORDER[11:8]` 0=UYVY, 1=VYUY, 2=YUYV, 3=YVYU), native linear ten-bit expansion, 4:2:2 scaling and 4:2:2 <-> 4:2:0 subsampling conversion (`VSP BIT(21)`, subject to the `<= 2048` px `VHD0` ZME output line-buffer ceiling), 2-node 90°/270° rotation, SNR/DB/DM, 3D TNR, LCHDR, 4-field MA-DEI, 4-strip 64px-overlap 1080i MCDI, and active 1/2/3/4-strip (up to 4-record, 5-slot trace window, 6-slot alternating field window) IFMD scheduling.

|Register or node offset|Use|
|---|---|
|0x000|Field-first 29, four-pixel mode 20, TNR 18, SNR 17, block detection 13, 10-bit bypass 12, region motion estimation 11, MCDI 8, DEI 7, output progressive 5, MAD vertical FIR 4, VHD0 output 3, MCNR 2, TNR MAD mode [1:0].|
|0x008|Letterbox 20, crop 17, vertical prefilter 6, scaler 3|
|0x010, 0x014|Read and write channel translation masks|
|0x018..0x028|Output dimensions and LH, LV, CH, CV coefficient pointers|
|0x02c, 0x034, 0x03c, 0x040|TNR, SNR, scaler and DEI configuration pointers|
|0x2fc|Next command pointer|
|0x304, 0x308, 0x30c, 0x31c, 0x324|Status, clear, raw, timeout and mask. End-of-frame completion is bit 3.|
|0x348, 0x354|Clock gate control bit 31 and hard gating [1:0]|
|0x400, 0x404|AXI master outstanding (`mstr0_routstanding` [3:0]=15, `mstr0_woutstanding` [7:4]=7 -> `0x7f`) and bus control (`split_mode` [3:0]=1, `arb_mode` [7:4]=1, `mid_enable` [8]=1 -> `0x111`); factory `vpss_hal_set_mac_cfg` (0x826608) -> `vpss_base_opt_set_out_std` (0x820904)|
|0x688..0x698|VHD0 crop size, origin and letterbox parameters|
|0x2100, 0x3800|Deblocking/demosquito bits 0/1 and paired NR enable bits 1/2|
|0x5000|MAC protection [1:0], progressive mode [3:2], rotate 4, angle 5|
|0x5080|CUR enable 31, luma read mode [25:23], UV invert 20, format [3:0]|
|0x5088, 0x5094, 0x509c, 0x50c8|CUR dimensions, Y low, C low, C/Y byte strides in high/low halves|
|0x5800|VHD0 enable 31, vertical flip 18, horizontal mirror 17, UV invert 16, format [3:0]|
|0x580c, 0x5814, 0x5818, 0x5830|Output Y, C, packed strides, dimensions|
|0xf000, 0xf020, 0xf024, 0xf028, 0xf02c, 0xf20c|Local SMMU control, interrupt mask, raw status (`SMMU_INTRAW_NS`), masked status (`SMMU_INTSTAT_NS`), clear, and normal table base|

The factory DEI node (0x82c8ec) configures multiple frames, statistics, DEI, translation and motion-compensated processing. The RGMV, BLKMV, BLKMT, DICNT, PRJH and PRJV history allocators and TNR MAD channels are distinct. Unified `histb-vpss` (`histb-vpss-gk6323.c` / `histb-vpss-mcdi.c`) now implements the complete GK6323 Solo RCHN/WCHN history allocators for 4-field MA-DEI (per-instance `dei_st`), single-pass and 4-strip 1080i MCDI, active 1/2/3/4-strip IFMD (`0x10d4..0x1104`, up to 4-record WSTT aggregation with a 5-slot trace window vs factory 5-record split loop), SD SNR/DB/DM, and pixel-MAD 3D TNR (`VPSS_CTRL BIT(18)`, with progressive SD MCNR and RGME history after the first picture). CV200's +0x210/+0x218 parameter pointer layout remains distinct.

### GK6323 field timing, color conversion and teardown

The V4L2 M2M `HISTB_VPSS_DEI_ALTERNATE` path retains two woven source
frames. `histb_vpss_dei_window()` builds six consecutive field slots across
`dei_older`, `dei_prev` and the current buffer. A slot number is a field
counter, independent of the buffer PTS. Each four-slot window places CUR at
offset 1 and the next field of matching parity (NX2) at offset 3.

| Pass | Slots | Output and state |
|---|---|---|
| PRIME | 2–5 | Deliver the first field immediately and initialize the motion history. |
| REPLAY | 0–3 | Reuse the last CAPTURE decision. Commit the previous first field with real NX2. |
| HISTORY | 1–4 | Process and commit the previous second field with real NX2. |
| CAPTURE | 2–5 | Deliver the current first field with a padded NX2. Leave the ring head, field history and stored statistics unchanged. |

The first buffer uses PRIME. The second uses HISTORY and CAPTURE. Each
subsequent buffer uses REPLAY, HISTORY and CAPTURE in that order. Only
REPLAY and HISTORY write to the scratch surface. Both measure real
same-parity differences at WSTT `0x2344..0x2350`. A failed history copy
forces the next buffer to prime again. A failed scratch job triggers a
prime on the current output. Direct MA-DEI and MCDI retain a single pass.

Before node submission, `histb_vpss_ifmd_prepare()` combines the previous
field's statistics with CUR parity. A single IFMD state holds the decision
for CAPTURE and its REPLAY. The detector steps once for that field. The
`histb_vpss_ifmd_shadow` and `histb_vpss_ifmd_alternate` events include
both passes, so a clean stream of `n >= 2` buffers yields `3n - 3` jobs and
`n` user outputs. Both field orders preserve the input timestamp.

GK6323 exposes `NV15` OUTPUT and `P010` CAPTURE as a progressive,
equal-size pair. The pitch minima are five bytes per four samples and
two bytes per sample respectively, with 64-byte alignment. The driver
rejects rotation, flips, crop, scaling, noise reduction and LCHDR for
this pair. With `RCHN_CF TYPE=0` and `WCHN_OUT0 BIT(26)` set, every
sample matched at 324×194, 1920×1080 and 3840×2160.

A temporary hardware test changed only the two low bits in 92,160
samples. With linear input all 92,160 samples changed. With tiled
input (`TYPE=1`) none changed, including when the 10-bit bypass
selector was toggled. Keep exact tiled to P010 conversion in
`gk_vdec_detile_p010()`. V0 can read the original four regions
[directly](display-hdmi-hdcp-tde-pq.md#native-ten-bit-scanout).

GK6323 CAPTURE advertises `V4L2_FMT_FLAG_CSC_COLORSPACE` and
`V4L2_FMT_FLAG_CSC_XFER_FUNC`. For single-planar ioctls set
`priv = V4L2_PIX_FMT_PRIV_MAGIC` to pass the extended fields. Set
`V4L2_PIX_FMT_FLAG_SET_CSC` on CAPTURE
and request the destination transfer function to select LCHDR. PQ, HLG and SDR support conversion in both
directions. SLF input uses the per-handle `V4L2_CID_HISTB_VPSS_SLF_INPUT`
control with BT.2020 and an unspecified source transfer. SLF maps to SDR
or PQ. With Rec. 709 transfer, request Rec. 709 to BT.2020 or its inverse
for matrix-only chroma conversion. The selected transfer and colorspace
determine the destination YCbCr encoding. Quantization follows the source.
An absent flag, interlacing or an unsupported request keeps the input
colorimetry. See [VPSS color parameters and measured limits](pq-hardware-atlas.md).

`histb_vpss_m2m_prepare_gk6323()` and `histb_vpss_gk6323_validate_frame()`
share `histb_vpss_gk6323_scale_valid()`. The VHD0 ZME output buffer is 2048
pixels wide. For wider output the effective crop dimensions must equal the
destination, chroma sampling must match and LCHDR must be off. LCHDR with
FOUR_PIX enables ZME even at 1:1 (`vpss_sys_config_check`, 802 `0x821454`).
Scaling to 2048 pixels succeeds. Scaling to 2052 or applying LCHDR at 3840
returns `-EINVAL` at STREAMON. Unscaled detiling, top-left or explicit
cropping and supported linear 10-bit CTS10 output can bypass ZME within
their existing format and geometry limits.

Both `.remove` and `.shutdown` call `histb_vpss_quiesce()` under `dev_mutex`.
It disconnects the node, pauses submissions, errors the queues, disables
runtime PM and stops the engine before gating an enabled clock. Removal
also frees the IRQ and drops the V4L2 device reference.

## Transport demultiplexer

DMX_OsiInit loads 0xf9c00000 and length 65536 at 0x87bf80..0x87bf90 and records IRQ 114. The count fields at context +0x18 and +0x44 are 4 inputs and 5 raw demuxes. Channel capacity is 96, FQ count 40 and OQ count 128. DmxHalConfigHardware at 0x893578 uses CRG +0xfc bit 24 for reset and bits 0..6 for bus, core, reference and four input gates. DmxHalDvbPortSetClkInPol maps input i to bit 15+i. The source-switch policy at CRG +0x100 bit 24 remains board dependent.

|Offset|Use|
|---|---|
|0xa30|Low-power setup, mask 0x0300c3ff, value 0x03000006. Factory code at 0x893514.|
|0x1100 + 0x100i|TS input control. Disable port and pulse sync-clear bit 28 before setting mode and enabling bit 31.|
|0x3000, 0x3200, 0x3400, 0x3600|Per-channel control, enable, PID and record routing arrays with four-byte stride|
|0x3a00, 0x3a10, 0x3a30|Input switch (one byte per port), fake data mode and record mode|
|0x3b04 + 16d, 0x3b08 + 16d|Record queue and SPS reference routing. Raw d is 0..4.|
|0x8400 + 4r, 0x84d0 + 4r|Recording buffer and flag|
|0xc130, 0xc140, 0xc160, 0xc164, 0xc180|OQ and FQ enable banks, initialization status and flush wait|
|0xcf10, 0xcf30|OQ translation clear/control. The factory disable helper sets the corresponding control bit.|
|0xd000 + 16q|FQ words 0..3. The queue control stride differs from descriptor size.|
|0xd800 + 4q|OQ interrupt count|
|0xe000 + 16q, 0xe800 + 16q|OQ words 0..3 and 4..7|

The Linux whole-stream path uses FQ 2+i and OQ i. Each free descriptor contains little-endian buffer address and capacity (8 bytes). Each output descriptor contains address, capacity/control, data length/control and a reserved word (16 bytes). Low 16 bits carry the two lengths. A block holds up to 256 packets of 188 bytes. The normal configuration allocates 16 buffers and a free queue one entry deeper. The output writer index is OQ word 5 [9:0]. Word 6 packs threshold, depth, almost-full threshold and FQ number. Word 7 is the descriptor address. Linux validates the physical buffer, capacity and whole packet count before passing packets to the DVB software demux. On an ALL_TS-only input (`!hardware_pid_filtering`), opening and closing PID feeds skips the shared hardware PID channels. The recording path forwards the whole transport stream for software filtering. Only inputs configured for hardware filtering allocate PID channels and can fall back to ALL_TS on exhaustion. GK6323 excludes the CV200-specific CA firmware calls and legacy TS tuning.

### Memory input on GK6323

On CM311-5 the board enables the demux without external input children.
The driver registers a single DVB memory frontend. Open `demux0` for
`DMX_SET_PES_FILTER` with `DMX_IN_DVR` and `DMX_OUT_TSDEMUX_TAP`, or use
`DMX_SET_FILTER` for a section. Write MPEG-TS bytes to `dvr0` and read
the demux descriptor. The adapter has no tuner. Applications receive the
network stream and remove any RTP headers before writing it.

IP port 0 feeds switch source `0x10` and records through FQ 2 and OQ 0.
Each of the 16 descriptors addresses a separate 4 KiB slice. The producer
publishes complete 188-byte packets and carries the last fragment in the
next free slice. The low half of `+0xc808` advances when the port fetches
a descriptor. The ring keeps that slot reserved until the following fetch.
Reusing its payload sooner corrupted a full-length read on hardware.

The record engine selects named PIDs or passes all packets for PID
`0x2000`. A short final block is readable without another write. A DVR
writer closing drops its unfinished packet and keeps submitted packets
available to active readers. Stopping the last feed disconnects the route,
flushes the live IP port, then stops and gates it. Reversing this order
allowed old packets to cross a filter restart. The driver uses physical
DMA addresses on both queues. See the [IP port registers](wol-pmoc-vbi-hdcp14-ddr-atlas.md#81-ram-ipport-descriptor-ring--backpressure-0xf9c0c800--port--0x100).

The original retail kernel had no DMX symbols. The reference firmware
provided the port contract and CM311-5 hardware verified it. No tuning,
conditional access or subscription service is implied.

## Resolved Multicipher capabilities, VPSS solo DMA channels, and accelerator census

### 1. Multicipher (`0xf9a00000`) complete non-secure capability matrix

- **SYMC (`0x400 + 0x80*chn`)** capability mask `0x1981ef1f` (`alg=[6:4]`, `mode=[3:1]`, `decrypt=[7]`, `width=[9:8]`, `klen=[11:10]`):
  - `alg=0` (DES): ECB(0), CBC(1), CFB(2), OFB(3)
  - `alg=1` (3DES/TDES): ECB(0), CBC(1), CFB(2), OFB(3)
  - `alg=2` (AES, `klen=0/1/2` for 128/192/256): ECB(0), CBC(1), CFB(2), OFB(3), CTR(4); no HW GCM/CCM/CTS
  - `alg=3` (SM4, `klen=0` 128-bit): ECB(0), CBC(1), CTR(4)
  - `alg=4` (SM1): disabled in silicon
  - `alg=5` (`SYMC_ALG_DMA`, `BIT(28)` `0x10000000` in `0x1981ef1f`, `cryp_symc_init @ 0xa0577324`): hardware pass-through M2M DMA copy mode via the Linux DMAengine memcpy channel. The worker shares the existing operation semaphore with the cipher and hash requests. Each hardware submission covers at most 1 MiB. The virtual channel owns the client cookie until all chunks complete.
- **HASH (`0x880`)** capability mask `0x3f` (`alg=[3:1]`, bit 5 clear, 16x32-bit state at `0x348`/`0x34c`):
  - `0` (`0x00`): SHA-1 (64 B block, 20 B digest)
  - `1` (`0x02`): SHA-224 (64 B block, 28 B digest)
  - `2` (`0x04`): SHA-256 (64 B block, 32 B digest)
  - `3` (`0x06`): SHA-384 (128 B block, 48 B digest)
  - `4` (`0x08`): SHA-512 (128 B block, 64 B digest)
  - `5` (`0x0a`): SM3 (64 B block, 32 B digest; IV `7380166f 4914b2b9 172442d7 da8a0600 a96f30bc 163138aa e38dee4d b0fb0e4e` in LE bus word order)
- **TrustZone SEC-world & Shared-CRG Note**: RSA (`0xf9a30000`) and SM2 (`0xf9a38000`) are absent from the non-secure hardware table. In factory `stock` (`nsec_hard_info_table @ 0x01653d98`), `multicipher` sets `flags = 0x3c` (omitting `BIT(0)` reset and `BIT(1)` clock gate) so non-secure Linux never pulses `CRG+0x3c0[4]` or gates `CRG+0x3c0[0]` across secure channel 0. Unified `gk6323-multicipher-{core,symc,hash}.c` pulses `CRG+0x3c0[4]`, reprograms `MC_SEC_CFG (0x304) = 0x00010001`, gates `CRG+0x3c0[0]` on suspend/shutdown, and leaves SMMU disabled (`CHAN_SMMU_EN = 0`, `< 2 GiB` physical DMA), which is safe because open-source TF-A BL31 unlocks TZPC and runs no TEE on secure channel 0.
- **Confirmed absent accelerators**: JPGE (`0xf8c9xxxx` absent; `JPGE_DRV_Suspend/Resume` operate on JPGD `0xf8c40000`), PVR (no HW), AENC (SW ioctl stub, zero MMIO), SCI (no HW active).

### 2. VPSS (`0xf8cb0000`) Solo RCHN / WCHN DMA channels and memory formulas

- **Solo RCHN (`0x5300 + (ch-5)*0x20`)**: `+0x00` (`bit 31 en`, `bit 28 dbypass`, `bit 27 en1`), `+0x04` (`[15:0] w-1`, `[31:16] h-1`), `+0x0c` `addr_l`, `+0x10` `stride` (16B aligned).
- **Solo WCHN (`0x58c0 + (ch-3)*0x20`)**: `+0x00` (`bit 31 en`, `bit 29 dbypass`), `+0x08` `addr_l`, `+0x0c` `stride` (16B aligned), `+0x10` (`[15:0] w-1`, `[31:16] h-1`).
- **Node pointers & enables**: `+0x0000` (`[1:0]` tnr_mad_mode, `2` mcnr, `4` mad_vfir, `7` dei, `8` mcdi, `11` rgme, `13` blk_det, `17` snr, `18` tnr, `21` hdr_in, `25` ifmd, `26` igbm), `+0x002c` tnr_cfg, `+0x0034` snr_cfg, `+0x0040` dei_cfg (`node+0x1000`), `+0x0044` hdr_cfg, `+0x1000` (`[27:26]` lmode, `[25:24]` cmode; `1`=4-field), `+0x2100` (`[0]` db, `[1]` dm), `+0x3800` (`[2:1]` nr), `+0x5010` global WSTT physical buffer (**160 KiB** = `0x28000` contiguous CMA).

| Channel | RCHN (`off`) | WCHN (`off`) | Slots | Non-split Stride & Per-slot Size |
|---|---|---|---|---|
| TNR/SNR MAD | `5` (`0x5300`) | `3` (`0x58c0`) | 2/3/4 | `ALIGN64(ALIGN16((5*w+7)>>3))` * `h` |
| DEI motion (`dei_st`) | `6` (`0x5320`) | `4` (`0x58e0`) | 3 | `ALIGN64(ALIGN16(w>>1))` * `h / 2` |
| DICNT (`di`) | `7` (`0x5340`) | `5` (`0x5900`) | 2 | `ALIGN64(ALIGN16((ALIGN4(w)+7)>>3))` * `(h+32)` |
| BLKMT | `8` (`0x5360`) | `6` (`0x5920`) | 2 | `ALIGN64(ALIGN16(((w+7)>>3)<<2))` * `(((h+32)>>1)+3)/4` |
| BLKMV | `9,10` (`0x5380,53a0`) | `7` (`0x5940`) | 4 | `ALIGN64(ALIGN16(((w+7)>>3)<<2))` * `((h>>1)+3)/4` |
| RGMV | `11,12` (`0x53c0,53e0`) | `8` (`0x5960`) | 3 | `ALIGN64(((w+33)>>6)<<4)` * `((h>>1)+5)/8` (16 B/cell in `histb-vpss-mcdi.c`; factory min 8 B/cell `ALIGN64(ALIGN16(((w+33)>>6)<<3))`) |
| PRJH | `13` (`0x5400`) | `9` (`0x5980`) | 3 | `(((w+33)>>6)<<8)` * `((h>>1)+5)/8` |
| PRJV | `14` (`0x5420`) | `10` (`0x59a0`) | 3 | `((w+33)&~63)` * `((h>>1)+5)/8` |

- **Hardware bounds**: MCNR requires `128 <= width <= 720` and `height <= 576` (SD only). MEDS 2x horizontal ME downscale activates when `!split && width > 960`.

### Progressive SD motion history

For progressive TNR the 802 allocator doubles the input height before
the field-size calculation. The resulting grid has `(width+33)/64`
columns and `(height+5)/8` rows, rounded down. It uses input geometry
before scaling. RGMV pitch is `ALIGN(columns*8,64)`. PRJH and PRJV
pitches are `columns*256` and `columns*64` bytes. For 720×576 this
gives 11×72, pitches 128/2816/704 and 787,968 bytes in three slots.
The separate field path retains its own pitch and strip rules.

RCHN 11 and 12 read vectors from t−1 and t−2. RCHN 13 and 14 read
projections from t−2. WCHN 8–10 write the current slot. Three such
slots follow two RFR and two MAD slots in one stream-local SMMU mapping.
The six-phase index advances once after a successful picture, including
a combined TNR and SNR job. A failed job invalidates history. No extra
motion channels or storage are used outside the SD gate. The [host
test](../../../../tests/vpss_motion.c) checks sizes, slot rotation,
signed vector extraction and the gain limits.

Each RGMV cell is a little-endian 64-bit word. Horizontal displacement
uses signed bits 8..0, vertical displacement signed bits 43..37. Read
only active columns from the completed t−1 slot after the DMA barrier.
The [gain policy](pq-hardware-atlas.md#progressive-sd-gain)
uses the fraction of fast cells in that slot.

## Exhaustive Silicon Parity Audit Additions (VDEC, VPSS, DMX, TRNG)

### VDEC (`gk-vdec`, `0xf8c30000`) S3 Suspend/Resume
- `gk-vdec` pauses M2M dispatch and masks the engine IRQs for S3. Resume restores `CRG[0x78]` and VDH glue `0xf8c3a004[13:0] = 0x2aaa`, checks pending reset handshakes and restores the SMMU before enabling IRQs. If clock or reset recovery fails, streaming queues receive errors and the scheduler stays paused. A subsequent hardware acquisition can retry recovery before restarting dispatch.

### VPSS (`histb-vpss`, `0xf8cb0000`) Split-MCDI, Rotation & SMMU Faults
- **SMMU fault registers**: `0xf360` (read fault address), `0xf340` (write fault address), `0xf320` (PTW fault address `SMMU_FAULT_PTW_NS`), masked interrupt status `0xf028` (`SMMU_INTNS`), unmask `0xf020[3:0]`.
- **Reset verification & bus config**: after asserting and releasing `vpss` reset on resume, poll `VPSS_VERSION (0x0340)` for `0x4000`, program AXI master outstanding/control (`0x0400 = 0x7f`, `0x0404 = 0x111` matching `vpss_base_opt_set_out_std`), and configure MAC burst register `0x5000`.
- **4-node horizontal split MCDI (`> 960 px`, up to `1920x1080i`)**: stock splits widths above the `960 px` MCDI line-buffer limit into 4 chained hardware nodes (`640 / 512 / 512 / 640` with 64 px overlap, linked via `PNEXT +0x2fc`, `VHD0_CROP_EN`, and sequential 8-ring reference slicing).
- **2-node 90° / 270° rotation**: executes rotation across a 2-node chain matching stock VPSS HAL limits.

### Demux (`histb-dmx`) & Hardware TRNG (`histb-rng`)
- **Demux low-power & TS clock**: sets `0x0a30[14]` only for physical inputs. IP port 0 uses `0x0a30[3]` while streaming. Both paths use RAM auto clock-gating bits `0x0a38[0]` and `0xc158[15]`.
- **TRNG S3 resume & output validation**: restores TRNG hardware state on S3 resume, verifies `DRBG_ENABLE`, and retries up to 64 times if a sample word reads `0` or `0xffffffff`.
