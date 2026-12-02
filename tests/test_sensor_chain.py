"""Pure unit tests for custom_components/safe_thermostat/sensor_chain.py (no Home Assistant)."""

import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "safe_thermostat"))

from sensor_chain import SensorChain, SensorReading  # noqa: E402

T0 = datetime(2026, 1, 1, 12, 0, tzinfo=timezone.utc)
TIMEOUT = timedelta(minutes=10)
DELAY = timedelta(minutes=5)
MINUTE = timedelta(minutes=1)


def fresh(now, **states):
    """Readings for entity ids given as kwargs-like dict, all reported at ``now``."""
    return {eid: SensorReading(eid, state, now) for eid, state in states.items()}


def chain(primary="P", fallback_1="F1", fallback_2="F2", delay=DELAY):
    return SensorChain(primary, fallback_1, fallback_2, TIMEOUT, delay)


# --- steps and ordering -------------------------------------------------------


def test_primary_used_when_healthy():
    c = chain()
    res = c.evaluate(T0, fresh(T0, P="20.5", F1="21", F2="22"), {"P", "F1", "F2"})
    assert (res.step, res.temperature, res.sensors_used) == ("primary", 20.5, ("P",))
    assert res.warnings == ()
    assert c.active_step == "primary"


def test_fallback_1_when_primary_dead():
    c = chain()
    res = c.evaluate(T0, fresh(T0, P="unavailable", F1="21", F2="22"), {"P", "F1", "F2"})
    assert (res.step, res.temperature, res.sensors_used) == ("fallback_1", 21.0, ("F1",))
    assert any("fallback_1" in w and "primary P unhealthy" in w for w in res.warnings)


def test_fallback_2_when_primary_and_fallback_1_dead():
    c = chain()
    res = c.evaluate(T0, fresh(T0, P="unknown", F1="", F2="22"), {"P", "F1", "F2"})
    assert (res.step, res.temperature, res.sensors_used) == ("fallback_2", 22.0, ("F2",))


def test_median_when_whole_chain_dead():
    c = chain()
    others = {"O1", "O2", "O3"}
    readings = fresh(T0, P="unavailable", F1="unknown", F2="unknown", O1="10", O2="20", O3="90")
    res = c.evaluate(T0, readings, {"P", "F1", "F2"} | others)
    # median of [10, 20, 90] is 20 (mean would be 40)
    assert (res.step, res.temperature) == ("median", 20.0)
    assert res.sensors_used == ("O1", "O2", "O3")


def test_median_average_of_two_middle_values():
    c = chain()
    readings = fresh(T0, P="unavailable", F1="unavailable", F2="unavailable", O1="10", O2="20")
    res = c.evaluate(T0, readings, {"P", "F1", "F2", "O1", "O2"})
    assert (res.step, res.temperature) == ("median", 15.0)


def test_median_picked_in_chain_is_computed_without_itself():
    c = chain(primary="M", fallback_1=None, fallback_2=None)
    readings = fresh(T0, M="99", O1="10", O2="20")  # a reading of M must be ignored
    res = c.evaluate(T0, readings, {"M", "O1", "O2"}, median_id="M")
    assert (res.step, res.temperature, res.median) == ("primary", 15.0, 15.0)
    assert (res.active_sensor, res.sensors_used) == ("M", ("O1", "O2"))
    assert res.warnings == ()


def test_median_picked_in_chain_is_unusable_without_other_sensors():
    c = chain(primary="M", fallback_1=None, fallback_2=None)
    res = c.evaluate(T0, fresh(T0, M="99"), set(), median_id="M")
    assert (res.step, res.temperature, res.median) == ("failsafe", None, None)
    assert res.active_sensor is None


def test_median_ignores_unhealthy_and_non_candidate_others():
    c = chain()
    readings = fresh(T0, P="unavailable", F1="unavailable", F2="unavailable", O1="10", O2="20", O3="99")
    res = c.evaluate(T0, readings, {"P", "F1", "F2", "O1", "O2"})  # O3 not in label set
    assert res.temperature == 15.0
    assert res.sensors_used == ("O1", "O2")


def test_failsafe_when_none_healthy():
    c = chain()
    res = c.evaluate(T0, fresh(T0, P="unavailable"), {"P", "F1"})
    assert res.step == "failsafe"
    assert res.temperature is None
    assert res.sensors_used == ()
    assert any("failsafe active" in w for w in res.warnings)


def test_unset_and_empty_entries_are_skipped():
    c = SensorChain(None, "", "F2", TIMEOUT, DELAY)
    res = c.evaluate(T0, fresh(T0, F2="23"), {"F2"})
    assert (res.step, res.sensors_used, res.temperature) == ("fallback_2", ("F2",), 23.0)


def test_unset_primary_with_fallback_1_uses_fallback_1():
    c = SensorChain(None, "F1", None, TIMEOUT, DELAY)
    res = c.evaluate(T0, fresh(T0, F1="19"), {"F1"})
    assert (res.step, res.temperature) == ("fallback_1", 19.0)


def test_duplicate_entries_are_skipped():
    c = SensorChain("A", "A", "B", TIMEOUT, DELAY)
    res = c.evaluate(T0, fresh(T0, A="unavailable", B="18"), {"A", "B"})
    assert (res.step, res.sensors_used) == ("fallback_2", ("B",))


def test_duplicate_of_primary_does_not_block_healthy_primary():
    c = SensorChain("A", "A", None, TIMEOUT, DELAY)
    res = c.evaluate(T0, fresh(T0, A="20"), {"A"})
    assert (res.step, res.sensors_used) == ("primary", ("A",))


