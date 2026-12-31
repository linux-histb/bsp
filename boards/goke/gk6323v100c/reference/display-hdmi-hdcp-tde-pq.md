# GK6323V100C display and blitter register reference

**Scope.** This is a static reconstruction from two 32-bit ARM kernels and the CM311-5 parameter partitions. It distinguishes what the factory code accesses from what the Linux patches actually enable. No electrical output, encrypted HDMI link or DMA completion was observed during the initial static extraction; see [cm311-5-parity.md](cm311-5-parity.md) for subsequent on-board verification.

## Reading the evidence

Addresses prefixed with 0xf are physical. Other code addresses in this document are byte offsets in the decompressed kernel unless a register or partition is named. The stock kernel has 69,341 kallsyms records and a 0xa0008000 virtual base. The 802 kernel has 114,930 and a 0xc0008000 base. The decoder expanded the relative-offset and token tables and used the LLVM 18 ARM disassembler. Duplicate symbols may share a PC.

The table inventories offline reverse-engineering artifacts kept outside Git. Reproducing the factory accessor and coefficient comparisons requires the original analysis inputs. The published Linux drivers expose the implemented HDMI audio settings in `histb-hdmi-mv310-phy.c` and the scaler coefficients in `histb-vdp-zme.c`. The [MMIO census](mmio-100pct-census.md), [symbol counts and input digests](data/census.json) and [mapping crosswalk](data/ioremap-crosswalk.tsv) let readers check the reported totals and mappings against the tracked summaries.

| Offline file | Contents |
|---|---|
| hdmi-registers.tsv | 1,240 HDMI get/set accessors, 290 distinct physical addresses, both kernel PCs and field slices. All 1,240 pairs agreed after normalizing ARM immediates, shifts and field insertion order. |
| vdp-accesses.tsv | 1,272 register-access functions. 1,263 have matching offset sets. Nine need branch or indexing review. |
| phy-divider.tsv, acr.tsv | All 17 PHY settings and 180 audio N/CTS settings, identical between kernels. |
| engine-coefficients.tsv | Actual little-endian SDATE filter, DAC routing and gain, PHY, TDE filter and graphics BT.601 data. |
| gfx2d-formats.tsv | The three 56-word 802 format maps. The row number is a word index, not a Linux fourcc. |
| pq-registers.tsv, pq-coefficients.tsv, linux-zme-matches.tsv | Parameter records, matching firmware table spans and all 13 in-tree ZME arrays. |
| pq-curves.h | 17 named numerical tables in C, including four GK6323 tone curves and their segment settings. These are offline reference data. |
| input-sha256.txt | Input identifiers. p34.bin, p42.bin and p72.bin are slices beginning at the indicated MiB offset. |

A field marked 31:0 means the accessor reads or writes a whole word. It does not certify that every bit is writable. An offset followed by +index means the function adds a layer, channel or caller-supplied offset. The VDP extractor follows local constant additions and collects BFI slices across a function. It does not pair each field with a particular branch of a multi-register function. Reads and writes have separate PC lists. Treat the nine review rows, in particular the zero offsets in optimized 802 code, as extraction limits. The hand traces below take precedence. Never replay the entire TSV as a register script.

## Composite video

The VDP aperture is 0xf8cc0000 through 0xf8ccffff. CRG is 0xf8a22000. The two display names in the vendor API count differently from hardware. At 0x488308, disp_hal_get_ch_id computes CLZ(id) >> 5. Logical DISP1 becomes DHD0. At 0x4b8bb4 the stock driver explicitly replaces the channel-1 enable argument with zero. The same check appears at 802 offset 0x549468. DHD registers start at +0xc200 with a 0x200 channel stride. The implemented route uses **one timing generator and switched outputs**. The presence of the DHD1 mixer routine does not establish concurrent live outputs.

### Wiring, timing and clocks

On CM311-5 MV033V02 the p8 partition begins at 34 MiB. Each table
and record starts with a 32-byte name and a four-byte payload size.
In the original display tables at `0x54` and `0x910`, `BASE_KEY_CVBS0`
contains `(9, 0, 0)` and `(6, 0, 0)` respectively. The stock PDM
loader at `0x42c08c` and `pdm_get_disp_intf_param` at `0x42b708`
copy the HDMI and CVBS records into offsets 68 and 140. The loop at
`0x4cc694` skips type 9. For DISP1, `disp_get_drv_intf.part.2` maps
type 6 to interface 3 and pin 0 to DAC0 via the pin table at `0x976401`.
The dispatch table at `0x9728a4` selects `pf_disp_intf_cvbs0_reset`.
Replaying these routines with both original records produced no output
entry on DISP0 and HDMI0 plus CVBS0 on DISP1.

The MV033V02 board DTS connects VDP port 1 to the fitted AV jack.
The stock detection helpers `pf_set_dac_det_en` at `0x4859f8` and
`vdp_vdac_get_enable` at `0x5119d0` perform no peripheral reads.
An enabled DAC does not establish electrical continuity at the jack.

The 36-word records at stock offsets 0x16511bc and 0x165124c in g_disp_format_param give the following values. The format-name table at 0x986ee0 identifies 11 as PAL and 24 as NTSC. The last two field blanking intervals differ by one line.

| Field | PAL | NTSC M |
|---|---:|---:|
| Active width, horizontal back including sync, front | 720, 132, 12 | 720, 119, 19 |
| First field active, back including sync, front | 288, 22, 2 | 240, 18, 4 |
| Second field active, back including sync, front | 288, 23, 2 | 240, 19, 4 |
| H sync, V sync, mid-line phase | 63, 3, 300 | 62, 3, 310 |
| Total samples x lines | 864 x 625 | 858 x 525 |
| Sample frequency | 13.5 MHz | 13.5 MHz |
| Fields per second | 50 | 60000/1001 |

The PLL helper at 0x5108c4 and display clock switch at 0x510a84 use the common SD profile. CRG +0x28 and +0x2c are 0x12000000 and 0x1048 in the format table. REF=1, FB=72, POST1=2 and POST2=1 from the 24 MHz oscillator. HPLL/2 is 432 MHz. CRG +0x34c[28:24]=7 and +0xd8[19:18]=0 divide by 8 and 2. +0xd8[28] selects the SD divide by two. +0xd8[16] selects the HD source and [27] is clear. The reset acknowledgement and HPLL lock checks stay in the existing controller. The separate SD selector [12], divider [15:14] and gate [2] are not part of this DHD0 path.

| CRG offset | Field | Function |
|---|---|---|
| 0xd8 | 0, 4, 30 | VO bus, HD, configuration gates |
| 0xd8 | 3, 6 | SDATE, channel-0 DAC gates |
| 0xd8 | 20, 29 | VDAC source selector, VDP reset |
| 0x11c | 0 | DAC reference gate, set by vdp_vdac_set_clk at 0x489d00 |
| 0x34c | 14, 20, 29 | VDP core gate, clock route, divider reset |

### Register sequence

The stock entry pf_disp_intf_cvbs0_reset at 0x48a028 calls pf_add_vdac_to_venc at 0x489d30 and vdp_vdac_reset_fmt at 0x511b38. pf_reset_intf_fmt2 at 0x48a7b0 selects interface 3 and VENC 1. The DHD0 source clears VO_MUX[13]. vdp_disp_open_intf at 0x4b8dbc writes counts minus one except for the horizontal mid-line phase.

| VDP offset | Value or fields |
|---|---|
| 0xc004 | SDATE source bit 13, HDMI source bit 12 |
| 0xc200 | bit 0 update, 4 progressive, 27 progressive-to-interlaced conversion, 31 enable. Use native fields with 4 and 27 clear. |
| 0xc208/0xc20c | Top active [15:0] and back [31:16], then front [15:0] |
| 0xc210/0xc214 | Horizontal active and back, then front and unmodified phase |
| 0xc218/0xc21c | Bottom active and back, then front |
| 0xc220 | H pulse [15:0], V pulse [23:16] |
| 0xc228 | Existing DHD0 vertical threshold and vblank path |
| 0x5000/0x6800 | Clear G0 update-progressive bit 29 and GP0 update/read bits 29/30. Route graphics through the colour matrix. Only G0 is accepted on TV. |
| 0xd500/0xd504..0xd524 | Graphics RGB-to-YCbCr enable bit 0 and nine signed 15-bit Q13 coefficients. Multiply the following Q10 values by 8. |
| 0xd528/0xd52c..0xd540 | Scale 5 and six signed 11-bit offsets (0,0,0,64,512,512) |
| 0xd544/0xd548 | 10-bit clip bounds 0 and 1023 |
| 0xce00 | Start with 0x6a8452dc for PAL or 0x048450dc for NTSC. Clear [12:9] and [26], set [14] for PAL only. Final 0x6a8440dc or 0x008400dc. |
| 0xce04 | Chroma gain [31:29]=0 |
| 0xce54/0xce58 | Preserve other bits under mask 0x777777 and insert 0x653421. Write 0xba to +0xce58. |
| 0xcec8..0xceec | Ten filter words from g_u32a_sddate_src_coef, row zero |
| 0x104 | Four 4-bit routing fields. g_vdac_link[1*11+1]=0 routes SDATE to DAC0. |
| 0x120 | Low half 8, control group [22:16]. Enable reference with bit 22. Power-down uses bit 21. |
| 0x130..0x13c | Rotated VDAC enable/gain map (`dac 0..3 -> 0x134, 0x138, 0x13c, 0x130`), bit 31 enable. Only DAC0 (`0x134`) is driven. |
| 0x150 | Drive mode low half 0x4100 |

The BT.601 coefficients are (264,516,100), (-152,-298,450), (450,-377,-73), from 0x95ac48. See pq_hal_set_gfx_gdm_csc at 0x4673f8. The filter words at 0x1652cbc and 802 0x1658940 are 000007f9 0000020e 000007f9 079f0014 014d014d 0014079f 00000001 80808181 00808080 00000113. vdp_date_set_src_coef.part.0 at 0x50dd78 writes all ten.

**Gain varies by image.** Stock vdp_set_vdac_gain at 0x5112a8 uses 0x80000070 for channel 0. The 802 code at 0x5a071c uses 0x80000380. Its g_vdac_gain table at 0xf79494 starts with 0x80000380 and 0x80000370. The patch uses stock 0x70, enabling bit 31 after the scanout latch. Field order, colour routing and electrical levels need physical confirmation.

