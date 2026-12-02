# Safe thermostat

A Home Assistant custom integration (HACS) that is currently a copy of the core
`generic_thermostat` helper, renamed to the `safe_thermostat` domain.

Planned additions (not yet implemented):

- Sensor fallback chain for the temperature input.
- Failsafe behaviour when sensors are unavailable.

## Installation

1. In HACS, open the menu and choose **Custom repositories**.
2. Add `https://github.com/OWNER/ha-multithermostat` with category **Integration**.
3. Install **Safe thermostat** and restart Home Assistant.
4. Add it under **Settings > Devices & services**.

## License

Apache License 2.0. See `LICENSE` and `NOTICE`. Contains code derived from
Home Assistant core, also Apache License 2.0.
