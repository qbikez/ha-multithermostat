"""Integration tests: label candidates, sensor chain through the entity, failsafe, selects, config flow."""

from __future__ import annotations

from datetime import timedelta

import pytest
from homeassistant.components.climate import HVACMode
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.safe_thermostat.const import DOMAIN
from custom_components.safe_thermostat.climate import SENSOR_CHECK_INTERVAL
from custom_components.safe_thermostat.sensor_source import (
    async_track_candidates,
    candidate_entity_ids,
)

HEATER = "switch.heater"
TEMPERATURE = {"device_class": "temperature", "unit_of_measurement": "°C"}
TWO_HOURS = {"hours": 2, "minutes": 0, "seconds": 0}
FIVE_MINUTES = {"hours": 0, "minutes": 5, "seconds": 0}


@pytest.fixture(autouse=True)
def auto_enable_custom_integrations(enable_custom_integrations):
    """Load custom integrations from custom_components/ for these tests only."""
    yield


def _options(**overrides):
    options = {
        "name": "Hall",
        "ac_mode": False,
        "sensor_label": "Heating",
        "heater": HEATER,
        "sensor_timeout": TWO_HOURS,
        "recovery_delay": FIVE_MINUTES,
        "failsafe_on_ratio": 0,
        "cold_tolerance": 0.3,
        "hot_tolerance": 0.3,
    }
    options.update(overrides)
    return options


def _labelled_sensor(hass, object_id, label_id, state="21", attributes=TEMPERATURE):
    registry = er.async_get(hass)
    entry = registry.async_get_or_create(
        "sensor", "test", object_id, suggested_object_id=object_id
    )
    # State first: candidacy of a labelled entity needs its state at label time.
    hass.states.async_set(entry.entity_id, state, attributes)
    registry.async_update_entity(entry.entity_id, labels={label_id})
    return entry.entity_id


async def _setup_thermostat(hass, **overrides):
    entry = MockConfigEntry(
        domain=DOMAIN,
        title="Hall",
        version=1,
        minor_version=2,
        options=_options(**overrides),
    )
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    return entry


def _entity_id(hass, domain, unique_id):
    return er.async_get(hass).async_get_entity_id(domain, DOMAIN, unique_id)


async def _tick(hass, freezer, delta=SENSOR_CHECK_INTERVAL):
    freezer.tick(delta)
    async_fire_time_changed(hass, dt_util.utcnow())
    await hass.async_block_till_done()


async def _set_hvac(hass, climate_id, mode):
    await hass.services.async_call(
        "climate",
        "set_hvac_mode",
        {"entity_id": climate_id, "hvac_mode": mode},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_candidates_are_labelled_temperature_sensors(hass):
    """Only sensors with the label and a temperature device class or °C unit qualify."""
    label = lr.async_get(hass).async_create("Heating")
    heating = _labelled_sensor(hass, "p", label.label_id)
    _labelled_sensor(
        hass,
        "humidity",
        label.label_id,
        state="40",
        attributes={"device_class": "humidity", "unit_of_measurement": "%"},
    )
    unlabelled = er.async_get(hass).async_get_or_create(
        "sensor", "test", "loose", suggested_object_id="loose"
    )
    hass.states.async_set(unlabelled.entity_id, "19", TEMPERATURE)

    assert candidate_entity_ids(hass, "heating") == frozenset({heating})
    assert candidate_entity_ids(hass, "HEATING ") == frozenset({heating})
    assert candidate_entity_ids(hass, "nope") == frozenset()

    seen: list[frozenset[str]] = []
    unsub = async_track_candidates(hass, "Heating", seen.append)
    new = _labelled_sensor(hass, "second", label.label_id)
    await hass.async_block_till_done()
    unsub()
    assert seen[-1] == frozenset({heating, new})


async def test_chain_order_through_entity(hass, freezer):
    """Primary is used, then fallback_1 when primary goes unavailable."""
    label = lr.async_get(hass).async_create("Heating")
    primary = _labelled_sensor(hass, "p", label.label_id, "21")
    fallback = _labelled_sensor(hass, "f1", label.label_id, "22")
    hass.states.async_set(HEATER, "off")
    entry = await _setup_thermostat(hass)

    climate_id = _entity_id(hass, "climate", entry.entry_id)
    select_primary = _entity_id(hass, "select", f"{entry.entry_id}_primary")
    select_fallback = _entity_id(hass, "select", f"{entry.entry_id}_fallback_1")
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select_primary, "option": primary}, blocking=True
    )
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select_fallback, "option": fallback}, blocking=True
    )
    await hass.async_block_till_done()
    await _set_hvac(hass, climate_id, HVACMode.HEAT)

    state = hass.states.get(climate_id)
    assert state.attributes["step"] == "primary"
    assert state.attributes["sensors_used"] == [primary]
    assert state.attributes["candidates"] == sorted([primary, fallback])
    assert state.attributes["failsafe_active"] is False
    assert state.attributes["current_temperature"] == 21

    hass.states.async_set(primary, "unavailable", TEMPERATURE)
    await hass.async_block_till_done()
    state = hass.states.get(climate_id)
    assert state.attributes["step"] == "fallback_1"
    assert state.attributes["sensors_used"] == [fallback]
    assert state.attributes["current_temperature"] == 22

    # Primary is healthy again: it takes over only after the recovery delay.
    hass.states.async_set(primary, "21", TEMPERATURE)
    await hass.async_block_till_done()
    assert hass.states.get(climate_id).attributes["step"] == "fallback_1"
    await _tick(hass, freezer, timedelta(minutes=6))
    assert hass.states.get(climate_id).attributes["step"] == "primary"


