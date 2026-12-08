"""In-app owner notifications.

Notifications are stored locally and shown on the dashboard. The *policy*
(which attempt produces which alert) is a pure function,
:func:`build_alert`, so it can be unit-tested without any storage.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime, timezone

from autoguard.database import Database
from autoguard.exceptions import DatabaseError, NotificationError
from autoguard.models import AccessStatus, Notification, Severity


@dataclass(frozen=True)
class Alert:
    """Content of a notification before it is stored."""

    severity: Severity
    title: str
    message: str


def build_alert(
    status: AccessStatus,
    driver_id: str | None,
    detail: str,
    unauthorized_count: int = 0,
    repeated_threshold: int = 3,
) -> Alert | None:
    """Decide whether and how to alert the owner about an access attempt.

    Args:
        status: Outcome of the attempt.
        driver_id: Identity involved, if any.
        detail: Explanation of the decision, appended to the message.
        unauthorized_count: Consecutive unauthorized attempts, including
            this one.
        repeated_threshold: Count at which the alert escalates to CRITICAL.

    Returns:
        The alert to send, or ``None`` for a normal granted access.
    """
    who = driver_id or "unidentified person"
    if status is AccessStatus.ACCESS_GRANTED:
        return None
    if status in (AccessStatus.ACCESS_DENIED, AccessStatus.UNKNOWN_DRIVER):
        if unauthorized_count >= repeated_threshold:
            return Alert(
                Severity.CRITICAL,
                "Repeated unauthorized access attempts",
                f"{unauthorized_count} consecutive unauthorized attempts detected "
                f"(latest: {who}). Possible theft attempt. {detail}",
            )
        if status is AccessStatus.ACCESS_DENIED:
            return Alert(
                Severity.WARNING,
                "Unauthorized driver denied",
                f"{who} tried to drive the vehicle but is not authorized. {detail}",
            )
        reported = f" (reported identity: {driver_id})" if driver_id else ""
        return Alert(
            Severity.WARNING,
            "Unknown person denied",
            f"An unknown person{reported} tried to drive the vehicle. {detail}",
        )
    if status is AccessStatus.CAMERA_ERROR:
        return Alert(
            Severity.WARNING,
            "Camera failure",
            f"The driver camera failed; vehicle access was blocked for safety. {detail}",
        )
    if status is AccessStatus.INVALID_INPUT:
        return Alert(
            Severity.WARNING,
            "Invalid camera data",
            f"The camera delivered invalid data; access was blocked. {detail}",
        )
    return Alert(
        Severity.CRITICAL,
        "System error",
        f"An internal error occurred; access was blocked for safety. {detail}",
    )


class NotificationManager:
    """Creates and manages in-app notifications for the vehicle owner.

    Args:
        database: Storage backend.
        clock: Returns "now"; injectable for deterministic tests.
    """

    def __init__(
        self, database: Database, clock: Callable[[], datetime] | None = None
    ) -> None:
        self._db = database
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    def send(self, alert: Alert, event_id: int | None = None) -> Notification:
        """Store ``alert`` as an unread in-app notification.

        Raises:
            NotificationError: If the notification could not be stored.
        """
        timestamp = self._clock()
        try:
            notification_id = self._db.insert_notification(
                timestamp, alert.severity, alert.title, alert.message, event_id
            )
        except DatabaseError as exc:
            raise NotificationError(f"could not deliver notification: {exc}") from exc
        return Notification(
            notification_id, timestamp, alert.severity, alert.title, alert.message, event_id
        )

    def get_notifications(
        self, unread_only: bool = False, limit: int | None = 50
    ) -> list[Notification]:
        """Return notifications, newest first."""
        return self._db.list_notifications(unread_only=unread_only, limit=limit)

    def unread_count(self) -> int:
        """Return the number of unread notifications."""
        return len(self._db.list_notifications(unread_only=True))

    def mark_read(self, notification_id: int) -> bool:
        """Mark a notification as read. Returns False if it does not exist."""
        return self._db.mark_notification_read(notification_id)
