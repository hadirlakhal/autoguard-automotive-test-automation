"""Negative and edge-case tests against the real, wired system.

These complement the mocked unit tests: here real components fail (the
database file disappears, the camera returns junk) and we check that the
system degrades safely - access is denied and nothing crashes.
"""

from __future__ import annotations

from pathlib import Path
from unittest.mock import MagicMock, patch

import pytest

from autoguard.camera import Camera
from autoguard.config import AutoGuardConfig, load_config
from autoguard.exceptions import ConfigurationError, DatabaseError
from autoguard.models import AccessStatus, CameraStatus
from autoguard.system import AutoGuardSystem, build_system
from tests.conftest import AUTHORIZED_ID, UNAUTHORIZED_ID

pytestmark = pytest.mark.negative


@pytest.mark.requirement("REQ-ACC-03")
def test_empty_driver_database_denies_everyone(system: AutoGuardSystem) -> None:
    assert system.drivers.count() == 0
    system.camera.present_person(AUTHORIZED_ID)

    result = system.controller.request_access()

    assert result.status is AccessStatus.UNKNOWN_DRIVER
    assert result.event_id is not None


@pytest.mark.parametrize(
    "raw_output",
    [None, {"subject_id": AUTHORIZED_ID}, b"\x00\x01", AUTHORIZED_ID, 3.14],
    ids=["none", "dict", "bytes", "bare-string", "float"],
)
@pytest.mark.requirement("REQ-SAF-02")
def test_camera_returning_wrong_type(enrolled_system: AutoGuardSystem, raw_output) -> None:
    """Even when the raw output *mentions* an authorized id, access is denied."""
    fake_camera = MagicMock(spec=Camera)
    fake_camera.capture.return_value = raw_output
    enrolled_system.controller.camera = fake_camera

    result = enrolled_system.controller.request_access()

    assert result.status is AccessStatus.INVALID_INPUT
    assert not result.access_granted


@pytest.mark.requirement("REQ-SAF-03")
def test_database_becomes_unavailable_at_runtime(
    enrolled_system: AutoGuardSystem, tmp_path: Path
) -> None:
    """The DB path suddenly points to a directory (e.g. storage unmounted)."""
    enrolled_system.camera.present_person(AUTHORIZED_ID)
    enrolled_system.database.path = tmp_path  # a directory cannot be opened as a DB

    result = enrolled_system.controller.request_access()

    assert result.status is AccessStatus.SYSTEM_ERROR
    assert not result.access_granted
    assert result.event_id is None and result.notification_id is None
    assert any("security event not recorded" in w for w in result.warnings)
    assert any("owner notification failed" in w for w in result.warnings)


@pytest.mark.requirement("REQ-PER-02")
def test_database_unavailable_at_startup(tmp_path: Path) -> None:
    with pytest.raises(DatabaseError):
        build_system(tmp_path)  # a directory, not a file


@pytest.mark.requirement("REQ-CFG-01")
def test_corrupted_configuration_prevents_startup(tmp_path: Path) -> None:
    config_file = tmp_path / "config.json"
    config_file.write_text('{"min_confidence": 0.8, "repeated_attempt_threshold": ')
    with pytest.raises(ConfigurationError, match="corrupted"):
        load_config(config_file)


@pytest.mark.requirement("REQ-SAF-04")
def test_notification_failure_does_not_block_logging(enrolled_system: AutoGuardSystem) -> None:
    enrolled_system.camera.present_person(UNAUTHORIZED_ID)
    with patch.object(
        enrolled_system.database, "insert_notification", side_effect=DatabaseError("full")
    ):
        result = enrolled_system.controller.request_access()

    assert result.status is AccessStatus.ACCESS_DENIED
    assert result.event_id is not None
    assert enrolled_system.events.get_history()[0].event_id == result.event_id
    assert enrolled_system.notifications.get_notifications() == []


@pytest.mark.parametrize(
    "exception",
    [RuntimeError("x"), MemoryError(), AttributeError("x"), TypeError("x"), IndexError("x")],
    ids=lambda e: type(e).__name__,
)
@pytest.mark.requirement("REQ-SAF-03")
def test_unexpected_exceptions_never_escape(enrolled_system: AutoGuardSystem, exception) -> None:
    with patch.object(enrolled_system.camera, "capture", side_effect=exception):
        result = enrolled_system.controller.request_access()
    assert result.status is AccessStatus.SYSTEM_ERROR
    assert type(exception).__name__ in result.message


@pytest.mark.requirement("REQ-NOT-02")
def test_many_repeated_unauthorized_attempts(enrolled_system: AutoGuardSystem, clock) -> None:
    enrolled_system.camera.present_person(UNAUTHORIZED_ID)
    results = []
    for _ in range(25):
        results.append(enrolled_system.controller.request_access())
        clock.advance(5)

    assert all(r.status is AccessStatus.ACCESS_DENIED for r in results)
    assert len(enrolled_system.events.get_history(limit=None)) == 25
    assert len({r.event_id for r in results}) == 25  # every attempt has its own record


@pytest.mark.requirement("REQ-SAF-01")
def test_camera_failure_then_recovery(enrolled_system: AutoGuardSystem) -> None:
    cam = enrolled_system.camera
    cam.disconnect()
    assert cam.status() is CameraStatus.DISCONNECTED
    assert enrolled_system.controller.request_access().status is AccessStatus.CAMERA_ERROR

    cam.present_person(AUTHORIZED_ID)

    assert enrolled_system.controller.request_access().access_granted


@pytest.mark.requirement("REQ-SAF-03")
def test_corrupted_driver_record_in_database(enrolled_system: AutoGuardSystem) -> None:
    """A row written by another tool with an out-of-range profile value."""
    import sqlite3

    with sqlite3.connect(enrolled_system.database.path) as conn:
        conn.execute("UPDATE drivers SET seat_position = 999 WHERE driver_id = ?", (AUTHORIZED_ID,))
    conn.close()
    enrolled_system.camera.present_person(AUTHORIZED_ID)

    result = enrolled_system.controller.request_access()

    assert result.access_granted  # identity and authorization are valid
    assert result.applied_settings is None
    assert any("seat_position" in w for w in result.warnings)


@pytest.mark.requirement("REQ-CFG-02")
def test_default_config_used_when_none_given(db_path: Path) -> None:
    assert build_system(db_path).config == AutoGuardConfig()
