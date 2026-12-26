# PIMA Alarm for Home Assistant

<img src="custom_components/pima/brand/logo.png" align="right" alt="PIMA logo" width="200">

A complete Home Assistant integration for **PIMA** alarm panels, with full UI setup, automatic discovery, and support for both panel generations.

* **Legacy panels:** Hunter Pro 32 / 96 / 144, via `net4pro` or any serial-to-Ethernet bridge (Lantronix XPort, Moxa NPort, Elfin EW11, etc.).
* **Modern panels:** Force / Vision, native JSON-over-TCP protocol (the same one PIMALINK 2.0 uses).

Once configured you get a real `alarm_control_panel` entity per partition, a `binary_sensor` for every zone (named with the panel's own labels on Force), system trouble sensors, output switches, automation-friendly events, a bypass service, an options flow, and diagnostics. Everything you would expect from a first-class Home Assistant integration.

## What you get

| Capability | Hunter Pro (legacy) | Force / Vision |
| --- | :---: | :---: |
| Add via UI (no YAML) | yes | yes |
| Auto-find panel on the LAN | yes | n/a (panel dials in) |
| Auto-detect zone count | yes (96 or 144) | yes (exact installed count) |
| Auto-detect partitions in use | partial | yes (panel reports "not exist") |
| Real zone names from panel | no (protocol limit) | yes |
| Arm away / home / night / disarm | yes | yes |
| ARMING / DISARMING progress in UI | yes | yes |
| Zone bypass service | yes | yes |
| Output switches (sirens + controlled outputs) | n/a | yes |
| HA events on alarm trigger | yes | yes |
| Fires `pima_alarm_triggered` event | yes | yes |
| Alarm panel is `triggered` while a zone is in alarm | no (see below) | yes |
| Smoke sensor for a fire alarm | no | yes |
| Diagnostics download (redacted) | yes | yes |
| Options flow (edit code, partitions, polling) | yes | yes |
| Optional "require code in UI" toggle | yes | yes |

### What counts as an alarm

A silent panic or a duress must never show at home: not in a state, an event or the log. So an alarm shows only when the
panel said what kind it is.

- **Force / Vision**: a burglary alarm (event 130) and a fire (events 110 and 115, or a zone's fire mark) make the
  partition `triggered`, until the zone's mark goes or the partition is disarmed. Panic (120), duress (121) and silent
  panic (122) show nowhere, and neither does an alarm mark without a burglary event. A medical alarm is not shown as such.
- **Hunter Pro (legacy)** marks only that a zone is in alarm, not why. It is `triggered` only after an administrator
  turned on **Show alarms** in the integration's options, once the installer confirmed that no zone is a silent panic,
  hold-up or duress zone. A duress code typed at the keypad is not a zone: ask the installer whether the panel marks one
  for it. Whatever the option says, the alarmed zones show in the attributes and the zone sensors as before.
- Until the panel's events have named a zone's partition, an alarm counts for every armed partition. A Hunter Pro never names
  it: with two partitions armed both show the alarm, each until it is disarmed.
- **Hunter Pro, after a restart** of Home Assistant or a change of these options: a zone's mark stays until the next arming,
  so with one of the listed partitions disarmed the marks found then count as old. List all partitions of the home, and only those, in the
  options, or an old mark can show as a new alarm then. An alarm that began while Home Assistant was down does
  not show in such a home.
- **Hunter Pro, an alarm while disarmed** (a 24-hour, smoke or flood zone): silenced at the keypad, it shows until somebody
  disarms in the app or the panel is armed again.

Open questions, for a real Force panel. First: does a zone with a silent alarm also send a burglary event (130)? Then it
would show. Does a zone keep its alarm mark after disarming and after arming again; are the
panic and duress marks set together with the alarm mark; which event does a loud panic send; does a keypad fire name its
partition; does an opened panic button report that it is open before it reports the alarm (then it shows as open for a
moment, the first time)? An output wired to a silent alarm shows as a switch that is on.

And for a real Hunter Pro: does a zone keep its mark after disarming, does it go at the next arming, does arming one
partition clear the other's mark, and does a duress code typed at the keypad mark a zone?

## Install

### Via HACS (recommended)

1. In HACS, open the three-dot menu and choose **Custom repositories**.
2. Add `https://github.com/nitaybz/ha-pima` with category **Integration**.
3. Install **PIMA Alarm**.
4. Restart Home Assistant.

### Manual

Copy the `custom_components/pima/` folder into your Home Assistant config directory, then restart.

## Configure

Open **Settings ▸ Devices & Services ▸ Add Integration**, search **PIMA Alarm**, and pick your panel family.

### Hunter Pro 32 / 96 / 144 (legacy `net4pro`)

The form opens with the panel pre-filled. If it does not, the integration scans your LAN, validates each candidate by reading a real PIMA frame, and prefills the host and port automatically. You fill in the access code; zone count and partition list are auto-detected if you leave them blank.

| Field | What to enter |
| --- | --- |
| Host / IP | Leave blank to auto-scan, or type the panel's address |
| TCP port | Auto-detected (4001 for `net4pro`, 10001 for Lantronix bridges, etc.) |
| Access code | User code, master code, or installer code. Many installs require the installer code for remote IP access. |
| Zone count | Leave on **Auto** (the panel tells us 96 vs 144) |
| Partitions | Leave blank to auto-detect, or list them (e.g. `1` or `1,2`) |

### Force / Vision (modern JSON protocol)

Force panels are TCP clients, so Home Assistant listens and the panel dials in. The integration auto-learns the account ID, installed zone count, partition list, zone names, user names, and fault state on the first connection.

1. Pick a free TCP port (default `9999`).
2. Enter the access code your panel accepts for remote operations.
3. Save. Home Assistant starts listening.
4. Open **PIMALINK 2.0** on the installer side, go to **Network**, and point the panel at your Home Assistant IP and the port you chose.
5. When the panel dials in, entities appear automatically.

## Services

| Service | What it does |
| --- | --- |
| `pima.bypass_zone` | Toggles the manual-bypass bit for a single zone. Works on both legacy and modern panels. |

## Events

The integration fires standard Home Assistant events you can use as automation triggers:

| Event | Fired when |
| --- | --- |
| `pima_alarm_triggered` | Any zone enters the alarmed state |
| `pima_zone_triggered` | A specific zone fires (includes `zone` and `at`) |

## Options

After setup, click **Configure** on the integration to adjust:

* Access code
* Partition list (extend if you have more than one)
* Polling interval (default 5 seconds, range 2 to 60)
* Whether Home Assistant prompts for the code in the UI before arming or disarming (off by default for RTI-style one-tap operation)

## Limitations and known gaps

The legacy `net4pro` protocol cannot tell an unconfigured partition apart from a real-but-currently-disarmed one. Both report `0x00`. We default to a single partition and let you extend the list via the options flow. The modern Force protocol does not have this limitation.

The Force protocol uses very small TCP frames at 2400-baud bridges, so the legacy frame parser includes a read-loop to assemble complete frames; this is automatic and transparent.

## Credits

* The legacy protocol implementation is based on the excellent reverse-engineered work by [Dror Eiger (deiger/Alarm)](https://github.com/deiger/Alarm), redistributed here under GPL-3.0-or-later.
* The Force JSON protocol is implemented from the official PIMA "Force Interface JSON Format Specification, Ver. 2.1".
* PIMA is a trademark of PIMA Electronic Systems Ltd. This integration has no affiliation with PIMA.

## Support the project

**ha-pima** is a free integration under GPL-3.0. It was built and is maintained by one person on personal time. Creating and maintaining Home Assistant integrations takes a lot of hours; if it helps you, a "Star" on GitHub or a small donation is hugely appreciated.

<a target="blank" href="https://www.paypal.me/nitaybz"><img src="https://img.shields.io/badge/PayPal-Donate-blue.svg?logo=paypal"/></a><br>
<a target="blank" href="https://www.patreon.com/nitaybz"><img src="https://img.shields.io/badge/PATREON-Become a patron-red.svg?logo=patreon"/></a><br>
<a target="blank" href="https://ko-fi.com/nitaybz"><img src="https://img.shields.io/badge/Ko--Fi-Buy%20me%20a%20coffee-29abe0.svg?logo=ko-fi"/></a>

## License

GPL-3.0-or-later. See [LICENSE](LICENSE).
