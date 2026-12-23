# GK6323V100C display and blitter register reference

**Scope.** This is a static reconstruction from two 32-bit ARM kernels and the CM311-5 parameter partitions. It distinguishes what the factory code accesses from what the Linux patches actually enable. No electrical output, protected playback or DMA completion has been observed.

## Reading the evidence

Addresses prefixed with 0xf are physical. Other code addresses in this document are byte offsets in the decompressed kernel unless a register or partition is named. The stock kernel has 69,341 kallsyms records and a 0xa0008000 virtual base. The 802 kernel has 114,930 and a 0xc0008000 base. The decoder expanded the relative-offset and token tables and used the LLVM 18 ARM disassembler. Duplicate symbols may share a PC. The TSVs are part of this reference and include source locations for inspection.

| Evidence file | Contents |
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

The p8 partition begins at 34 MiB. Its first two little-endian words are 0x232323 and 0x166c. Each display table has a 32-byte name and a four-byte payload size, followed by records in the same form. The two BASE_KEY_CVBS0 records at 0x588 and 0xe44 contain (9, 0, 0) and (6, 0, 0). They do not supply a reliable gain or establish that a jack is soldered. The clock helper implements channel 0 only. The physical board must opt in using a remote composite-video-connector endpoint.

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
| 0x130..0x13c | DAC0 through DAC3, 4-byte stride, bit 31 enable. Only DAC0 is driven. |
| 0x150 | Drive mode low half 0x4100 |

The BT.601 coefficients are (264,516,100), (-152,-298,450), (450,-377,-73), from 0x95ac48. See pq_hal_set_gfx_gdm_csc at 0x4673f8. The filter words at 0x1652cbc and 802 0x1658940 are 000007f9 0000020e 000007f9 079f0014 014d014d 0014079f 00000001 80808181 00808080 00000113. vdp_date_set_src_coef.part.0 at 0x50dd78 writes all ten.

**Gain varies by image.** Stock vdp_set_vdac_gain at 0x5112a8 uses 0x80000070 for channel 0. The 802 code at 0x5a071c uses 0x80000380. Its g_vdac_gain table at 0xf79494 starts with 0x80000380 and 0x80000370. The patch uses stock 0x70, enabling bit 31 after the scanout latch. Field order, colour routing and electrical levels need physical confirmation.

## HDMI transmitter

Use offset 0xf8ce0000 for the transmitter and 0xf8d30000 for its PHY. Registers are word-addressed in bytes, not the CV200 indexed TPI layout. hdmi-registers.tsv gives the full matched accessor set. Group bases come from the corresponding regs_init functions.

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

The bridge checks blob length, metadata type 0, EDID EOTF and static descriptor support, BT.2020 CTA colorimetry, chromaticity and luminance bounds. PQ uses EOTF 2, HLG uses 3. AVI uses extended colorimetry BT.2020 and the selected RGB or YCC format. The VDP accepts a single opaque, already encoded XRGB8888 primary in this mode. Its eight-bit precision remains a source limit. No CV200 VDM register writes, SDR compositing or tone conversion are applied.

| TX offset | Fields |
|---|---|
| 0x08ec | Dither mode [2:1], rounding bypass [0]. Digital RGB8 keeps the prior setting 4. Deep colour or 4:2:2 uses bypass 7. |
| 0x0934 | CSC enable 0, saturation 3, CSC mode [11:4]. Each four-bit input/output half describes RGB, range and matrix. 709=0, 601=1, 2020 NCL=2. |
| 0x0980 | Horizontal enable/filter 0/1, vertical enable/bypass 2/3 |
| 0x098c | 420 demux 0 and pixel divider 10 |
| 0x09a8 | Y, Cb, Cr selectors [2:0], [5:3], [8:6]. 422 uses 3,4,3. RGB input wiring retains 0x11. |
| 0x1800 | TMDS packing [1:0] = 0,1,2 for 24,30,36 bits per pixel. Preserve FIFO clock checks on bits 2 and 4. |
| 0x1a08 | HDMI mixer, deep-colour packet bit 1 |
| 0x1a60 | Encoder scrambling and high clock ratio [1:0]. Match SCDC 0x20 at sink address 0x54. |

