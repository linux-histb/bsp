# Factory MMIO and driver coverage ledger

**Every entry in both kernel symbol tables was decoded. Hardware coverage remains open.** The two device trees each describe 47 high-address resources. Two rows (the unused DDR watchzone/watchpoint debug windows) have no matching range in the compiled Linux 6.18 CM311-5 device tree. The count describes resource records. A controller can own multiple ranges and different devices can share a range.

## Count proof

| Measure | Stock 4.9.118 | 802 |
|---|---:|---:|
| Kernel bytes | 23,629,824 | 23,842,816 |
| Declared entries | 69,341 | 114,930 |
| Stock entries (`data/stock-symbols.tsv`) and 802 entries (`data/ref802-symbols.tsv`) emitted | 69,341 | 114,930 |
| Unique offsets | 68,230 | 113,667 |
| Entries that a map keyed by offset would lose | 1,111 | 1,263 |
| Distinct names | 68,232 | 112,072 |
| Name markers validated | 271 | 449 |
| Token-index entries validated | 256 | 256 |
| Exact name also present in 6.18 System.map | 18,463 | 22,251 |

The denominator for symbol completeness is the declared count in each image. The result is 69,341 / 69,341 and 114,930 / 114,930. The total is 184,271 entries. The decoder (`tools/census.py`) verifies monotone relative addresses, all 256 token offsets, every 256th name marker and printable, nonempty symbol expansions. A second check (`tools/audit.py`) re-reads each of the 184,271 offsets from the source and validates the index and virtual-address arithmetic. The files preserve aliases and types. The stock (`data/stock-name-overlap.tsv`) and 802 (`data/ref802-name-overlap.tsv`) overlap ledgers count name matches only. A common name cannot establish equivalent behavior. Renamed drivers, local symbols, data and generic kernel infrastructure limit this comparison.

The [counts and input SHA-256s](data/census.json) include table offsets and type histograms. The source locations are `item2-bt/vmlinux_4.9.bin`, `item2-2a/kernel802.bin` and `item2-bt/{stock-vendor,vendor802}.img` under the local histb data directory. Tree sources are `phase2-hdmi-cec/re/{stock,ref802}.dts`. [Tree digests](data/ledger.json) pin those inputs and the exact final board DTB. Note that `reference/data/` ships only the five compact summary/crosswalk artifacts (`census.json`, `factory-coverage.tsv`, `ioremap-crosswalk.tsv`, `ledger.json`, `retention-model.tsv`); the large raw symbol, overlap, high-cell, A32-crosswalk, module, and resource dumps referenced in parentheses below (`data/*-symbols.tsv`, `data/*-name-overlap.tsv`, `data/linux-resources.tsv`, `data/*-high-cells.tsv`, `data/*-a32-crosswalk.tsv`, `data/*-modules.tsv`) are external offline archive tables omitted from the repository tree.

## Bus resources

[The factory ledger](data/factory-coverage.tsv) joins both factory trees to the 70 top-level Linux `/soc` MMIO resource rows in the compiled CM311-5 DTB (excluding the 4 nested `tianlai` child sub-ranges; offline archive table `data/linux-resources.tsv`). It records the original node, resource index, address, extent, compatible, local status, matching Linux node, driver path, build evidence and review note. Every base and extent is taken from `reg` with parent address and size cells and translated bus ranges. Thus the factory regulator named `@f8a23020` actually maps `0xf8a2301c`. The two factory resource sets coincide. Their 47 rows have 45 distinct starts because the OTG node also lists the two USB host windows.

| Result for 47 factory rows | Rows | Meaning |
|---|---:|---|
| Same base, Linux enabled | 18 | Linux declares an enclosing resource starting at the same address (including `0xf98c0000` DWC2 gadget). |
| Same base, Linux disabled | 21 | UART3, three I²C controllers, SPI, seven GPIO banks, SD0, SDIO, FMC100 (control + memory windows) and five timer channels. |
| Contained subrange | 3 | SDIO-related field inside the peripheral syscon (`0xf8a20008`), plus SDIO/SD0 pad mux subranges (`0xf8a21090`, `0xf8a210c0`) inside `/soc/pinctrl@f8a21040`. |
| Shared OTG ranges | 3 | Host mappings and a system-control field provide address overlap only. |
| No enclosing resource | 2 | Listed below. |

The Linux lookup checks source paths and corresponding object files in the actual build. The disabled PL022 SPI (`spi-pl022.c`) and disabled FMC100 (`spi-gk6323-fmc.c`) rows are intentionally left unbuilt in `cm311_5_defconfig` (unwired on CM311-5). Compiled code can still lack clocks, wiring, firmware setup or board-level enablement. Lane 4 adds the eMMC system sleep path, hardware ID reporting, the PHY trim selector and a disabled five-channel timer. See [the follow-up analysis](chip-phy-timer.md).

| Open factory resource | Addresses | Rows |
|---|---|---:|
| DDR watchzone and watchpoint | `0xf8a35000`, `0xf8a36000` | 2 |

Both factory DTS files also have a separate `ldo-addr` cell at `0xf8a2011c` and a `0xffffffff` bus extent. The latter is a size. See stock cells (`data/stock-high-cells.tsv`) and 802 cells (`data/ref802-high-cells.tsv`). The corresponding `*-nodes.tsv` lists include devices with no physical register resource.

