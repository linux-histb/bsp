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

## Multicipher

The stock hardware table starts at 0x1653c08. The non-secure table starts at 0x1653d98, exactly ten 40-byte entries later. In 802 the corresponding offsets are 0x16598e4 and 0x1659a74. Fields are name pointer +0, flags +4, physical base +8, length +12, CRG address +16, gate/reset/IRQ bytes +20/+21/+22, version register +24 and expected value +28. The final two words hold runtime mappings. The two images agree on these static values.

|Absolute slot|Name|Flags|SPI|Version offset|Table value|
|---|---|---|---|---|---|
|0|cipher|0x3f|126|0x308|0x20170928|
|2|cipher|0x24|126|0|0|
|10|multicipher|0x3c|75|0x308|0x20170928|
|12|multicipher|0x34|75|0x308|0x20161031|

All four rows share CRG 0xf8a223c0, gate bit 0 and reset bit 4. Stock module_enable tests flags 1 and 0 for gate and reset access respectively. Slots 10 and 12 lack those flags. The new Linux driver requires explicit exclusive board assignment of this shared block. Its DT node is disabled on both boards. It validates the cipher revision, checks ownership and only submits on channel 1 of each engine. It does not change the secure attribution registers. The secondary hash table value is preserved here as a separate observation.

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

The 0xfe channel mask in drv_symc_entry_init and drv_symc_alloc_chn admits channels 1 through 7. Ownership is dynamic. Channel 0 is excluded from descriptor allocation. AES is algorithm 2. The mode values used here are ECB 0, CBC 1 and CTR 4. AES key sizes 16, 24 and 32 bytes select 0, 1 and 2. The capacity bytes are 1f ef 81 19. The factory registration sequence includes DES, TDES and SM4 candidates with per-mode capability checks. There is no Linux registration for those candidates in this series.

The factory allocates two 4096-byte regions per symmetric channel. The hardware ring modulus is **127**. The 128th physical slot is unused. The word fields are depth [30:24], producer [22:16], consumer [14:8] and interrupt threshold [6:0]. In the hash path the corresponding fields are eight bits wide, with the same numeric depth. The driver posts one descriptor at a time, arms output first, uses a DMA write barrier before the doorbells and waits for completion before reading results. It uses separate coherent 4 KiB input and output bounce buffers and a 32-bit DMA mask.

|Byte offset|Symmetric input, 32 bytes|Symmetric output, 32 bytes|Hash input, 16 bytes|
|---|---|---|---|
|0x00|Usage bits above bit 7, first/IV-load bit 8, last bit 9|Last bit 9|First and last bits 8 and 9|
|0x04|Address high|Address low|Address low|
|0x08|Address low|Byte length|Byte length|
|0x0c|Byte length|Zero|Address high|
|0x10|IV bytes 0..3|Address high|Outside descriptor|
|0x14..0x1f|IV bytes 4..15|Zero|Outside descriptor|

Input and output address word order differs. The input builder saves ARM r2 at +8, r3 at +4 and its first stacked argument at +12. Output saves r2 at +4, r3 at +16 and length at +8. The stock drv_symc_get_iv loop at 0x566064 computes 16c + 4i for four readback words. The Linux driver instead updates CBC feedback from the last ciphertext block and advances the CTR counter for each block consumed.

**Translation boundary.** The factory writes low seven bits set and high seven clear to 0x410/0x414, and low bit set and high bit clear to 0x810, then installs a page table. The patch requests both descriptor and payload bypass for channel 1 only, using bits 0 and 16. The payload-bypass interpretation is an inference. It needs silicon validation. The driver checks the bits read back and verifies known answers before registering. A successful register read cannot establish that the device can DMA safely. Do not enable it on a board without exclusive assignment.

### Hash engine

The hardware hash path selects only channel 1. Stock hash_enrty_init at 0x568678 uses value 1 for a normal CPU and 2 for a secure CPU in the two-bit ownership field at 0x3a0 [3:2]. The 16 indexed state words are at 0x348 data and 0x34c index. SHA-1 selects 0 and SHA-256 selects 2 in control [3:1]. Bit 5 is cleared. The initial SHA-256 H0 register value is 0x67e6096a. The 16-word state is reloaded around each request so streams can interleave. Only the first 20 or 32 digest bytes are returned.

