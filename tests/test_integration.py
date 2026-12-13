"""End-to-end tests of the complete pipeline with real components.

Camera input -> identification -> decision -> vehicle access result
             -> security event -> owner notification

Only the camera is simulated; database, managers and controller are real.
Each test verifies the *persisted* outcome, not just the return value.
"""

from __future__ import annotations

import pytest

from autoguard.config import AutoGuardConfig
from autoguard.models import AccessStatus, Severity
from autoguard.system import AutoGuardSystem, build_system
from tests.conftest import AUTHORIZED_ID, STRANGER_ID, UNAUTHORIZED_ID

pytestmark = pytest.mark.integration


def _assert_audited(system: AutoGuardSystem, result) -> None:
    """The result is the newest event and (if notified) linked to it."""
    latest = system.events.get_history(limit=1)[0]
    assert latest.event_id == result.event_id
    assert latest.status is result.status
    assert latest.driver_id == result.driver_id
    if result.notification_id is not None:
        notification = system.notifications.get_notifications(limit=1)[0]
        assert notification.notification_id == result.notification_id
        assert notification.event_id == result.event_id


@pytest.mark.parametrize(
    ("setup", "expected_status", "expected_alert"),
    [
        (lambda cam: cam.present_person(AUTHORIZED_ID), AccessStatus.ACCESS_GRANTED, None),
        (
            lambda cam: cam.present_person(UNAUTHORIZED_ID),
            AccessStatus.ACCESS_DENIED,
            "Unauthorized driver denied",
        ),
        (
            lambda cam: cam.present_person(STRANGER_ID),
            AccessStatus.UNKNOWN_DRIVER,
            "Unknown person denied",
        ),
        (lambda cam: cam.present_unknown_person(), AccessStatus.UNKNOWN_DRIVER, "Unknown person denied"),
        (
            lambda cam: cam.present_low_confidence(AUTHORIZED_ID),
            AccessStatus.UNKNOWN_DRIVER,
            "Unknown person denied",
        ),
        (lambda cam: cam.disconnect(), AccessStatus.CAMERA_ERROR, "Camera failure"),
        (lambda cam: cam.inject_corrupted_data(), AccessStatus.INVALID_INPUT, "Invalid camera data"),
    ],
    ids=["authorized", "unauthorized", "not-enrolled", "no-face-match", "low-confidence",
         "camera-disconnected", "corrupted-data"],
)
@pytest.mark.requirement("REQ-ACC-01", "REQ-ACC-02", "REQ-ACC-03", "REQ-ACC-04", "REQ-SAF-01", "REQ-SAF-02", "REQ-LOG-01", "REQ-NOT-01")
def test_full_pipeline_scenarios(
    enrolled_system: AutoGuardSystem, setup, expected_status, expected_alert
) -> None:
    setup(enrolled_system.camera)

    result = enrolled_system.controller.request_access()

    assert result.status is expected_status
    assert result.access_granted is (expected_status is AccessStatus.ACCESS_GRANTED)
    assert result.warnings == ()
    _assert_audited(enrolled_system, result)
    notifications = enrolled_system.notifications.get_notifications()
    if expected_alert is None:
        assert notifications == []
    else:
        assert [n.title for n in notifications] == [expected_alert]


@pytest.mark.requirement("REQ-PRF-01")
def test_granted_access_applies_driver_profile(enrolled_system: AutoGuardSystem) -> None:
    enrolled_system.camera.present_person(AUTHORIZED_ID)

    result = enrolled_system.controller.request_access()

    settings = enrolled_system.profiles.current_settings
    assert settings == result.applied_settings
    assert settings is not None
    assert (settings.driver_id, settings.seat_position, settings.mirror_angle) == (
        AUTHORIZED_ID,
        35,
        -5,
    )
    assert settings.climate_temperature_c == 21.5


