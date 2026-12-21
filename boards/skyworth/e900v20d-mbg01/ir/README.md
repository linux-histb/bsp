# Skyworth E900V20D (MBG01) factory NEC profile

Distilled from factory `/vendor/etc/key.xml` (`216` unambiguous NEC scan codes; ambiguous raw code `0x649bfd01` mapping simultaneously to `KEY_F14` and `KEY_BACKSPACE` in vendor XML is omitted). The board device tree binds `linux,rc-map-name = "rc-e900v20d"` so `rc-core` autoloads the in-kernel `rc-e900v20d` keymap module directly onto `hix5hd2-ir` at boot (`e900v20d.toml` retains the plain-text table for `ir-keytable` inspection and verification).

The 8051 standby firmware recognizes all six factory power scan codes during `PSCI SYSTEM_OFF` while leaving the three GPIO5 indicators (`power`, `ir`, `net`) untouched.