|Offset|Use|
|---|---|
|0x804, 0x808, 0x80c|Status, enable, raw/acknowledge. Channel 1 completion is bit 19. Factory enables both global bits, Linux requests only the normal side.|
|0x810|Hash translation control.|
|0x880, 0x884, 0x888, 0x8a0|Channel 1 control, queue word, descriptor address low, descriptor address high.|

Hash blocks are 64 bytes. Finalization adds 0x80, zero padding and a big-endian 64-bit length in bits. The input buffer contains either one or two final blocks. The streaming tests cover split updates, saved/restored state and both padding cases.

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
|SMMU|0x00, 0x20, 0x28, 0x2c|Translation control, interrupt mask, status and clear. Low four bits report faults.|
|SMMU|0x20c, 0x304, 0x308, 0x340, 0x360|Table root, read sink, write sink, write fault and read fault addresses|

In the existing Linux decoder a coherent DOWN arena is 0x3dc00 bytes. CORE starts at +0x100, PIC at +0x800, slices at +0xe00, reports at +0x32e80 and tile positions at +0x33b00. PUB +0x0c bit 28 is low_delay_en, bit 29 selects linear output, and bit 30 selects HFBC. PUB +0x20 is `tunnel_line_num` (default 1 in factory `vctrl_init_dflt`/`dec_hal_calc_mem_param`, not a chroma-order switch; live GK6323V100C silicon always writes NV21 `[V,U]` in both linear and tiled modes, and SKU 24 silicon decodes VP9 Profile 0 bit-exact despite the factory software OTP gate), +0x24 is current Y in 16-byte units, +0x28 is byte pitch, +0x30 is C displacement, +0x34 is header size, +0x38/+0x3c/+0x40 define the two-bit extension and +0x50 gives the end in 16-byte units. CORE +0x500/+0x540/+0x580 hold reference addresses, +0x5c0 padding values, +0x5cc dimensions, +0x5d8 chroma offsets, +0x5e4 gaps, +0x5f0 two-bit C offsets, +0x5fc and +0x608 strides. Current end, gap, low-plane base and padding are at +0x614/+0x618/+0x61c/+0x620.

### 720p and Main 10

The decisive paths in 802 are pdt_get_slot_wh 0x773480, pdt_get_dec_size 0x7735f4, dec_hal_calc_mem_param 0x6aea3c, dec_hal_calc_dec_mem_param 0x6ae8ec, dec_hal_write_pub_msg 0x6ae09c, hal_h265_write_msg 0x6f9374 and hal_vp9_write_msg 0x703ea8. The factory uses separate values for allocated height, active image height and per-reference padding.

* For an already 256-byte-aligned width, pitch equals width. Otherwise clear the low eight bits and add 512 when bit 8 is set or 256 when it is clear.
* For the uncompressed cases implemented here, reserve pitch × ALIGN(height,64) × 3/2 + 1024 bytes. For a 10-bit slot add one quarter of that total. The high eight bits use 64×16 Y and 64×8 C tiles. The low two bits use a pitch divided by four and 64×2 groups.
* Linear C begins at pitch × active even height. The tiled C base uses the padded height. The reference HAL adds a separate header contribution when compression is enabled. Linear capture can be direct only if the negotiated destination C base agrees.
* VP9 CORE +0x5c0..+0x5c8 and +0x620 use (ALIGN(h,8) − ALIGN(h,2)) << 16 in linear mode. The 802 producer is at 0x6fe5cc and 0x6fe978, with consumers at 0x7040ec and 0x704328. Reference gaps use the current pitch at 0x70426c..0x7042c8. HEVC takes the bottom conformance-window contribution at 0x6f948c and 0x6f9548. The stateless HEVC SPS control does not carry this crop value directly.
* At 1280×720 the pitch is 1280, padded height 768, active linear C offset 921600, tiled C offset 983040, and gap 61440 bytes. The corrected slot is 1475584 bytes. The former private allocation requested 1383424. VP9 row padding at height 720 is zero. No evidence established a blanket rule moving linear C to row 736 or 768. Hardware comparison is required to resolve whether the slot correction alone fixes the reported colors.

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
|VP6|0x73aee0|VP6 and VP6F|
|VP8|0x740bbc|Stateless VP8 frames|

