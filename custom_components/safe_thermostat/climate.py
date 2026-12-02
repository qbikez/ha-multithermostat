# Derived from Home Assistant core (homeassistant/components/generic_thermostat, 2026.3.3), Apache License 2.0. Modified for safe_thermostat.
"""Adds support for safe thermostat units."""

from __future__ import annotations

import asyncio
from collections.abc import Mapping
from datetime import datetime, timedelta
import logging
from typing import Any

import voluptuous as vol

from homeassistant.components.climate import (
    ATTR_PRESET_MODE,
    PLATFORM_SCHEMA as CLIMATE_PLATFORM_SCHEMA,
    PRESET_NONE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_TEMPERATURE,
    CONF_NAME,
    CONF_UNIQUE_ID,
    EVENT_HOMEASSISTANT_START,
    PRECISION_HALVES,
    PRECISION_TENTHS,
    PRECISION_WHOLE,
    SERVICE_TURN_OFF,
    SERVICE_TURN_ON,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
    UnitOfTemperature,
)
from homeassistant.core import (
    DOMAIN as HOMEASSISTANT_DOMAIN,
    CALLBACK_TYPE,
    CoreState,
    Event,
    EventStateChangedData,
    HomeAssistant,
    callback,
)
from homeassistant.exceptions import ConditionError
from homeassistant.helpers import condition, config_validation as cv
from homeassistant.helpers.device import async_entity_id_to_device
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.entity_platform import (
    AddConfigEntryEntitiesCallback,
    AddEntitiesCallback,
)
from homeassistant.helpers.event import (
    async_track_state_change_event,
    async_track_state_report_event,
    async_track_time_interval,
)
from homeassistant.helpers.reload import async_setup_reload_service
from homeassistant.helpers.restore_state import RestoreEntity
from homeassistant.helpers.typing import ConfigType, DiscoveryInfoType, VolDictType
from homeassistant.util import dt as dt_util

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
    DEFAULT_FAILSAFE_ON_RATIO,
    DEFAULT_RECOVERY_DELAY,
    DEFAULT_SENSOR_TIMEOUT,
    DEFAULT_TOLERANCE,
    DOMAIN,
    PLATFORMS,
)
from .failsafe import FailsafePolicy
from .sensor_chain import ChainResult, SensorChain, SensorReading
from .sensor_source import (
    SLOTS,
    SensorChoices,
    async_track_candidates,
    candidate_entity_ids,
    chain_signal,
    median_entity_id,
)

_LOGGER = logging.getLogger(__name__)

DEFAULT_NAME = "Safe thermostat"
SENSOR_CHECK_INTERVAL = timedelta(minutes=1)

CONF_INITIAL_HVAC_MODE = "initial_hvac_mode"
CONF_PRECISION = "precision"
CONF_TARGET_TEMP = "target_temp"
CONF_TEMP_STEP = "target_temp_step"


PRESETS_SCHEMA: VolDictType = {
    vol.Optional(v): vol.Coerce(float) for v in CONF_PRESETS.values()
}

PLATFORM_SCHEMA_COMMON = vol.Schema(
    {
        vol.Required(CONF_HEATER): cv.entity_id,
        vol.Required(CONF_SENSOR_LABEL): cv.string,
        vol.Optional(CONF_SENSOR_TIMEOUT, default=DEFAULT_SENSOR_TIMEOUT): cv.positive_time_period,
        vol.Optional(CONF_RECOVERY_DELAY, default=DEFAULT_RECOVERY_DELAY): cv.positive_time_period,
        vol.Optional(CONF_FAILSAFE_ON_RATIO, default=DEFAULT_FAILSAFE_ON_RATIO): vol.All(
            vol.Coerce(float), vol.Range(min=0, max=1)
        ),
        vol.Optional(CONF_AC_MODE): cv.boolean,
        vol.Optional(CONF_MAX_TEMP): vol.Coerce(float),
        vol.Optional(CONF_MIN_DUR): cv.positive_time_period,
        vol.Optional(CONF_MIN_TEMP): vol.Coerce(float),
        vol.Optional(CONF_NAME, default=DEFAULT_NAME): cv.string,
        vol.Optional(CONF_COLD_TOLERANCE, default=DEFAULT_TOLERANCE): vol.Coerce(float),
        vol.Optional(CONF_HOT_TOLERANCE, default=DEFAULT_TOLERANCE): vol.Coerce(float),
        vol.Optional(CONF_TARGET_TEMP): vol.Coerce(float),
        vol.Optional(CONF_KEEP_ALIVE): cv.positive_time_period,
        vol.Optional(CONF_INITIAL_HVAC_MODE): vol.In(
            [HVACMode.COOL, HVACMode.HEAT, HVACMode.OFF]
        ),
        vol.Optional(CONF_PRECISION): vol.All(
            vol.Coerce(float),
            vol.In([PRECISION_TENTHS, PRECISION_HALVES, PRECISION_WHOLE]),
        ),
        vol.Optional(CONF_TEMP_STEP): vol.All(
            vol.In([PRECISION_TENTHS, PRECISION_HALVES, PRECISION_WHOLE])
        ),
        vol.Optional(CONF_UNIQUE_ID): cv.string,
        **PRESETS_SCHEMA,
    }
)


