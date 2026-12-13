"""Tests for the CAN gateway: frame validation, alive counter and bus errors.

The access controller is mocked here, so the tests can assert that an
invalid frame **never** triggers an access check.
"""

from __future__ import annotations

from datetime import datetime, timezone
from unittest.mock import MagicMock

import can
import pytest

from autoguard.can_codec import REQUEST_FRAME_ID, STATUS_FRAME_ID, AccessCanCodec
from autoguard.can_gateway import AccessCanGateway, AliveCounterMonitor, CounterCheck
from autoguard.models import AccessResult, AccessStatus
from autoguard.vehicle_controller import VehicleAccessController
from tests.conftest import BodyEcuTester

pytestmark = [pytest.mark.unit, pytest.mark.can]

NOW = datetime(2026, 1, 15, 8, 0, tzinfo=timezone.utc)
GRANTED = AccessResult(AccessStatus.ACCESS_GRANTED, "ok", NOW)


@pytest.mark.requirement("REQ-CAN-03")
class TestAliveCounterMonitor:
    @pytest.mark.parametrize(
        ("sequence", "expected"),
        [
            ([5], [CounterCheck.OK]),
            ([0, 1, 2], [CounterCheck.OK] * 3),
            ([14, 15, 0, 1], [CounterCheck.OK] * 4),  # wrap-around
            ([3, 3], [CounterCheck.OK, CounterCheck.REPEATED]),
            ([3, 5], [CounterCheck.OK, CounterCheck.OK]),  # one lost frame tolerated
            ([3, 6], [CounterCheck.OK, CounterCheck.WRONG_SEQUENCE]),
            ([3, 6, 7], [CounterCheck.OK, CounterCheck.WRONG_SEQUENCE, CounterCheck.OK]),
            ([3, 3, 3, 4], [CounterCheck.OK, CounterCheck.REPEATED, CounterCheck.REPEATED,
                            CounterCheck.OK]),
        ],
        ids=["first", "increasing", "wrap", "repeated", "gap-ok", "gap-too-big", "resync",
             "replay-stays-rejected"],
    )
    def test_sequences(self, sequence, expected) -> None:
        monitor = AliveCounterMonitor(max_delta=2)
        assert [monitor.check(c) for c in sequence] == expected

    def test_strict_monitor(self) -> None:
        monitor = AliveCounterMonitor(max_delta=1)
        assert [monitor.check(c) for c in (0, 2)] == [CounterCheck.OK, CounterCheck.WRONG_SEQUENCE]

    def test_reset(self) -> None:
        monitor = AliveCounterMonitor()
        monitor.check(4)
        monitor.reset()
        assert monitor.check(4) is CounterCheck.OK

    @pytest.mark.parametrize("max_delta", [0, 15])
    def test_invalid_max_delta(self, max_delta: int) -> None:
        with pytest.raises(ValueError):
            AliveCounterMonitor(max_delta)


@pytest.fixture
def controller() -> MagicMock:
    mock = MagicMock(spec=VehicleAccessController)
    mock.request_access.return_value = GRANTED
    return mock


@pytest.fixture
def gateway(ecu_bus: can.BusABC, controller: MagicMock) -> AccessCanGateway:
    return AccessCanGateway(ecu_bus, controller)


class TestValidRequests:
    @pytest.mark.requirement("REQ-CAN-01")
    def test_request_triggers_access_check_and_response(
        self, gateway: AccessCanGateway, controller: MagicMock, tester: BodyEcuTester
    ) -> None:
        tester.send_request()

        result = gateway.poll(timeout=1.0)

        assert result is GRANTED
        controller.request_access.assert_called_once_with()
        response = tester.receive_status()
        assert response is not None
        assert response.status is AccessStatus.ACCESS_GRANTED and response.vehicle_unlock
        assert (gateway.stats.accepted, gateway.stats.sent) == (1, 1)

    @pytest.mark.requirement("REQ-CAN-03")
    def test_status_alive_counter_increments_and_wraps(
        self, gateway: AccessCanGateway, tester: BodyEcuTester
    ) -> None:
        counters = []
        for _ in range(17):
            tester.send_request()
            gateway.poll(timeout=1.0)
            response = tester.receive_status()
            assert response is not None
            counters.append(response.alive_counter)
        assert counters == list(range(16)) + [0]

    @pytest.mark.requirement("REQ-CAN-04")
    def test_poll_without_traffic_returns_none(self, gateway: AccessCanGateway) -> None:
        assert gateway.poll(timeout=0.01) is None
        assert gateway.stats.received == 0

    @pytest.mark.requirement("REQ-CAN-04")
    def test_other_bus_traffic_is_ignored(
        self, gateway: AccessCanGateway, controller: MagicMock, tester: BodyEcuTester
    ) -> None:
        tester.send_raw(bytes(8), frame_id=0x123)
        tester.send_raw(tester.codec.encode_request(0), frame_id=REQUEST_FRAME_ID,
                        is_extended_id=True)
        for _ in range(2):
            gateway.poll(timeout=1.0)
        assert (gateway.stats.received, gateway.stats.ignored, gateway.stats.rejected) == (2, 2, 0)
        controller.request_access.assert_not_called()


