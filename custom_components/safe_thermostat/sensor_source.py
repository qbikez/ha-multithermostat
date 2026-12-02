# Derived from Home Assistant core (homeassistant/components/generic_thermostat, 2026.3.3), Apache License 2.0. Modified for safe_thermostat.
"""Temperature sensor candidates and primary/fallback choices for a safe thermostat.

Candidates are the sensor entities that carry the configured entity registry
label. The primary and fallback choices are picked per thermostat through the
select entities and shared with the thermostat through ``SensorChoices``.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from homeassistant.components.sensor import DOMAIN as SENSOR_DOMAIN, SensorDeviceClass
from homeassistant.const import (
    ATTR_DEVICE_CLASS,
    ATTR_UNIT_OF_MEASUREMENT,
    UnitOfTemperature,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

SLOTS: Final = ("primary", "fallback_1", "fallback_2")
NONE_OPTION: Final = "none"


def _label_id(hass: HomeAssistant, label: str) -> str | None:
    """Return the label id matching a label id or a label name (case-insensitive)."""
    wanted = label.strip().casefold()
    for entry in lr.async_get(hass).async_list_labels():
        if entry.label_id == wanted or entry.name.casefold() == wanted:
            return entry.label_id
    return None


def _is_temperature(hass: HomeAssistant, entry: er.RegistryEntry) -> bool:
    """Return True if the sensor reports temperature (device class or °C unit)."""
    state = hass.states.get(entry.entity_id)
    if state is not None:
        return (
            state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.TEMPERATURE
            or state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
            == UnitOfTemperature.CELSIUS
        )
    return (entry.device_class or entry.original_device_class) == (
        SensorDeviceClass.TEMPERATURE
    )


def candidate_entity_ids(hass: HomeAssistant, label: str) -> frozenset[str]:
    """Return the temperature sensors carrying the label (matched by name or id)."""
    label_id = _label_id(hass, label)
    if label_id is None:
        return frozenset()
    return frozenset(
        entry.entity_id
        for entry in er.async_get(hass).entities.values()
        if label_id in entry.labels
        and entry.domain == SENSOR_DOMAIN
        and _is_temperature(hass, entry)
    )


@callback
def async_track_candidates(
    hass: HomeAssistant,
    label: str,
    action: Callable[[frozenset[str]], None],
) -> CALLBACK_TYPE:
    """Call ``action`` with the new candidate set whenever it changes.

    Reacts to entity registry and label registry changes. Changes of the
    temperature state itself are not tracked here.
    """
    current = candidate_entity_ids(hass, label)

    @callback
    def _refresh(_event: Event | None = None) -> None:
        nonlocal current
        new = candidate_entity_ids(hass, label)
        if new != current:
            current = new
            action(new)

    unsub_entities = hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, _refresh)
    unsub_labels = hass.bus.async_listen(lr.EVENT_LABEL_REGISTRY_UPDATED, _refresh)

    @callback
    def _unsub() -> None:
        unsub_entities()
        unsub_labels()

    return _unsub


class SensorChoices:
    """Primary and fallback sensor picks of one thermostat."""

    def __init__(self) -> None:
        """Initialize with nothing picked."""
        self._choices: dict[str, str | None] = dict.fromkeys(SLOTS)
        self._listeners: list[Callable[[], None]] = []

    def get(self, slot: str) -> str | None:
        """Return the entity id picked for a slot, or None if unset."""
        return self._choices[slot]

    @callback
    def async_set(self, slot: str, entity_id: str | None) -> None:
        """Set the pick of a slot and notify listeners on change."""
        if self._choices[slot] == entity_id:
            return
        self._choices[slot] = entity_id
        for listener in list(self._listeners):
            listener()

    @callback
    def async_add_listener(self, listener: Callable[[], None]) -> CALLBACK_TYPE:
        """Call ``listener`` after every change; return the unsubscribe callable."""
        self._listeners.append(listener)

        @callback
        def _remove() -> None:
            self._listeners.remove(listener)

        return _remove
