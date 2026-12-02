"""Pure unit tests for custom_components/safe_thermostat/failsafe.py (no Home Assistant)."""

import sys
from datetime import timedelta
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "custom_components" / "safe_thermostat"))

from failsafe import FailsafePolicy  # noqa: E402

HOUR = timedelta(minutes=60)


def test_ratio_zero_always_off():
    policy = FailsafePolicy(0.0)
    for elapsed in (timedelta(0), timedelta(minutes=5), timedelta(hours=7, seconds=1)):
        assert policy.relay_on(elapsed) is False


def test_ratio_one_always_on():
    policy = FailsafePolicy(1.0)
    for elapsed in (timedelta(0), timedelta(minutes=30), timedelta(hours=7, seconds=1)):
        assert policy.relay_on(elapsed) is True


def test_ratio_020_pattern_over_one_hour_cycle():
    policy = FailsafePolicy(0.2, HOUR)
    assert policy.relay_on(timedelta(0)) is True
    assert policy.relay_on(timedelta(minutes=11, seconds=59)) is True
    assert policy.relay_on(timedelta(minutes=12)) is False
    assert policy.relay_on(timedelta(minutes=59)) is False
    assert policy.relay_on(timedelta(minutes=60)) is True


def test_pattern_repeats_every_cycle():
    policy = FailsafePolicy(0.2, HOUR)
    assert policy.relay_on(timedelta(hours=3, minutes=11, seconds=59)) is True
    assert policy.relay_on(timedelta(hours=3, minutes=12)) is False


def test_default_cycle_is_one_hour():
    policy = FailsafePolicy(0.5)
    assert policy.relay_on(timedelta(minutes=29)) is True
    assert policy.relay_on(timedelta(minutes=30)) is False


@pytest.mark.parametrize("ratio", [-0.01, 1.01, float("nan")])
def test_invalid_ratio_raises(ratio):
    with pytest.raises(ValueError):
        FailsafePolicy(ratio)


@pytest.mark.parametrize("cycle", [timedelta(0), timedelta(minutes=-5)])
def test_non_positive_cycle_raises(cycle):
    with pytest.raises(ValueError):
        FailsafePolicy(0.5, cycle)


def test_negative_elapsed_raises():
    with pytest.raises(ValueError):
        FailsafePolicy(0.5).relay_on(timedelta(seconds=-1))