In ctrl_video_dither_set at 0x5b0028, output depth drives the packer at 0x5b00d0 and the DC packet switch at 0x5b00d8. hal_hdmi_ctrl_videopath_set at 0x5b0ca8 sets the CSC and filters. For RGB or 444 use the full pixel clock. For 420 use half, as hdmi_attr_to_video_cfg does at 0x5cdba0. For 422 the transport clock is the pixel clock regardless of component depth and the special multiplexer carries the components.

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

GK6323 receives the internal AIAO S/PDIF carrier. Stock 0x5b206c selects S/PDIF and 0x5b220c looks up N. TX +0x1000 has stream enable bit 0, layout bit 2, S/PDIF bit 8 and FIFO channel indices [19:12]. +0x1018[11:8] masks HBR FIFOs. +0x1040[0] requests ACR, [1] selects software CTS and [2] selects generation. +0x1048[19:0] is N. +0x104c holds software CTS. The patch keeps automatic CTS. Pulse +0x10[8:6] after programming N. Audio InfoFrame layout is stereo and the sink ELD must allow the content coding, rate and channels.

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

The DTS core resource is [0xf8ce0000,0xf8cf0000). It ends **before** the MCU program, data and control windows. The CV200 CRA/TPI block layout is different. hal_hdmi_hdcp14_mach_enable calls hal_hdmi_hdcp14_load_key at 0x5b6808, which requests the hardware slot and checks completion and BIST. The cipher driver has a separate drv_cipher_load_hdcp_key function at 0x58fa28 and OTP exposes a root-lock status handler at 0x593250. Neither proves the availability of a licensed key package or a trusted provisioning service for Linux 6.18. hal_hdmi_hdcp22_mcu_code_load at 0x5b776c uses a separate controller program. No authorization to export keys is inferred. No keys, OTP contents or MCU program were copied. The GK6323 patch does not expose Content Protection or claim authentication. Provisioning, the firmware contract, authentication and repeater handling remain unresolved.

## TDE and GFX2D

The stock drv_tde_module_init_k at 0x545968 supplies **0xf8c10000**. tde_hal_init at 0x54b53c maps 0x40a4 bytes and the graphics SMMU at 0xf8c1f000. In 802 the GFX2D_HAL_HWC_GetBaseAddr function at 0x8c1328 returns 0xf8c10000. GetIsrNum at 0x8c1320 returns GIC interrupt 123, equivalent to SPI 91. Both labels occupy the same interrupt in stock.dts. The Linux device reserves the complete 64 KiB block once.

The stock vendor filesystem reports an EXT2 directory corruption for /lib/modules. The intact 802 image has userspace /lib/libgk_gfx2d.so (gk_gfx2d_compose at Thumb offset 0xa7c) and /lib/libgk_msp.so (TDE quick copy/fill/resize, HDMI API). They target /dev/gk_gfx2d, /dev/gk_tde and /dev/gk_hdmi. The register implementation is built into the kernels. The 802 GFX2D HWC path at 0x8bb190 also programs CRG, SMMU and the list interface. Its list setup value includes 0x0300647f, distinct from stock TDE 0x03006466. The driver uses stock TDE semantics.

### Engine and memory lifecycle

| Location | Observed operation |
|---|---|
| CRG +0x330, +0x94 | SMMU then core gate bit 0. Both reset requests bit 4. Stock tde_hal_set_clock at 0x54b0dc. |
| CRG +0x174 | Reset acknowledgement bit 5. Stock waits at 0x54b1f8..0x54b20c then releases core and SMMU. |
| TDE +0x4000 | Busy bit 0. Check idle before reclaiming memory. |
| TDE +0x4fc | First command address, cleared then set before launch |
| TDE +0x500 | Start, write 1 after publishing the list |
| TDE +0x504/+0x508 | Status and acknowledge. Stock clears 7. Bit 0 node complete, 2 error, remaining list status handled by completion. |
| TDE +0x514/+0x600 | Stock list configuration 0x03006466 and bus configuration 0x66 |
| SMMU +0 | Bit 0 bypass and bit 3 translation configuration |
| SMMU +0x18/+0x28 | Secure and non-secure status in tde_hal_ctl_int_status. Error bits 2 read and 3 write. |
| SMMU +0x208/+0x20c | Two page-table base fields [30:0] |
| SMMU +0x304/+0x308 | Error-buffer addresses [30:0] |
| SMMU +0x330..0x360 | Four fault-address registers, 0x10 spacing |

