"""Security event log.

Every access attempt - granted or not - is recorded. The event log is the
audit trail of the system and the source of truth for detecting repeated
unauthorized attempts.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone

from autoguard.database import Database
from autoguard.models import AccessStatus, SecurityEvent

#: Statuses that count as an unauthorized attempt by a person. Technical
#: failures (camera, system) are not counted as intrusion attempts.
UNAUTHORIZED_STATUSES = frozenset({AccessStatus.ACCESS_DENIED, AccessStatus.UNKNOWN_DRIVER})


@dataclass(frozen=True)
class AccessStatistics:
    """Aggregated counts over the event log."""

    total: int
    granted: int
    unauthorized: int
    errors: int


class EventManager:
    """Records and queries security events.

    Args:
        database: Storage backend.
        window_seconds: Time window used by :meth:`recent_unauthorized_count`.
        clock: Returns "now"; injectable for deterministic tests.
    """

    def __init__(
        self,
        database: Database,
        window_seconds: int = 300,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self._db = database
        self._window = timedelta(seconds=window_seconds)
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def record_attempt(
        self,
        status: AccessStatus,
        driver_id: str | None,
        message: str,
        timestamp: datetime | None = None,
    ) -> SecurityEvent:
        """Persist one access attempt.

        Raises:
            DatabaseError: If the event could not be stored.
        """
        when = timestamp or self._clock()
        event_id = self._db.insert_event(when, status, driver_id, message)
        return SecurityEvent(event_id, when, status, driver_id, message)

    def get_history(self, limit: int | None = 50) -> list[SecurityEvent]:
        """Return the most recent events, newest first."""
        return self._db.list_events(limit)

    def statistics(self) -> AccessStatistics:
        """Count granted, unauthorized and technical-error attempts."""
        events = self._db.list_events()
        granted = sum(1 for e in events if e.status is AccessStatus.ACCESS_GRANTED)
        unauthorized = sum(1 for e in events if e.status in UNAUTHORIZED_STATUSES)
        return AccessStatistics(
            total=len(events),
            granted=granted,
            unauthorized=unauthorized,
            errors=len(events) - granted - unauthorized,
        )

    def recent_unauthorized_count(self, now: datetime | None = None) -> int:
        """Count consecutive unauthorized attempts inside the time window.

        Walks the log from newest to oldest and stops at the first granted
        access (a legitimate driver "resets" the counter) or at the first
        event older than the window. Technical errors neither count nor reset.
        """
        cutoff = (now or self._clock()) - self._window
        count = 0
        for event in self._db.list_events():
            if event.timestamp < cutoff or event.status is AccessStatus.ACCESS_GRANTED:
                break
            if event.status in UNAUTHORIZED_STATUSES:
                count += 1
        return count
