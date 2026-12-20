# CM311 factory NEC profiles

The seven vendor remote tables contain 284 distinct NEC scan codes with zero collisions. The board device tree requests `rc-cm311` so systems with matching kernel modules load the combined map automatically. Loading an individual TOML profile with `ir-keytable` replaces the combined kernel table until reboot; test physical handsets with `ir-keytable -s rc0 -t`.

The 8051 standby firmware recognizes the eight factory power scan codes during `PSCI SYSTEM_OFF` and wakes the SoC via watchdog cold reset. RAM rescue reads raw LIRC NEC scan codes directly when confirming interactive `FLASH_PLAN` jobs.