@pytest.mark.negative
@pytest.mark.requirement("REQ-CAN-04")
class TestInvalidRequestsAreRejected:
    """Security-relevant: an invalid frame must never start an access check."""

    def _assert_rejected(self, gateway, controller, tester, reason: str) -> None:
        assert gateway.poll(timeout=1.0) is None
        controller.request_access.assert_not_called()
        assert gateway.stats.rejected == 1
        assert reason in (gateway.stats.last_rejection or "")
        assert tester.receive_status(timeout=0.05) is None  # no answer is sent

    @pytest.mark.requirement("REQ-CAN-02")
    def test_corrupted_checksum(self, gateway, controller, tester) -> None:
        data = bytearray(tester.codec.encode_request(0))
        data[0] ^= 0xFF
        tester.send_raw(bytes(data))
        self._assert_rejected(gateway, controller, tester, "checksum")

    @pytest.mark.requirement("REQ-CAN-02")
    def test_short_frame(self, gateway, controller, tester) -> None:
        tester.send_raw(tester.codec.encode_request(0)[:4])
        self._assert_rejected(gateway, controller, tester, "data bytes")

    @pytest.mark.requirement("REQ-CAN-02")
    def test_status_frame_sent_with_request_id(self, gateway, controller, tester) -> None:
        """A frame with valid content for another identifier (masquerade)."""
        codec = AccessCanCodec()
        tester.send_raw(codec.encode_status(GRANTED, 0))
        self._assert_rejected(gateway, controller, tester, "checksum")

    @pytest.mark.requirement("REQ-CAN-02")
    def test_unsupported_request_type(self, gateway, controller, tester) -> None:
        tester.send_raw(tester.codec.encode_request(0, request_type=5))
        self._assert_rejected(gateway, controller, tester, "RequestType")

    @pytest.mark.requirement("REQ-CAN-02")
    def test_remote_frame(self, gateway, controller, tester) -> None:
        tester.bus.send(can.Message(arbitration_id=REQUEST_FRAME_ID, is_remote_frame=True,
                                    is_extended_id=False, dlc=8))
        self._assert_rejected(gateway, controller, tester, "remote")

    @pytest.mark.requirement("REQ-CAN-03")
    def test_replayed_frame(self, gateway, controller, tester) -> None:
        """Recording a valid request and sending it again must not work."""
        recorded = tester.codec.encode_request(4)
        tester.send_raw(recorded)
        gateway.poll(timeout=1.0)
        tester.receive_status()
        controller.request_access.reset_mock()

        tester.send_raw(recorded)  # replay

        self._assert_rejected(gateway, controller, tester, "REPEATED")


@pytest.mark.negative
@pytest.mark.requirement("REQ-CAN-04")
def test_bus_send_failure_is_counted_not_raised(controller: MagicMock) -> None:
    bus = MagicMock(spec=can.BusABC)
    bus.send.side_effect = can.CanOperationError("bus off")
    gateway = AccessCanGateway(bus, controller)

    assert gateway.publish(GRANTED) is None

    assert (gateway.stats.sent, gateway.stats.send_errors) == (0, 1)


@pytest.mark.requirement("REQ-CAN-01")
def test_published_frame_uses_status_id(gateway: AccessCanGateway) -> None:
    message = gateway.publish(GRANTED)
    assert message is not None
    assert message.arbitration_id == STATUS_FRAME_ID and not message.is_extended_id
    assert len(message.data) == 8
