# CM311 factory NEC profiles

The board device tree selects `rc-cm311`. Its 285 entries include the 284
distinct NEC codes from the seven vendor tables. The supplied handset adds
`0x22ff` (`KEY_VOICECOMMAND`). Both a short press and a long press produced
the NEC word `0x00ffdd22`. This mapping reports a button event. It neither
captures audio nor adds a standby wake key. Replaying the two captured
sequences on the board produced one press and release each, plus eight
repeats for the long press. The installed module matched the replayed
build and retained all eight power keys.

## Voice button and the Android receiver

The retail receiver and the 802 reference use an identical
`android_ir_user` binary. Its main routine requests four key profiles
at `0x1a16`. The event loop compares the complete IR word for each
profile at `0x1230..0x1280`. An unmatched word skips both calls to
`ReportKeyEvent`. The native name table at `0x5be8` has no entry for
Linux code 582, although the retail Android layout for `0001:0001`
maps that code to `VOICE_ASSIST`.

The retail XML file was not recoverable. With the 802 XML and the
retail lookup code, all 19 ordinary button captures matched their
Linux codes. Neither voice word matched. The 802 voice application
contains separate Bluetooth LE callbacks for starting and stopping
recording. This establishes neither the retail application's action
nor a Bluetooth audio connection to this handset. The Linux mapping
is based on the physical button and the two captured sequences.

## Power code shared with a projector

The supplied handset sends NEC bytes `22 dd dc 23`. With CEC disabled
on the box, both the box and the tested projector reported a power key.
Use the separate device controls in the Mi Home app to avoid this
collision on the tested pair. The box control produced `0xb3dc` on the
box and no projector event. The projector control produced `0x801910`
on the box without a key event. It woke the projector. This test used
the app directly. The physical handset still reaches both receivers.

Use `ir-keytable -s rc0 -r` to inspect the active map and
`ir-keytable -s rc0 -t` to observe input events. Replacing the map with a
single vendor TOML file omits the measured voice key.

Under Linux (`10-histb-power-key.conf`), short power-key presses trigger `PSCI SYSTEM_SUSPEND` (true S3) and 5 s long presses trigger `PSCI SYSTEM_OFF` (8051 AON core power-down). The 8051 standby firmware recognizes the eight factory power scan codes in both states, resuming S3 or cold-booting via `SC_LOW_POWER_CTRL` (with WDT0 fallback). RAM rescue reads raw LIRC NEC scan codes directly when confirming interactive `FLASH_PLAN` jobs.

## Standby selection

With matching Linux and BL31, `ir_wake` selects one wire word for the
next and subsequent S3 and S5 entries. The override replaces the default
table while selected. A cold boot or writing `default` restores the
eight board keys. The running Linux keymap stays unchanged.

```sh
ir=/sys/bus/platform/devices/f8407000.rtc/ir_wake
cat "$ir"
echo 'raw-nec 0x23dcdd22' > "$ir"
cat "$ir"
echo default > "$ir"
```

Use the full 32-bit `IR_DATAL` value with `nec`, `tc9012`,
`nec-2-header` or `sony-12`. The pulse-distance choices `raw-12`,
`raw-nec`, `raw-48` and `raw-40` use 12, 32, 48 and 40 bits in wire
order, least significant bit first. `rc-5` takes 14 bits including
the start fields. `rc-6-6a` takes the five-bit prefix `0x1c` and
a 32-bit body. Both toggle values match for RC5 and RC6. Read
`wakeup_reason` and `wakeup_key` after resume. The latter includes the
upper bits for long words. Only the original NEC power key has been
tested over the air for both power states.