PLATFORM_SCHEMA = CLIMATE_PLATFORM_SCHEMA.extend(PLATFORM_SCHEMA_COMMON.schema)


async def async_setup_entry(
    hass: HomeAssistant,
    config_entry: ConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Initialize config entry."""
    await _async_setup_config(
        hass,
        PLATFORM_SCHEMA_COMMON(dict(config_entry.options)),
        config_entry.entry_id,
        hass.data[DOMAIN][config_entry.entry_id],
        async_add_entities,
    )


async def async_setup_platform(
    hass: HomeAssistant,
    config: ConfigType,
    async_add_entities: AddEntitiesCallback,
    discovery_info: DiscoveryInfoType | None = None,
) -> None:
    """Set up the safe thermostat platform."""

    await async_setup_reload_service(hass, DOMAIN, PLATFORMS)
    # YAML thermostats have no select entities, so no primary/fallback picks.
    await _async_setup_config(
        hass, config, config.get(CONF_UNIQUE_ID), SensorChoices(), async_add_entities
    )


async def _async_setup_config(
    hass: HomeAssistant,
    config: Mapping[str, Any],
    unique_id: str | None,
    choices: SensorChoices,
    async_add_entities: AddEntitiesCallback | AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the safe thermostat platform."""

    name: str = config[CONF_NAME]
    heater_entity_id: str = config[CONF_HEATER]
    sensor_label: str = config[CONF_SENSOR_LABEL]
    sensor_timeout: timedelta = config[CONF_SENSOR_TIMEOUT]
    recovery_delay: timedelta = config[CONF_RECOVERY_DELAY]
    failsafe_on_ratio: float = config[CONF_FAILSAFE_ON_RATIO]
    min_temp: float | None = config.get(CONF_MIN_TEMP)
    max_temp: float | None = config.get(CONF_MAX_TEMP)
    target_temp: float | None = config.get(CONF_TARGET_TEMP)
    ac_mode: bool | None = config.get(CONF_AC_MODE)
    min_cycle_duration: timedelta | None = config.get(CONF_MIN_DUR)
    cold_tolerance: float = config[CONF_COLD_TOLERANCE]
    hot_tolerance: float = config[CONF_HOT_TOLERANCE]
    keep_alive: timedelta | None = config.get(CONF_KEEP_ALIVE)
    initial_hvac_mode: HVACMode | None = config.get(CONF_INITIAL_HVAC_MODE)
    presets: dict[str, float] = {
        key: config[value] for key, value in CONF_PRESETS.items() if value in config
    }
    precision: float | None = config.get(CONF_PRECISION)
    target_temperature_step: float | None = config.get(CONF_TEMP_STEP)
    unit = hass.config.units.temperature_unit

    async_add_entities(
        [
            SafeThermostat(
                hass,
                name=name,
                heater_entity_id=heater_entity_id,
                sensor_label=sensor_label,
                choices=choices,
                sensor_timeout=sensor_timeout,
                recovery_delay=recovery_delay,
                failsafe_on_ratio=failsafe_on_ratio,
                min_temp=min_temp,
                max_temp=max_temp,
                target_temp=target_temp,
                ac_mode=ac_mode,
                min_cycle_duration=min_cycle_duration,
                cold_tolerance=cold_tolerance,
                hot_tolerance=hot_tolerance,
                keep_alive=keep_alive,
                initial_hvac_mode=initial_hvac_mode,
                presets=presets,
                precision=precision,
                target_temperature_step=target_temperature_step,
                unit=unit,
                unique_id=unique_id,
            )
        ]
    )


class SafeThermostat(ClimateEntity, RestoreEntity):
    """Representation of a Safe thermostat device."""

    _attr_should_poll = False

    def __init__(
        self,
        hass: HomeAssistant,
        *,
        name: str,
        heater_entity_id: str,
        sensor_label: str,
        choices: SensorChoices,
        sensor_timeout: timedelta,
        recovery_delay: timedelta,
        failsafe_on_ratio: float,
        min_temp: float | None,
        max_temp: float | None,
        target_temp: float | None,
        ac_mode: bool | None,
        min_cycle_duration: timedelta | None,
        cold_tolerance: float,
        hot_tolerance: float,
        keep_alive: timedelta | None,
        initial_hvac_mode: HVACMode | None,
        presets: dict[str, float],
        precision: float | None,
        target_temperature_step: float | None,
        unit: UnitOfTemperature,
        unique_id: str | None,
    ) -> None:
        """Initialize the thermostat."""
        self._attr_name = name
        self.heater_entity_id = heater_entity_id
        self._sensor_label = sensor_label
        self._choices = choices
        self._sensor_timeout = sensor_timeout
        self._recovery_delay = recovery_delay
        self._failsafe = FailsafePolicy(failsafe_on_ratio)
        self._failsafe_since: datetime | None = None
        self._candidates: frozenset[str] = frozenset()
        self._chain_result: ChainResult | None = None
        self._sensor_unsubs: list[CALLBACK_TYPE] = []
        self._chain = self._build_chain()
        self.device_entry = async_entity_id_to_device(
            hass,
            heater_entity_id,
        )
        self.ac_mode = ac_mode
        self.min_cycle_duration = min_cycle_duration
        self._cold_tolerance = cold_tolerance
        self._hot_tolerance = hot_tolerance
        self._keep_alive = keep_alive
        self._hvac_mode = initial_hvac_mode
        self._saved_target_temp = target_temp or next(iter(presets.values()), None)
        self._temp_precision = precision
        self._temp_target_temperature_step = target_temperature_step
        if self.ac_mode:
            self._attr_hvac_modes = [HVACMode.COOL, HVACMode.OFF]
        else:
            self._attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
        self._active = False
        self._cur_temp: float | None = None
        self._temp_lock = asyncio.Lock()
        self._min_temp = min_temp
        self._max_temp = max_temp
        self._attr_preset_mode = PRESET_NONE
        self._target_temp = target_temp
        self._attr_temperature_unit = unit
        self._attr_unique_id = unique_id
        self._attr_supported_features = (
            ClimateEntityFeature.TARGET_TEMPERATURE
            | ClimateEntityFeature.TURN_OFF
            | ClimateEntityFeature.TURN_ON
        )
        if len(presets):
            self._attr_supported_features |= ClimateEntityFeature.PRESET_MODE
            self._attr_preset_modes = [PRESET_NONE, *presets.keys()]
        else:
            self._attr_preset_modes = [PRESET_NONE]
        self._presets = presets
        self._presets_inv = {v: k for k, v in presets.items()}

    async def async_added_to_hass(self) -> None:
        """Run when entity about to be added."""
        await super().async_added_to_hass()

        # Add listener
        self.async_on_remove(
            async_track_state_change_event(
                self.hass, [self.heater_entity_id], self._async_switch_changed
            )
        )
        self._candidates = candidate_entity_ids(self.hass, self._sensor_label)
        self.async_on_remove(self._async_unsubscribe_sensors)
        self._async_subscribe_sensors()
        self.async_on_remove(
            async_track_candidates(
                self.hass, self._sensor_label, self._async_candidates_changed
            )
        )
        self.async_on_remove(
            self._choices.async_add_listener(self._async_choices_changed)
        )
        self.async_on_remove(
            async_track_time_interval(
                self.hass, self._async_evaluate_sensors, SENSOR_CHECK_INTERVAL
            )
        )

        if self._keep_alive:
            self.async_on_remove(
                async_track_time_interval(
                    self.hass, self._async_control_heating, self._keep_alive
                )
            )

        @callback
        def _async_startup(_: Event | None = None) -> None:
            """Init on startup."""
            self.hass.async_create_task(
                self._async_evaluate_sensors(), eager_start=True
            )
            switch_state = self.hass.states.get(self.heater_entity_id)
            if switch_state and switch_state.state not in (
                STATE_UNAVAILABLE,
                STATE_UNKNOWN,
            ):
                self.hass.async_create_task(
                    self._check_switch_initial_state(), eager_start=True
                )

        if self.hass.state is CoreState.running:
            _async_startup()
        else:
            self.hass.bus.async_listen_once(EVENT_HOMEASSISTANT_START, _async_startup)

        # Check If we have an old state
        if (old_state := await self.async_get_last_state()) is not None:
            # If we have no initial temperature, restore
            if self._target_temp is None:
                # If we have a previously saved temperature
                if old_state.attributes.get(ATTR_TEMPERATURE) is None:
                    if self.ac_mode:
                        self._target_temp = self.max_temp
                    else:
                        self._target_temp = self.min_temp
                    _LOGGER.warning(
                        "Undefined target temperature, falling back to %s",
                        self._target_temp,
                    )
                else:
                    self._target_temp = float(old_state.attributes[ATTR_TEMPERATURE])
            if (
                self.preset_modes
                and old_state.attributes.get(ATTR_PRESET_MODE) in self.preset_modes
            ):
                self._attr_preset_mode = old_state.attributes.get(ATTR_PRESET_MODE)
            if not self._hvac_mode and old_state.state:
                self._hvac_mode = HVACMode(old_state.state)

        else:
            # No previous state, try and restore defaults
            if self._target_temp is None:
                if self.ac_mode:
                    self._target_temp = self.max_temp
                else:
                    self._target_temp = self.min_temp
            _LOGGER.warning(
                "No previously saved temperature, setting to %s", self._target_temp
            )

        # Set default state to off
        if not self._hvac_mode:
            self._hvac_mode = HVACMode.OFF

    @property
    def precision(self) -> float:
        """Return the precision of the system."""
        if self._temp_precision is not None:
            return self._temp_precision
        return super().precision

    @property
    def target_temperature_step(self) -> float:
        """Return the supported step of target temperature."""
        if self._temp_target_temperature_step is not None:
            return self._temp_target_temperature_step
        # if a target_temperature_step is not defined, fallback to equal the precision
        return self.precision

    @property
    def current_temperature(self) -> float | None:
        """Return the sensor temperature."""
        return self._cur_temp

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return how the temperature was chosen and whether the failsafe runs."""
        result = self._chain_result
        return {
            "step": result.step if result else None,
            "sensors_used": list(result.sensors_used) if result else [],
            "candidates": sorted(self._candidates),
            "warnings": list(result.warnings) if result else [],
            "failsafe_active": self._failsafe_since is not None,
        }

    @property
    def hvac_mode(self) -> HVACMode | None:
        """Return current operation."""
        return self._hvac_mode

    @property
    def hvac_action(self) -> HVACAction:
        """Return the current running hvac operation if supported.

        Need to be one of CURRENT_HVAC_*.
        """
        if self._hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        if not self._is_device_active:
            return HVACAction.IDLE
        if self.ac_mode:
            return HVACAction.COOLING
        return HVACAction.HEATING

    @property
    def target_temperature(self) -> float | None:
        """Return the temperature we try to reach."""
        return self._target_temp

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set hvac mode."""
        if hvac_mode == HVACMode.HEAT:
            self._hvac_mode = HVACMode.HEAT
            await self._async_control_heating(force=True)
        elif hvac_mode == HVACMode.COOL:
            self._hvac_mode = HVACMode.COOL
            await self._async_control_heating(force=True)
        elif hvac_mode == HVACMode.OFF:
            self._hvac_mode = HVACMode.OFF
            if self._is_device_active:
                await self._async_heater_turn_off()
        else:
            _LOGGER.error("Unrecognized hvac mode: %s", hvac_mode)
            return
        # Ensure we update the current operation after changing the mode
        self.async_write_ha_state()

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set new target temperature."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is None:
            return
        self._attr_preset_mode = self._presets_inv.get(temperature, PRESET_NONE)
        self._target_temp = temperature
        await self._async_control_heating(force=True)
        self.async_write_ha_state()

    @property
    def min_temp(self) -> float:
        """Return the minimum temperature."""
        if self._min_temp is not None:
            return self._min_temp

        # get default temp from super class
        return super().min_temp

    @property
    def max_temp(self) -> float:
        """Return the maximum temperature."""
        if self._max_temp is not None:
            return self._max_temp

        # Get default temp from super class
        return super().max_temp

    def _build_chain(self) -> SensorChain:
        """Build the sensor chain from the current primary/fallback picks."""
        primary, fallback_1, fallback_2 = (self._choices.get(s) for s in SLOTS)
        return SensorChain(
            primary,
            fallback_1,
            fallback_2,
            self._sensor_timeout,
            self._recovery_delay,
        )

    def _chosen_entity_ids(self) -> set[str]:
        """Return the picked entity ids whose states the chain reads."""
        picked = {eid for slot in SLOTS if (eid := self._choices.get(slot))}
        # The chain computes the median itself. Listening to its sensor would loop.
        return picked - {median_entity_id(self.hass, self.unique_id)}

    @callback
    def _async_subscribe_sensors(self) -> None:
        """Listen to state changes and reports of chain entities and candidates."""
        self._async_unsubscribe_sensors()
        entity_ids = sorted({*self._candidates, *self._chosen_entity_ids()})
        if not entity_ids:
            return
        self._sensor_unsubs = [
            async_track_state_change_event(
                self.hass, entity_ids, self._async_sensor_event
            ),
            async_track_state_report_event(
                self.hass, entity_ids, self._async_sensor_event
            ),
        ]

    @callback
    def _async_unsubscribe_sensors(self) -> None:
        """Stop listening to sensor entities."""
        for unsub in self._sensor_unsubs:
            unsub()
        self._sensor_unsubs = []

    @callback
    def _async_candidates_changed(self, candidates: frozenset[str]) -> None:
        """Re-subscribe and re-evaluate after the label set changed."""
        self._candidates = candidates
        self._async_subscribe_sensors()
        self.hass.async_create_task(self._async_evaluate_sensors(), eager_start=True)

    @callback
    def _async_choices_changed(self) -> None:
        """Rebuild the chain after a primary/fallback pick changed."""
        self._chain = self._build_chain()
        self._async_subscribe_sensors()
        self.hass.async_create_task(self._async_evaluate_sensors(), eager_start=True)

    async def _async_sensor_event(self, _event: Event) -> None:
        """Handle a state change or report of a sensor."""
        await self._async_evaluate_sensors()

    async def _async_evaluate_sensors(self, _now: datetime | None = None) -> None:
        """Run the sensor chain and drive either normal control or the failsafe."""
        now = dt_util.utcnow()
        readings: dict[str, SensorReading] = {}
        for entity_id in {*self._candidates, *self._chosen_entity_ids()}:
            state = self.hass.states.get(entity_id)
            if state is None:
                readings[entity_id] = SensorReading(entity_id, None, now)
            else:
                readings[entity_id] = SensorReading(
                    entity_id, state.state, state.last_reported
                )

        self._chain_result = self._chain.evaluate(
            now,
            readings,
            self._candidates,
            median_entity_id(self.hass, self.unique_id),
        )
        if self.unique_id is not None:
            async_dispatcher_send(
                self.hass, chain_signal(self.unique_id), self._chain_result
            )
        if self._chain_result.temperature is None:
            await self._async_failsafe(now)
        else:
            self._failsafe_since = None
            self._cur_temp = self._chain_result.temperature
            await self._async_control_heating()
        self.async_write_ha_state()

    async def _async_failsafe(self, now: datetime) -> None:
        """Cycle the heater on its failsafe duty cycle while no sensor is healthy."""
        if self._failsafe_since is None:
            self._failsafe_since = now
            _LOGGER.warning(
                "No healthy temperature sensor for %s, failsafe active",
                self.entity_id,
            )
        # Hysteresis control must not run on a stale temperature.
        self._cur_temp = None
        # An unset mode (still starting up) must not drive the relay either.
        if not self._hvac_mode or self._hvac_mode == HVACMode.OFF:
            return
        relay_on = self._failsafe.relay_on(now - self._failsafe_since)
        if relay_on != bool(self._is_device_active):
            if relay_on:
                await self._async_heater_turn_on()
            else:
                await self._async_heater_turn_off()

    async def _check_switch_initial_state(self) -> None:
        """Prevent the device from keep running if HVACMode.OFF."""
        if self._hvac_mode == HVACMode.OFF and self._is_device_active:
            _LOGGER.warning(
                (
                    "The climate mode is OFF, but the switch device is ON. Turning off"
                    " device %s"
                ),
                self.heater_entity_id,
            )
            await self._async_heater_turn_off()

    @callback
    def _async_switch_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle heater switch state changes."""
        new_state = event.data["new_state"]
        old_state = event.data["old_state"]
        if new_state is None:
            return
        if old_state is None:
            self.hass.async_create_task(
                self._check_switch_initial_state(), eager_start=True
            )
        self.async_write_ha_state()

    async def _async_control_heating(
        self, time: datetime | None = None, force: bool = False
    ) -> None:
        """Check if we need to turn heating on or off."""
        async with self._temp_lock:
            if not self._active and None not in (
                self._cur_temp,
                self._target_temp,
            ):
                self._active = True
                _LOGGER.debug(
                    (
                        "Obtained current and target temperature. "
                        "Safe thermostat active. %s, %s"
                    ),
                    self._cur_temp,
                    self._target_temp,
                )

            # No temperature while the failsafe is active: the failsafe owns the relay.
            if (
                not self._active
                or self._hvac_mode == HVACMode.OFF
                or self._cur_temp is None
            ):
                return

            # If the `force` argument is True, we
            # ignore `min_cycle_duration`.
            # If the `time` argument is not none, we were invoked for
            # keep-alive purposes, and `min_cycle_duration` is irrelevant.
            if not force and time is None and self.min_cycle_duration:
                if self._is_device_active:
                    current_state = STATE_ON
                else:
                    current_state = HVACMode.OFF
                try:
                    long_enough = condition.state(
                        self.hass,
                        self.heater_entity_id,
                        current_state,
                        self.min_cycle_duration,
                    )
                except ConditionError:
                    long_enough = False

                if not long_enough:
                    return

            assert self._cur_temp is not None and self._target_temp is not None

            min_temp = self._target_temp - self._cold_tolerance
            max_temp = self._target_temp + self._hot_tolerance

            if self._is_device_active:
                if (self.ac_mode and self._cur_temp <= min_temp) or (
                    not self.ac_mode and self._cur_temp >= max_temp
                ):
                    _LOGGER.debug("Turning off heater %s", self.heater_entity_id)
                    await self._async_heater_turn_off()
                elif time is not None:
                    # The time argument is passed only in keep-alive case
                    _LOGGER.debug(
                        "Keep-alive - Turning on heater heater %s",
                        self.heater_entity_id,
                    )
                    await self._async_heater_turn_on()
            elif (self.ac_mode and self._cur_temp > max_temp) or (
                not self.ac_mode and self._cur_temp < min_temp
            ):
                _LOGGER.debug("Turning on heater %s", self.heater_entity_id)
                await self._async_heater_turn_on()
            elif time is not None:
                # The time argument is passed only in keep-alive case
                _LOGGER.debug(
                    "Keep-alive - Turning off heater %s", self.heater_entity_id
                )
                await self._async_heater_turn_off()

    @property
    def _is_device_active(self) -> bool | None:
        """If the toggleable device is currently active."""
        if not self.hass.states.get(self.heater_entity_id):
            return None

        return self.hass.states.is_state(self.heater_entity_id, STATE_ON)

    async def _async_heater_turn_on(self) -> None:
        """Turn heater toggleable device on."""
        data = {ATTR_ENTITY_ID: self.heater_entity_id}
        await self.hass.services.async_call(
            HOMEASSISTANT_DOMAIN, SERVICE_TURN_ON, data, context=self._context
        )

    async def _async_heater_turn_off(self) -> None:
        """Turn heater toggleable device off."""
        data = {ATTR_ENTITY_ID: self.heater_entity_id}
        await self.hass.services.async_call(
            HOMEASSISTANT_DOMAIN, SERVICE_TURN_OFF, data, context=self._context
        )

    async def async_set_preset_mode(self, preset_mode: str) -> None:
        """Set new preset mode."""
        if preset_mode not in (self.preset_modes or []):
            raise ValueError(
                f"Got unsupported preset_mode {preset_mode}. Must be one of"
                f" {self.preset_modes}"
            )
        if preset_mode == self._attr_preset_mode:
            # I don't think we need to call async_write_ha_state if we didn't change the state
            return
        if preset_mode == PRESET_NONE:
            self._attr_preset_mode = PRESET_NONE
            self._target_temp = self._saved_target_temp
            await self._async_control_heating(force=True)
        else:
            if self._attr_preset_mode == PRESET_NONE:
                self._saved_target_temp = self._target_temp
            self._attr_preset_mode = preset_mode
            self._target_temp = self._presets[preset_mode]
            await self._async_control_heating(force=True)

        self.async_write_ha_state()
