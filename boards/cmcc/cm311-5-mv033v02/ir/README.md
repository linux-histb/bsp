# CM311 factory NEC profiles

The seven vendor remote tables contain 284 distinct NEC scan codes with zero collisions. The board device tree requests `rc-cm311` so systems with matching kernel modules load the combined map automatically. Loading an individual TOML profile with `ir-keytable` replaces the combined kernel table until reboot; test physical handsets with `ir-keytable -s rc0 -t`.

Under Linux (`10-histb-power-key.conf`), short power-key presses trigger `PSCI SYSTEM_SUSPEND` (true S3) and 5 s long presses trigger `PSCI SYSTEM_OFF` (8051 AON core power-down). The 8051 standby firmware recognizes the eight factory power scan codes in both states, resuming S3 or cold-booting via `SC_LOW_POWER_CTRL` (with WDT0 fallback). RAM rescue reads raw LIRC NEC scan codes directly when confirming interactive `FLASH_PLAN` jobs.