@pytest.mark.requirement("REQ-NOT-02")
class TestRepeatedUnauthorizedAttempts:
    def test_escalation_on_third_attempt(self, enrolled_system: AutoGuardSystem, clock) -> None:
        enrolled_system.camera.present_person(UNAUTHORIZED_ID)
        severities = []
        for _ in range(4):
            enrolled_system.controller.request_access()
            severities.append(enrolled_system.notifications.get_notifications(limit=1)[0].severity)
            clock.advance(20)

        assert severities == [Severity.WARNING, Severity.WARNING, Severity.CRITICAL, Severity.CRITICAL]
        assert enrolled_system.events.statistics().unauthorized == 4

    def test_mixed_unknown_and_unauthorized_attempts_add_up(
        self, enrolled_system: AutoGuardSystem
    ) -> None:
        cam = enrolled_system.camera
        for action in (cam.present_unknown_person, lambda: cam.present_person(UNAUTHORIZED_ID),
                       lambda: cam.present_person(STRANGER_ID)):
            action()
            enrolled_system.controller.request_access()
        latest = enrolled_system.notifications.get_notifications(limit=1)[0]
        assert latest.severity is Severity.CRITICAL
        assert "3 consecutive" in latest.message

    def test_authorized_access_resets_counter(self, enrolled_system: AutoGuardSystem) -> None:
        cam, controller = enrolled_system.camera, enrolled_system.controller
        cam.present_unknown_person()
        controller.request_access()
        controller.request_access()
        cam.present_person(AUTHORIZED_ID)
        controller.request_access()
        cam.present_unknown_person()
        controller.request_access()

        assert enrolled_system.notifications.get_notifications(limit=1)[0].severity is Severity.WARNING

    def test_attempts_outside_window_do_not_escalate(
        self, enrolled_system: AutoGuardSystem, clock
    ) -> None:
        enrolled_system.camera.present_unknown_person()
        for _ in range(3):
            enrolled_system.controller.request_access()
            clock.advance(200)  # window is 300 s -> at most 2 attempts inside it
        assert all(
            n.severity is Severity.WARNING for n in enrolled_system.notifications.get_notifications()
        )


class TestDriverLifecycle:
    @pytest.mark.requirement("REQ-DRV-04", "REQ-ACC-02")
    def test_revoking_authorization_takes_effect_immediately(
        self, enrolled_system: AutoGuardSystem
    ) -> None:
        enrolled_system.camera.present_person(AUTHORIZED_ID)
        assert enrolled_system.controller.request_access().access_granted

        enrolled_system.drivers.update_driver(AUTHORIZED_ID, authorized=False)

        assert enrolled_system.controller.request_access().status is AccessStatus.ACCESS_DENIED

    @pytest.mark.requirement("REQ-DRV-04", "REQ-ACC-01")
    def test_granting_authorization(self, enrolled_system: AutoGuardSystem) -> None:
        enrolled_system.drivers.update_driver(UNAUTHORIZED_ID, authorized=True)
        enrolled_system.camera.present_person(UNAUTHORIZED_ID)
        assert enrolled_system.controller.request_access().access_granted

    @pytest.mark.requirement("REQ-DRV-04", "REQ-ACC-03", "REQ-LOG-01")
    def test_removed_driver_becomes_unknown_but_history_is_kept(
        self, enrolled_system: AutoGuardSystem
    ) -> None:
        enrolled_system.camera.present_person(AUTHORIZED_ID)
        enrolled_system.controller.request_access()

        enrolled_system.drivers.remove_driver(AUTHORIZED_ID)

        assert enrolled_system.controller.request_access().status is AccessStatus.UNKNOWN_DRIVER
        statuses = [e.status for e in enrolled_system.events.get_history()]
        assert statuses == [AccessStatus.UNKNOWN_DRIVER, AccessStatus.ACCESS_GRANTED]

    @pytest.mark.requirement("REQ-DRV-01", "REQ-ACC-01")
    def test_newly_registered_driver_is_recognised(self, system: AutoGuardSystem) -> None:
        system.camera.present_person("CARL-03")
        assert system.controller.request_access().status is AccessStatus.UNKNOWN_DRIVER
        system.drivers.register_driver("CARL-03", "Carl")
        assert system.controller.request_access().access_granted


@pytest.mark.requirement("REQ-PER-01")
def test_state_persists_across_restart(db_path, clock, enrolled_system: AutoGuardSystem) -> None:
    """Simulates a vehicle restart: a new system instance on the same file."""
    enrolled_system.camera.present_person(UNAUTHORIZED_ID)
    enrolled_system.controller.request_access()

    restarted = build_system(db_path, AutoGuardConfig(), clock=clock)

    assert restarted.drivers.count() == 2
    assert len(restarted.events.get_history()) == 1
    assert restarted.notifications.unread_count() == 1


@pytest.mark.requirement("REQ-ACC-04", "REQ-CFG-02")
def test_custom_config_threshold_is_respected(db_path, clock) -> None:
    config = AutoGuardConfig(min_confidence=0.99, repeated_attempt_threshold=1)
    system = build_system(db_path, config, clock=clock)
    system.drivers.register_driver(AUTHORIZED_ID, "Alice")
    system.camera.present_person(AUTHORIZED_ID, confidence=0.97)  # below 0.99

    result = system.controller.request_access()

    assert result.status is AccessStatus.UNKNOWN_DRIVER
    assert system.notifications.get_notifications()[0].severity is Severity.CRITICAL