The stock driver initializes a shared media translation table. The patch instead uses the hardware bypass and a 32-bit contiguous DMA contract. The kernel owns the command and filter allocations. It rejects overlapping source and destination spans, requires 16-byte alignment and checks the complete plane size. Successful completion requires an interrupt and the busy flag clear. Streamoff and removal wake the worker, which resets the engine before returning buffers. This path does not expose raw register writes or user command lists. Bypass and the reset sequence have not been verified on silicon.

### Command image

tde_hal_init_node at 0x54b97c allocates 1304 bytes. The stock allocator keeps 16 software bytes ahead of the hardware image. The first DMA address points at the image itself. tde_osi_set_node_finish at 0x55398c records a 1276-byte body. At +0x4fc a next-node pointer is followed by two control words for chaining (0xffffffff, 0x3ff). Use a zero terminator for single jobs. Stock submission at 0x54bc1c agrees with the 802 TDE path at 0x5dc26c.

| Node offset | Contents |
|---|---|
| 0x000, 0x040, 0x1c0 | SRC1, SRC2 and destination. Enable bit 31. Each has a +0x04 bus address, +0x0c byte stride and +0x14 packed width minus one and height minus one. |
| Surface +0 | Format [5:0], component order [10:6], alpha-range flag 18, scan direction bits 19/20. Destination bypass bits 27/28. |
| 0x000, 0x018 | SRC1 direct copy control 0xa0000000, fill control 0xe0000000 plus replicated solid colour at 0x018. |
| 0x048, 0x050, 0x05c | SRC2 auxiliary address, auxiliary stride and alpha expansion values |
| 0x1d8 | Destination alpha threshold, stock default 0xff |
| 0x1fc | Initial 0xffff0000. SRC1 bypass bit 0 and SRC2 bits 2/3. |
| 0x230..0x250 | Input conversion. Enable bit 31. Three signed 11-bit input and output DCs paired per word, then nine signed 15-bit coefficients in 16-bit lanes. |
| 0x280, 0x288 | Horizontal step [23:0] in Q20, upper control bits, and horizontal phase |
| 0x28c, 0x290 | Vertical controls including format [22:19], step [15:0] in Q12 |
| 0x298, 0x29c | Output and input sizes, each dimension minus one |
| 0x2a8/0x2ac | Large reduction controls and original width minus one. The driver rejects ratios at or above 16:1. |
| 0x2b0, 0x2b4..0x2d4 | CSC selection and second matrix. See stock 0x54eee8..0x54f008. |
| 0x300 | ALU control. SRC2 alone 0x82200000, dual-source blend 0x82600000. |
| 0x320, 0x328 | Background and foreground blend factors [7:4], flags [2:0], foreground global alpha at byte 0x329 |
| 0x490/0x498, 0x494/0x49c | Horizontal and vertical filter DMA address pairs |
| 0x4f8 | Command interrupt enables [2:0], bit 3 clear |
| 0x4fc | Next descriptor pointer |

Relevant stock PCs are 0x54bd88 for SRC1, 0x54bf40 for SRC2, 0x54c1f0 for target, 0x54c4d4 for the operation switch, 0x54cee8 for global alpha, 0x54d374 for blend, 0x54e100 for resize and 0x54ec2c for CSC. In factory `g_en_tde_common_drv_color_fmt` (and verified on live GK6323V100C silicon), hardware colour formats are: 0=ARGB8888, 2=ARGB4444, 3=ARGB1555, 4=ARGB8565, 5=RGB888, 6=RGB444, 7=RGB555, and 8=RGB565. The target format 12 special case uses order 23 with a 32-bit store. The patch maps the latter to VUYA32. Validate byte order with primary colour bars before deployment.

