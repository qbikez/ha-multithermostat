# Derived from Home Assistant core (homeassistant/components/generic_thermostat, 2026.3.3), Apache License 2.0. Modified for safe_thermostat.
"""Config flow for Safe thermostat."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, cast

import voluptuous as vol

from homeassistant.components import fan, switch
from homeassistant.const import CONF_NAME, DEGREE
from homeassistant.helpers import selector
from homeassistant.helpers.schema_config_entry_flow import (
    SchemaConfigFlowHandler,
    SchemaFlowError,
    SchemaFlowFormStep,
)

from .const import (
    CONF_AC_MODE,
    CONF_COLD_TOLERANCE,
    CONF_FAILSAFE_ON_RATIO,
    CONF_HEATER,
    CONF_HOT_TOLERANCE,
    CONF_KEEP_ALIVE,
    CONF_MAX_TEMP,
    CONF_MIN_DUR,
    CONF_MIN_TEMP,
    CONF_PRESETS,
    CONF_RECOVERY_DELAY,
    CONF_SENSOR_LABEL,
    CONF_SENSOR_TIMEOUT,
    DEFAULT_TOLERANCE,
    DOMAIN,
)

DEFAULT_SENSOR_TIMEOUT_SELECTOR = {"hours": 2, "minutes": 0, "seconds": 0}
DEFAULT_RECOVERY_DELAY_SELECTOR = {"hours": 0, "minutes": 5, "seconds": 0}

OPTIONS_SCHEMA = {
    vol.Required(CONF_AC_MODE): selector.BooleanSelector(
        selector.BooleanSelectorConfig(),
    ),
    vol.Required(CONF_SENSOR_LABEL): selector.TextSelector(),
    vol.Required(CONF_HEATER): selector.EntitySelector(
        selector.EntitySelectorConfig(domain=[fan.DOMAIN, switch.DOMAIN])
    ),
    vol.Required(
        CONF_SENSOR_TIMEOUT, default=DEFAULT_SENSOR_TIMEOUT_SELECTOR
    ): selector.DurationSelector(selector.DurationSelectorConfig(allow_negative=False)),
    vol.Required(
        CONF_RECOVERY_DELAY, default=DEFAULT_RECOVERY_DELAY_SELECTOR
    ): selector.DurationSelector(selector.DurationSelectorConfig(allow_negative=False)),
    vol.Required(CONF_FAILSAFE_ON_RATIO, default=0): selector.NumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX, min=0, max=1, step=0.01
        )
    ),
    vol.Required(
        CONF_COLD_TOLERANCE, default=DEFAULT_TOLERANCE
    ): selector.NumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX, unit_of_measurement=DEGREE, step=0.1
        )
    ),
    vol.Required(
        CONF_HOT_TOLERANCE, default=DEFAULT_TOLERANCE
    ): selector.NumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX, unit_of_measurement=DEGREE, step=0.1
        )
    ),
    vol.Optional(CONF_MIN_DUR): selector.DurationSelector(
        selector.DurationSelectorConfig(allow_negative=False)
    ),
    vol.Optional(CONF_KEEP_ALIVE): selector.DurationSelector(
        selector.DurationSelectorConfig(allow_negative=False)
    ),
    vol.Optional(CONF_MIN_TEMP): selector.NumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX, unit_of_measurement=DEGREE, step=0.1
        )
    ),
    vol.Optional(CONF_MAX_TEMP): selector.NumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX, unit_of_measurement=DEGREE, step=0.1
        )
    ),
}

PRESETS_SCHEMA = {
    vol.Optional(v): selector.NumberSelector(
        selector.NumberSelectorConfig(
            mode=selector.NumberSelectorMode.BOX, unit_of_measurement=DEGREE, step=0.1
        )
    )
    for v in CONF_PRESETS.values()
}

CONFIG_SCHEMA = {
    vol.Required(CONF_NAME): selector.TextSelector(),
    **OPTIONS_SCHEMA,
}


async def _async_validate_sensor_label(
    _handler: Any, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Reject an empty sensor label and strip surrounding whitespace."""
    label = str(user_input[CONF_SENSOR_LABEL]).strip()
    if not label:
        raise SchemaFlowError("sensor_label_empty")
    return {**user_input, CONF_SENSOR_LABEL: label}


CONFIG_FLOW = {
    "user": SchemaFlowFormStep(
        vol.Schema(CONFIG_SCHEMA),
        next_step="presets",
        validate_user_input=_async_validate_sensor_label,
    ),
    "presets": SchemaFlowFormStep(vol.Schema(PRESETS_SCHEMA)),
}

OPTIONS_FLOW = {
    "init": SchemaFlowFormStep(
        vol.Schema(OPTIONS_SCHEMA),
        next_step="presets",
        validate_user_input=_async_validate_sensor_label,
    ),
    "presets": SchemaFlowFormStep(vol.Schema(PRESETS_SCHEMA)),
}


class ConfigFlowHandler(SchemaConfigFlowHandler, domain=DOMAIN):
    """Handle a config or options flow."""

    MINOR_VERSION = 2

    config_flow = CONFIG_FLOW
    options_flow = OPTIONS_FLOW
    options_flow_reloads = True

    def async_config_entry_title(self, options: Mapping[str, Any]) -> str:
        """Return config entry title."""
        return cast(str, options["name"])
