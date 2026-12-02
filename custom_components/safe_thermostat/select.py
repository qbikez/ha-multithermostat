# Derived from Home Assistant core (homeassistant/components/generic_thermostat, 2026.3.3), Apache License 2.0. Modified for safe_thermostat.
"""Primary and fallback sensor selects for a safe thermostat."""

from __future__ import annotations

from typing import Final

from homeassistant.components.select import SelectEntity
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import CONF_NAME
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.restore_state import RestoreEntity

from .const import CONF_SENSOR_LABEL, DOMAIN
from .sensor_source import (
    NONE_OPTION,
    SLOTS,
    SensorChoices,
    async_track_candidates,
    candidate_entity_ids,
)

SLOT_TITLES: Final = {
    "primary": "Primary sensor",
    "fallback_1": "Fallback 1 sensor",
    "fallback_2": "Fallback 2 sensor",
}


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensor selects of a config entry."""
    choices: SensorChoices = hass.data[DOMAIN][config_entry.entry_id]
    async_add_entities(
        SensorChoiceSelect(
            thermostat_name=config_entry.options[CONF_NAME],
            entry_id=config_entry.entry_id,
            slot=slot,
            label=config_entry.options[CONF_SENSOR_LABEL],
            choices=choices,
        )
        for slot in SLOTS
    )


class SensorChoiceSelect(SelectEntity, RestoreEntity):
    """Pick the primary or a fallback temperature sensor of a thermostat."""

    _attr_should_poll = False

    def __init__(
        self,
        *,
        thermostat_name: str,
        entry_id: str,
        slot: str,
        label: str,
        choices: SensorChoices,
    ) -> None:
        """Initialize the select."""
        self._attr_name = f"{thermostat_name} {SLOT_TITLES[slot]}"
        self._attr_unique_id = f"{entry_id}_{slot}"
        self._entry_id = entry_id
        self._attr_options = [NONE_OPTION]
        self._slot = slot
        self._label = label
        self._choices = choices

    @property
    def current_option(self) -> str:
        """Return the picked sensor, or none."""
        return self._choices.get(self._slot) or NONE_OPTION

    async def async_added_to_hass(self) -> None:
        """Restore the last pick and track label changes."""
        await super().async_added_to_hass()
        self._apply_candidates(
            candidate_entity_ids(self.hass, self._label, self._entry_id)
        )

        if (last_state := await self.async_get_last_state()) is not None and (
            last_state.state in self._attr_options and last_state.state != NONE_OPTION
        ):
            self._choices.async_set(self._slot, last_state.state)

        self.async_on_remove(
            async_track_candidates(
                self.hass, self._label, self._async_candidates_changed, self._entry_id
            )
        )
        self.async_on_remove(
            self._choices.async_add_listener(self._async_choice_changed)
        )

    @callback
    def _apply_candidates(self, candidates: frozenset[str]) -> None:
        """Refresh the options; a pick that left the label set is cleared."""
        self._attr_options = [NONE_OPTION, *sorted(candidates)]
        picked = self._choices.get(self._slot)
        if picked is not None and picked not in candidates:
            self._choices.async_set(self._slot, None)

    @callback
    def _async_candidates_changed(self, candidates: frozenset[str]) -> None:
        """Refresh the options when the label set changes."""
        self._apply_candidates(candidates)
        self.async_write_ha_state()

    @callback
    def _async_choice_changed(self) -> None:
        """Reflect a pick made elsewhere (service call, restore, reset)."""
        self.async_write_ha_state()

    async def async_select_option(self, option: str) -> None:
        """Pick a sensor for this slot."""
        self._choices.async_set(self._slot, None if option == NONE_OPTION else option)