The RGB to limited Rec.709 matrix is (188,629,63), (-103,-347,450), (450,-409,-41), with DC (512,512,64) in register order. The second matrix case has (1024,0,1436), (1024,-352,-732), (1024,1816,0) and input DC (-512,-512,0). Current capture supports the former direction only. An XBGR32 capture invokes a separate fill then a source-over command with factors 5 and 4. The generic GFX2D eight-layer compositor, arbitrary ROP, palette, clipping, deflicker and multi-node scheduling are not exposed.

Stock 0x54b6c8..0x54b768 copies seven 204-byte horizontal and seven 136-byte vertical banks into 256-byte slots. The separate deflicker banks have 136 bytes each. The scaler uses floor(input * 2^20 / output) horizontally and floor(input * 2^12 / output) vertically. The horizontal coefficient breakpoints include unity, 0x155555, 0x200000, 0x307c1f and 0x400000. The two ordinary coefficient arrays are in gk-tde-coeff.h. The third table is preserved in engine-coefficients.tsv.

## Picture quality partitions and tables

p9 is the 8 MiB slice at 42 MiB. Its first 0x2aae0 bytes are the PQ object, followed by zeros. The first word is 0x41410, exactly the sum of bytes from 0x564 through 0x2aadf inclusive. The loop uses pre-increment at stock offset 0x4316e8. Header fields include the length at +4, version 1.0.2.0 at +8, maker goke at +0x28, GK6323V100C at +0x48 and date 2021-07-14 at +0x448. p13 is the 20 MiB slice at 72 MiB and is all zero in this dump.

pq_table_init_pqtable at 0x43c484 locates 2,560 physical records at 0x1eae0 and 512 software records at 0x28ae0. Each 16-byte record is little-endian address u32, low bit u8, high bit u8, source selector u8, output selector u8, algorithm u32 and value u32. The first zero address plus zero bit pair terminates the list. Source and output zero act as wildcards. The address is a module-relative parameter and can target VPSS or VDP. Never assume it is a physical MMIO address.

* The 1,174 physical records include DEI 332, TNR 248, sharpness 172, deblocking 111, DM 87, LCACM 47, SNR 45, FMD 40, ACC 38, LCHDR 30 and ART DS 24.
* The 42 software records include six CSC defaults at 0xfffe0201..203 and 0xfffe1111..1113. Their values are 50,50,50 and 1,1,1. They are not complete CSC matrices. Algorithm IDs 4 and 14 are left numeric.
* No physical list entries identify CSC 11, ZME 12, graphics CSC 16, graphics ZME 17, HDR 18 or graphics HDR 19. LCHDR is a distinct module numbered 23. Its 30 physical words and three software entries are present in pq-registers.tsv.
* Every one of the 13 signed arrays in histb-vdp-zme.c occurs byte-for-byte in both kernels. None occurs verbatim in p9. The two 4-tap chroma arrays are found in stock at 0x956d04 and 0x164754c. Additional factory banks exist outside this Linux selection.
* Among the 298 named comparison spans in pq-coefficients.tsv, all have an identical sequence in 802. This is a selected set of numeric spans, not a proof of full symbol-size discovery. A match can be inside a larger table. The 13 p9 matches include eight all-zero DC records and four names sharing the same constant 256 sequence. Those repetitions cannot identify the active algorithm.
* The discriminating p9 match is a 32-word graphics SDR-to-HDR1500 tone curve at 0x1e874, identical to stock 0x95b69c. The adjacent 32 words at 0x1e8f4 are all 256. The four specific GK6323 tables at 0x164d084, 0x164d184, 0x164d284 and 0x164d384 implement HLG-to-PQ, HLG-to-SDR, PQ-to-PQ and PQ-to-SDR mappings. The segments start at 0x164cfc4. None of those four 256-byte curves occurs verbatim in p9.
* histb-vdp-hdr.c currently supplies CV200 pass-through CSC and format conversion. It lacks the GK6323 tone and gamut conversion pipelines. The new link signalling keeps them bypassed. Loading a tone curve without the matching input transfer, segment layout, scale and gamut path could corrupt colour. These data are exported for inspection and not installed blindly into the active display.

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

