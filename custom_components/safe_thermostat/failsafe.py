"""Time-based relay duty cycle used when the thermostat has no usable sensor.

Pure Python: no Home Assistant imports.
"""

from __future__ import annotations

from datetime import timedelta


class FailsafePolicy:
    """Relay on/off pattern: on for the first ``on_ratio * cycle`` of each cycle.

    ``elapsed`` is measured from the moment the failsafe started.
    """

    def __init__(self, on_ratio: float, cycle: timedelta = timedelta(minutes=60)) -> None:
        if not 0.0 <= on_ratio <= 1.0:
            raise ValueError(f"on_ratio must be within [0, 1], got {on_ratio}")
        if cycle <= timedelta(0):
            raise ValueError(f"cycle must be positive, got {cycle}")
        self._on_ratio = float(on_ratio)
        self._cycle = cycle

    def relay_on(self, elapsed: timedelta) -> bool:
        if elapsed < timedelta(0):
            raise ValueError(f"elapsed must not be negative, got {elapsed}")
        if self._on_ratio == 0.0:
            return False
        if self._on_ratio == 1.0:
            return True
        position = elapsed % self._cycle
        return position < self._cycle * self._on_ratio
