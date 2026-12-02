"""Ordered sensor fallback chain with stateful switching.

Pure Python: no Home Assistant imports.
"""

from __future__ import annotations

import math
import statistics
from collections.abc import Collection, Mapping
from dataclasses import dataclass
from datetime import datetime, timedelta

_SLOTS = ("primary", "fallback_1", "fallback_2")
_BAD_STATES = frozenset({"unavailable", "unknown", ""})
MEDIAN = "median"
FAILSAFE = "failsafe"


@dataclass(frozen=True)
class SensorReading:
    entity_id: str
    raw_state: str | None  # None means the entity is missing
    last_reported: datetime  # timezone-aware


@dataclass(frozen=True)
class ChainResult:
    temperature: float | None
    step: str  # "primary", "fallback_1", "fallback_2", "median" or "failsafe"
    sensors_used: tuple[str, ...]
    warnings: tuple[str, ...]
    median: float | None = None  # median of the healthy candidates outside the chain
    active_sensor: str | None = None  # entity supplying the temperature


def _healthy_value(reading: SensorReading | None, now: datetime, timeout: timedelta) -> float | None:
    """Return the numeric state of a healthy reading, or None if unhealthy."""
    if reading is None or now - reading.last_reported > timeout:
        return None
    if reading.raw_state is None or reading.raw_state in _BAD_STATES:
        return None
    try:
        value = float(reading.raw_state)
    except ValueError:
        return None
    return value if math.isfinite(value) else None


class SensorChain:
    """Temperature source selection over primary, fallback_1, fallback_2, median, failsafe.

    Chain entries that are None/empty or repeat an earlier entry are skipped; a
    step keeps the name of the slot it was configured in. Candidates for
    ``median`` are the other healthy entities in the candidate set that are not
    in the chain; the median of their values is used (average of the two middle
    values when even). With none, the ``failsafe`` step applies.

    A chain entry equal to ``median_id`` stands for that same median. It is
    computed here, never read from ``readings``, and never one of its own inputs.

    Health of a reading at ``now``: not None, not "unavailable"/"unknown"/"",
    a finite float, and ``now - last_reported <= timeout``. The entity must
    also be in the candidate set, otherwise it is unhealthy (with a warning).

    Switching rule (``active`` is the step from the previous call):
    - First call: the highest-priority usable step is chosen immediately.
    - While ``active`` is usable, it is kept, except that a higher-priority step
      that has been continuously usable for at least ``recovery_delay`` takes
      over (the highest such step wins).
    - When ``active`` is no longer usable, the highest-priority step that is
      either lower priority than ``active`` (going down: immediate) or
      higher priority and continuously usable for at least ``recovery_delay``
      (going up) is chosen. ``failsafe`` is always usable, so this always
      resolves.
    - ``healthy_since`` is tracked per chain entity: set at the first call where
      it is healthy, cleared as soon as it is unhealthy. The median step uses the
      same rule on the time its candidate set first became non-empty.
    """

    def __init__(
        self,
        primary: str | None,
        fallback_1: str | None,
        fallback_2: str | None,
        timeout: timedelta,
        recovery_delay: timedelta,
    ) -> None:
        self._primary = primary or None
        self._chain: list[tuple[str, str]] = []
        seen: set[str] = set()
        for slot, entity_id in zip(_SLOTS, (primary, fallback_1, fallback_2)):
            if not entity_id or entity_id in seen:
                continue
            seen.add(entity_id)
            self._chain.append((slot, entity_id))
        self._timeout = timeout
        self._recovery_delay = recovery_delay
        self._active: str | None = None
        self._healthy_since: dict[str, datetime] = {}
        self._median_since: datetime | None = None

    @property
    def active_step(self) -> str | None:
        return self._active

    def evaluate(
        self,
        now: datetime,
        readings: Mapping[str, SensorReading],
        candidates: Collection[str],
        median_id: str | None = None,
    ) -> ChainResult:
        warnings: list[str] = []
        info: dict[str, tuple[str, ...]] = {}
        values: dict[str, float] = {}

        chain_ids = {eid for _, eid in self._chain}
        others: dict[str, float] = {}
        for eid in candidates:
            if eid in chain_ids or eid == median_id:
                continue
            value = _healthy_value(readings.get(eid), now, self._timeout)
            if value is not None:
                others[eid] = value
        median = statistics.median(others.values()) if others else None

        for slot, eid in self._chain:
            info[slot] = (eid,)
            if eid == median_id:
                value = median
            elif eid not in candidates:
                warnings.append(f"{slot} sensor {eid} is not in the label set")
                value = None
            else:
                value = _healthy_value(readings.get(eid), now, self._timeout)
            if value is None:
                self._healthy_since.pop(eid, None)
            else:
                self._healthy_since.setdefault(eid, now)
                values[slot] = value

        if median is not None:
            self._median_since = self._median_since or now
            info[MEDIAN] = tuple(sorted(others))
            values[MEDIAN] = median
        else:
            self._median_since = None

        order = [slot for slot, _ in self._chain] + [MEDIAN, FAILSAFE]

        def usable(name: str) -> bool:
            return name == FAILSAFE or name in values

        def recovered(name: str) -> bool:
            since = self._median_since if name == MEDIAN else self._healthy_since.get(info[name][0])
            return since is not None and now - since >= self._recovery_delay

        pick: str | None = None
        if self._active is None:
            pick = next(name for name in order if usable(name))
        else:
            for name in order:
                if not usable(name):
                    continue
                if name == self._active:
                    pick = name
                    break
                if order.index(name) < order.index(self._active) and not recovered(name):
                    continue
                pick = name
                break
        assert pick is not None  # failsafe is always usable
        self._active = pick

        if pick == FAILSAFE:
            warnings.append("no healthy sensor in label set; failsafe active")
            return ChainResult(None, FAILSAFE, (), tuple(warnings), median)
        if pick != "primary":
            reason = f"primary {self._primary} unhealthy" if self._primary else "no primary configured"
            warnings.append(f"using {pick}: {reason}")
        used = info[pick]
        active_sensor = median_id if pick == MEDIAN else used[0]
        if median_id is not None and used == (median_id,):
            used = tuple(sorted(others))  # report the real sensors behind the median
        return ChainResult(
            values[pick], pick, used, tuple(warnings), median, active_sensor
        )
