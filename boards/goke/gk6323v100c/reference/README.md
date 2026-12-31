# Goke GK6323V100C Hardware Register Reference

SoC-generic register maps, MMIO crosswalks, and disassembly-verified hardware specifications for the Goke GK6323V100C platform. Both chip-level microcode slices (`ddr-auxcode-48k.bin` and `gk6323-hdcp22-mcu-8051.bin`) are tracked directly in `boards/goke/gk6323v100c/firmware/` (on CM311-5 MV033V02, `CA:0, TEE:0`, factory `p17 trustedcore` is 20 MiB of `0x00` and factory `p6 securestore` is empty, with no HDCP 1.4 key data provisioned). Only per-unit `MAC` and `SERIAL` device identities (plus local SSH public keys), offline reverse-engineering tables, and full factory partition backups stay outside Git.

## Evidence and reproduction status

The [CM311-5 parity ledger](cm311-5-parity.md) records each known path and
its reconstruction evidence. The current driver contracts cover
[shared media memory and unbind](media-vdec-vpss-dmx-crypto.md#linux-media-memory-and-device-lifetime),
[decoder formats and drain](media-vdec-vpss-dmx-crypto.md#capture-negotiation-and-drain),
[VPSS field timing and color conversion](media-vdec-vpss-dmx-crypto.md#gk6323-field-timing-color-conversion-and-teardown),
[DVB memory replay](media-vdec-vpss-dmx-crypto.md#memory-input-on-gk6323),
[AIAO playback](hwc-adsp-mali-catchall-census.md#23-linux-aiao-playback-and-drain)
and [S3 resume ordering](suspend-to-ram.md#linux-s3-resume-ordering).
See the ledger for the image, configuration and physical fixtures used in each run.

A register census identifies the hardware the original firmware used. Each
feature also needs a sequence that includes clocks and resets, the register
values and their ordering, memory and interrupt handling, and a way to verify
the result. Treat source-code observations, offline checks and board results as
separate evidence.

| Feature | Implementation and measured scope | Reference |
| --- | --- | --- |
| JPGD downscale and native 4:4:4 (`NV42`) | On Linux `771fd7ba`, all 32 width, subsampling and scale combinations matched visible pixels and preserved the DMA guards. | [JPGD programming and live verification](jpgd-png-venc-v500.md#314-gk6323-downscale-programming-and-buffer-contract) |
| JPGD native 4:2:2V (`GK4V`), low delay and luma statistics | All nine `diag_422v=1` cases passed. Four hardware luma sums matched independent decoding. Per-file V4L2 events report the luma sum and unscaled native line progress. | [JPGD boundaries](jpgd-png-venc-v500.md#4-unified-implementation-status--architectural-boundaries) |
| PNG transforms and indexed PNG | All 66 non-indexed and 44 indexed combinations passed. TDE packs all 11 indexed outputs. Separate 8191-wide and 8191-high trials passed. | [PNG](jpgd-png-venc-v500.md#324-gk6323-png-output-transform-and-live-verification) and [indexed PNG](indexed-png.md) |
| V500 inputs, row splitting and rate control | The opt-in slice interface delivered 128 slices from 40 pictures. The earlier 12-group suite covered nine formats, four-slice 720p output, 1080p crop, live QP controls and same-frame retries. The hardware decoder returned 239/239 frames. VYUY matched NV12 in both codecs. The later CBR and AVBR run decoded 224/224 frames with 16 retries. | [VENC](jpgd-png-venc-v500.md#334-gk6323-v500-packed-and-planar-input) and [row splitting](jpgd-png-venc-v500.md#335-gk6323-v500-row-splitting) |
| GK6323 V500 regions and refresh | H.264 and HEVC applied eight independent QP offsets. All refresh locations matched on 70 pictures, including a forced IDR followed by ROI and four slices. | [V500 region and refresh tests](jpgd-png-venc-v500.md#336-gk6323-v500-regions-and-refresh) |
| HEVC B pictures | One optional B picture uses a zero-motion predictor computed from both reconstructed anchors. V500 encodes the picture. Independent decoding and the on-board VDH agreed on all 77 frames. | [Reference selection and limits](jpgd-png-venc-v500.md#337-gk6323-v500-b-picture-tests) |
| Display and post-processing | V0 scans out uncompressed GK6323 HT10 from the decoder. VDP supports ART_DS, SHARP up to 1920×1080, ACC, LCACM and writeback. VPSS implements 3D TNR with [SD motion compensation](media-vdec-vpss-dmx-crypto.md#progressive-sd-motion-history), SNR, DB, DM, eight LCHDR transfer conversions and two SDR chroma matrices, MCDI and IFMD. Rows `#21–22` and `#36–37` distinguish baseline measurements and driver revisions. | [PQ](pq-hardware-atlas.md#6-unified-implementation--remaining-architectural-boundaries) and [parity ledger](cm311-5-parity.md) |
| Additional standby IR protocols | The RTC selects one decoded or raw wake word. BL31, emulator and SRAM-fed 8051 tests cover the raw path. CM311-5 defaults to eight NEC keys. | Capture per-protocol decoded words and IRQ status. Validate real wake and ignored frames. See [standby IR](wol-pmoc-vbi-hdcp14-ddr-atlas.md). |

For whole-device recovery, see the [CM311-5 migration guide](../../../cmcc/cm311-5-mv033v02/docs/migration.md).
Reference coverage does not certify that the original image or every hardware
path can be reconstructed from the repositories.

## Documents

| File | Coverage |
| --- | --- |
| [`display-hdmi-hdcp-tde-pq.md`](display-hdmi-hdcp-tde-pq.md) | Composite (SDATE/VDAC), HDMI 2.0 deep color/YCbCr/HDR10/HLG/ACR/IEC 61937, HDCP 2.2 ARM-to-8051 MCU protocol, VDP VHDR/GHDR pipelines, resolved VDP offsets, and TDE/GFX2D |
| [`media-vdec-vpss-dmx-crypto.md`](media-vdec-vpss-dmx-crypto.md) | Multicipher full algorithm capability matrix (AES/SM4/3DES/SHA-1/224/256/384/512/SM3), VDH/VDEC 64-row slots, VPSS solo DMA channels & fields ([`vpss-fields.tsv`](vpss-fields.tsv)), MDMA0, DVB Demux, and accelerator census ([`factory-symbols.tsv`](factory-symbols.tsv)) |
| [`usb-ioshare-sd-fmc-peripherals.md`](usb-ioshare-sd-fmc-peripherals.md) | USB2 PHY role switch & DWC2 FIFOs, 268-byte IOShare mux table, SD0/SDIO1 bank clocks & DLLs, FMC100, CT1642 KeyLED, I2C, Cortex-A55 PMU SPIs, and thermal IPA parameters |
| [`mmio-100pct-census.md`](mmio-100pct-census.md) | Symbol census and 47-row DT MMIO coverage ledger ([`data/factory-coverage.tsv`](data/factory-coverage.tsv), [`data/ioremap-crosswalk.tsv`](data/ioremap-crosswalk.tsv)) |
| [`suspend-to-ram.md`](suspend-to-ram.md) | End-to-end S3 suspend/wake mailbox protocol (`0xf8000080`/`0xf80000bc`/`0xf8000008`/`0xf840ec20`/`0xf840ec34`/`0xf840ed00`/`0xf8a80100`), non-secure bypass, and SRAM retention model ([`data/retention-model.tsv`](data/retention-model.tsv)) |
| [`tzasc-2gib-analysis.md`](tzasc-2gib-analysis.md) | 2,048 MiB DRAM non-secure ownership proof, MDDRC AXI region bitfields, and unused DDR watchzone/watchpoint (`0xf8a35000`/`0xf8a36000`) audit |
| [`chip-phy-timer.md`](chip-phy-timer.md) | 37-bit hardware chip ID, internal FEPHY `+3/+5` trim selector predicate, and 5-channel `gksp804` timer notes |
| [`pmc-avs-hpm.md`](pmc-avs-hpm.md) | Complete PMC (`0xf8a23000..0x37c`) HPM/AVS register map, `g_cpu_freq_hpm_table`, disassembly proof that vendor closed-loop AVS is disabled, and shared PWM1 `VDD_CORE` floor analysis |
| [`jpgd-png-venc-v500.md`](jpgd-png-venc-v500.md) | Disassembly-verified JPGD (`0xf8c40000`), PNG (`0xf8c70000`), and VENC/VEDU V500 (`0xf8c80000`) register maps, CRG/SMMU sequences, tuning tables, and runtime/S3 PM contracts |
| [`hwc-adsp-mali-catchall-census.md`](hwc-adsp-mali-catchall-census.md) | Proof that GFX2D/HWC shares TDE silicon (`0xf8c10000`, 1,288-byte 7-layer descriptor), ADSP/AOE pure-ARM-SW proof, AIAO RX (`AI`) & VBI register maps, Mali-450 platform hooks, and 55-row 100% SoC block disposition table |
| [indexed-png.md](indexed-png.md) | PNG index decode, PACKSWAP and TDE palette expansion with live evidence across all 11 indexed output formats |
| [`pq-hardware-atlas.md`](pq-hardware-atlas.md) | Complete VDP (`0xf8cc0000`) & VPSS (`0xf8cb0000`) PQ hardware register atlas across all 17 active and 9 absent modules (VHDR, GHDR, ZME, ART_DS, SHARP, ACC, LCACM, IFMD, DEI/MCDI, TNR/MCNR alpha LUTs, SNR ratio/motion-edge LUTs, DB, DM, LCHDR) |
| [`wol-pmoc-vbi-hdcp14-ddr-atlas.md`](wol-pmoc-vbi-hdcp14-ddr-atlas.md) | Complete FESTA S28V112 & FEMAC MAC Wake-on-LAN (`0x1f00..0x1f29`, `+0x500..+0x520`), 8051 IRQ router SFRs (`0xb2..0xb6`/`0xba..0xbd`), core-domain keep-on WoL/USB S3 wake rule, 4 HW IR protocol tables, HDMI HDCP 1.4 TX (`0xf8ce2000..0xf8ce20fc`), VDP SDATE CVBS VBI/TTX/CC/WSS, VDEC SCD (`0xf8c39c00`), FMC100 raw NAND timings, and multi-capacity 2/3/4 GiB LPDDR4 BootROM `.reg` deltas |
| [`trustzone-sm2-otp-klad-atlas.md`](trustzone-sm2-otp-klad-atlas.md) | Forensic TrustZone `BL31` & TEE-absence closure plus disassembly-verified register maps for hardware `SM2` (`0xf9a38000`), `RSA` metadata (`0xf9a30000`), `OTP v200` (`0xf8ab0000` + fuse map), `ADVCA/KLAD` (`0xf8a90000`), `Multicipher` HDCP key-RAM (`0xf9a00000`), and `fastboot.ub`/userspace closure |

## Integrity

Verify all reference files with:

```sh
sha256sum -c SHA256SUMS.txt
```
