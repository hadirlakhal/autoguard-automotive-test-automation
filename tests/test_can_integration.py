"""End-to-end CAN tests with the complete, real AutoGuard system.

Body ECU (tester) --AG_AccessRequest--> AutoGuard gateway -> controller
    -> camera, identification, decision, event log, notification
Body ECU (tester) <--AG_AccessStatus--- AutoGuard gateway

This mirrors how an ECU is tested with a tool such as CANoe: the test only
talks to the device under test through the bus.
"""

from __future__ import annotations

import threading
import time
from pathlib import Path

import can
import pytest

from autoguard.can_codec import REQUEST_FRAME_ID, STATUS_FRAME_ID
from autoguard.can_gateway import AccessCanGateway
from autoguard.models import AccessStatus, Severity
from autoguard.system import AutoGuardSystem
from tests.conftest import AUTHORIZED_ID, UNAUTHORIZED_ID, BodyEcuTester

pytestmark = [pytest.mark.integration, pytest.mark.can]

#: Requirement used in the timing test. Generous on purpose: it must hold on
#: slow CI machines, too. A real ECU requirement would be much tighter and
#: measured on the target hardware.
MAX_RESPONSE_TIME_S = 0.5


@pytest.fixture
def gateway(ecu_bus: can.BusABC, enrolled_system: AutoGuardSystem) -> AccessCanGateway:
    return AccessCanGateway(ecu_bus, enrolled_system.controller)


def _request(tester: BodyEcuTester, gateway: AccessCanGateway):
    tester.send_request()
    gateway.poll(timeout=1.0)
    response = tester.receive_status()
    assert response is not None, "no AG_AccessStatus received"
    return response


@pytest.mark.parametrize(
    ("setup", "status", "unlock", "alert"),
    [
        (lambda cam: cam.present_person(AUTHORIZED_ID), AccessStatus.ACCESS_GRANTED, True, None),
        (lambda cam: cam.present_person(UNAUTHORIZED_ID), AccessStatus.ACCESS_DENIED, False,
         Severity.WARNING),
        (lambda cam: cam.present_unknown_person(), AccessStatus.UNKNOWN_DRIVER, False,
         Severity.WARNING),
        (lambda cam: cam.disconnect(), AccessStatus.CAMERA_ERROR, False, Severity.WARNING),
        (lambda cam: cam.inject_corrupted_data(), AccessStatus.INVALID_INPUT, False,
         Severity.WARNING),
    ],
    ids=["authorized", "unauthorized", "unknown", "camera-disconnected", "corrupted-camera"],
)
@pytest.mark.requirement("REQ-CAN-01", "REQ-ACC-01", "REQ-ACC-02", "REQ-ACC-03", "REQ-SAF-01", "REQ-SAF-02")
def test_access_decision_on_the_bus(
    enrolled_system, gateway, tester, setup, status, unlock, alert
) -> None:
    setup(enrolled_system.camera)

    response = _request(tester, gateway)

    assert response.status is status
    assert response.vehicle_unlock is unlock
    assert response.alert_level is alert
    # The bus answer and the audit log agree.
    assert enrolled_system.events.get_history(limit=1)[0].status is status


@pytest.mark.requirement("REQ-CAN-01", "REQ-PRF-01")
def test_granted_frame_carries_driver_profile(enrolled_system, gateway, tester) -> None:
    enrolled_system.camera.present_person(AUTHORIZED_ID)

    response = _request(tester, gateway)

    assert response.profile_valid is True
    assert (response.seat_position, response.mirror_angle, response.climate_temperature_c) == (
        35,
        -5,
        21.5,
    )


@pytest.mark.requirement("REQ-CAN-01", "REQ-NOT-02")
def test_repeated_attempts_escalate_alert_level_on_bus(enrolled_system, gateway, tester) -> None:
    enrolled_system.camera.present_person(UNAUTHORIZED_ID)
    levels = [_request(tester, gateway).alert_level for _ in range(3)]
    assert levels == [Severity.WARNING, Severity.WARNING, Severity.CRITICAL]


@pytest.mark.requirement("REQ-CAN-03", "REQ-CAN-04")
def test_replayed_request_does_not_create_an_access_attempt(
    enrolled_system, gateway, tester
) -> None:
    enrolled_system.camera.present_person(AUTHORIZED_ID)
    recorded = tester.codec.encode_request(0)
    tester.send_raw(recorded)
    gateway.poll(timeout=1.0)

    tester.send_raw(recorded)  # an attacker replays the recorded frame
    gateway.poll(timeout=1.0)

    assert len(enrolled_system.events.get_history()) == 1
    assert gateway.stats.rejected == 1


@pytest.mark.requirement("REQ-CAN-05")
def test_running_ecu_answers_within_response_time(enrolled_system, gateway, tester) -> None:
    """Gateway runs in its own thread, like a real ECU; the tester only uses the bus."""
    enrolled_system.camera.present_person(AUTHORIZED_ID)
    stop = threading.Event()
    worker = threading.Thread(target=gateway.serve, args=(stop,), kwargs={"poll_interval": 0.01})
    worker.start()
    try:
        timings = []
        for _ in range(5):
            start = time.perf_counter()
            tester.send_request()
            response = tester.receive_status(timeout=2.0)
            timings.append(time.perf_counter() - start)
            assert response is not None and response.status is AccessStatus.ACCESS_GRANTED
    finally:
        stop.set()
        worker.join(timeout=2.0)

    assert not worker.is_alive()
    assert max(timings) < MAX_RESPONSE_TIME_S, f"response times: {timings}"


@pytest.mark.requirement("REQ-CAN-06")
def test_bus_traffic_is_recorded_as_asc_trace(
    enrolled_system, gateway, tester, can_channel: str, tmp_path: Path
) -> None:
    """A passive logger node records the traffic in Vector ASC format."""
    trace_file = tmp_path / "trace.asc"
    logger_bus = can.Bus(interface="virtual", channel=can_channel)
    writer = can.ASCWriter(trace_file)
    notifier = can.Notifier(logger_bus, [writer])
    try:
        enrolled_system.camera.present_person(AUTHORIZED_ID)
        _request(tester, gateway)
        time.sleep(0.2)  # let the notifier thread write the frames
    finally:
        notifier.stop()
        writer.stop()
        logger_bus.shutdown()

    frames = list(can.ASCReader(trace_file))
    assert [f.arbitration_id for f in frames] == [REQUEST_FRAME_ID, STATUS_FRAME_ID]
    assert tester.codec.decode_status(bytes(frames[1].data)).vehicle_unlock is True