### Sliced VBI output

A routed composite endpoint and reachable V4L2 core enable a sliced
output device. DRM selects the standard. The connector reports unknown
plug status so connected HDMI takes precedence on the shared CRTC.
The [SDATE registers](wol-pmoc-vbi-hdcp14-ddr-atlas.md#4-vdp-sdate-cvbs-vbi--teletext--closed-caption--wss-0xf8ccce000xf8ccce88)
accept PAL Teletext B on lines 7–22 in each field, WSS on line 23 in the
first field and NTSC-M captions on line 21 in both fields. A 42-byte
teletext payload occupies eleven 16-byte beats. The final DMA address
points to the start of the last packet.

A temporary connector with the external DAC held off exercised the
digital path. The 13.5 MHz timing generator produced 40.0 ms PAL and
33.37 ms NTSC frame intervals. The teletext ready bit cleared for
32, two and one packet. Eight consecutive writes retained the last WSS.
Caption line enables cleared on the following blank. HDMI recovered
at 3840×2160p60.

A separate MV033V02 trial enabled the actual DAC with the same driver
sequence as the board DTS. For both standards the DAC control read
`0x00400008`, link `0`, drive `0x4100` and DAC0 `0x80000070`.
Twelve frame intervals took 479,992 µs in PAL and 400,393 µs in
NTSC-M. Both shutdowns restored `0x00200008` and `0x70` before
clock removal. Read SDATE registers only with the TV clocks active.
Physical PAL and NTSC signals still need a capture device.

## HDMI transmitter

The DRM bridge chain determines 4:2:0 eligibility. Both the CV200
bridge in `histb-hdmi-drv.c` and the GK6323 branch of
`histb-hdmi-mv310-drv.c` set `ycbcr_420_allowed`. Plain MV310 advertises
only RGB at 8 bpc. `drm_bridge_connector.c` no longer overrides the chain's
decision when a bridge exposes a color-format property. The HDMI state
helper checks the mode and sink before selecting 4:2:0, including the
8 bpc fallback. TMDS character rates above 340 MHz require both SCDC
and scrambling support.

Use offset 0xf8ce0000 for the transmitter and 0xf8d30000 for its PHY. Registers are word-addressed in bytes, not the CV200 indexed TPI layout. The offline `hdmi-registers.tsv` records the full matched accessor set. Group bases come from the corresponding regs_init functions.

| Physical base | Accessor group | Paired accessors |
|---|---|---:|
| 0xf8ce0000 | TX control, reset, DDC, interrupt | 162 |
| 0xf8ce0800 | Video processing | 134 |
| 0xf8ce1000 | Audio input and clock regeneration | 111 |
| 0xf8ce1800 | Packet engine | 239 |
| 0xf8ce2000 | HDCP core | 101 |
| 0xf8ce4000 | Always-on, HPD | 60 |
| 0xf8ce4800 | CEC | 89 |
| 0xf8cfc000 | MCU status and control | 121 |
| 0xf8d30000 | DPHY and analogue PHY | 89 |
| 0xf8a22000, 0xf8000048, 0xf8000210 | CRG and two separately mapped system control windows | 134 |

### HDR, colour and packet RAM

The switch at stock 0x5b14c8 dispatches type 0x87 to 0x5b1824, calling hdmi_reg_gen_pkt_header_hb_set at 0x59f098. The enable comparison at 0x5b1318 takes the branch to 0x5b13c4. This is the generic slot, distinct from GEN3. The 802 entry points are 0x7b1900 and 0x7b171c.

| Frame | Header | Control |
|---|---:|---:|
| AVI | 0x1818 | 0x19a4 |
| Audio | 0x183c | 0x19ac |
| SPD | 0x1860 | 0x19a8 |
| Dynamic Range and Mastering | 0x18a8 | 0x19b4 |
| Vendor | 0x1980 | 0x19d0 |

Stop transmission before writing RAM. Header low to high bytes are HB0, HB1, HB2. Each group of seven payload bytes uses a low 32-bit word and a high 24-bit word. For group i=0..3 these start at header+4+8*i and header+8+8*i. PB0 is the checksum. Type 0x87 uses HB1=1, HB2=26, zero fill in the last spare byte, and control bits 0 enable and 1 repeat. Metadata changes require an enable cycle. Packet shutdown clears 0x19a4..0x19d0 including the HDR slot.

The bridge checks blob length, metadata type 0, EDID EOTF and static descriptor support, BT.2020 CTA colorimetry (cached into `sink_bt2020_rgb`/`sink_bt2020_ycc` during bridge EDID reads and cleared on disconnect/release/detach), chromaticity and luminance bounds. PQ uses EOTF 2, HLG uses 3. Under `color_format = AUTO` with `HDR_OUTPUT_METADATA` and `colorspace = BT2020_YCC`, `drm_hdmi_state_helper.c:hdmi_compute_hdr_ycc_config()` promotes directly to `>=10`-bit YCbCr inside `drm_atomic_helper_connector_hdmi_check()` (`>340 MHz`: `YUV420 -> YUV422`; `<=340 MHz`: `YUV444 -> YUV422 -> YUV420`, enforcing CTA-861-F VIC 1 8-bpc rules and per-bpc SCDC scrambling checks, matching factory `hdmi_color_and_bit_strategy @ 0x5cf234` while avoiding spurious `crtc_state->mode_changed` on zero-modeset `WBC_DHD0` / `ALLOW_MODESET=0` commits). AVI uses extended colorimetry BT.2020 and the selected RGB or YCC format. On GK6323, `histb-vdp-hdr.c` programs the full VHDR (`0xb000..0xb748`) and GHDR (`0xd000..0xd548`) degamma/gamut/tone-mapping/gamma/dither pipelines (CHN09/10/14/15 DMA LUTs) for SDR, HDR10 (PQ) and HLG output. VHDR can convert HDR video to SDR or between PQ and HLG. Only GHDR converts SDR to HDR. HDR output rejects visible V1 and SDR video on V0. An opaque `XRGB8888` G0 plane alone can carry pre-encoded PQ or HLG directly.

| TX offset | Fields |
|---|---|
| 0x08ec | Dither mode [2:1], rounding bypass [0]. Digital RGB8 keeps the prior setting 4. Deep colour or 4:2:2 uses bypass 7. |
| 0x0934 | CSC enable 0, saturation 3, CSC mode [11:4]. Each four-bit input/output half describes RGB, range and matrix. 709=0, 601=1, 2020 NCL=2. |
| 0x0980 | Horizontal enable/filter 0/1, vertical enable/bypass 2/3 |
| 0x098c | 420 demux 0 and pixel divider 10 |
| 0x09a8 | Y, Cb, Cr selectors [2:0], [5:3], [8:6]. 422 uses `0xe3` (`3,4,3`). RGB, YCbCr 4:4:4 and YCbCr 4:2:0 use `0x88` (`0,1,2`), paired with VDP `INTF_HDMI_CTRL (0xc600)` `BIT(6)=0` for RGB input (matching `stock` `vdp_disp_set_intf_rgb_mode_en @ 0x4b9a34` and `hal_hdmi_ctrl_videopath_set @ 0x5b0ca8`). |
| 0x1800 | TMDS packing [1:0] = 0,1,2 for 24,30,36 bits per pixel. Preserve FIFO clock checks on bits 2 and 4. |
| 0x1a08 | HDMI mixer, deep-colour packet bit 1 |
| 0x1a60 | Encoder scrambling and high clock ratio [1:0]. Match SCDC 0x20 at sink address 0x54. |

In ctrl_video_dither_set at 0x5b0028, output depth drives the packer at 0x5b00d0 and the DC packet switch at 0x5b00d8. hal_hdmi_ctrl_videopath_set at 0x5b0ca8 sets the CSC and filters. For RGB or 444 use the full pixel clock. For 420 use half, as hdmi_attr_to_video_cfg does at 0x5cdba0. For 4:2:2 the multiplexer carries two 12-bit slots per pixel. GK6323 and CV200 use 24-bit TMDS packing at the pixel clock with deep-color signaling disabled, preserving the selected 8, 10 or 12 bpc in the video path.

### Clock generation and PHY

The 17 records at 0x16594b4, 802 0x166db40 are nine little-endian words each. phy_div_cfg_get at 0x5bdcb8 searches by sample clock in kHz and depth enum. hal_hdmi_phy_tmds_set at 0x5bede0 (802 0x7be7c0) uses record offsets +16/+20 for SSC/TMDS divisors, +24 feedback, +28 ratio and +32 divider select. drv_hdmi_prod_crg_div_set writes divisor minus one to CRG +0x10c[13:10] and +0x110[8:6]. The 10-bit and 12-bit ratio transitions in the table occur after 272000 and 227000 kHz respectively. The patch uses the actual negotiated 340 MHz character-rate limit and bounds the transport to 594 MHz. Rows above 340 MHz sample rate at deep colour are recorded but the driver does not select those full-rate configurations. 4K 50/60 deep colour can use a sink-supported 420 mode or packed 422.

| PHY offset | Detail |
|---|---|
| 0x10 | Soft reset before settling |
| 0x50/0x54 | Clock pattern 0x1f in [18:9] with low 0x01f07c1f, or 0 and 0xfffff for high ratio |
| 0x64 | Divider select [22:21] = 3,2,1,0 in sample bands up to 50,100,200 and above 200 MHz. Lower fields power lanes. |
| 0x68/0x6c/0x74/0x78 | Main drive, pre-emphasis, capacitance and termination. Existing GK6323 drive strengths use the negotiated character rate. |
| 0x8c/0x90 | PLL and test. For 36-bit output enable [19] and use 0x30000 in test [19:0]. |
| 0x98 | Clock comparator bit 20. Software waits up to 100 ms. |
| 0xb0/0xb8 | Feedback [23:0] = 0x640000 or 0x5a0000, load bit 24, SSC mode 27. For 36-bit mode pulse load 0,1,0. Step/span remains zero. |

### Audio

GK6323 receives the internal AIAO S/PDIF carrier. Stock 0x5b206c selects S/PDIF and 0x5b220c looks up N. TX +0x1000 has stream enable bit 0, audio mute bit 1, layout bit 2, S/PDIF bit 8 and FIFO channel indices [19:12]. +0x1018[11:8] masks HBR FIFOs. +0x1040[0] requests ACR, [1] selects software CTS and [2] selects generation. +0x1048[19:0] is N. +0x104c holds software CTS (`CTS_SW`), and +0x1050[19:0] reports hardware-measured CTS (`CTS_HW`). During `prepare`, the driver writes `CTS_SW` to +0x104c and holds software CTS (+0x1040 `BIT(0)|BIT(1)|BIT(2)`) with `aud_mute_en` (`+0x1000 BIT(1)`) asserted. Pulse +0x10[8:6] after programming N. Audio InfoFrame layout is stereo and the sink ELD must allow the content coding, rate and channels.

On `SNDRV_PCM_TRIGGER_START`, `audio_unmute_work` switches +0x1040 to hardware
CTS tracking (`BIT(0)|BIT(2)`). It polls up to 20 times, sleeping 1.0–1.2 ms
before each read. It stops early when a nonzero `CTS_HW` is within
30 counts of `CTS_SW`. With `CTS_SW = 0`, two consecutive nonzero
hardware samples must agree within 30 counts.
If TX remains active, the worker clears `aud_mute_en` even after all 20
polls, matching stock `hal_hdmi_ctrl_audio_mute_set @ 0x5b1e60..0x5b1e90`.
On CM311-5 with Linux `ccb9fabf5cb0`, a forced 4,096-count mismatch kept
mute asserted at 18 ms. The measured unmute times were 28.233 ms with
the mismatch and 1.255 ms after restoring the matching value.

The 180 factory records at 0x1654120 and 802 0x166895c contain rate in Hz, TMDS in kHz, N and CTS. The factory match window is +/-20 kHz, with a zero-frequency fallback. The seven AIAO frequencies are 32, 44.1, 48, 88.2, 96, 176.4 and 192 kHz. For 176400 Hz at 594000 kHz both images give N=27632, CTS=990000. Their fixed pair gives 129525 Hz by Fs=TMDS*N/(128*CTS). Do not infer that this is a valid fixed CTS. Confirm automatic tracking with a receiver. The two-channel 16-bit burst rules cover AC-3, DTS and E-AC-3. E-AC-3 uses four times the content rate. Eight-channel HBR is unavailable on this S/PDIF path.

### HDCP boundary

The stock kernel maps 0xf8ce2000 in hdmi_tx_hdcp_regs_init at 0x5a2a50. The command and status interface is visible in normal-world code. This evidence does **not** prove that EL3 gates the whole block or that the board has a provisioned usable transmitter key.

| Physical address | Observed interface |
|---|---|
| 0xf8ce0010 | TX 1.x and 2.x reset request bits 4 and 9 |
| 0xf8ce2000 | 1.x slot load bit 0, command [5:1], command-valid 6, completion 7 and BIST error bits 8..10 |
| 0xf8ce201c/0xf8ce2020 | Separate secure and normal encryption controls, bit 0 |
| 0xf8ce2080/0xf8ce208c | Automatic checks and 1.x FSM status [3:0] |
| 0xf8ce20b4 | 2.x encryption state bit 0 |
| 0xf8cf0000/0xf8cf0004 | First program words checked by the 2.x MCU loader at 0x5b77d8 and 0x5b77fc |
| 0xf8cf8000 | MCU data mapping in hal_hdmi_hdcp22_init at 0x5b7280 |
| 0xf8cfc000 | MCU register mapping in hdmi_mcu_cpu_regs_init at 0x5bab08 |
| 0xf8cfc054/0xf8cfc0f0..0xf8cfc0fc | Start/stop bits 0/1 and four authentication status bytes |

The DTS maps the HDMI core `[0xf8ce0000,0xf8cf0000)` together with the GK6323 HDCP 2.2 MCU windows (`pram` `0xf8cf0000`, `dram` `0xf8cf8000`, `mcu-cpu` `0xf8cfc000`). The CV200 CRA/TPI block layout is different. `hal_hdmi_hdcp14_mach_enable` calls `hal_hdmi_hdcp14_load_key` at `0x5b6808`, which requests the hardware slot and checks completion and BIST. The cipher driver has a separate `drv_cipher_load_hdcp_key` function at `0x58fa28` and OTP exposes a root-lock status handler at `0x593250`. On CM311-5 MV033V02 (`CA:0, TEE:0`, factory `p17 trustedcore` is 20 MiB of `0x00` and factory `p6 securestore` is empty), the [controller self-test](wol-pmoc-vbi-hdcp14-ddr-atlas.md) completed with a BIST error. The factory inventory contains no usable 1.4 provision. The separate 1.4 block is unavailable on this unit. `histb-hdmi-mv310-drv.c` and `histb-hdmi-mv310-hdcp.c` expose the standard DRM `Content Protection` and `HDCP Content Type` connector properties and load the SoC-generic HDCP 2.2 8051 MCU microcode `goke/gk6323-hdcp22-mcu-8051.bin` (tracked in-tree at `boards/goke/gk6323v100c/firmware/gk6323-hdcp22-mcu-8051.bin`, `17,668` B, SHA-256 `529de43b7779c81a97abe23954fa84ef8b0a3713be99d9fc73705382625f9157`, and installed automatically by `rootfs/assemble_p5.py`) plus optional user-supplied `display_hdcp_srm.bin` via `request_firmware()` (live-verified at 4K60 on an HDCP 2.2 projector; see `#47`). Only per-unit `MAC`/`SERIAL` identities and full factory partition backups stay outside Git.

## TDE and GFX2D

The stock drv_tde_module_init_k at 0x545968 supplies **0xf8c10000**. tde_hal_init at 0x54b53c maps 0x40a4 bytes and the graphics SMMU at 0xf8c1f000. In 802 the GFX2D_HAL_HWC_GetBaseAddr function at 0x8c1328 returns 0xf8c10000. GetIsrNum at 0x8c1320 returns GIC interrupt 123, equivalent to SPI 91. Both labels occupy the same interrupt in stock.dts. The Linux device reserves the complete 64 KiB block once.

The stock vendor filesystem reports an EXT2 directory corruption for /lib/modules. The intact 802 image has userspace /lib/libgk_gfx2d.so (gk_gfx2d_compose at Thumb offset 0xa7c) and /lib/libgk_msp.so (TDE quick copy/fill/resize, HDMI API). They target /dev/gk_gfx2d, /dev/gk_tde and /dev/gk_hdmi. The register implementation is built into the kernels. The 802 GFX2D HWC path at 0x8bb190 also programs CRG, SMMU and the list interface. Its list setup value is `0x0300647f`, distinct from stock TDE `0x03006466`. Unified `gk-tde-{core,2d,hwc,v4l2}.c` dynamically arbitrates the single `0xf8c10000` engine under `hw_lock`, writing `TDE_LIST_CTRL (0x514) = 0x03006466` for regular TDE/`GK2D` jobs (`done = TDE_INT_DONE` `BIT(0)`) and `0x0300647f` for GFX2D/HWC (`GKCP`/`GKCM`/`GKPL` v1–v5) jobs (`done = TDE_INT_LIST_DONE` `BIT(3)`).

### Engine and memory lifecycle

| Location | Observed operation |
|---|---|
| CRG +0x330, +0x94 | SMMU then core gate bit 0 (`CRG+0x330[0]`, `+0x94[0]`); reset requests bit 4 (`+0x94[4]`, `+0x330[4]`). Stock `tde_hal_set_clock(1)` (`0x54b0dc`) enables/resets both core and SMMU before each idle batch, whereas `tde_hal_set_clock(0)` (`0x54b334..0x54b4e4`) asserts only core reset `0x94[4]` and gates only core clock `0x94[0]` (leaving SMMU `0x330` untouched). On 500 ms autosuspend or S3, Linux gates both clocks only after both resets and a confirmed stop. Runtime resume enables clocks. The next submission runs `tde_hw_init()` if needed. |
| CRG +0x174 | Reset acknowledgement bit 5. Stock waits at 0x54b1f8..0x54b20c then releases core and SMMU. |
| TDE +0x4000 | Busy bit 0. Stock `tde_hal_ctl_is_idle_safely` (`0x54ae9c`) polls 10 consecutive idle reads before starting a new batch; unified `gk-tde-{core,2d,hwc,v4l2}.c` checks `TDE_BUSY` after completion IRQ and hard-resets if still busy. |
| TDE +0x4fc | First command address, cleared then set before launch |
| TDE +0x500 | Start, write 1 after publishing the list |
| TDE +0x504/+0x508 | Status and acknowledge. Unified `gk-tde-{core,2d,hwc,v4l2}.c` clears `0xf`: bit 0 node complete (`TDE_INT_DONE`), bit 1 timeout, bit 2 error, bit 3 HWC list complete (`TDE_INT_LIST_DONE`). |
| TDE +0x514/+0x600 | Per-submission list configuration (`0x03006466` regular TDE/`GK2D` vs `0x0300647f` GFX2D/HWC) and bus configuration `0x66` |
| SMMU +0 | Bit 0 bypass and bit 3 translation configuration |
| SMMU +0x18/+0x28 | Secure and non-secure status in tde_hal_ctl_int_status. Error bits 2 read and 3 write. |
| SMMU +0x208/+0x20c | Two page-table base fields [30:0] |
| SMMU +0x304/+0x308 | Error-buffer addresses [30:0] |
| SMMU +0x330..0x360 | Four fault-address registers, 0x10 spacing |

The stock driver initializes a shared media translation table, arbitrates cross-driver access via exported `drv_tde_{lock,unlock,get,set}_working_flag` (`g_tde_export_func[19..22] @ 0x1653810..0x165381c`, spinlock `g_working_flag_lock`), registers SPI 91 (`IRQF_SHARED`, pinned to CPU 1 via `drv_sys_set_irq_affinity`), waits up to `20000` jiffies (`20 s` in `tde_list_wait_for_done @ 0x547f70`), performs per-batch `tde_hal_set_clock(1)/(0)` core gating, and executes reset/reinit inside hard-IRQ `tde_osr_isr` (`0x545770`) on timeout/error. Linux uses hardware bypass (`+0xf000 = 0x1`, `+0xf020/+0xf02c = 0xf`) and checks the full contiguous 32-bit DMA range below 2 GiB with `check_add_overflow()`.

In `gk-tde-core.c`, `tde_hw_get()` gets a runtime PM reference before
locking `hw_lock`. Both runtime callbacks take the same mutex. The
submitter initializes the engine as needed, then uses `IRQF_NO_AUTOEN`
with per-job IRQ gating. Each pass has a 500 ms IRQ timeout followed on
completion by a 100 ms BUSY poll and a final error check. Reset runs in
process context. `tde_hw_put()` unlocks before the autosuspend put.
If reset fails during suspend, the driver returns `-EBUSY` with clocks
enabled so a later submission can retry.

The driver owns command and filter storage. Direct DMA jobs pin both VB2
buffers before taking `hw_lock`. The MMAP path pre-exports a `dma_buf`
under `q->lock` in `.buf_init`. Each import needs a second attachment
and mapping at the same DMA address as VB2. `tde_hw_dma_busy()` covers
both `TDE_HW_DMA_RUNNING` and `TDE_HW_DMA_STUCK`. After an unconfirmed
stop the pins stay in quarantine until reset confirms idle. See the
[shared engine sequence](indexed-png.md#shared-engine-scheduling-and-dma-plan)
and [media lifetime rules](media-vdec-vpss-dmx-crypto.md#linux-media-memory-and-device-lifetime).

The baseline CM311-5 run verified SMMU bypass and the CRG `0x174[5]` reset acknowledgement across 600+ mixed concurrent TDE/HWC jobs and S3 suspend/resume. The Linux `771fd7ba` run added 400 mixed submissions from four threads, five mid-job terminations and runtime PM checks. See [the board ledger](cm311-5-parity.md) `#43`.

### Command image

tde_hal_init_node at 0x54b97c allocates 1304 bytes. The stock allocator keeps 16 software bytes ahead of the hardware image. The first DMA address points at the image itself. tde_osi_set_node_finish at 0x55398c records a 1276-byte body (`0x508` bytes for `HWC_NODE_S`). At +0x4fc a next-node pointer is followed in legacy stock software structs by two `u64Update` words (`0xffffffff, 0x3ff`), which GK6323V100C list hardware ignores (`tde_hal_node_execute @ 0x54bc1c` ignores `r2/r3`, and `gk-tde-{core,2d,hwc,v4l2}.c` packs chained nodes at fixed 16-byte-aligned `TDE_NODE_SIZE = 0x510` = 1,296-byte stride). Use a zero terminator at `+0x4fc` for single jobs. Stock submission at 0x54bc1c agrees with the 802 TDE path at 0x5dc26c.

| Node offset | Contents |
|---|---|
| 0x000, 0x040, 0x1c0 | SRC1, SRC2 and destination. Enable bit 31. Each has a +0x04 bus address, +0x0c byte stride and +0x14 packed width minus one and height minus one. |
| Surface +0 | Format [5:0], component order [10:6], active-low alpha-range flag 18 (`0` = `0..255`, `1` = `0..128`; cleared to `0` by `tde_hal_set_src2`), scan direction bits 19/20. Destination bypass bits 27/28. |
| 0x000, 0x018 | SRC1 direct copy control 0xa0000000, fill control 0xe0000000 plus replicated solid colour at 0x018. |
| 0x048, 0x050, 0x05c | SRC2 auxiliary address, auxiliary stride and alpha expansion values |
| 0x1d8 | Destination alpha threshold, stock default 0xff |
| 0x1fc | Initial 0xffff0000. SRC1 bypass bit 0 and SRC2 bits 2/3. |
| 0x230..0x250 | Input conversion. Enable bit 31. Three signed 11-bit input and output DCs paired per word, then nine signed 15-bit coefficients in 16-bit lanes. |
| 0x280, 0x288 | Horizontal step [23:0] in Q20, upper control bits, and horizontal phase |
| 0x28c, 0x290 | Vertical controls including format [22:19], step [15:0] in Q12 |
| 0x298, 0x29c | Output and input sizes, each dimension minus one |
| 0x2a8/0x2ac | Horizontal pre-decimation enable and factor minus one in bits 7..4, then the post-decimation width minus one. `0x60` uses original source pixels. Vertical row selection multiplies the luma and chroma pitches. |
| 0x2b0, 0x2b4..0x2d4 | CSC selection and second matrix. See stock 0x54eee8..0x54f008. |
| 0x300 | ALU control. SRC2 alone 0x82200000, dual-source blend 0x82600000. |
| 0x320, 0x328 | Background and foreground blend factors [7:4], flags [2:0], foreground global alpha at byte 0x329 |
| 0x490/0x498, 0x494/0x49c | Horizontal and vertical filter DMA address pairs |
| 0x4f8 | Command interrupt enables: regular TDE/`GK2D` writes `0x06` (`TIMEOUT\|ERROR`) on intermediate chained slices and `0x07` (`DONE\|TIMEOUT\|ERROR`) on the final slice; HWC writes `0x0e` (`LIST_DONE\|TIMEOUT\|ERROR`, bit 3 set). |
| 0x4fc | Next descriptor pointer |

Relevant stock PCs are 0x54bd88 for SRC1, 0x54bf40 for SRC2, 0x54c1f0 for target, 0x54c4d4 for the operation switch, 0x54cee8 for global alpha, 0x54d374 for blend, 0x54e100 for resize and 0x54ec2c for CSC. In factory `g_en_tde_common_drv_color_fmt` (and verified on live GK6323V100C silicon), hardware colour formats are: 0=ARGB8888, 2=ARGB4444, 3=ARGB1555, 4=ARGB8565, 5=RGB888, 6=RGB444, 7=RGB555, and 8=RGB565. While stock `tde_hal_node_set_tqt` (`0x54c1f0`) target format `12` with `order = 23` writes vendor `AYCbCr8888` (`[Y, U, A, V]`), unified `gk-tde-{core,2d,hwc,v4l2}.c` (`tde_surface`) maps `V4L2_PIX_FMT_VUYA32` (`[V, U, Y, A]`) using 32-bit `dst_fmt = 0` with `argb_order = 0`.

The RGB to limited Rec.709 matrix is (188,629,63), (-103,-347,450), (450,-409,-41), with DC (512,512,64) in register order. The second matrix case has (1024,0,1436), (1024,-352,-732), (1024,1816,0) and input DC (-512,-512,0). An XBGR32 capture invokes a separate fill then a source-over command with factors 5 and 4.

Stock 0x54b6c8..0x54b768 copies seven 204-byte horizontal and seven 136-byte vertical banks into 256-byte slots. The separate deflicker banks have 136 bytes each. The scaler uses floor(input * 2^20 / output) horizontally and floor(input * 2^12 / output) vertically. The horizontal coefficient breakpoints include unity, 0x155555, 0x200000, 0x307c1f and 0x400000. All three 7-bank regular TDE tables (`tde_horizontal[7][51]`, `tde_vertical[7][34]`, and `tde_deflicker[7][34]`) are compiled directly in `gk-tde-coeff.h` and loaded into coherent DMA memory (`3 * TDE_COEFF_SIZE`) at `gk-tde-{core,2d,hwc,v4l2}.c` probe, while HWC `GKPL` v3/v4 YUV scaling uses the separate Ref802 7-bank tables (`gk_tde_hwc_horizontal[7][52]` and `gk_tde_hwc_vertical[7][36]`) in `gk-tde-hwc-yuv-coeff.h`.

### SRC2 formats, filters and repeated patterns

The retail `tde_osr_pattern_fill` path at `0x545d28` reaches
`tde_hal_pattern_fill` at `0x55efe0`. Operations 9 and 10 set
`SRC2[30:29]=2` for a repeated source with or without a background.
The maximum pattern width is 256 pixels. The driver validates the
entire packet surface and limits the fetched area to the destination
before starting hardware. A larger initial fetch stalled in a board trial.
With `diag_hwc=1`, GK2D v1 operation 10 fills a rectangle and flag bit 5
selects repetition for blend, ROP, key and colorize. The original ten
operations keep their numbers. The factory bitmap-mask entry points
log an error and return failure without submitting a node.

Both RGB queues accept 12 layouts. They include RGB444, RGB555, RGB565,
both RGB888 byte orders, ARGB4444, ARGB1555, ARGB8565 and four 32-bit
channel orders. The source selector at `0x54c1b4..0x54c1c4` uses bits
10..6 for hardware codes 0 through 8. Direct input preserves the
negotiated width and padded DMA pitch. The seven-layer stack retains
its fixed four bytes per pixel. Reduced source components expand by
left alignment. A maximum four-bit alpha expands to 255. The UAPI
header `include/uapi/linux/histb-tde.h` defines the GK86 layout and
per-file controls. `OUTALPHA[7:0]` at `0x1d8` is an inclusive threshold
for one-bit alpha. The default is 128. Hardware rounds reduced RGB
values with saturation and uses the upper nibble for four-bit alpha.

The retail MB table maps entries 38 through 45 to codes 0x30, 0x31,
0x32, four copies of 0x33 and 0x34. Tests distinguished luma-only
0x30 from 4:4:4 code 0x34 using non-neutral Cb and Cr. Both 4:2:2V
and 4:4:4 store two chroma bytes per luma column. Bit 11 exchanges
CrCb and CbCr on semiplanar input.

| SRC2 | GK2D op 8 layout | Direct V4L2 input |
| --- | --- | --- |
| 0x20..0x25 | VYUY, UYVY, YVYU, YUYV, YYUV, VUYY | First five packed orders |
| 0x30 | Luma only | GREY |
| 0x31 | 4:2:2 horizontal | NV61, NV16 |
| 0x32 | 4:2:2 vertical | GK4V, CrCb |
| 0x33 | 4:2:0 | NV21, NV12 |
| 0x34 | 4:4:4 | NV42, NV24 |

At `0x54e3f8` and `0x54e490` the factory chooses a column interval and
a row step for reductions of 16:1 or more. Replaying 32:1, 64:1 and
128:1 produced a zero horizontal step. The replacement selects the
smallest power of two that keeps the post-decimation dimension below
16 times the output. Both pitches must fit 16 bits after stepping.
The maximum reduction is 255:1. For RGB, independent silicon tests
mapped colour to H[25]/V[23] and alpha to H[26]/V[24]. Both are on
by default. The HWC packet path keeps its own coefficient tables.

`tde_mb_blit` at `0x55a4e0..0x55a51c` allows a dimension over 4096
only at 1:1. The direct queue handles up to 8192 per axis by projecting
overlapping tiles with a 16-pixel filter margin onto the existing
256-column list nodes. The hardware clip excludes duplicate borders.
The packet path keeps the 4096 limit. See the [board results](cm311-5-parity.md#312-graphics-and-image-scheduling).

## Picture quality partitions and tables

p9 is the 8 MiB slice at 42 MiB. Its first 0x2aae0 bytes are the PQ object, followed by zeros. The first word is 0x41410, exactly the sum of bytes from 0x564 through 0x2aadf inclusive. The loop uses pre-increment at stock offset 0x4316e8. Header fields include the length at +4, version 1.0.2.0 at +8, maker goke at +0x28, GK6323V100C at +0x48 and date 2021-07-14 at +0x448. p13 is the 20 MiB slice at 72 MiB and is all zero in this dump.

pq_table_init_pqtable at 0x43c484 locates 2,560 physical records at 0x1eae0 and 512 software records at 0x28ae0. Each 16-byte record is little-endian address u32, low bit u8, high bit u8, source selector u8, output selector u8, algorithm u32 and value u32. The first zero address plus zero bit pair terminates the list. Source and output zero act as wildcards. The address is a module-relative parameter and can target VPSS or VDP. Never assume it is a physical MMIO address.

* The 1,174 physical records include DEI 332, TNR 248, sharpness 172, deblocking 111, DM 87, LCACM 47, SNR 45, FMD 40, ACC 38, LCHDR 30 and ART DS 24.
* The 42 software records include six CSC defaults at 0xfffe0201..203 and 0xfffe1111..1113. Their values are 50,50,50 and 1,1,1. They are not complete CSC matrices. Algorithm IDs 4 and 14 are left numeric.
* No physical list entries identify CSC 11, ZME 12, graphics CSC 16, graphics ZME 17, HDR 18 or graphics HDR 19. LCHDR is a distinct module numbered 23. Its 30 physical words and three software entries appear in the offline `pq-registers.tsv`.
* Every one of the 13 signed arrays in histb-vdp-zme.c occurs byte-for-byte in both kernels. None occurs verbatim in p9. The two 4-tap chroma arrays are found in stock at 0x956d04 and 0x164754c. Additional factory banks exist outside this Linux selection.
* Among the 298 named comparison spans in the offline `pq-coefficients.tsv`, all have an identical sequence in 802. This is a selected set of numeric spans, not a proof of full symbol-size discovery. A match can be inside a larger table. The 13 p9 matches include eight all-zero DC records and four names sharing the same constant 256 sequence. Those repetitions cannot identify the active algorithm.
* The discriminating p9 match is a 32-word graphics SDR-to-HDR1500 tone curve at 0x1e874, identical to stock 0x95b69c. The adjacent 32 words at 0x1e8f4 are all 256. The four specific GK6323 tables at 0x164d084, 0x164d184, 0x164d284 and 0x164d384 implement HLG-to-PQ, HLG-to-SDR, PQ-to-PQ and PQ-to-SDR mappings. The segments start at 0x164cfc4. None of those four 256-byte curves occurs verbatim in p9.
* `histb-vdp-hdr.c` implements the GK6323 VHDR (`0xb000..0xb748`, CHN09/10 DMA LUTs) and GHDR (`0xd000..0xd548`, CHN14/15 DMA LUTs) degamma/gamut/tone-mapping/gamma/dither pipelines alongside the CV200 pass-through path, pairing each transfer curve with its matching segment layout, scale, and gamut matrix.

## Resolved VDP PQ / VHDR / GHDR and HDCP 2.2 MCU protocol

### 1. Resolution of all 9 VDP review rows and additional offsets

| Function | Exact VDP (`0xf8ccxxxx`) offsets & bitfields |
|---|---|
| `vdp_disp_set_clip_coef` | DHD (`intf==0`): `0xc608/0xc60c + ch*0x200`; DATE (`intf==3`): `0xca10/0xca14 + ch*0x200` |
| `vdp_disp_set_vt_thd` / `mode` | `thd 1/2`: `0xc228`, `3/4`: `0xc224`, `5/6`: `0xc2e8` (`+ ch*0x200`); values `[12:0]`/`[28:16]`, mode bits `15`/`31` |
| `vdp_set_vdac_gain` / `enable` | `id 0..3` -> `0x134, 0x138, 0x13c, 0x130` (bit 31 enable) |
| `vdp_vid_get_layer_enable_flag` | `0x2000 + (layer << 12)` bit 31 |
| `vdp_vid_set_zme_coef_addr` | H: `0x0e04` / `0x0e14`; V: `0x0e0c` / `0x0e1c` (`(addr + 256) & ~15`) |
| `vdp_vid_set_zme2_coef_addr` | H: `0x0e2c` / `0x0e3c`; V: `0x0e34` / `0x0e44` (`(addr + 256) & ~15`) |
| `vdp_wbc_set_hvzme_coef_addr` | H: `0x0e5c`; V: `0x0e64` |

### 2. Active VDP & VPSS PQ hardware pipelines

- **Video GKHDR (`VHDR`)** (`0xf8ccxxxx`):
  - `0xb000..0xb084`: Y2R CSC (`bit 0 y2r_en`, `bit 1 ck_gt_en`, `bits 4/5 v0/v1_y2r_en`, `bits 6/7 v0/v1_vhdr_en`)
  - `0xb100`: VHDR top (`bit 0 vhdr_en`, `bit 2 ck_gt_en`)
  - `0xb200..0xb2xx`: VHDR Degamma piecewise LUT (`0xb200` `bit 0 degmm_en`, `0xb204` `rd_en`, `0xb208` `para_data`, `0xb20c/0xb210` `x1..x8_step`, `0xb214+` `x_pos`)
  - `0xb300..0xb328`: VHDR 3x3 signed 16-bit Gamut matrix (`0xb300` `bit 0 gamut_en`, `0xb304..0xb324` coefs, `0xb328[2:0]` right-shift scale)
  - `0xb400..0xb48c`: VHDR Tmap/Smap LUT (`0xb400` `bit 0 tmap_en`, `0xb404..0xb40c`, `0xb470..0xb48c`)
  - `0xb500..0xb5xx`: VHDR Gamma piecewise LUT (`0xb500` `bit 0 gmm_en`, `0xb504` `rd_en`, `0xb508` `para_data`, `0xb50c/0xb510` `x1..x8_step`, `0xb514+` `x_pos`)
  - `0xb600..0xb624`: VHDR Dither (`0xb600` `bit 5 en`, `0xb604` thr, `0xb608..0xb624` seeds)
  - `0xb700..0xb7xx`: VHDR R2Y CSC + Cadj (`0xb700` `bit 0 r2y_en`, `bit 1 cadj_en`, `0xb704..0xb724` 15-bit coefs)
- **Graphics GKHDR (`GHDR`)** (`0xf8ccxxxx`):
  - `0xd000`: GHDR top + Degamma (`bit 0 ghdr_en`, `bit 1 degmm_en`, `bit 2 ck_gt_en`, `bit 12 demo_en`)
  - `0xd100..0xd128`: GHDR 3x3 signed 16-bit Gamut matrix (`0xd100` `bit 0 gamut_en`, `0xd104..0xd124` coefs, `0xd128[2:0]` scale)
  - `0xd200..0xd234`: GHDR Tone Mapping LUT (`0xd200` `bit 0 tmap_en`, `0xd204..0xd208`, `0xd224..0xd234`)
  - `0xd300..0xd3xx`: GHDR Gamma piecewise LUT (`0xd300` `bit 0 gmm_en`, `0xd304..0xd314+`)
  - `0xd400`: GHDR Dither (`bit 5 dither_en`)
  - `0xd500..0xd548`: GHDR R2Y CSC (`0xd500` `bit 0 en`, `0xd504..0xd524`, `0xd528[2:0]`, `0xd52c..0xd548`)
- **Other PQ blocks**: Sharpen `0x7000..0x704c` (stride `0x800`), ACC/DCI `0x7200..0x733c` (DCI dispatches directly to ACC; no separate DCI block), LCACM `0xb800..0xb81c`, LCHDR in VPSS at `0xf8cb2400` (not VDP).

### 3. HDCP 2.2 ARM <-> 8051 MCU protocol & key boundaries

- **No per-unit OTP key is required for HDCP 2.2 TX** (the SoC-generic `gk6323-hdcp22-mcu-8051.bin` microcode handles HDCP 2.2 autonomously; only the separate non-MCU `0xf8ce2000` HDCP 1.4 block uses a 332-byte Multicipher channel 0 key blob, which CM311-5 MV033V02 `CA:0, TEE:0` factory storage does not provision).
- **Four hardware windows**:
  1. Reset control `0xf8ce0010`: `tx_mcu_srst_req`, `tx_hdcp1x_srst_req`, `tx_hdcp2x_srst_req`.
  2. HDCP core `0xf8ce2000`: `+0x014[0]` `hdcp_fun_sel` (`0`=1.x, `1`=2.2), `+0x0a0[0]` `hdcp2x_enc_en`, `+0x0b4[0]` `hdcp2x_enc_state`.
  3. 8051 PRAM `0xf8cf0000`: 17,668 bytes (`4,417` 32-bit LE words packed 4 bytes/word, retry up to 5x on readback mismatch while `tx_mcu_srst_req=1`).
  4. Shared DRAM `0xf8cf8000` & Mailbox `0xf8cfc000` (8051 `XDATA[0x1000 + N]` maps 1:1 to ARM `0xf8cfc000 + 4*N`):
     - `+0x000..+0x00c`: `hw_ver_b0..b3` (ARM writes `0, 1, 0, 0`)
     - `+0x010..+0x01c`: `sw_ver_b0..b3` (8051 writes `0x00, 0x1a, 0x04, 0x12`)
     - `+0x054`: `[0]` `mcu_auth_start`, `[1]` `mcu_auth_stop`
     - `+0x0a4..+0x0b0`: `mcu_intr0..31` (bit 0 = RxID ready, bit 1 = repeater topology ready, bit 3 = auth fail, bit 4 = auth success)
     - `+0x0e8`, `+0x0ec`: step-done flags; `+0x0f0..+0x0fc`: 4-byte FSM state
     - `+0x114..+0x148`: cert/repeater/stream-manage fields (`rpt_dev_cnt`, `rpt_dep_cnt`, `rpt_strm_id`, `rpt_strm_type`)
     - Sink 5-byte RxID: `0xf8cfac80 + 4*b` (`b=0..4`, 1 byte per 32-bit word)
     - Repeater downstream RxID list: `0xf8cfaa04 + 20*i + 4*b`
- **HDMI modeset hygiene**: GCP AVMUTE before TMDS disable/reconfig (`>=120 ms` pre-stop / `>=500 ms` post-start settle where required by sinks) and HPD low-pulse debounce filtering.

## Indexed graphics and UHD video scaling

G0 and G1 each advertise 13 FourCCs and 15 format/modifier pairs.
The native RGB layouts are RGB565, XRGB8888, ARGB8888, ARGB1555,
RGB888, ABGR8888, BGR565, ABGR1555 and BGR888. The GHDR input matrix
exchanges red and blue for BGR565, BGR888 and ABGR1555. Visible planes
must agree on this shared matrix. The CRTC `GK6323_CLUT` property takes
256 native-endian AARRGGBB entries. The layer selects the update bit
at `0x0f00` and the palette address at `0x0e8c + 8 * layer`. Simultaneous
indexed layers corrupted pixels even with identical tables. Atomic checks
allow one indexed layer alongside RGB.

C1, C2 and C4 use the explicit low-group-first modifier. C8 supports
linear layout. The alpha modifier selects A4:C4 or A8:C8 with the
index in the low bits. The per-plane `GK6323_COLORKEY` blob holds
minimum, maximum, mask and flags. The normal comparison requires all
masked components inside their closed intervals. OUTSIDE requires each
component at or beyond one of its endpoints. A zero blob disables keying.
See `include/uapi/drm/histb_drm.h` for the layouts.

In the normal UHD branch of `pq_hal_get_vdp_zme_strategy` at
`0x449b2c`, a display at least 3840×2160 and a destination at least
twice the source on each axis select an intermediate at half the
destination size. On a 4096×2160 display the intermediate is 1920×1080
for sources up to HD when both destination dimensions exceed HD.
ZME2 completes the enlargement. Atomic validation admits up to 8x
overall and checks the first stage against its 4x bound. This permits
720×576 anamorphic material to fill the UHD mode. SHARP remains gated on both source
and intermediate dimensions fitting 1920×1080. The atomic check,
video programmer and PQ path share `histb_gk6323_v0_zme_plan()`.

## Native ten-bit scanout

Use `DRM_FORMAT_YUV420_10BIT` and the project-local
`DRM_FORMAT_MOD_HISTB_GK6323_10BIT` for a single uncompressed HT10 object
on GK6323 V0. Pass the coded size and pitch with explicit modifiers.
The decoder, VPSS and display use `include/media/gk-vdh.h`. The pitches
for widths 1920 and 3840 are 2304 and 3840. The older CV200 modifier
remains separate. See `include/uapi/drm/histb_drm.h` for the layout.

The retail `xdp_drv_set_vid_layer_fdr` uses four base addresses.
Set `SRC_INFO=0x10a`, clear chroma swap, and supply the luma and CrCb
high bytes at VDP offsets `0x8254/0x825c`, the low pairs at
`0x8284/0x828c` and byte strides S and S/4 at `0x8290/0x8294`.
An import must map the entire physical surface directly below 2 GiB.
Use the crop registers for a source rectangle starting at a 64-pixel
horizontal boundary. No conversion or TDE staging runs on this path.

## Exhaustive Silicon Parity Audit Additions (HDMI, VDP/HDR/CVBS, TDE)

All items below were verified against retail `stock` (authoritative hardware truth) and cross-checked against `802` (`android`, with `802`-only capabilities explicitly tagged).

### HDMI 2.0 PHY, OTP IO Trim, DDC Recovery, SCDC & HDCP 2.2 MCU
- **PHY load termination above 340 MHz** (`g_phy_hw_spec_tab_gk6323v100c`, `hal_hdmi_phy_oe_set` -> `hdmi_reg_gc_pd_rterm_set`): `0xf8d30064[18:11]` (`gc_pd_rterm`) is powered down (`0xff`) whenever PHY OE is off (including `mv310_phy_off` and SCDC retry OE-off), and switches at OE-on to `0x01` for `rate <= 340 MHz` (`rterm_mode = 2,3,3,3`) or **`0x55`** for `rate > 340 MHz` (`rterm_mode = 2,2,2,2`, enabling D0/D1/D2 load termination for 12-bit 1440p60 and 4K60).
- **SYSCTRL HDMI IO mux & per-chip OTP IO trim** (`drv_hdmi_prod_io_cfg_set @ 0x5c56bc`, `drv_hdmi_prod_io_trim_set @ 0x5c5718`): clear `SYSCTRL+0x44` (`0xf8000044`) bits `[24:21]` (`bic #0x01e00000` = `GENMASK(24, 21)`, matching both `stock` and `802` and preserving BootROM's `[20:18]` field); read aligned 32-bit OTP word at `0x4fc` and write `(raw >> 8) & 0xf00` (OTP bits `[19:16]`) into `SYSCTRL 0xf800005c[11:8]` on HDMI power-on and S3 resume.
- **DDC SDA-stuck-low bus recovery** (`hal_hdmi_ddc_err_clear` -> `ddc_sda_wait`): if `DDC_MANUAL (0xf8ce405c)[1:0] != 3`, set `DDC_CTRL (0xf8ce4040)[1] = 1` (`ddc_man_en`), clock up to 30 SCL pulses on `0xf8ce405c[3:2]`, emit an I2C STOP sequence, and clear `ddc_man_en`.
- **HDMI 2.0 SCDC sequence & lock-free sleep scheduling** (`hdmi_mode_strategy`, `hal_hdmi_scdc_attr_set`): read `SCDC[0x01]` (`SINK_VERSION`, logging unexpected values including `0` without aborting), write `SCDC[0x02] = 1`, clear `SCDC[0x30] = 0` and `SCDC[0xc0] = 0`, wait `20 ms`; for `<= 340 MHz` modes clearing `SCDC[0x20] = 0` is best-effort and never aborts HDMI 1.4 modesets; for `> 340 MHz` modes with PHY OE off write `SCDC[0x20] = 0x03`, wait `>= 20 ms`, enable PHY OE, and verify `(SCDC[0x20] & 0x03) == 0x03` (`SCDC_TMDS_CONFIG` — strictly stronger than `stock` `scdc_scramble_get @ 0x5b38a0` / `hal_hdmi_scdc_attr_set @ 0x5b41dc`, which checks only `BIT(1)` `TMDS_Bit_Clock_Ratio` across a linearly stepped `20..200 ms` loop). Linux reads `SCDC[0x21]` (`Scrambler_Status`) for diagnosis. A full verification pass takes 11 post-OE waits and 10 pre-OE waits of 20–22 ms each, at least 420 ms excluding DDC transactions. An unplug or `-ENODEV` aborts the pass. The cached `!sink_scdc` early exit applies only to replacement-sink verification (`oe_on == NULL`). The enable path passes `&oe_on` so a retry can update the OE timestamp. `mv310_scdc_verify_locked()`, `mv310_enable()` and `mv310_disable()` drop `hdmi->lock` during sleeps to let the shared AON HPD/CEC threaded IRQ (`mv310_irq`) run. After its 120–130 ms AVMUTE delay, disable checks only generation and power. After the HDMI enable settle of at least 500 ms, enable additionally checks suspend, removal, the pre-enabled link and connection. Each SCDC settle also requires active scrambling and a live connection. `scdc_verifying` and `scdc_wait` serialize verification and defer `mv310_audio_unmute_work()` and `mv310_hdcp_work()` until PHY OE is restored. `mode_is_hdmi` keeps `Set_AVMUTE` / `Clear_AVMUTE` strictly paired even if concurrent HPD EDID refresh momentarily clears `display_info.is_hdmi`.
- **Short HPD pulses and HDCP 2.2 re-authentication.** `mv310_irq()` records each HPD edge in `hpd_irq_seen` and advances `hpd_seq`. On IRQ-less Hi3798MV310 the worker checks and clears only the HPD bit in the shared AON W1C register and samples the level every 40 ms. Masked edge retention still needs a hardware test. A connected-to-connected pulse can replace the sink. The worker sets `hpd_reinit`, begins audio refresh and stops HDCP before refreshing EDID, ELD and SCDC capabilities under `mode_config.mutex` then `connection_mutex`. With an unchanged `mode_gen` and a powered, ready link, GK6323 and Hi3798MV310 recheck active scrambling at `SCDC[0x20]` before calling `mv310_recover_link()`. A persistent mismatch turns the PHY off and triggers one full modeset retry. A failed retry sets `DRM_LINK_STATUS_BAD` and sends a hotplug event even with DRM polling disabled. GK6323 restarts its 500 ms AVMUTE settle interval if HPD changes during enable. PCM and HDCP restart only after transport validation. Before S3 the bridge invalidates the CEC physical address and clears live logical address capture. PMOC retains its separate wake mask. The adapter reclaims addresses after a fresh EDID read on resume. Authentication can promote content protection to `ENABLED` only after the connector commit reaches `hw_done` and the session matches the requested content type. GK6323 reloads the optional SRM for each authentication attempt and checks all generations in the same firmware snapshot. A malformed list or transient read error defers authentication. A replayed link with unchanged sink data needs no second EDID probe unless HPD changed. When a kernel modeset ends an authenticated session, both bridges send one Content Protection property event after the state swap from `ENABLED` to `DESIRED`. On CV200, reconnect also demotes an encrypted session to `DESIRED` before retraining. HDCP 1.4 and 2.2 require a subsequent poll confirming authentication and a clear TPI encryption inhibit bit. HDCP 2.2 also requires the core encryption bit on every poll.
- **Sink loss during suspend.** VDP probes HDMI before replaying the saved CRTC state. If the only output was HDMI and the unforced connector is disconnected, VDP clears that snapshot. DRM resumes clients and polling with an empty commit, then VDP sends a connector hotplug event. A fresh enable on the same disconnected route returns `-ENODEV` so the console cannot replay its cached mode before reprobe. Forced connectors and routes including writeback or composite keep their normal checks.
- **HDMI and PCM after reprobe.** The worker drops the bridge lock before `drm_bridge_hpd_notify()`. A direct disconnect or failed EDID read clears the cached ELD and BT.2020 flags and stops active PCM. Both bridges recheck the published ELD, HDMI/DVI protocol, AVI versus HDMI Vendor InfoFrame signaling, pixel format, depth, mode-specific 4:2:0 support, TMDS rate and scrambling under the DRM modeset locks followed by the bridge lock. HDR also requires the requested EOTF, static metadata type 1 and matching BT.2020 RGB or YCC support, including CTA blocks covered by an HF-EEODB extension count. Both bridges wait for `hw_done` before validating the published transport or resetting the CRTC. A sink change during a producer fence wait or GK6323’s 500 ms settle defers PCM until validation. CV200, MV310 and GK6323 cache the new ELD at probe completion. A changed ELD or lost audio capability stops PCM immediately, including during a producer fence wait. New PCM opens and parameter changes wait for validation. Disconnect clears any pending MV310 or GK6323 reinitialization so a direct reprobe can recover with polling disabled. An identical probe leaves active PCM running. After unplug, a routed transition from `ACTIVE=1` to `ACTIVE=0` can retain the last validated HDMI configuration, including HDR metadata. Changing the mode, color format, depth, colorspace, range or metadata still requires validation while powering down. Reactivation rechecks sink capabilities. A successful `GETCONNECTOR` reprobe above 340 MHz checks the live `SCDC[0x20]` bits even with `poll=0`. An unchanged link with both low bits set keeps PHY OE and TMDS running. Missing bits trigger retraining before PCM resumes. If the link is off or the transport no longer fits, the worker drops the bridge lock and calls `drm_atomic_helper_reset_crtc()` once to renegotiate at the same timings. Failure shuts down PCM and the transmitter output, sets `DRM_LINK_STATUS_BAD` and triggers a hotplug notification. Recovery reports `GOOD` only after the bridge is ready and DRM can acquire a CRTC vblank reference. A userspace probe, a changed EDID or a physical HPD edge can retry a failed link. Physical sink-swap tests remain pending.
- **Modeset reset hygiene** (`hal_hdmi_ctrl_data_reset`, `drv_hdmi_prod_crg_init`): modeset data resets on `0xf8ce0010` toggle only bits `[8:6]` and `[3]` (preserving HDCP reset bits `[10:9]`); init clears `0xf8ce0850 = 0` and sets `0xf8ce0840[0] = 1`.
- **HDCP 2.2 MCU bus reset & W1C interrupt semantics** (`hal_hdmi_hdcp22_init`, `hdcp22_intr_info_clear`, `hdcp22_auth_stop`):
  - `0xf8ce0010` bit 9 (`tx_hdcp2x_srst_req`) gates the PRAM/DRAM/MCU register bus (reading `0xeeeeeeee` while asserted). Firmware download must deassert bit 9 while holding bit 10 (`tx_mcu_srst_req`) asserted, then release bit 10 to boot the 8051 core.
  - `0xf8cfc0a4..0xf8cfc0b0` (`mcu_intr0..31`) are **write-1-to-clear (W1C)**: clear all pending interrupts by writing `0xff` to each register, or clear individual bits by writing `BIT(n)`.

### VDP, HDR10/HLG, CVBS & TDE
- **CVBS rotated VDAC map & global reset** (`vdp_vdac_set_enable @ 0x511a14`, `vdp_set_vdac_gain @ 0x5112a8`, `vdp_vdac_set_clock_enable @ 0x511b84`, `vdp_vdac_reset @ 0x511c80`): `dac = 0..3` map to `0xf8cc0134` (`GK6323_VDAC0`), `0x0138`, `0x013c`, and `0x0130`, with clock gate `CRG[0xd8] BIT(6)`. Before enable, global `vdp_vdac_reset` calls `vdp_vdac_ctrl(0)` (`0x511bf0`: masked RMW on `0x0120` setting active-high power-down `BIT(21)` and clearing VBG `BIT(22)` + `[20:16]`, plus `0x0150[15:0] = 0x4100`), waits `1 ms`, and clears `0x0104` (`GK6323_VDAC_LINK = 0`).
- **DHD0 interrupts, AXI bus errors, SMMU bypass & secondary VDP divider reset**: `stock` `disp_cb_pre_process` (`0x04ffd10`) checks `VOINTSTA (0x0004)` `BIT(3)` for **DHD0 underflow** (`BIT(7)` for DSD0 underflow) and polls/clears VDP SMMU fault registers (`0xe018`/`0xe028`/`0xe01c`/`0xe02c` via `vdp_hal_get_smmusta @ 0x483f54` / `vdp_hal_clear_smmuint @ 0x483e44`), whereas `g_disp_int_table[20]` (`BIT(29)`) is the `WBC_DHD0` low-delay partial-finish interrupt (`disp_cast_create @ 0x04e0b14`); because unified Linux runs VDP in SMMU global bypass (`0xf8cce000[0] = 1`), `histb-vdp-drv.c` additionally polls and clears AXI master bus errors (`GK6323_MST_BUS_ERR_STA 0x8044[5:0]`, cleared via `0x8040 BIT(0)`) on every VDP IRQ and `vdp_regs` debugfs read as a bypass-mode bus-error guard; secondary VDP divider reset is `CRG[0x34c] BIT(29)` (asserted during DPMS-off after HDMI `post_disable` and deasserted before pixel clock setup).
  In a separate CM311-5 probe on 2026-12-29, G0 fetched the expected
  colors through non-identity mappings at `0x80000000` and `0x90000`.
  An unmapped read at `0x80000` set raw and masked fault status `0x4`.
  Reset restored global bypass with no pending fault.
- **Plane latch and flip completion.** For live updates CV200, MV310 and GK6323 stage the layer and mixer registers first. Under `irq_lock` the driver issues the shadow update requests back-to-back through DHD0, then reads DHD0 control to flush posted writes. A self-clearing latch indication has not been verified across these chips. After the final update, `histb_vdp_wait_latch()` samples `VOINTSTA[0]` under the same lock the IRQ handler uses to claim and acknowledge DHD0 vblank. An edge already claimed or pending counts for DRM but cannot complete the flip. The first fresh edge releases the commit tail after DRM updates its vblank count. The driver retires video buffers and signals the page-flip event and display fence before starting WBC. A later capture timeout affects only the writeback fence. Plane cleanup follows capture. A timeout takes the reset and clock-gating path below. Flip and WBC timing passed on the installed stack.
  On CM311-5 with Linux `ccb9fabf5cb0`, holding the IRQ for 24.256 ms
  left a stale edge pending. The early polls saw neither a signaled fence
  nor a DRM event. The flip completed 8.941 ms after IRQ delivery resumed,
  with sequence 321 → 323.
- **DMA retirement and PRIME imports.** The driver asserts the main reset before enabling VDP clocks. If scanout or writeback stalls, gating the clocks ends DMA even when reset confirmation times out. On a routed HDMI fault the driver stops PCM, HDCP, packets and the PHY, stops DHD0, then gates the HDMI link clock and VDP clocks. A later clean disable signals a successful fence even if the preceding flip failed. The driver completes faulted flips with `-EIO`, completes draining writeback with `-ETIMEDOUT` and releases scanout references before unbind. After a pipe enable failure, DHD0 latch timeout or writeback timeout, the worker waits for any pending CRTC commit to reach `hw_done`, then attempts one full modeset if the CRTC is still active and faulted. The VDP and HDMI workers share the result of that retry through the connector status so a persistent HPLL failure cannot trigger reciprocal modesets. A failed retry marks the active connector `DRM_LINK_STATUS_BAD` and sends a hotplug event after dropping the modeset locks. An explicit userspace `BAD` to `GOOD` modeset renews the retry budget. Internal resets and synchronous fbdev hotplug callbacks with unchanged EDID preserve it. A writeback-only fault leaves detached outputs untouched. Unbind and shutdown unregister DRM clients while fbdev can still detach its framebuffer in a blocking atomic commit. The driver then holds all modeset locks to serialize submissions and framebuffer removal against teardown. Accepted commits drain, including producer fence waits, with DMA, interrupts and bridges still available. Under the same locks the driver disables all outputs, detaches every plane and permanently closes the commit gate. Device unplug follows after unlocking. Linear G0 DMA scanout accepts contiguous PRIME imports without CPU mapping support. Only shadow copies and diagnostic AR+GB compression map the primary for CPU access, preserving `iosys_map.is_iomem` through unmap. Shadow copies use `iosys_map_memcpy_from()`. P010 packing requires RAM mappings for both planes and rejects I/O mappings before the atomic state swap.
  On the same board, holding the IRQ for 86.150 ms forced a DHD0 latch
  timeout. The flip fence returned `-EIO`. Recovery restored all 36 modes
  and five subsequent flips passed. This run did not inject a writeback
  timeout.
- **V0/V1 overlay & graphics parity**: V0 supports up to `4K60` with ZME scaling, cropping, and arbitrary positioning, while V1 supports up to `4K60` unscaled overlay (`DRM_PLANE_NO_SCALING`, no hardware ZME) with cropping and arbitrary positioning; both support `NV12`/`NV21`/`NV16`/`NV61` (plus `NV15`/`P010` on V0), SMMU bypass `0xf`, G0/G1 `head_stride = 1`, Q12 10-bit Y2R gain `4784`, and removal of dead writes to RAZ `GP0_CTRL[24:17]` (`vdp_gp_set_ip_order` has zero callers in both `stock` and `802`). **Graphics `G0`/`G1` hardware ceiling (`g_gfx_cap`)**: `stock` `GFXCAPABILITY_Init` (`0x51743c`, rodata template `0x97c9e0` `+0xa8/+0xac`) caps all graphics surfaces (`G0..G5`) to **`32..1920 × 32..1080`**; live CM311-5 silicon proves that driving a native `3840×2160` `G0` surface at `4K60 (594 MHz)` triggers continuous DHD0 underflows (`VOINTSTA BIT(3)`), bottom-half scanout corruption, and `WBC_DHD0` timeouts, whereas `G0 <= 1920×1080 -> GP0 2× ZME -> 3840×2160@60` scans out cleanly with `0` underflows. Accordingly, `histb-vdp-{drv,gfx}.c` enforces `32..1920 × 32..1080` in `atomic_check` for the full framebuffer as well as the crop on both `G0` (`histb_vdp_pipe_check()` / `histb_gk6323_check_gp0()`) and `G1` (`histb_gk6323_check_g1()` in `histb-vdp-gfx.c`): legacy 1:1 `DRM_IOCTL_MODE_SETCRTC` and atomic commits submitting native `>1920×1080` `G0` surfaces return `-EINVAL` and must scale `G0 <= 1920×1080` via `GP0 ZME` or use `V0` for native 4K scanout.
  - **P010 shadow copy.** On ARM64, V0 uses NEON to pack 64 P010 samples into 80 NV15 bytes when SIMD is available. The scalar fallback buffers up to 128 samples on the stack and handles row tails. Both paths write the inactive bank. Luma and interleaved chroma use the same packing. A final pair gets two zero samples without reading row padding. [The host test](../../../../tests/test_vdp_p010.py) compares both planes with a 10-bit reference stream. On Linux `d7cdbab476d3` (`histb-vdp.ko` `43e5c49e4dcd`), 120-flip sequences raised V0 P010 throughput from 2.22 to 12.00 Hz at 1080p60 SDR (5.40x) and from 0.531 to 3.333 Hz at 2160p60 SDR and HDR10 (6.28x, 300 ms per flip). No underflows or master errors occurred. The 4,147,200-byte `WBC_DHD0` captures at 1080p and 2160p matched native NV15 with 0/0/0 Y/Cb/Cr mismatches. See the [earlier measurements](cm311-5-parity.md#38-full-stack-live-verification).
    On 2026-12-29, the NEON-enabled CM311-5 build (`ccb9fabf5cb0`) slowed to
    8.5612 Hz at 1080p and 2.0690 Hz at both 2160p settings with
    write-combined DRM dumb buffers. A temporary system DMA heap supplied
    cacheable PRIME buffers for a separate run at 59.9986, 29.7523 and
    29.8758 Hz respectively. This release omitted the heap. At both input
    sizes, 1080p NV16 writeback from each P010 path matched native NV15.
    NV15 sustained 60 Hz with no skipped vblanks in all three modes.
    Linux `655a3e74c683` loads each 128-byte input block with four NEON
    register pairs. With HDMI disconnected and only the writeback connector
    active, two alternating write-combined buffers improved from 8.57 to
    20.00 Hz at 1080p and from 2.07 to 6.67 Hz at 2160p over 120 flips.
    Native NV15 kept 60 Hz. At both input sizes the 1080p NV16 capture
    matched all 4,147,200 bytes of the NV15 reference. This comparison
    covers SDR and leaves HDMI HDR10 timing unmeasured for the new module.
    Linux `7bb905fdc9de` divides a P010 frame at chroma-row boundaries.
    Each band owns the matching pairs of luma rows. The commit thread
    packs one band and queues up to three more on the default unbound
    workqueue. A band covers about 1 MiB of luma before applying the
    CPU count and four-band cap. Each job orders its stores. The caller
    waits for all jobs before ending DMA-BUF CPU access and selecting
    the new NV15 bank. Reusing a framebuffer ID still repacks its contents.

    On CM311-5, two prefilled write-combined buffers alternated for 120
    flips with HDMI connected. At 1080p SDR, P010 improved from 20.00
    to 60.00 flips/s. At 2160p SDR it improved from 6.67 to 19.94.
    NV15 reached 60 at both sizes. A separate 60-flip comparison with
    a temporary cacheable system heap reached 60 and 30 flips/s for
    imported P010. The board profile does not ship that heap. Overwriting
    the same P010 framebuffer with the low two bits present, cleared and
    restored matched each NV15 reference in the 1080p NV16 writeback.
    The 2160p input was scaled to 1080p for this pixel comparison.
    These rates cover display submission and exclude video decoding.
  - **Large P010 inputs on GK6323.** Linux `2826c935ca2a` can use
    TDE SRC1 direct copy when a local write-combined GEM object contains
    both P010 planes at the same pitch with UV immediately after Y.
    Above 1920×1080 pixels, the VDP exports that object and requests a
    readback. The blitter attaches it as a DMA-BUF, validates one DMA
    segment and copies the rows as opaque 32-bit words. The original WC
    mapping stays intact. Small frames, imports and layouts outside this
    contract keep the existing parallel CPU path, as does a failed request.

    The blitter owns one cacheable DMA allocation, 24,883,200 bytes for
    3840×2160 at pitch 7680. It pins the source before runtime PM and
    `hw_lock` and synchronizes the zeroed allocation for device access
    once. CPU consumers only read this `DMA_FROM_DEVICE` mapping.
    Each transfer must complete and go idle before the driver
    synchronizes for CPU access. The
    callback packs the inactive NV15 bank and joins all workers before
    releasing the mapping. Runtime suspend releases the scratch space.
    An unconfirmed reset retains both the source pin and scratch space
    under the existing TDE DMA quarantine rules.

    At 2160p60 SDR on CM311-5, 120 alternating P010 flips reached 30.00
    per second. A separate moving-box test on WC buffers submitted frames
    31 ms before their target and hit all 120 targets over 300 refreshes
    (24 fps). Both tests measure presentation only. The 1080p P010 and
    both native NV15 controls maintained 60 flips/s. The in-place P010
    writebacks matched NV15 with and without the blitter loaded.
    During timer resume, the 115200 baud console delayed display IRQ
    handling and pack workers. CM311-5 limits console traffic after boot
    through its [board profile](../../../cmcc/cm311-5-mv033v02/README.md#serial-console-during-playback).
    The [measurements](cm311-5-parity.md) use the default IRQ placement
    unless a test explicitly changes it.
  - **GP0 and CBM.** An enabled GP0 with a full 3840×2160 input underflows DHD0 at 594 MHz even with both graphics layers hidden. This occurs on RGB and YCbCr 4:2:0, with both NV12 and P010 video. The driver disables GP0 when neither graphics layer is visible and latches the CBM slots with the plane updates. `CBM_MIX1` is `0` for background, `1` for video alone, `2` for graphics alone and `0x21` for VP0 below GP0. G1 requires an unscaled canvas. With G0 off, the driver accepts G1 through the verified 297 MHz timing and rejects higher pixel clocks. Use scaled G0 for 4K60 graphics.
  - **Console scaling.** `histb_vdp_fbdev_probe()` keeps GK6323 G0 within the 1920×1080 limit. The virtual surface is at least 1024×540, derived from the 4096×2160 output limit and GP0's 4× scaling range. A small visible console still uses a 1:1 crop. This preserves UHD modes when `drm_fb_helper_hotplug_event()` limits the probe to four times each surface dimension. On MV033V02 a 720×576 PAL-first allocation previously left only 19 HDMI modes and selected 1080p60. With HDMI delayed during the initial probe, a 1024×576 surface retained all 36 modes and selected 4K60. The EDID matched the original 256 bytes. An HDMI-first boot continues to use a 1920×1080 surface.
- **VHDR / GHDR exact LUT knots & HDR+OSD coexistence**:
  - Gamma and degamma LUTs require equal red, green and blue samples. A visible graphics plane excludes a programmable degamma LUT because GHDR has a fixed sRGB EOTF. VHDR conversion and graphics SDR-to-HDR conversion exclude CRTC LUTs and CTM.
  - GK6323 applies gamma before CBM blending. With visible video and translucent G0 or G1 (global alpha or a format with per-pixel alpha), a CRTC gamma LUT must follow the identity ramp within one LSB.
  - VHDR degamma (`g_de_gmm_step/pos/num`): `step=[0,1,2,3,4,5,4,0]`, `pos=[0,0,16,96,640,928,1023,1023]`, `num=[0,0,4,14,48,57,63,63]`.
  - VHDR gamma (`g_gmm_step/pos/num`): `step=[5,7,9,10,11,13,15,17]`, `pos=[128,1024,2048,6144,16384,131072,655360,2097151]`, `num=[4,11,13,17,22,36,52,63]`.
  - GHDR degamma (`0xf8ccd000 BIT(1)`) is a fixed-function sRGB EOTF (no programmable segment registers); the programmable 4-segment GHDR table is **GHDR TMAP** (`0xf8ccd20c..0xf8ccd220`: `step=[9,10,12,13]`, `pos=[8192,16384,24576,65535]`, `num=[16,8,2,5]`), and **GHDR gamma** (`g_gfx_hdr_gmm_*`) uses 8 segments (`step=[0,2,4,5,6,8,10,12]`, `pos=[4,32,64,192,512,4096,20480,65535]`, `num=[4,11,13,17,22,36,52,63]`).
  - Under `HDR_OUTPUT_METADATA`, V0 (`P010`/BT.2020 PQ or HLG) and G0/G1 (SDR ARGB8888 OSD) coexist simultaneously by enabling GHDR fixed sRGB EOTF (`0xf8ccd000 BIT(1)` + `BIT(0)` + `BIT(2)`) and SDR-to-HDR10/HLG mapping independently of V0.
- **TDE (`0xf8c10000`) parity**:
  - Interrupt status/enable uses 3 bits for regular TDE (`BIT(0)` done, `BIT(1)` timeout, `BIT(2)` error; HWC adds `BIT(3)` list-done). Stock `tde_hal_set_clock(0)` (`0x54b334..0x54b4e4`) asserts only core reset (`CRG+0x94[4]`), polls `CRG+0x174[5]`, writes `0xffffffff` to `0xf8c10000` and polls `== 0` up to `10 ms`, then gates only core clock `CRG+0x94[0]` (leaving SMMU `CRG+0x330` untouched); Linux asserts both resets on 500 ms autosuspend or S3, gates both clocks only after confirming idle and defers `tde_hw_init()` to the next submission.
  - Color conversion (`tde_hal_node_set_color_convert`): ICSC lives at node offset `0x230..0x250`, OCSC at `0x2b4..0x2d4`, and **`TDE_CSC_MUX` at offset `0x2b0` `BIT(0)` selects the ICSC input (`1` = SRC2, `0` = SRC1)**. Leaving `0x2b0 = 0` on a SRC2 blit silently bypasses RGB-to-YUV conversion.
  - Because ICSC outputs `(R=Y, G=U, B=V, A=A)`, `dst_fmt = 0` with `argb_order = 0` writes little-endian `[V, U, Y, A]` matching `V4L2_PIX_FMT_VUYA32` (whereas stock `tde_hal_node_set_tqt` uses `argb_order = 23` for vendor `[Y, U, A, V]` `HI_TDE2_COLOR_FMT_AYCbCr8888`).
  - `802`-only note: `g_gfx2d_capability_info` (absent in retail `stock`) confirms the same `0xf8c10000` block supports up to 7-layer HWC composition (`6G + 1V`, `LIST_CTRL = 0x0300647f`).
