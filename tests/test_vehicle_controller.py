"""Unit tests for the access controller with all collaborators mocked.

Mocking lets each decision rule be tested in isolation and lets us verify
*interactions* (what was logged, what was notified) - not only return values.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock, call

import pytest

from autoguard.camera import Camera
from autoguard.event_manager import EventManager
from autoguard.exceptions import (
    CameraDisconnectedError,
    DatabaseError,
    InvalidCameraDataError,
    NotificationError,
)
from autoguard.identifier import DriverIdentifier, Identification
from autoguard.models import (
    AccessStatus,
    CameraFrame,
    Driver,
    DriverProfile,
    Notification,
    SecurityEvent,
    Severity,
)
from autoguard.profile_manager import ProfileManager
from autoguard.notification_manager import NotificationManager
from autoguard.vehicle_controller import VehicleAccessController

pytestmark = pytest.mark.unit

NOW = datetime(2026, 1, 15, 8, 0, tzinfo=timezone.utc)
ALICE = Driver("ALICE-01", "Alice", True, DriverProfile(35, -5, 21.5))
BOB = Driver("BOB-02", "Bob", False)
FRAME = CameraFrame("ALICE-01", 0.95, NOW)


@pytest.fixture
def mocks() -> dict[str, MagicMock]:
    """Mocked collaborators with sensible happy-path defaults."""
    camera = MagicMock(spec=Camera)
    camera.capture.return_value = FRAME
    identifier = MagicMock(spec=DriverIdentifier)
    identifier.identify.return_value = Identification("ALICE-01", 0.95, ALICE)
    events = MagicMock(spec=EventManager)
    events.record_attempt.side_effect = lambda status, driver_id, message, ts: SecurityEvent(
        42, ts, status, driver_id, message
    )
    events.recent_unauthorized_count.return_value = 1
    notifications = MagicMock(spec=NotificationManager)
    notifications.send.side_effect = lambda alert, event_id: Notification(
        7, NOW, alert.severity, alert.title, alert.message, event_id
    )
    return {
        "camera": camera,
        "identifier": identifier,
        "events": events,
        "notifications": notifications,
    }


@pytest.fixture
def controller(mocks) -> VehicleAccessController:
    return VehicleAccessController(
        camera=mocks["camera"],
        identifier=mocks["identifier"],
        event_manager=mocks["events"],
        notification_manager=mocks["notifications"],
        profile_manager=ProfileManager(lambda: NOW),
        repeated_attempt_threshold=3,
        clock=lambda: NOW,
    )


class TestDecisions:
    @pytest.mark.requirement("REQ-ACC-01", "REQ-PRF-01")
    def test_authorized_driver_is_granted(self, controller, mocks) -> None:
        result = controller.request_access()

        assert result.status is AccessStatus.ACCESS_GRANTED
        assert result.access_granted is True
        assert (result.driver_id, result.driver_name) == ("ALICE-01", "Alice")
        assert result.applied_settings is not None
        assert result.applied_settings.seat_position == 35
        assert result.warnings == ()
        mocks["identifier"].identify.assert_called_once_with(FRAME)

    @pytest.mark.requirement("REQ-LOG-01", "REQ-NOT-01")
    def test_granted_access_is_logged_but_not_notified(self, controller, mocks) -> None:
        result = controller.request_access()

        mocks["events"].record_attempt.assert_called_once_with(
            AccessStatus.ACCESS_GRANTED, "ALICE-01", "Welcome, Alice", NOW
        )
        mocks["notifications"].send.assert_not_called()
        assert (result.event_id, result.notification_id, result.alert_severity) == (42, None, None)

    @pytest.mark.requirement("REQ-ACC-02", "REQ-NOT-01")
    def test_unauthorized_driver_is_denied_and_owner_notified(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification("BOB-02", 0.95, BOB)

        result = controller.request_access()

        assert result.status is AccessStatus.ACCESS_DENIED
        assert result.access_granted is False
        assert result.applied_settings is None
        alert, event_id = mocks["notifications"].send.call_args.args
        assert (alert.severity, event_id) == (Severity.WARNING, 42)
        assert result.notification_id == 7

    @pytest.mark.requirement("REQ-ACC-03")
    def test_unknown_driver_is_denied(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification(
            "STRANGER-99", 0.95, None, "identity not enrolled"
        )
        result = controller.request_access()
        assert result.status is AccessStatus.UNKNOWN_DRIVER
        assert "identity not enrolled" in result.message
        assert result.driver_name is None

    @pytest.mark.requirement("REQ-NOT-02")
    def test_third_unauthorized_attempt_escalates_to_critical(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification(None, 0.0, None, "no match")
        mocks["events"].recent_unauthorized_count.return_value = 3

        controller.request_access()

        alert = mocks["notifications"].send.call_args.args[0]
        assert alert.severity is Severity.CRITICAL
        mocks["events"].recent_unauthorized_count.assert_called_once_with(NOW)

    @pytest.mark.requirement("REQ-PRF-01")
    def test_denial_clears_previously_applied_profile(self, controller, mocks) -> None:
        controller.request_access()  # Alice granted
        mocks["identifier"].identify.return_value = Identification("BOB-02", 0.95, BOB)
        controller.request_access()  # Bob denied
        assert controller._profiles.current_settings is None  # noqa: SLF001


@pytest.mark.negative
class TestFailSafe:
    """Any failure before the decision must deny access - never grant."""

    @pytest.mark.parametrize(
        ("failure", "expected"),
        [
            (CameraDisconnectedError("unplugged"), AccessStatus.CAMERA_ERROR),
            (InvalidCameraDataError("garbage"), AccessStatus.INVALID_INPUT),
            (RuntimeError("driver crashed"), AccessStatus.SYSTEM_ERROR),
            (OSError("usb reset"), AccessStatus.SYSTEM_ERROR),
        ],
    )
    @pytest.mark.requirement("REQ-SAF-01")
    def test_camera_failures(self, controller, mocks, failure, expected) -> None:
        mocks["camera"].capture.side_effect = failure

        result = controller.request_access()

        assert result.status is expected
        assert result.access_granted is False
        mocks["identifier"].identify.assert_not_called()
        mocks["events"].record_attempt.assert_called_once()  # still audited
        mocks["notifications"].send.assert_called_once()  # owner informed

    @pytest.mark.parametrize(
        ("failure", "expected"),
        [
            (DatabaseError("db locked"), AccessStatus.SYSTEM_ERROR),
            (InvalidCameraDataError("bad frame"), AccessStatus.INVALID_INPUT),
            (KeyError("bug"), AccessStatus.SYSTEM_ERROR),
            (ZeroDivisionError("bug"), AccessStatus.SYSTEM_ERROR),
        ],
    )
    @pytest.mark.requirement("REQ-SAF-02", "REQ-SAF-03")
    def test_identification_failures(self, controller, mocks, failure, expected) -> None:
        mocks["identifier"].identify.side_effect = failure
        result = controller.request_access()
        assert result.status is expected
        assert result.access_granted is False

    @pytest.mark.requirement("REQ-SAF-03")
    def test_unexpected_error_message_names_exception(self, controller, mocks) -> None:
        mocks["camera"].capture.side_effect = ValueError("boom")
        assert "ValueError: boom" in controller.request_access().message


@pytest.mark.negative
@pytest.mark.requirement("REQ-SAF-04")
class TestPostDecisionFailures:
    """Failures after the decision produce warnings but never change it."""

    def test_event_log_failure_keeps_grant(self, controller, mocks) -> None:
        mocks["events"].record_attempt.side_effect = DatabaseError("disk full")

        result = controller.request_access()

        assert result.status is AccessStatus.ACCESS_GRANTED
        assert result.event_id is None
        assert any("security event not recorded" in w for w in result.warnings)

    def test_event_log_failure_still_counts_current_attempt(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification("BOB-02", 0.95, BOB)
        mocks["events"].record_attempt.side_effect = DatabaseError("disk full")
        mocks["events"].recent_unauthorized_count.return_value = 2  # previous attempts

        controller.request_access()

        alert, event_id = mocks["notifications"].send.call_args.args
        assert alert.severity is Severity.CRITICAL  # 2 logged + this one = 3
        assert event_id is None

    def test_repeated_attempt_check_failure(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification("BOB-02", 0.95, BOB)
        mocks["events"].recent_unauthorized_count.side_effect = DatabaseError("locked")

        result = controller.request_access()

        assert result.status is AccessStatus.ACCESS_DENIED
        assert any("repeated-attempt check" in w for w in result.warnings)
        mocks["notifications"].send.assert_called_once()  # owner still alerted

    def test_notification_failure_keeps_denial(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification("BOB-02", 0.95, BOB)
        mocks["notifications"].send.side_effect = NotificationError("push service down")

        result = controller.request_access()

        assert result.status is AccessStatus.ACCESS_DENIED
        assert result.notification_id is None
        assert result.alert_severity is Severity.WARNING  # alert was due, delivery failed
        assert result.event_id == 42  # the event is still recorded
        assert any("owner notification failed" in w for w in result.warnings)

    def test_invalid_stored_profile_still_grants(self, controller, mocks) -> None:
        bad = Driver("ALICE-01", "Alice", True, DriverProfile(seat_position=500))
        mocks["identifier"].identify.return_value = Identification("ALICE-01", 0.95, bad)

        result = controller.request_access()

        assert result.status is AccessStatus.ACCESS_GRANTED
        assert result.applied_settings is None
        assert any("profile not applied" in w for w in result.warnings)

    def test_everything_after_decision_fails(self, controller, mocks) -> None:
        mocks["identifier"].identify.return_value = Identification(None, 0.0, None, "x")
        mocks["events"].record_attempt.side_effect = DatabaseError("down")
        mocks["events"].recent_unauthorized_count.side_effect = DatabaseError("down")
        mocks["notifications"].send.side_effect = NotificationError("down")

        result = controller.request_access()

        assert result.status is AccessStatus.UNKNOWN_DRIVER
        assert len(result.warnings) == 3


@pytest.mark.requirement("REQ-LOG-01")
def test_pipeline_call_order(controller, mocks) -> None:
    """Camera -> identification -> event -> notification, in that order."""
    manager = MagicMock()
    manager.attach_mock(mocks["camera"].capture, "capture")
    manager.attach_mock(mocks["identifier"].identify, "identify")
    manager.attach_mock(mocks["events"].record_attempt, "record_attempt")
    manager.attach_mock(mocks["notifications"].send, "send")
    mocks["identifier"].identify.return_value = Identification("BOB-02", 0.95, BOB)

    controller.request_access()

    names = [c[0] for c in manager.mock_calls if c[0] in {"capture", "identify", "record_attempt", "send"}]
    assert names == ["capture", "identify", "record_attempt", "send"]
    assert manager.mock_calls[0] == call.capture()
