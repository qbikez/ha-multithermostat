# Safe thermostat

A Home Assistant custom integration (HACS) based on the core `generic_thermostat`
helper, with a temperature sensor fallback chain and a failsafe for when no
sensor is usable.

## Installation

1. In HACS, open the menu and choose **Custom repositories**.
2. Add `https://github.com/qbikez/ha-multithermostat` with category **Integration**.
3. Install **Safe thermostat** and restart Home Assistant.
4. Add it under **Settings > Devices & services**.

To install by hand instead, copy `custom_components/safe_thermostat` into the
`custom_components` folder of your Home Assistant configuration and restart.

## Setup

1. Give each temperature sensor you want to use a common label, for example
   `thermostat-temp`. A sensor qualifies if it has the temperature device class
   or reports in °C.
2. Add a **Safe thermostat** and enter the actuator (switch or fan) and that
   label.
3. Pick the sensors in the thermostat's three select entities:
   **Primary sensor**, **Fallback 1 sensor** and **Fallback 2 sensor**.

| Setting | Default | Meaning |
|---|---|---|
| Sensor timeout | 2 hours | A sensor whose last report is older than this is unhealthy. |
| Recovery delay | 5 minutes | How long a higher-priority source must stay healthy before it takes over again. |
| Failsafe on-time ratio | 0 | Fraction of each hour the actuator is on during failsafe. 0 keeps it off. |

## How the temperature is chosen

The thermostat uses the first usable source in this order:

1. Primary sensor
2. Fallback 1 sensor
3. Fallback 2 sensor
4. Median of the healthy labelled sensors not picked above
5. Failsafe

Switching to a lower source is immediate. Switching back up waits for the
recovery delay. A sensor is unhealthy when it is missing, `unavailable`,
`unknown`, not a number, or older than the sensor timeout. A sensor reporting a
wrong but numeric value is not detected.

If nothing is picked, the thermostat uses the median of all healthy labelled
sensors.

## Sensor entities

Each thermostat creates three sensors.

**Effective temperature** is the value the thermostat is controlling on. It is
`unknown` during failsafe.

| Attribute | Meaning |
|---|---|
| `source_step` | `primary`, `fallback_1`, `fallback_2`, `median` or `failsafe` |
| `active_sensor` | Entity supplying the value: a picked sensor or the median sensor |
| `sensors_used` | Sensors behind the value; for a median, the ones that went into it |
| `warnings` | Why the primary is not being used |

**Median temperature** is the median of the healthy labelled sensors that are
not picked as primary or fallback.

**Active thermometer** is the entity id of the thermometer the thermostat is
currently using: a picked sensor, or the median sensor when the median supplies
the value. It is `unknown` during failsafe.

The median sensor can be picked as primary or fallback, with or without the
label. It never counts itself, and sensors picked in the other slots are left
out of it too. Sensors created by this integration are never part of the
labelled set, so the effective temperature cannot be picked.

## YAML configuration

Thermostats configured in YAML have no select or sensor entities. They use the
median of the labelled sensors, then failsafe.

## Development

Tests need Linux, so they run in Docker through the `test` entry in
`.build.map.ps1`:

```powershell
qbuild test
```

## License

Apache License 2.0. See `LICENSE` and `NOTICE`. Contains code derived from
Home Assistant core, also Apache License 2.0.
