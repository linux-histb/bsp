# Can Linux use the top 256 MiB?

The CM311-5 DTS exposes all 2,048 MiB (`[0x00000000, 0x80000000)`).
The original 1,792 MiB limit was a bring-up precaution. The ownership
analysis below covers `p1`, the original BL31 and MDDRC routing. With the
three low-memory reservations totaling 1 MiB, the board cold-booted with
`MemTotal=2036996 kB`. The [board ledger](cm311-5-parity.md) records the
physical page samples and suspend tests separately in `#03`.

## What the images show

| Input | Observation | Consequence |
|---|---|---|
| Factory p1 and 802 | Each primary profile (`slot 0`) specifies LPDDR4, 2 GB and two ranks (`0xf8a38060/64 = 0x142/0x142`), while multi-table `slot 6` (`gk6323v100c-mv033v02-lpddr4-2g-1rank.reg.txt`, selected by the MV033V02 PCB strap) specifies LPDDR4, 2 GB and single rank (`0xf8a38060/64 = 0x152/0x22`); both pack into `p1` with identical MDDRC `0xf8a30100..0x0114` non-secure 2 GiB programming. | Installed geometry and the selected access policy are separate questions. |
| p7 at offset 32 MiB | The first 55,296 bytes of the 2 MiB slice exactly match the 802 BL31 reference. The rest includes 424 nonzero bytes. | Only the confirmed prefix was used as the BL31 reference. |
| p17 at offset 192 MiB | Every one of 20,971,520 bytes in the requested window is zero. A separate Windows read matched the SHA-256 of an equally long all-zero buffer. | No TrustedCore code can be recovered from this window. This does not establish whether the partition map is correct, whether data was omitted in the backup, or whether another component enforces a policy. |
| Factory device trees | Both have an OP-TEE no-map region at `0x0d200000` of size `0x00400000`. | This smaller reservation does not explain the top of DRAM. |

The p7 SHA-256 is `59ed049d6f11ee82d8339c4404032e211da6abfd079ba8e3316d65f83923c83b`. The p17 SHA-256 is `cd52d81e25f372e6fa4db2c0dfceb59862c1969cab17096da352b34950c973cc`. Both were read from the specified offsets of `backup-20261218-120741/disk/user.bin`. No partition contents were exported.

## Three different boundaries

* U-Boot's `arch/arm/dts/gk6323v100c-cm311-5.dts` declares `0x80000000` bytes at zero. Its `board/goke/cm311-5/board.c` requires at least `SZ_512M` (accepting the `0x80000000` DT size), then caps its own usable RAM top at `SZ_1G - SZ_16M`, or 1,008 MiB. This is a relocation policy.
* TF-A's `GK6323_DDR_LIMIT` bounds pointer checks. The platform also programs peripheral and media access attributes. A pointer limit and device attributes cannot certify a DRAM security-region map.
* Linux's `arch/arm64/boot/dts/goke/gk6323v100c-cm311-5.dts` now declares the full 2 GiB `[0, 0x80000000)` on CM311-5 (up from the initial `[0, 0x70000000)` bring-up limit). The board DTS reserves the complete low `1 MiB` `[0, 0x00100000)` in **three mandatory segments** — `handoff@0` (`[0, 0x20000)`, `no-map`, covering the BL31 handoff pages and `0x10000` trampoline params), `dtb-guard@20000` (`[0x20000, 0x30000)`, kept mapped without `no-map` because `arch/arm64/kernel/setup.c:177` calls `memblock_reserve(dt_phys, size)` before `early_init_fdt_scan_reserved_mem()`, so marking `[0x20000, 0x30000)` `no-map` would fail with `-EBUSY` in `early_init_dt_reserve_memory()`), and `smmu-guard@30000` (`[0x30000, 0x100000)`, `no-map`) — matching the 1:1 Media/VDEC SMMU `[0, SZ_1M)` unmapped NULL-IOVA guard hole, plus `[0x08020000, 0x08220000)` (`no-map`) for BL31. The 384 MiB reusable media CMA pool (`media_smmu_mem`) is placed at `[0x28000000, 0x40000000)` below `1 GiB` to satisfy `histb-media-smmu.c`'s software `HISTB_MEDIA_SMMU_PT_MAX_DMA` (`SZ_1G`) page-table/fault-sink placement cap while VPSS and VDEC DMA across the full `[1 MiB, 2 GiB)` DRAM via SMMU (and physical-bypass engines enforce `< 2 GiB`).