The 802 image also contains MVC parsing and picture preparation (dps_mvc_make_dps_pic at 0x75a63c). The GK driver has no dedicated MVC path. No dedicated H.263 or RealVideo VDH message writer was identified. H.263 occurs in OMX userspace. These observations do not establish hardware exclusion or exhaustive codec validation.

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

The 802 write routine is at 0x6b03a4, start at 0x6b04c4, cancel at 0x6b0540, status branch at 0x6ae688 and clear at 0x6ae8c8. In the 14-word uncompressed MPEG-4 repeat message (0x71fbf8), words 0..3 carry source Y/C and destination Y/C addresses in 16-byte units. Words 4 and 11 hold pitch. Words 6 and 13 hold (width in macroblocks − 1) in bits 8:0 and (height in macroblocks − 1) in bits 24:16. Word 7 has bit 29 set for the tiled 8-bit case. Other words are zero for that case. The parser at 0x71d76c rounds dimensions to 16 pixels. The driver limits this to matching internal surfaces and progressive low-delay repeats. VP9, VP6, VC-1 and repair messages have separate builders and remain unimplemented.

## VPSS

The 802 conversion table at file offset 0xfb51b4 contains 25 pairs. cbb_frame_fmt_trans (0x821ea4) feeds cbb_rfrm_pixel_fmt_map (0x821f5c) and cbb_wfrm_pixel_fmt_map (0x822000). IDs 63/64 map to code 0. IDs 66..69 map to 1. The name array at 0x16703f8 includes NV12/NV21 and NV16/NV61. Both channel format fields are four bits. The writer checks codes 0 and 1. The Linux series adds matching linear NV16/NV61, with a full-height second plane and no 4:2:2 scaling or subsampling conversion.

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
|0x688..0x698|VHD0 crop size, origin and letterbox parameters|
|0x2100, 0x3800|Deblocking/demosquito bits 0/1 and paired NR enable bits 1/2|
|0x5000|MAC protection [1:0], progressive mode [3:2], rotate 4, angle 5|
|0x5080|CUR enable 31, luma read mode [25:23], UV invert 20, format [3:0]|
|0x5088, 0x5094, 0x509c, 0x50c8|CUR dimensions, Y low, C low, C/Y byte strides in high/low halves|
|0x5800|VHD0 enable 31, vertical flip 18, horizontal mirror 17, UV invert 16, format [3:0]|
|0x580c, 0x5814, 0x5818, 0x5830|Output Y, C, packed strides, dimensions|
|0xf000, 0xf024, 0xf02c, 0xf20c|Local SMMU control, normal status, normal clear and normal table base|

The factory DEI node (0x82c8ec) configures multiple frames, statistics, DEI, translation and motion-compensated processing. The RGMV, BLKMV, BLKMT, DICNT, PRJH and PRJV history allocators and TNR MAD channels are distinct. The setters prove that motion-assisted processing is present. Bits alone do not define the history allocation, initialization, cadence changes or tuning payloads. The GK path therefore keeps these controls unavailable. There is no independently verified sharpness table. CV200's +0x210/+0x218 parameter pointer layout is different.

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

The Linux whole-stream path uses FQ 2+i and OQ i. Each free descriptor contains little-endian buffer address and capacity (8 bytes). Each output descriptor contains address, capacity/control, data length/control and a reserved word (16 bytes). Low 16 bits carry the two lengths. A block holds up to 256 packets of 188 bytes. The normal configuration allocates 16 buffers and a free queue one entry deeper. The output writer index is OQ word 5 [9:0]. Word 6 packs threshold, depth, almost-full threshold and FQ number. Word 7 is the descriptor address. Linux validates the physical buffer, capacity and whole packet count before passing packets to the DVB software demux. GK deliberately excludes CV200-specific CA firmware calls, PID-filter policy and legacy TS tuning.

The board tree has no confirmed tuner wiring. The disabled SoC node needs a board-specific input child, valid pin routing and a real signal before streaming can be tested.

## Resolved Multicipher capabilities, VPSS solo DMA channels, and accelerator census

### 1. Multicipher (`0xf9a00000`) complete non-secure capability matrix