- **No per-unit OTP key is required for HDCP 2.2 TX** (only HDCP 1.4 requires a unit-unique 332-byte encrypted key package decrypted via Multicipher channel 0 OTP root key).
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

## Exhaustive Silicon Parity Audit Additions (HDMI, VDP/HDR/CVBS, TDE)

All items below were verified against retail `stock` (authoritative hardware truth) and cross-checked against `802` (`android`, with `802`-only capabilities explicitly tagged).

### HDMI 2.0 PHY, OTP IO Trim, DDC Recovery, SCDC & HDCP 2.2 MCU
- **PHY load termination above 340 MHz** (`g_phy_hw_spec_tab_gk6323v100c`, `hal_hdmi_phy_oe_set` -> `hdmi_reg_gc_pd_rterm_set`): `0xf8d30064[18:11]` (`gc_pd_rterm`) is `0x01` for `rate <= 340 MHz` (`rterm_mode = 2,3,3,3`) and **`0x55`** for `rate > 340 MHz` (`rterm_mode = 2,2,2,2`, enabling D0/D1/D2 load termination for 12-bit 1440p60 and 4K60).
- **Per-chip factory OTP HDMI PHY IO trim** (`drv_hdmi_prod_io_trim_set`): read aligned 32-bit OTP word at `0x4fc` and write `(raw >> 8) & 0xf00` (OTP bits `[19:16]`) into `SYSCTRL 0xf800005c[11:8]` on HDMI power-on and S3 resume.
- **DDC SDA-stuck-low bus recovery** (`hal_hdmi_ddc_err_clear` -> `ddc_sda_wait`): if `DDC_MANUAL (0xf8ce405c)[1:0] != 3`, set `DDC_CTRL (0xf8ce4040)[1] = 1` (`ddc_man_en`), clock up to 30 SCL pulses on `0xf8ce405c[3:2]`, emit an I2C STOP sequence, and clear `ddc_man_en`.
- **HDMI 2.0 SCDC sequence** (`hal_hdmi_scdc_attr_set`): write `SCDC[0x02] = 1`, clear `SCDC[0x30] = 0` and `SCDC[0xc0] = 0`, wait `20 ms`; with PHY OE off write `SCDC[0x20] = 0x03`, wait `>= 20 ms`, enable PHY OE, and poll `SCDC[0x21]` bit 0 (`Scrambler_Status`) with a stock-aligned `200–1000 ms` lock window.
- **Modeset reset hygiene** (`hal_hdmi_ctrl_data_reset`, `drv_hdmi_prod_crg_init`): modeset data resets on `0xf8ce0010` toggle only bits `[8:6]` and `[3]` (preserving HDCP reset bits `[10:9]`); init clears `0xf8ce0850 = 0` and sets `0xf8ce0840[0] = 1`.
- **HDCP 2.2 MCU bus reset & W1C interrupt semantics** (`hal_hdmi_hdcp22_init`, `hdcp22_intr_info_clear`, `hdcp22_auth_stop`):
  - `0xf8ce0010` bit 9 (`tx_hdcp2x_srst_req`) gates the PRAM/DRAM/MCU register bus (reading `0xeeeeeeee` while asserted). Firmware download must deassert bit 9 while holding bit 10 (`tx_mcu_srst_req`) asserted, then release bit 10 to boot the 8051 core.
  - `0xf8cfc0a4..0xf8cfc0b0` (`mcu_intr0..31`) are **write-1-to-clear (W1C)**: clear all pending interrupts by writing `0xff` to each register, or clear individual bits by writing `BIT(n)`.

