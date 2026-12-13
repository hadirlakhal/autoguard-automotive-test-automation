"""Tests for security event recording, history and repeated-attempt detection."""

from __future__ import annotations

import pytest

from autoguard.event_manager import EventManager
from autoguard.models import AccessStatus

pytestmark = pytest.mark.unit

GRANTED = AccessStatus.ACCESS_GRANTED
DENIED = AccessStatus.ACCESS_DENIED
UNKNOWN = AccessStatus.UNKNOWN_DRIVER
CAMERA = AccessStatus.CAMERA_ERROR


class TestRecording:
    @pytest.mark.requirement("REQ-LOG-01")
    def test_record_attempt_persists_all_fields(self, event_manager: EventManager, clock) -> None:
        event = event_manager.record_attempt(GRANTED, "ALICE-01", "Welcome")

        [stored] = event_manager.get_history()
        assert stored == event
        assert stored.timestamp == clock.now
        assert (stored.status, stored.driver_id, stored.message) == (GRANTED, "ALICE-01", "Welcome")

    @pytest.mark.requirement("REQ-LOG-01")
    def test_event_without_identity(self, event_manager: EventManager) -> None:
        event_manager.record_attempt(CAMERA, None, "camera failed")
        assert event_manager.get_history()[0].driver_id is None

    @pytest.mark.requirement("REQ-LOG-02")
    def test_history_is_newest_first_and_limited(self, event_manager: EventManager, clock) -> None:
        for index in range(5):
            event_manager.record_attempt(DENIED, f"USER-{index}", "denied")
            clock.advance(1)
        history = event_manager.get_history(limit=3)
        assert [e.driver_id for e in history] == ["USER-4", "USER-3", "USER-2"]

    @pytest.mark.requirement("REQ-LOG-02")
    def test_empty_history(self, event_manager: EventManager) -> None:
        assert event_manager.get_history() == []
        stats = event_manager.statistics()
        assert (stats.total, stats.granted, stats.unauthorized, stats.errors) == (0, 0, 0, 0)

    @pytest.mark.requirement("REQ-LOG-02")
    def test_statistics(self, event_manager: EventManager) -> None:
        for status in (GRANTED, GRANTED, DENIED, UNKNOWN, CAMERA, AccessStatus.SYSTEM_ERROR):
            event_manager.record_attempt(status, None, "x")
        stats = event_manager.statistics()
        assert (stats.total, stats.granted, stats.unauthorized, stats.errors) == (6, 2, 2, 2)


@pytest.mark.requirement("REQ-NOT-02")
class TestRepeatedAttempts:
    """``recent_unauthorized_count`` drives the CRITICAL escalation."""

    def _record(self, manager: EventManager, clock, statuses, step: float = 10) -> None:
        for status in statuses:
            manager.record_attempt(status, None, "x")
            clock.advance(step)

    @pytest.mark.parametrize(
        ("statuses", "expected"),
        [
            ([], 0),
            ([DENIED], 1),
            ([DENIED, UNKNOWN, DENIED], 3),
            ([DENIED, DENIED, GRANTED], 0),  # legitimate driver resets the counter
            ([DENIED, GRANTED, DENIED, UNKNOWN], 2),
            ([DENIED, CAMERA, DENIED], 2),  # technical errors neither count nor reset
        ],
        ids=["none", "single", "three", "reset-by-grant", "after-grant", "camera-ignored"],
    )
    def test_count(self, event_manager: EventManager, clock, statuses, expected) -> None:
        self._record(event_manager, clock, statuses)
        assert event_manager.recent_unauthorized_count() == expected

    def test_old_attempts_outside_window_are_ignored(self, event_manager: EventManager, clock) -> None:
        self._record(event_manager, clock, [DENIED, DENIED])
        clock.advance(301)  # window is 300 s
        self._record(event_manager, clock, [DENIED])
        assert event_manager.recent_unauthorized_count() == 1

    def test_explicit_now_parameter(self, event_manager: EventManager, clock) -> None:
        start = clock.now
        self._record(event_manager, clock, [DENIED, DENIED])
        assert event_manager.recent_unauthorized_count(now=start) == 2