# --- health rules --------------------------------------------------------------


@pytest.mark.parametrize("bad_state", ["unavailable", "unknown", "", "abc", "nan", "inf", "-inf"])
def test_bad_states_are_unhealthy(bad_state):
    c = chain()
    res = c.evaluate(T0, fresh(T0, P=bad_state, F1="21"), {"P", "F1"})
    assert res.step == "fallback_1"


def test_missing_reading_is_unhealthy():
    c = chain()
    res = c.evaluate(T0, fresh(T0, F1="21"), {"P", "F1"})  # no P reading at all
    assert res.step == "fallback_1"


def test_none_raw_state_is_unhealthy():
    c = chain()
    readings = {"P": SensorReading("P", None, T0), "F1": SensorReading("F1", "21", T0)}
    res = c.evaluate(T0, readings, {"P", "F1"})
    assert res.step == "fallback_1"


def test_stale_reading_is_unhealthy_and_exact_timeout_is_healthy():
    c = chain()
    stale = T0 - TIMEOUT - timedelta(seconds=1)
    res = c.evaluate(T0, {"P": SensorReading("P", "20", stale), "F1": SensorReading("F1", "21", T0)}, {"P", "F1"})
    assert res.step == "fallback_1"

    c = chain()
    edge = T0 - TIMEOUT
    res = c.evaluate(T0, {"P": SensorReading("P", "20", edge), "F1": SensorReading("F1", "21", T0)}, {"P", "F1"})
    assert res.step == "primary"


def test_entry_not_in_candidates_is_unhealthy_with_warning():
    c = chain()
    res = c.evaluate(T0, fresh(T0, P="20", F1="21"), {"F1"})
    assert res.step == "fallback_1"
    assert "primary sensor P is not in the label set" in res.warnings


# --- switching -----------------------------------------------------------------


def test_restart_with_good_primary_uses_it_immediately():
    c = chain(delay=timedelta(days=1))
    res = c.evaluate(T0, fresh(T0, P="20", F1="21"), {"P", "F1"})
    assert res.step == "primary"


def test_restart_picks_best_healthy_step_immediately():
    c = chain(delay=timedelta(days=1))
    res = c.evaluate(T0, fresh(T0, P="unavailable", F1="unavailable", F2="22"), {"P", "F1", "F2"})
    assert res.step == "fallback_2"


def test_going_down_is_immediate():
    c = chain()
    c.evaluate(T0, fresh(T0, P="20", F1="21"), {"P", "F1"})
    res = c.evaluate(T0 + MINUTE, fresh(T0 + MINUTE, P="unavailable", F1="21"), {"P", "F1"})
    assert res.step == "fallback_1"
    assert c.active_step == "fallback_1"


def test_going_up_waits_exactly_recovery_delay():
    c = chain()
    c.evaluate(T0, fresh(T0, P="unavailable", F1="21"), {"P", "F1"})
    assert c.active_step == "fallback_1"

    t = T0 + MINUTE  # primary healthy from here
    res = c.evaluate(t, fresh(t, P="20", F1="21"), {"P", "F1"})
    assert res.step == "fallback_1"
    res = c.evaluate(t + DELAY - timedelta(seconds=1), fresh(t + DELAY - timedelta(seconds=1), P="20", F1="21"), {"P", "F1"})
    assert res.step == "fallback_1"
    now = t + DELAY
    res = c.evaluate(now, fresh(now, P="20", F1="21"), {"P", "F1"})
    assert (res.step, res.temperature) == ("primary", 20.0)


def test_flapping_primary_does_not_switch_up_early():
    c = chain()
    c.evaluate(T0, fresh(T0, P="unavailable", F1="21"), {"P", "F1"})  # on fallback_1

    # healthy at T0, unhealthy at T0+4m (before recovery), healthy again at T0+5m
    c.evaluate(T0, fresh(T0, P="20", F1="21"), {"P", "F1"})
    t4 = T0 + 4 * MINUTE
    assert c.evaluate(t4, fresh(t4, P="unavailable", F1="21"), {"P", "F1"}).step == "fallback_1"
    t5 = T0 + 5 * MINUTE
    assert c.evaluate(t5, fresh(t5, P="20", F1="21"), {"P", "F1"}).step == "fallback_1"

    # 4 minutes after the healthy period restarted: still not enough
    t9 = T0 + 9 * MINUTE
    assert c.evaluate(t9, fresh(t9, P="20", F1="21"), {"P", "F1"}).step == "fallback_1"
    # the continuous healthy period started at t5, so the switch happens at t5 + delay
    t10 = t5 + DELAY
    assert c.evaluate(t10, fresh(t10, P="20", F1="21"), {"P", "F1"}).step == "primary"


def test_going_up_from_failsafe_to_median_waits_recovery_delay():
    c = chain()
    others = ("O1", "O2")
    c.evaluate(T0, fresh(T0, P="unavailable"), {"P", "O1", "O2"})
    assert c.active_step == "failsafe"

    res = c.evaluate(T0 + MINUTE, fresh(T0 + MINUTE, P="unavailable", O1="10", O2="20"), {"P", "O1", "O2"})
    assert res.step == "failsafe"
    now = T0 + MINUTE + DELAY
    res = c.evaluate(now, fresh(now, P="unavailable", O1="10", O2="20"), {"P", "O1", "O2"})
    assert (res.step, res.temperature, res.sensors_used) == ("median", 15.0, others)


def test_active_step_starts_none():
    assert chain().active_step is None
