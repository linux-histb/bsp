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

## Integrity

Verify all reference files with:

```sh
sha256sum -c SHA256SUMS.txt
```