async def test_failsafe_ratio_zero_turns_relay_off_once(hass, freezer):
    """With no healthy sensor and ratio 0 the heater is switched off and stays off."""
    label = lr.async_get(hass).async_create("Heating")
    _labelled_sensor(hass, "p", label.label_id, "unavailable")
    hass.states.async_set(HEATER, "off")
    turn_off = async_mock_service(hass, "homeassistant", "turn_off")
    turn_on = async_mock_service(hass, "homeassistant", "turn_on")
    entry = await _setup_thermostat(hass, failsafe_on_ratio=0)
    climate_id = _entity_id(hass, "climate", entry.entry_id)

    await _set_hvac(hass, climate_id, HVACMode.HEAT)
    hass.states.async_set(HEATER, "on")  # heater was running when the failsafe starts
    await _tick(hass, freezer)
    assert len(turn_off) == 1
    assert turn_off[0].data["entity_id"] == HEATER
    hass.states.async_set(HEATER, "off")  # the mocked service does not change state

    for _ in range(3):
        await _tick(hass, freezer)
    assert len(turn_off) == 1
    assert turn_on == []
    state = hass.states.get(climate_id)
    assert state.attributes["step"] == "failsafe"
    assert state.attributes["failsafe_active"] is True


async def test_hvac_off_wins_over_failsafe(hass, freezer):
    """HVAC mode OFF: no failsafe relay actions even at ratio 1."""
    label = lr.async_get(hass).async_create("Heating")
    _labelled_sensor(hass, "p", label.label_id, "unavailable")
    hass.states.async_set(HEATER, "off")
    turn_on = async_mock_service(hass, "homeassistant", "turn_on")
    turn_off = async_mock_service(hass, "homeassistant", "turn_off")
    entry = await _setup_thermostat(hass, failsafe_on_ratio=1)
    climate_id = _entity_id(hass, "climate", entry.entry_id)

    assert hass.states.get(climate_id).state == HVACMode.OFF
    for _ in range(3):
        await _tick(hass, freezer)
    assert turn_on == []
    assert turn_off == []
    assert hass.states.get(climate_id).attributes["failsafe_active"] is True

    # Same setup in HEAT with ratio 1 turns the relay on (positive control).
    await _set_hvac(hass, climate_id, HVACMode.HEAT)
    await _tick(hass, freezer)
    assert len(turn_on) == 1
    assert turn_on[0].data["entity_id"] == HEATER


async def test_select_options_refresh_on_label_change(hass):
    """Options follow the label set; a pick that leaves the label set is cleared."""
    label = lr.async_get(hass).async_create("Heating")
    first = _labelled_sensor(hass, "a", label.label_id, "20")
    hass.states.async_set(HEATER, "off")
    unlabelled = er.async_get(hass).async_get_or_create(
        "sensor", "test", "b", suggested_object_id="b"
    )
    hass.states.async_set(unlabelled.entity_id, "19", TEMPERATURE)
    entry = await _setup_thermostat(hass)
    select_primary = _entity_id(hass, "select", f"{entry.entry_id}_primary")

    median = _entity_id(hass, "sensor", f"{entry.entry_id}_median_temperature")
    assert hass.states.get(select_primary).attributes["options"] == [
        "none",
        *sorted([first, median]),
    ]
    await hass.services.async_call(
        "select", "select_option", {"entity_id": select_primary, "option": first}, blocking=True
    )
    assert hass.states.get(select_primary).state == first

    er.async_get(hass).async_update_entity(
        unlabelled.entity_id, labels={label.label_id}
    )
    await hass.async_block_till_done()
    assert hass.states.get(select_primary).attributes["options"] == [
        "none",
        *sorted([first, unlabelled.entity_id, median]),
    ]

    er.async_get(hass).async_update_entity(first, labels=set())
    await hass.async_block_till_done()
    assert hass.states.get(select_primary).attributes["options"] == [
        "none",
        *sorted([unlabelled.entity_id, median]),
    ]
    assert hass.states.get(select_primary).state == "none"


async def _pick(hass, entry, slot, option):
    await hass.services.async_call(
        "select",
        "select_option",
        {"entity_id": _entity_id(hass, "select", f"{entry.entry_id}_{slot}"), "option": option},
        blocking=True,
    )
    await hass.async_block_till_done()


