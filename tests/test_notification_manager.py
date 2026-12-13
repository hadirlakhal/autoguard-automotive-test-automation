"""Tests for the alert policy and in-app notification storage."""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest

from autoguard.database import Database
from autoguard.exceptions import DatabaseError, NotificationError
from autoguard.models import AccessStatus, Severity
from autoguard.notification_manager import Alert, NotificationManager, build_alert

pytestmark = pytest.mark.unit


class TestAlertPolicy:
    """``build_alert`` is pure logic, so it is tested without any storage."""

    @pytest.mark.requirement("REQ-NOT-01")
    def test_granted_access_creates_no_alert(self) -> None:
        assert build_alert(AccessStatus.ACCESS_GRANTED, "ALICE-01", "ok") is None

    @pytest.mark.parametrize(
        ("status", "severity", "title"),
        [
            (AccessStatus.ACCESS_DENIED, Severity.WARNING, "Unauthorized driver denied"),
            (AccessStatus.UNKNOWN_DRIVER, Severity.WARNING, "Unknown person denied"),
            (AccessStatus.CAMERA_ERROR, Severity.WARNING, "Camera failure"),
            (AccessStatus.INVALID_INPUT, Severity.WARNING, "Invalid camera data"),
            (AccessStatus.SYSTEM_ERROR, Severity.CRITICAL, "System error"),
        ],
    )
    @pytest.mark.requirement("REQ-NOT-01")
    def test_alert_per_status(self, status, severity, title) -> None:
        alert = build_alert(status, "BOB-02", "detail text", unauthorized_count=1)
        assert alert is not None
        assert (alert.severity, alert.title) == (severity, title)
        assert "detail text" in alert.message

    @pytest.mark.requirement("REQ-NOT-01")
    def test_message_names_the_driver(self) -> None:
        alert = build_alert(AccessStatus.ACCESS_DENIED, "BOB-02", "", unauthorized_count=1)
        assert alert is not None and "BOB-02" in alert.message

    @pytest.mark.parametrize(
        ("driver_id", "expected"),
        [
            (None, "An unknown person tried"),
            ("STRANGER-99", "An unknown person (reported identity: STRANGER-99) tried"),
        ],
    )
    @pytest.mark.requirement("REQ-NOT-01")
    def test_unknown_person_wording(self, driver_id, expected) -> None:
        alert = build_alert(AccessStatus.UNKNOWN_DRIVER, driver_id, "", unauthorized_count=1)
        assert alert is not None and expected in alert.message

    @pytest.mark.requirement("REQ-NOT-02")
    def test_critical_alert_without_identity(self) -> None:
        alert = build_alert(AccessStatus.UNKNOWN_DRIVER, None, "", 3, 3)
        assert alert is not None and "latest: unidentified person" in alert.message

    @pytest.mark.parametrize(
        ("count", "severity"),
        [(1, Severity.WARNING), (2, Severity.WARNING), (3, Severity.CRITICAL), (7, Severity.CRITICAL)],
    )
    @pytest.mark.parametrize("status", [AccessStatus.ACCESS_DENIED, AccessStatus.UNKNOWN_DRIVER])
    @pytest.mark.requirement("REQ-NOT-02")
    def test_escalation_at_threshold(self, status, count, severity) -> None:
        alert = build_alert(status, "X-1", "", unauthorized_count=count, repeated_threshold=3)
        assert alert is not None and alert.severity is severity

    @pytest.mark.requirement("REQ-NOT-02")
    def test_critical_alert_reports_count(self) -> None:
        alert = build_alert(AccessStatus.UNKNOWN_DRIVER, None, "", 4, 3)
        assert alert is not None and alert.message.startswith("4 consecutive")


class TestNotificationManager:
    ALERT = Alert(Severity.WARNING, "Title", "Message")

    @pytest.mark.requirement("REQ-NOT-03")
    def test_send_stores_unread_notification(
        self, notification_manager: NotificationManager, clock
    ) -> None:
        sent = notification_manager.send(self.ALERT, event_id=7)

        [stored] = notification_manager.get_notifications()
        assert stored == sent
        assert (stored.event_id, stored.read, stored.timestamp) == (7, False, clock.now)
        assert notification_manager.unread_count() == 1

    @pytest.mark.requirement("REQ-NOT-03")
    def test_mark_read(self, notification_manager: NotificationManager) -> None:
        sent = notification_manager.send(self.ALERT)
        assert notification_manager.mark_read(sent.notification_id) is True
        assert notification_manager.unread_count() == 0
        assert notification_manager.get_notifications(unread_only=True) == []
        assert notification_manager.get_notifications()[0].read is True

    @pytest.mark.requirement("REQ-NOT-03")
    def test_mark_read_unknown_id(self, notification_manager: NotificationManager) -> None:
        assert notification_manager.mark_read(999) is False

    @pytest.mark.requirement("REQ-NOT-03")
    def test_newest_first_and_limit(self, notification_manager: NotificationManager) -> None:
        for index in range(4):
            notification_manager.send(Alert(Severity.INFO, f"T{index}", "m"))
        titles = [n.title for n in notification_manager.get_notifications(limit=2)]
        assert titles == ["T3", "T2"]

    @pytest.mark.requirement("REQ-PER-02")
    def test_storage_failure_raises_notification_error(self) -> None:
        broken_db = MagicMock(spec=Database)
        broken_db.insert_notification.side_effect = DatabaseError("disk full")
        manager = NotificationManager(broken_db)

        with pytest.raises(NotificationError, match="disk full"):
            manager.send(self.ALERT)
