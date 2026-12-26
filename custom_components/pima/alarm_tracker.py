"""Which partitions are in alarm now, from what the panel reports. No Home Assistant in here."""

from __future__ import annotations

from .adapters.base import PimaStatus
from .const import STATE_DISARMED


class AlarmTracker:
    """An alarm begins when a zone gets its alarm or fire mark, and ends when the mark goes or the partition is disarmed.

    A mark may stay after disarming, so each alarm keeps the partitions it still
    sounds in. The zone status does not name a zone's partition; only the
    panel's events do. Until one did, an alarm counts for every armed
    partition, or for all of them when none is armed: too many rather than none.
    """

    def __init__(self) -> None:
        # Zone -> partitions it is in alarm in; empty once disarmed while the mark stays.
        self._active: dict[int, set[int]] = {}
        self._armed: set[int] | None = None

    def update(self, status: PimaStatus) -> set[int]:
        """Take in the newest status; the partitions in alarm."""
        # An alarm that may be a silent panic must never show, so a panel that does
        # not say what kind it is triggers nothing.
        marked = status.fire_zones | (status.alarmed_zones if status.kinds_known else set())
        armed = {p for p, state in status.partitions.items() if state != STATE_DISARMED}
        first = self._armed is None
        just_disarmed = (self._armed or set()) & (set(status.partitions) - armed)
        for zone in set(self._active) - marked:
            del self._active[zone]
        for partition in just_disarmed:
            self.disarmed(partition)
        for zone in marked - set(self._active):
            # Not a fire, and nothing is armed any more, or we only just started: a mark left over from before.
            # At a start one disarmed partition is enough where the panel does not say whose the mark is.
            left_over = not armed or (first and not status.names_partitions and len(armed) < len(status.partitions))
            over = zone not in status.fire_zones and left_over and (first or just_disarmed)
            known = status.zone_partitions.get(zone)
            if over:
                self._active[zone] = set()
            elif known in status.partitions:
                self._active[zone] = {known}
            else:
                self._active[zone] = armed or set(status.partitions)
        self._armed = armed
        return self.triggered

    def new_alarm(self, zone: int) -> None:
        """The panel reports a new alarm of ``zone``, though its mark may never have gone."""
        self._active.pop(zone, None)

    def disarmed(self, partition: int) -> None:
        """``partition`` was disarmed: what sounded there until now is over."""
        for partitions in self._active.values():
            partitions.discard(partition)

    @property
    def triggered(self) -> set[int]:
        return set().union(*self._active.values())