async def test_effective_and_median_sensors_follow_the_chain(hass):
    """Effective reports the chain's value and source; median covers the sensors outside it."""
    label = lr.async_get(hass).async_create("Heating")
    primary = _labelled_sensor(hass, "p", label.label_id, "21")
    others = [
        _labelled_sensor(hass, "a", label.label_id, "18"),
        _labelled_sensor(hass, "b", label.label_id, "20"),
    ]
    hass.states.async_set(HEATER, "off")
    entry = await _setup_thermostat(hass)
    effective = _entity_id(hass, "sensor", f"{entry.entry_id}_effective_temperature")
    median = _entity_id(hass, "sensor", f"{entry.entry_id}_median_temperature")
    active = _entity_id(hass, "sensor", f"{entry.entry_id}_active_thermometer")
    await _pick(hass, entry, "primary", primary)

    assert hass.states.get(active).state == primary
    state = hass.states.get(effective)
    assert float(state.state) == 21
    assert state.attributes["source_step"] == "primary"
    assert state.attributes["active_sensor"] == primary
    assert state.attributes["sensors_used"] == [primary]
    assert float(hass.states.get(median).state) == 19

    hass.states.async_set(primary, "unavailable", TEMPERATURE)
    await hass.async_block_till_done()
    state = hass.states.get(effective)
    assert float(state.state) == 19
    assert state.attributes["source_step"] == "median"
    assert state.attributes["active_sensor"] == median
    assert state.attributes["sensors_used"] == sorted(others)
    assert hass.states.get(active).state == median

    for sensor in others:
        hass.states.async_set(sensor, "unavailable", TEMPERATURE)
    await hass.async_block_till_done()
    state = hass.states.get(effective)
    assert state.state == "unknown"
    assert state.attributes["source_step"] == "failsafe"
    assert state.attributes["active_sensor"] is None
    assert hass.states.get(median).state == "unknown"
    assert hass.states.get(active).state == "unknown"


async def test_labelled_own_sensors_do_not_feed_back(hass):
    """Labelled integration sensors: effective is not offered, median never counts itself."""
    label = lr.async_get(hass).async_create("Heating")
    first = _labelled_sensor(hass, "a", label.label_id, "18")
    second = _labelled_sensor(hass, "b", label.label_id, "20")
    hass.states.async_set(HEATER, "off")
    entry = await _setup_thermostat(hass)
    effective = _entity_id(hass, "sensor", f"{entry.entry_id}_effective_temperature")
    median = _entity_id(hass, "sensor", f"{entry.entry_id}_median_temperature")
    for own in (effective, median):
        er.async_get(hass).async_update_entity(own, labels={label.label_id})
    await hass.async_block_till_done()

    select_primary = _entity_id(hass, "select", f"{entry.entry_id}_primary")
    assert hass.states.get(select_primary).attributes["options"] == [
        "none",
        *sorted([first, second, median]),
    ]
    assert candidate_entity_ids(hass, "Heating") == frozenset({first, second})

    await _pick(hass, entry, "primary", median)
    assert hass.states.get(select_primary).state == median
    state = hass.states.get(effective)
    assert state.attributes["source_step"] == "primary"
    assert state.attributes["active_sensor"] == median
    assert state.attributes["sensors_used"] == [first, second]
    assert float(state.state) == 19
    assert float(hass.states.get(median).state) == 19

    hass.states.async_set(first, "24", TEMPERATURE)
    await hass.async_block_till_done()
    assert float(hass.states.get(median).state) == 22
    assert float(hass.states.get(effective).state) == 22


async def test_median_pick_is_offered_without_label_and_restored(hass):
    """The median sensor needs no label, and a saved pick of it survives a reload."""
    lr.async_get(hass).async_create("Heating")
    hass.states.async_set(HEATER, "off")
    entry = await _setup_thermostat(hass)
    median = _entity_id(hass, "sensor", f"{entry.entry_id}_median_temperature")
    select_primary = _entity_id(hass, "select", f"{entry.entry_id}_primary")
    assert hass.states.get(select_primary).attributes["options"] == ["none", median]

    await _pick(hass, entry, "primary", median)
    assert await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(select_primary).state == median


async def test_config_flow_validates_sensor_label(hass):
    """An empty sensor label is rejected; a valid one is stored stripped, without target_sensor."""
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "user"
    flow_id = result["flow_id"]
    data = _options(name="Hall")
    data.pop("sensor_label")

    result = await hass.config_entries.flow.async_configure(
        flow_id, {**data, "sensor_label": "   "}
    )
    assert result["type"] is FlowResultType.FORM
    assert "sensor_label_empty" in result["errors"].values()

    result = await hass.config_entries.flow.async_configure(
        flow_id, {**data, "sensor_label": " Heating "}
    )
    assert result["type"] is FlowResultType.FORM
    assert result["step_id"] == "presets"

    result = await hass.config_entries.flow.async_configure(flow_id, {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Hall"
    assert result["options"]["sensor_label"] == "Heating"
    assert result["options"]["failsafe_on_ratio"] == 0
    assert "target_sensor" not in result["options"]
