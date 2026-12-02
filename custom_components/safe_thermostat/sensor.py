"""Effective and median temperature sensors of a safe thermostat."""

from __future__ import annotations

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .sensor_chain import ChainResult
from .sensor_source import chain_signal, median_unique_id


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the temperature sensors of a config entry."""
    name: str = config_entry.options[CONF_NAME]
    entry_id = config_entry.entry_id
    async_add_entities(
        [
            EffectiveTemperatureSensor(
                f"{name} Effective temperature",
                f"{entry_id}_effective_temperature",
                entry_id,
            ),
            MedianTemperatureSensor(
                f"{name} Median temperature", median_unique_id(entry_id), entry_id
            ),
        ]
    )


class _ChainSensor(SensorEntity):
    """Temperature published by a thermostat after each chain evaluation."""

    _attr_should_poll = False
    _attr_device_class = SensorDeviceClass.TEMPERATURE
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, name: str, unique_id: str, entry_id: str) -> None:
        """Initialize the sensor."""
        self._attr_name = name
        self._attr_unique_id = unique_id
        self._entry_id = entry_id

    async def async_added_to_hass(self) -> None:
        """Subscribe to the thermostat's results."""
        await super().async_added_to_hass()
        self.async_on_remove(
            async_dispatcher_connect(
                self.hass, chain_signal(self._entry_id), self._async_chain_result
            )
        )

    @property
    def native_unit_of_measurement(self) -> str:
        """Return the unit the thermostat works in."""
        return self.hass.config.units.temperature_unit

    @callback
    def _async_chain_result(self, result: ChainResult) -> None:
        """Publish a new chain result."""
        self._apply(result)
        self.async_write_ha_state()

    def _apply(self, result: ChainResult) -> None:
        """Take over the values of a chain result."""
        raise NotImplementedError


class EffectiveTemperatureSensor(_ChainSensor):
    """The temperature the thermostat is controlling on, and where it came from."""

    def _apply(self, result: ChainResult) -> None:
        """Take over the selected temperature; unknown during failsafe."""
        self._attr_native_value = result.temperature
        self._attr_extra_state_attributes = {
            "source_step": result.step,
            "active_sensor": result.active_sensor,
            "sensors_used": list(result.sensors_used),
            "warnings": list(result.warnings),
        }


class MedianTemperatureSensor(_ChainSensor):
    """Median of the healthy labelled sensors that are not picked in the chain."""

    def _apply(self, result: ChainResult) -> None:
        """Take over the median; unknown when no sensor contributes."""
        self._attr_native_value = result.median
