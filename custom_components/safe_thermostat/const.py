# Derived from Home Assistant core (homeassistant/components/generic_thermostat, 2026.3.3), Apache License 2.0. Modified for safe_thermostat.
"""Constants for the Safe thermostat helper."""

from datetime import timedelta

from homeassistant.components.climate import (
    PRESET_ACTIVITY,
    PRESET_AWAY,
    PRESET_COMFORT,
    PRESET_ECO,
    PRESET_HOME,
    PRESET_SLEEP,
)
from homeassistant.const import Platform

DOMAIN = "safe_thermostat"

PLATFORMS = [Platform.CLIMATE, Platform.SELECT, Platform.SENSOR]

CONF_AC_MODE = "ac_mode"
CONF_COLD_TOLERANCE = "cold_tolerance"
CONF_HEATER = "heater"
CONF_HOT_TOLERANCE = "hot_tolerance"
CONF_MAX_TEMP = "max_temp"
CONF_MIN_DUR = "min_cycle_duration"
CONF_MIN_TEMP = "min_temp"
CONF_PRESETS = {
    p: f"{p}_temp"
    for p in (
        PRESET_AWAY,
        PRESET_COMFORT,
        PRESET_ECO,
        PRESET_HOME,
        PRESET_SLEEP,
        PRESET_ACTIVITY,
    )
}
CONF_KEEP_ALIVE = "keep_alive"
CONF_SENSOR_LABEL = "sensor_label"
CONF_SENSOR_TIMEOUT = "sensor_timeout"
CONF_RECOVERY_DELAY = "recovery_delay"
CONF_FAILSAFE_ON_RATIO = "failsafe_on_ratio"
DEFAULT_TOLERANCE = 0.3
DEFAULT_SENSOR_TIMEOUT = timedelta(hours=2)
DEFAULT_RECOVERY_DELAY = timedelta(minutes=5)
DEFAULT_FAILSAFE_ON_RATIO = 0.0