- **SYMC (`0x400 + 0x80*chn`)** capability mask `0x1981ef1f` (`alg=[6:4]`, `mode=[3:1]`, `decrypt=[7]`, `width=[9:8]`, `klen=[11:10]`):
  - `alg=0` (DES): ECB(0), CBC(1), CFB(2), OFB(3)
  - `alg=1` (3DES/TDES): ECB(0), CBC(1), CFB(2), OFB(3)
  - `alg=2` (AES, `klen=0/1/2` for 128/192/256): ECB(0), CBC(1), CFB(2), OFB(3), CTR(4); no HW GCM/CCM/CTS
  - `alg=3` (SM4, `klen=0` 128-bit): ECB(0), CBC(1), CTR(4)
  - `alg=4` (SM1): disabled in silicon
- **HASH (`0x880`)** capability mask `0x3f` (`alg=[3:1]`, bit 5 clear, 16x32-bit state at `0x348`/`0x34c`):
  - `0` (`0x00`): SHA-1 (64 B block, 20 B digest)
  - `1` (`0x02`): SHA-224 (64 B block, 28 B digest)
  - `2` (`0x04`): SHA-256 (64 B block, 32 B digest)
  - `3` (`0x06`): SHA-384 (128 B block, 48 B digest)
  - `4` (`0x08`): SHA-512 (128 B block, 64 B digest)
  - `5` (`0x0a`): SM3 (64 B block, 32 B digest; IV `7380166f 4914b2b9 172442d7 da8a0600 a96f30bc 163138aa e38dee4d b0fb0e4e` in LE bus word order)
- **TrustZone SEC-world only**: RSA (`0xf9a30000`) and SM2 (`0xf9a38000`) are absent from the non-secure hardware table.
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
| RGMV | `11,12` (`0x53c0,53e0`) | `8` (`0x5960`) | 3 | `ALIGN64(ALIGN16(((w+33)>>6)<<3))` * `((h>>1)+5)/8` |
| PRJH | `13` (`0x5400`) | `9` (`0x5980`) | 3 | `(((w+33)>>6)<<8)` * `((h>>1)+5)/8` |
| PRJV | `14` (`0x5420`) | `10` (`0x59a0`) | 3 | `((w+33)&~63)` * `((h>>1)+5)/8` |

- **Hardware bounds**: MCNR requires `128 <= width <= 720` and `height <= 576` (SD only). MEDS 2x horizontal ME downscale activates when `!split && width > 960`.

## Exhaustive Silicon Parity Audit Additions (VDEC, VPSS, DMX, TRNG)

### VDEC (`gk-vdec`, `0xf8c30000`) S3 Suspend/Resume
- `gk-vdec` implements full system PM (`v4l2_m2m_suspend` / `v4l2_m2m_resume`, IRQ mask/disable across S3) and unconditionally re-initializes `CRG[0x78]`, VDH glue `0xf8c3a004[13:0] = 0x2aaa`, and VDEC SMMU registers on resume (guarding bitmask checks with `(val & 0x3fffU) != 0x2aaaU`).

### VPSS (`histb-vpss`, `0xf8cb0000`) Split-MCDI, Rotation & SMMU Faults
- **SMMU fault registers**: `0xf360` (read fault address), `0xf340` (write fault address), `0xf320` (fault status/ID), masked interrupt status `0xf028`, unmask `0xf020[3:0]`.
- **Reset verification & bus config**: after asserting and releasing `vpss` reset on resume, poll `VPSS_VERSION (0x0340)` for `0x4000` and configure MAC burst register `0x5000`.
- **4-node horizontal split MCDI (`> 960 px`, up to `1920x1080i`)**: stock splits widths above the `960 px` MCDI line-buffer limit into 4 chained hardware nodes (`640 / 512 / 512 / 640` with 64 px overlap, linked via `PNEXT +0x2fc`, `VHD0_CROP_EN`, and sequential 8-ring reference slicing).
- **2-node 90° / 270° rotation**: executes rotation across a 2-node chain matching stock VPSS HAL limits.

### Demux (`histb-dmx`) & Hardware TRNG (`histb-rng`)
- **Demux low-power & TS clock**: sets DVB TS clock enable `0x0a30[14]` and RAM auto clock-gating bits `0x0a38[0]` and `0xc158[15]`.
- **TRNG S3 resume & output validation**: restores TRNG hardware state on S3 resume, verifies `DRBG_ENABLE`, and retries up to 64 times if a sample word reads `0` or `0xffffffff`.