### VDP, HDR10/HLG, CVBS & TDE
- **CVBS rotated VDAC map** (`hal_disp_set_dac_enable`): `dac = 0` maps to `0xf8cc0134` (`GK6323_VDAC0`) and `dac = 3` maps to `0xf8cc0130`, with clock gate `CRG[0xd8] BIT(6)` and `vdp_vdac_reset` on `dac = 0`.
- **DHD0 interrupts, SMMU bypass & secondary VDP divider reset**: `g_disp_int_table` places DHD0 underflow at `BIT(29)` (not `BIT(25)`); VDP SMMU global bypass is `0xf8cce000[0] = 1`; secondary VDP divider reset is `CRG[0x34c] BIT(29)` (asserted during DPMS-off after HDMI `post_disable` and deasserted before pixel clock setup).
- **V0/V1 overlay & graphics parity**: V0/V1 support up to `4K60` with ZME scaling, cropping, arbitrary positioning, `NV12`/`NV21`/`NV16`/`NV61` (plus `NV15`/`P010` on V0), SMMU bypass `0xf`, G0/G1 `head_stride = 1`, Q12 10-bit Y2R gain `4784`, and removal of dead writes to RAZ `GP0_CTRL[24:17]` (`vdp_gp_set_ip_order` has zero callers in both `stock` and `802`).
- **VHDR / GHDR exact LUT knots & HDR+OSD coexistence**:
  - VHDR degamma (`g_de_gmm_step/pos/num`): `step=[0,1,2,3,4,5,4,0]`, `pos=[0,0,16,96,640,928,1023,1023]`, `num=[0,0,4,14,48,57,63,63]`.
  - VHDR gamma (`g_gmm_step/pos/num`): `step=[5,7,9,10,11,13,15,17]`, `pos=[128,1024,2048,6144,16384,131072,655360,2097151]`, `num=[4,11,13,17,22,36,52,63]`.
  - GHDR degamma (`g_gfx_hdr_de_gmm_*`): `step=[4,4,4,5]`, `pos=[672,832,992,1023]`, `num=[42,10,10,1]`; GHDR gamma (`g_gfx_hdr_gmm_*`): `step=[0,2,4,5,6,8,10,12]`, `pos=[4,32,64,192,512,4096,20480,65535]`, `num=[4,11,13,17,22,36,52,63]`.
  - Under `HDR_OUTPUT_METADATA`, V0 (`P010`/BT.2020 PQ or HLG) and G0/G1 (SDR ARGB8888 OSD) coexist simultaneously by enabling GHDR fixed sRGB EOTF (`0xf8ccd000 BIT(1)` + `BIT(0)` + `BIT(2)`) and SDR-to-HDR10/HLG mapping independently of V0.
- **TDE (`0xf8c10000`) parity**:
  - Interrupt status/enable uses 3 bits: `BIT(0)` done, `BIT(1)` timeout, `BIT(2)` error (`tde_hal_set_clock` also writes `0xffffffff` to `0xf8c10000` while reset is asserted and polls `== 0` up to `10 ms` before gating clocks off).
  - Color conversion (`tde_hal_node_set_color_convert`): ICSC lives at node offset `0x230..0x250`, OCSC at `0x2b4..0x2d4`, and **`TDE_CSC_MUX` at offset `0x2b0` `BIT(0)` selects the ICSC input (`1` = SRC2, `0` = SRC1)**. Leaving `0x2b0 = 0` on a SRC2 blit silently bypasses RGB-to-YUV conversion.
  - Because ICSC outputs `(R=Y, G=U, B=V, A=A)`, `dst_fmt = 0` with `argb_order = 0` writes little-endian `[V, U, Y, A]` matching `V4L2_PIX_FMT_VUYA32` (whereas stock `tde_hal_node_set_tqt` uses `argb_order = 23` for vendor `[Y, U, A, V]` `HI_TDE2_COLOR_FMT_AYCbCr8888`).
  - `802`-only note: `g_gfx2d_capability_info` (absent in retail `stock`) confirms the same `0xf8c10000` block supports up to 7-layer HWC composition (`6G + 1V`, `LIST_CTRL = 0x0300647f`).