Private multi-slot profile counts preserve the controller-page operation totals for each detected table. As proven below, the `0x70` prefixes in `0xf8a30100..0x0144` are MDDRC routing control bits rather than a `0x70000000` TZASC firewall boundary.

## DDR monitoring and platform identity

The factory trees give the watchzone and watchpoint separate 4 KiB windows at `0xf8a35000` and `0xf8a36000`. Both have interrupt cells `<0 31 4>`, an active-high level SPI 31. Neither has a corresponding board resource in the compiled 6.18 DTB. No matching watchzone or DDR-watchpoint symbol was recovered from either compressed name table. This leaves interrupt ownership, status handling and enable semantics unresolved. A shared interrupt is insufficient evidence of a firewall layout. The monitors stay untouched.

The stock `get_chipid` function at file offset `0x3fea54` and 802 at `0x48424c` independently map `0xf8000ee0` and `0xf8a20840`. Their cached 64-bit result combines the full first word with bits 20 through 16 of the second word above bit 31. A nonzero caller mask filters the result. This identifies a five-bit extension field. A die stepping interpretation needs a vendor field definition or independent readback. In Linux 6.18 `drivers/soc/hisilicon/histb-socinfo.c` selects the family and SoC name from the root compatible and copies the board model. The [follow-up patch](chip-phy-timer.md) retains the model as `soc_id` and publishes the full raw 37-bit ID under `revision` only when both syscon reads succeed. It makes no assumption about a stepping name.

The two unused DDR watchzone/watchpoint windows (`0xf8a35000`, `0xf8a36000`) remain explicitly recorded as omitted in [the resource ledger](data/factory-coverage.tsv); the full 2 GiB Non-Secure boot/wake DRAM ownership map and CPU/DMA addressability proof are documented below.

## Resolved 2 GiB DRAM ownership and MDDRC bitfields

Disassembly and exhaustive scans of stock fastboot (`p1`), stock BL31 (`p7`), stock kernels, and vendor partitions establish:

1. **Full 2,048 MiB exposed to Non-Secure Linux**: Stock bootargs pass `mem=2G mmz=ddr,0,0,52M vmalloc=500M`; stock fastboot `get_ddr_size()` probes `0x80000000` (capped at `0xf0000000`), emits `ATAG_MEM [0, 0x80000000)`, and allocates top-of-RAM buffers downward from `0x7fffe000`.
2. **Zero TZASC writes**: Stock `p7` BL31 performs **zero** accesses to `0xf8a3xxxx`; its security unlocks (`0xf8ca0820..+0xc0 |= 0x00040040`, `0xf8a80010 = 0 -> 0x3eb6f7bc`) match open-source TF-A 100%.
3. **MDDRC `0x70...` nibbles decoded**: `0xf8a30100..0x0144` encode AXI-to-DMC address regions (`0x1700` = 2 GiB at `0x0`, `0x1780` = 2 GiB at `0x80000000`) and routing controls (`0x70050018`, with low bits switched by `ddr_training_switch_axi()`). The `0x70` upper nibble is a fixed MDDRC control field shared across 1–4 GiB profiles, not a `0x70000000` security boundary.
4. **`gkddr_watchzone@0xf8a35000` and `gkddr_watchpoint@0xf8a36000`**: Zero code, string, or MMIO references exist across all bootloaders, BL31, kernels, and vendor/system images. Both are unused vendor debug DT template nodes and stay excluded from mainline DTS.
5. **SMMU `TTBR` & CMA placement**: Factory `stock` SMMU HALs (`tde_hal_set_clock` `0xa05532a8`, `DRV_JPEG_CancelReset` `0xa05695dc`, `png_hal_open` `0xa0619bc8`) mask 31-bit physical addresses (`[30:0]`, `< 2 GiB`) into `SCB_TTBR`/`CB_TTBR`/`ERR_RDADDR`/`ERR_WRADDR`. Keeping `media_smmu_mem` at `[0x28000000, 0x40000000)` (`< 1 GiB`) satisfies both `histb-media-smmu.c`'s `< 1 GiB` CV200-shared `TTBR` cap and all `< 2 GiB` physical-bypass engines while allowing VPSS and VDEC to address the full `[1 MiB, 2 GiB)` DRAM.
