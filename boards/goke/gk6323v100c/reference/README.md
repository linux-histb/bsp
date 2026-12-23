# Goke GK6323V100C Hardware Register Reference

SoC-generic register maps, MMIO crosswalks, and disassembly-verified hardware specifications for the Goke GK6323V100C platform. Proprietary silicon microcodes, vendor PQ curve tables, and per-unit board calibration seeds remain excluded from this public repository.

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
| [`pq-hardware-atlas.md`](pq-hardware-atlas.md) | Complete VDP (`0xf8cc0000`) & VPSS (`0xf8cb0000`) PQ hardware register atlas across all 17 active and 9 absent modules (VHDR, GHDR, ZME, ART_DS, SHARP, ACC, LCACM, IFMD, DEI/MCDI, TNR/MCNR alpha LUTs, SNR ratio/motion-edge LUTs, DB, DM, LCHDR) |
| [`wol-pmoc-vbi-hdcp14-ddr-atlas.md`](wol-pmoc-vbi-hdcp14-ddr-atlas.md) | Complete FESTA S28V112 & FEMAC MAC Wake-on-LAN (`0x1f00..0x1f29`, `+0x500..+0x520`), 8051 IRQ router SFRs (`0xb2..0xb6`/`0xba..0xbd`), core-domain keep-on WoL/USB S3 wake rule, 4 HW IR protocol tables, HDMI HDCP 1.4 TX (`0xf8ce2000..0xf8ce20fc`), VDP SDATE CVBS VBI/TTX/CC/WSS, VDEC SCD (`0xf8c39c00`), FMC100 raw NAND timings, and multi-capacity 2/3/4 GiB LPDDR4 BootROM `.reg` deltas |
| [`trustzone-sm2-otp-klad-atlas.md`](trustzone-sm2-otp-klad-atlas.md) | Forensic TrustZone `BL31` & TEE-absence closure plus disassembly-verified register maps for hardware `SM2` (`0xf9a38000`), `RSA` metadata (`0xf9a30000`), `OTP v200` (`0xf8ab0000` + fuse map), `ADVCA/KLAD` (`0xf8a90000`), `Multicipher` HDCP key-RAM (`0xf9a00000`), and `fastboot.ub`/userspace closure |

## Integrity

Verify all reference files with:

```sh
sha256sum -c SHA256SUMS.txt
```