### Vendor timer

Both trees give `goke,gksp804` five windows of 32 bytes and four level-high SPI numbers 26, 59, 27 and 60, with a 24 MHz clock. In the stock image `gksp804_clocksource_enable` at `0x3fd418` disables control, writes all ones at offsets 0 and 4, then writes `0xc2` at offset 8. Resume at `0x3fd45c` calls that sequence. The scheduler reads and inverts the value at offset 4. The next-event and periodic routines use control 2, two writes of the load and final control `0xa3` or `0xe2`. The ISR at `0x3fd5a8` writes 1 at offset 12 before calling the event handler. 802 also contains a timer initializer and resume function. Linux 6.18 uses the ARM architectural timer. The GK6323V100C binding in `timer-hi3798cv200.c` now covers all five channels. The combined node is disabled on the board to preserve architectural timekeeping. The PMOC timer is separate.

## High-address scan and false positives

| Scan | Stock | 802 |
|---|---:|---:|
| Every possible four-byte window | 23,629,821 | 23,842,813 |
| Little-endian values at least `0xf0000000`, any alignment | 1,137,917 | 1,028,258 |
| Such values at four-byte alignment | 188,830 | 75,597 |
| Distinct 4 KiB pages from aligned values | 57,573 | 9,913 |
| A32 high-constant candidates near text labels | 1,666 | 2,811 |
| Direct calls to selected mapping functions | 127 | 172 |
| Calls with a nearby high argument candidate | 71 | 94 |

For each kernel, `*-le32-offsets.bits.gz` is a compressed bitmap. Bit `offset % 8` of byte `offset // 8` is set if the four bytes at that original file offset have a high little-endian value. The independent audit expands and compares **every bit** with the high nibble of the original fourth byte. The `*-raw-pages.tsv` files summarize aligned words. They include masks, padding, literal data, opcodes and virtual addresses. They must never be treated as device counts.

The stock A32 (`data/stock-a32-crosswalk.tsv`) and 802 A32 (`data/ref802-a32-crosswalk.tsv`) tables include PC-relative loads, MOV immediates and MOV or MOVW followed by MOVT, with an eight-instruction search window. The nearest text label is a hint. These are static patterns with no proof that the instruction ran, that its destination reached a bus transaction or that a conditional value survived. The [mapping-call comparison](data/ioremap-crosswalk.tsv) uses a separate 12-instruction argument window for selected direct calls. Of 70 distinct address candidates, 9 lack a containing Linux DT resource (the 8051 PMOC code/control windows `0xf8400000`/`0xf840f000`/`0xffff9000`, PMC base `0xf8a23000`, ADVCA/KLAD `0xf8a90000..0x144`, and private OTP status fuses `0xf8ab0128`/`0xf8ab012c`), while the remaining 61 map directly to Linux DT resources including PMOC wake-mailbox `0xf8407ff0`/`0xf8407ff8` (`/soc/rtc@f8407000`), OTP `0xf8ab0178`, DMC0/1 (`0xf8a38000`/`0xf8a39000`), TDE/HWC (`0xf8c10000`), HDMI HDCP22/MCU (`0xf8cf8000`/`0xf8cfc000`), and disabled KeyLED (`0xf8003000`). Indirect calls, computed bases, mixed code and data, additional instruction sets and run-time resource discovery preclude a proof of every physical reference.

## Vendor filesystem audit

Both images have 601 allocated inodes, 406 regular files, 30 directories and exactly eight regular ARM ELF relocatable files. The stock image has 17 unreadable directories, including `/lib`. The scan used the allocation bitmaps and inode tables of the images directly, then read each regular file and each directory by inode with read-only debugfs. The intact inode 569 contains the eight module filenames. The 802 tree independently resolves that directory as `/lib/modules`. The stock record (`data/stock-modules.tsv`) retains its inode name to avoid inventing a path. The 802 record (`data/ref802-modules.tsv`) includes full paths. All eight pairs match in size and SHA-256. No factory code was loaded or executed. The unreadable parent directories limit claims about other filenames or symlinks.

| Factory modules | 6.18 evidence |
|---|---|
| `ehci-platform.ko`, `ohci-platform.ko` | The two generic host-controller drivers are built and enabled in the board tree. |
| `gk_sdio_detect.ko` | Host glue exists. SDIO is disabled in this board DT. Detection parity is unproven. |
| `rtk_btusb.ko` | Generic `drivers/bluetooth/btusb.c` exists. This board selects UART Bluetooth with `realtek,rtl8761b-bt`. |
| `rtl8822cs.ko` | In-tree `rtw88/rtw8822cs.c` exists. The current build does not enable this Wi-Fi path. |
| `uwe5621_bsp_sdio.ko`, `uwe5621_bt_sdio.ko`, `uwe5621_wifi_sdio.ko` | No verified equivalent for this optional combo-radio stack was established. Module presence does not prove a fitted radio. |

## Scope of the result

A finite symbol list and a finite image can be counted exactly. A physical block can be unused, disabled, reachable only from another processor or controlled entirely by firmware. No count derived from these images can exclude such blocks. A percentage for all silicon would need an independent complete IP inventory, the installed board variant and validated runtime behavior. The present ledger therefore leaves the unaccounted hardware percentage **undetermined**.
