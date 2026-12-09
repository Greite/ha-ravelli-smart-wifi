# Ravelli Smart Wi-Fi for Home Assistant

Unofficial Home Assistant integration for Ravelli pellet stoves fitted with
the **Ravelli Smart Wi-Fi** module. It talks to the module on your local
network: no cloud account, no extra hardware.

This project is not affiliated with Ravelli or with the maker of the module.

> **Your stove uses the "Ravelli Wi-Fi" app instead?** That is another
> module. Use [Micronova Agua IOT](https://github.com/vincentwolsink/home_assistant_micronova_agua_iot).

## Supported stoves

The module reports the electronic board of the stove. Support depends on the
board, not on the commercial name of the stove.

| Board | Status |
|---|---|
| AIR-RDS | Verified on a real stove, reads and commands, firmware 0.51 |
| HYDRO-RDS | Written from the module's own web page, not tested on a stove. As on STILO: no status code was read on this board, so the status shows unknown, the thermostat always shows on, turning on, turning the schedule on and storing a program are refused, and turning off is always sent |
| ECO-RDS | Written from the module's own web page, not tested on a stove. As on HYDRO-RDS: the status shows unknown, the thermostat always shows on, turning on, turning the schedule on and storing a program are refused, and turning off is always sent |
| KTR-AIR BLDC | Checked by a user on a real stove, firmware 0.51: status and eco stop, on and off, target, power, schedule switch, clock, ambient temperature and front fan. Only the code 0 counts as off: final cleaning, eco stop and unknown codes count as on, so turning on is sent only from 0. Storing a program and alarms are not verified on this board. The ducting settings were read on a second stove against the vendor app and the remote; there, the rear left fan set from Home Assistant blew from the left duct. On a third stove, set up another way, the rear fan was read against the page of the module only |
| KTR-HYDRO | Checked by a user on a real stove, firmware 0.51: status, ambient and water temperatures, on and off, room and water targets, and clock. Only the code 0 counts as off: final cleaning, eco stop and unknown codes count as on, so turning on is sent only from 0. Turning the schedule on and storing a program stay refused: the schedule has two flags, one set by the remote and one by the page of the module, and which one starts the stove is not known. Manual mode and alarms are not verified on this board. No power level: the board has MIN and MAX instead |
| STILO | Written from the module's own web page, not tested on a stove. No status code was read on this board yet: the status shows unknown, the thermostat always shows on, and turning on, turning the schedule on and storing a program are refused. Turning off is always sent. The room temperature is not shown until it is read against the display of a stove, and the ducting settings are not shown |
| KTR-AIR | Checked by a user on a real stove over three cycles, firmware 0.51: status, eco stop and its restart, room temperature, on and off from Home Assistant (off while the stove works and during eco stop), and target, power and clock set from Home Assistant (the clock checked on the page of the module). Only the code 0 counts as off: final cleaning, eco stop, alarm and unknown codes count as on, so turning on is sent only from 0. An alarm (AL7, the refill latch left open too long) showed code 10 once: the thermostat stays on during an alarm, since what the stove does then is not known, and turning on is refused while the alarm register is not 0. Turning the schedule on and storing a program are refused: the schedule table said enabled while the stove showed its timer off, then disabled once after Chrono was turned off in the settings of the stove, and which flag starts the programs is not known. The ducting settings are not shown |
| AIR-TOUCH | Checked by a user on a real stove, firmware 0.51: status over two cycles started from the remote, the power level while working, and with the stove off the room temperature, and target and power set from Home Assistant. Only the code 0 counts as off: final cleaning and unknown codes count as on, so turning on is sent only from 0. Turning on from Home Assistant was checked by the owner at the stove; turning off from Home Assistant is reported by the owner to work in daily use. The alarm register read 9 on a single poll, three times, at two kinds of status change, while the remote showed no alarm; the module was polled every 5 seconds, and how long the value lasts is not known. The alarm sensors can show it with no alarm on the stove: depending on the polling interval, Home Assistant can miss it or show it until the next poll. A fresh read must show alarm register 3 at zero before Home Assistant can turn the stove on, regardless of the displayed sensor. The clock sync was not checked on this board. Turning the schedule on and storing a program stay refused: which schedule flag the stove follows was not read |
| Any other board | Refused at setup |

To find your board, open `http://<address of the module>/` in a browser: the
name is at the top of the page.

To report a problem with a stove that is set up, open an issue and attach the
diagnostics download of the device. The integration removes the addresses,
the network name, the identifiers of the device and of its entry, and the
names. It keeps every register value, so the clock of the stove, and the
times and temperatures of your programs; Home Assistant adds its version and
your time zone. Remove what you'd rather not share before you attach it.

If your board is refused at setup, there is no device to download from. Open
an issue and attach the output of this command, after removing the values of
`name`, `netatmo` and `tsense` from it:

```bash
curl -X POST -H "Content-Type: application/json; charset=utf-8" \
  -d "key=020&category=2" http://192.0.2.10/ajax/get-registers
```

## What you get

| Entity | What it does |
|---|---|
| Thermostat "Stove" | On and off, target temperature (5 to 40 °C), power level (1 to 5) as fan mode (not on KTR-HYDRO), manual mode as preset, and what the stove is doing (not on HYDRO-RDS, ECO-RDS and STILO, where it always shows on) |
| Thermostats "Ducting right" and "Ducting left" | Target (7 to 41 °C) and temperature of each ducted outlet, and the preset "External thermostat". Disabled by default: enable them if your stove has ducting. AIR-RDS only |
| Thermostat "Water" | Water target and temperature. HYDRO-RDS and KTR-HYDRO only |
| Sensor "Status" | Off, ignition, waiting for the flame, flame present, working, final cleaning or eco stop. On KTR-AIR: off, waiting to start, ignition, flame present, working, brazier cleaning (seen once, two hours into work, for up to a minute), final cleaning, eco stop and alarm; the code 3 shows as unknown. On KTR-AIR BLDC: off, waiting to start, ignition, flame present, working, final cleaning and eco stop; the codes 3 and 6 show as unknown. On KTR-HYDRO: off, waiting to start, ignition, working, final cleaning and eco stop; the codes 3, 4, 6 and 9 show as unknown. On AIR-TOUCH: off, waiting to start, ignition, waiting for the flame, flame present, working (modulation included) and final cleaning; the codes 6, 8 and 9 show as unknown, and 6 comes about every 30 minutes while the stove works. Always unknown on HYDRO-RDS, ECO-RDS and STILO. The raw code is an attribute |
| Sensor "Alarm message" and binary sensor "Alarm" | The alarm text of the stove, or "code N" with the raw alarm code when the module sends no text, and whether an alarm is active |
| Sensor "Ambient temperature" | In °C. On AIR-TOUCH, KTR-AIR, KTR-AIR BLDC and KTR-HYDRO, in whole degrees, and empty while the stove reports none; on KTR-AIR it follows the probe of the remote control, on KTR-AIR BLDC it can lag the remote control by several minutes, and on AIR-TOUCH it was seen one degree behind it. Always empty on STILO for now |
| Sensor "Front fan" | The front fan setting, 0 to 5 or auto, with the raw value as attribute. KTR-AIR BLDC only. Which register holds it depends on how the installer set up the ducting of the stove: only one setup was read so far, and on the others the sensor stays empty |
| Select "Rear left fan" | The rear left fan of the ducting, seen from the front of the stove: off, P1 to P5 or auto (the vendor app calls it "Vent. front" on one ducting setup, the page of the module calls it the rear fan on another). KTR-AIR BLDC only, and only on the two ducting setups it was read on; on another setup it is not created. On the second setup, whether setting it from Home Assistant moves the air was not checked yet. No register for the rear right fan was identified in the readings so far: it is not shown. Direction and split, which the vendor app also shows, are left out: on the stove read, they moved no air whatever was set |
| Sensor "Extractor speed" | In revolutions per minute. The conversion was checked on AIR-RDS and AIR-TOUCH only |
| Sensor "Water temperature" | In °C. HYDRO-RDS and KTR-HYDRO only |
| Sensor "Wi-Fi signal" | In dBm, disabled by default |
| Binary sensor "Flame" | Whether the flame is lit. Created only if your stove reports it. On KTR-AIR, KTR-AIR BLDC and KTR-HYDRO, it does not follow the visible flame: these stoves reported a flame in every phase, off included. On AIR-TOUCH it follows the flue gas temperature, not the flame: it can turn on before the flame is seen and stays on about 13 minutes after the fire is out. It is disabled by default on these four, and on HYDRO-RDS, ECO-RDS and STILO, when the device is first added |
| Binary sensor "Firmware update" | On when the module has an update to install |
| Number "Power level" | The same power level as the fan mode of the thermostat. Not on KTR-HYDRO |
| Numbers "Comfort climate delta" and "Comfort climate delay" | The comfort climate settings of the stove. Not on AIR-TOUCH, KTR-AIR, KTR-AIR BLDC, KTR-HYDRO and STILO |
| Switch "Schedule" | Makes the stove follow or ignore the programs it stores. On KTR-HYDRO, HYDRO-RDS, ECO-RDS, STILO, KTR-AIR and AIR-TOUCH it shows unknown when the schedule table and the status of the module disagree, and turning it on is refused: use the stove or its remote control |
| Calendar "Schedule" | Shows when the stove will run by itself. Like any calendar in Home Assistant, it is on only while a program runs: it does not tell whether the schedule is on, the switch does. While the switch shows unknown, the calendar shows every enabled program |
| Button "Synchronize clock" | Sets the clock of the stove to the time of Home Assistant |

<!-- ha-marketplace:exclude-start -->
## Installation

### With the Marketplace or HACS

The integration needs Home Assistant 2026.12 or later. Go to
**Settings > Marketplace**, search for **Ravelli Smart Wi-Fi** and download
it: you can set it up right away. On older versions, only the releases made
for them are offered: up to 2026.11.2 on Home Assistant 2026.11, and up to
2026.11.0 in HACS before it, where you restart Home Assistant after the
download. The button below opens the same page in your Home Assistant.

[![Open your Home Assistant instance and open a repository inside the Home Assistant Community Store.](https://my.home-assistant.io/badges/hacs_repository.svg)](https://my.home-assistant.io/redirect/hacs_repository/?owner=Greite&repository=ha-ravelli-smart-wifi&category=integration)

### By hand

Copy the folder `custom_components/ravelli_smart_wifi` into the
`custom_components` folder of your Home Assistant configuration, then restart
Home Assistant.
<!-- ha-marketplace:exclude-end -->

## Setup

1. Give the module a fixed address in your router.
2. In Home Assistant, go to **Settings > Devices & services > Add
   integration** and search for **Ravelli Smart Wi-Fi**.
3. Choose **Search the local network**, or enter the address yourself.

The search covers the networks Home Assistant is connected to, up to 1022
addresses each, and can take up to a minute.

To change the address later, use **Reconfigure** on the integration: the
entities and their history are kept.

The polling interval is in the options of the integration: 30 seconds by
default, from 10 to 300.

## Schedule actions

The stove stores six programs. Two actions edit them. Use the calendar to see
the result.

### `ravelli_smart_wifi.set_schedule_program`

```yaml
action: ravelli_smart_wifi.set_schedule_program
data:
  device_id: 0123456789abcdef0123456789abcdef
  slot: 2
  name: Morning
  start: "06:30:00"
  end: "08:00:00"
  temperature: 21
  power: 3
  weekdays: [mon, tue, wed, thu, fri]
```

| Field | Rule |
|---|---|
| `slot` | 1 to 6. A used slot is replaced |
| `name` | 1 to 15 characters. Accented letters are kept; control characters, such as a tab, are refused |
| `enabled` | Optional, true by default |
| `start`, `end` | Optional, on a quarter of an hour. Give one of them at least. `end` must be later than `start` |
| `temperature` | 5 to 40 °C. Not needed when `manual` is true |
| `manual` | Optional. Runs at the chosen power without a target temperature |
| `power` | 1 to 5 |
| `weekdays` | One or more of `mon`, `tue`, `wed`, `thu`, `fri`, `sat`, `sun` |

### `ravelli_smart_wifi.delete_schedule_program`

```yaml
action: ravelli_smart_wifi.delete_schedule_program
data:
  device_id: 0123456789abcdef0123456789abcdef
  slot: 2
```

## Safety

- **The module has no authentication.** Any device on your local network can
  turn the stove on. This is how the module works, with or without this
  integration. Keep it on a network you trust.
- The integration refuses to turn the stove off while it is igniting and the
  flame is not established, as the module's own page does. On HYDRO-RDS,
  ECO-RDS and STILO, no code was read as an ignition: off is always sent.
- The integration refuses to turn the stove on while it reports an alarm.
  Acknowledge the alarm on the stove itself, or turn the stove off from Home
  Assistant, then turn it on.
- It also refuses to turn the stove on while the module does not report the
  alarm register at all: turn the stove on from the stove itself. Turning it
  off from Home Assistant still works.
- A command is never sent twice. When the module does not answer, you get an
  error and nothing is retried.
- Only the settings listed above are written. There is no action that writes
  an arbitrary register.

A pellet stove is a combustion appliance. Do not start it remotely unless you
know the room is safe and the stove is ready to run.

## What to know about the stove

- With the comfort climate on, the stove goes to eco stop when the room
  reaches the target, and **restarts by itself** when the room cools down.
  Turning the thermostat off in Home Assistant takes it out of eco stop.
- The module does not tell "Travail" from "Modulation": both show as
  working.
- The module does not send the messages of the display of the stove, such
  as "Chargement excessif". Home Assistant cannot show them.
- The flue gas temperature is not available through the module.
- On AIR-RDS, the status codes 5 and 8 were never seen on a real stove. The
  code 9 was seen once, while the display of the stove showed the alarm
  "01-Black-out": the module sent 255 as the alarm code and no alarm text, so
  the sensor "Alarm message" showed "code 255". These codes show as unknown
  on AIR-RDS, and an alarm is still reported by the alarm sensors. On
  KTR-AIR BLDC, the code 8 is eco stop.
- The clock is set to the minute: the module has no seconds.
- On KTR-AIR BLDC, the module can keep old values of the room temperature,
  the target and the power for many minutes after they change on the remote
  control. Values written from Home Assistant reach the stove; the status is
  not affected.

## What is not verified yet

See [docs/hardware-verification.md](docs/hardware-verification.md) for the
list of points checked on a real stove and their results.

## Troubleshooting

| Message | Meaning |
|---|---|
| Nothing answers at this address. | Wrong address, stove unplugged, or module not connected to the Wi-Fi |
| A device answers at this address, but it is not a Ravelli Smart Wi-Fi module. | The address belongs to another device |
| Stove model N is not supported yet. Ask for it at https://github.com/Greite/ha-ravelli-smart-wifi/issues. | The board is not in the table above. Open an issue with the code N |

The diagnostics download of the device holds every register of the stove and
the schedule. Addresses, network name, identifiers and names are removed from
it; see "Supported stoves" for what it keeps.

### Debug logging

To see every answer of the module in the log, add this to
`configuration.yaml` and restart Home Assistant, or use **Enable debug
logging** on the page of the integration:

```yaml
logger:
  logs:
    custom_components.ravelli_smart_wifi: debug
```

Each request then logs its path, the HTTP status and the answer of the module.
The address of the module is never logged, and neither is the system status,
which holds the network name. The other answers hold the name given to the
stove, the names of the programs, `netatmo` (a free text) and `tsense` (the
MAC addresses of wireless probes): remove them before you post a log, or post
the diagnostics download instead of a debug log.

## Development

```bash
uv sync
uv run ruff format .
uv run ruff check .
uv run pytest
```

Tests run against a simulator of the module, `tests/fake_module.py`. No stove
is needed.

## Thanks

Thanks to [@nicolasquenard-cpu](https://github.com/nicolasquenard-cpu) for the
readings on a Ravelli Flexi 7 that made the KTR-AIR BLDC support possible
([#1](https://github.com/Greite/ha-ravelli-smart-wifi/issues/1)).

Thanks to [@piewankell](https://github.com/piewankell) for the readings
that made the KTR-HYDRO support possible
([#2](https://github.com/Greite/ha-ravelli-smart-wifi/issues/2)).

Thanks to [@martijnelzinga](https://github.com/martijnelzinga) for the
readings on a Ravelli Aria and the code that made the AIR-TOUCH support
possible ([#6](https://github.com/Greite/ha-ravelli-smart-wifi/pull/6)).

## Licence

MIT. See [LICENSE](LICENSE).

The Ravelli name and logo are trademarks of their owner. The images in
`custom_components/ravelli_smart_wifi/brand/` only identify the brand of the
stove in Home Assistant; the licence above does not cover them.
