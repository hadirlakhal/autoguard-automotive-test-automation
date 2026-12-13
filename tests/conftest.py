"""Shared Pytest fixtures.

Design goals for the test data:

* **Isolation** - every test gets its own SQLite file inside ``tmp_path``;
  no test can see data written by another test.
* **Determinism** - time is controlled by :class:`FakeClock`, so time-window
  logic (repeated attempts) is tested without ``sleep``.
* **No hardware** - only the simulated camera or mocks are used.
"""

from __future__ import annotations

import time
import uuid
from collections.abc import Iterator
from datetime import datetime, timedelta, timezone
from pathlib import Path

import can
import pytest

from autoguard.camera_simulator import SimulatedCamera
from autoguard.can_codec import REQUEST_FRAME_ID, STATUS_FRAME_ID, AccessCanCodec, StatusFrame
from autoguard.config import AutoGuardConfig
from autoguard.database import Database
from autoguard.driver_manager import DriverManager
from autoguard.event_manager import EventManager
from autoguard.models import DriverProfile
from autoguard.notification_manager import NotificationManager
from autoguard.system import AutoGuardSystem, build_system

# pytester: runs pytest inside a test (used to test the traceability plugin).
# reqtrace.plugin: links tests to docs/requirements.md (see pytest.ini).
pytest_plugins = ("pytester", "reqtrace.plugin")

AUTHORIZED_ID = "ALICE-01"
UNAUTHORIZED_ID = "BOB-02"
STRANGER_ID = "STRANGER-99"  # a recognised identity that is not enrolled

ALICE_PROFILE = DriverProfile(seat_position=35, mirror_angle=-5, climate_temperature_c=21.5)


class FakeClock:
    """A controllable clock. Call it to get "now"; ``advance`` to move time."""

    def __init__(self, start: datetime | None = None) -> None:
        self.now = start or datetime(2026, 1, 15, 8, 0, 0, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, seconds: float) -> None:
        """Move the clock forward by ``seconds``."""
        self.now += timedelta(seconds=seconds)


@pytest.fixture
def clock() -> FakeClock:
    """Deterministic clock starting at a fixed date."""
    return FakeClock()


@pytest.fixture
def db_path(tmp_path: Path) -> Path:
    """Path to a not-yet-existing database file in a temp directory."""
    return tmp_path / "autoguard_test.db"


@pytest.fixture
def database(db_path: Path) -> Database:
    """An initialised, empty database."""
    db = Database(db_path)
    db.initialize()
    return db


@pytest.fixture
def driver_manager(database: Database) -> DriverManager:
    """Driver manager backed by an empty database."""
    return DriverManager(database)


@pytest.fixture
def event_manager(database: Database, clock: FakeClock) -> EventManager:
    """Event manager with a 300 s window and the fake clock."""
    return EventManager(database, window_seconds=300, clock=clock)


@pytest.fixture
def notification_manager(database: Database, clock: FakeClock) -> NotificationManager:
    """Notification manager using the fake clock."""
    return NotificationManager(database, clock=clock)


@pytest.fixture
def camera(clock: FakeClock) -> SimulatedCamera:
    """A simulated camera (defaults to the UNKNOWN_PERSON scenario)."""
    return SimulatedCamera(clock=clock)


@pytest.fixture
def system(db_path: Path, clock: FakeClock, camera: SimulatedCamera) -> AutoGuardSystem:
    """A complete, wired system with an empty driver database."""
    return build_system(db_path, AutoGuardConfig(), camera=camera, clock=clock)


@pytest.fixture
def enrolled_system(system: AutoGuardSystem) -> AutoGuardSystem:
    """A complete system with one authorized and one unauthorized driver."""
    system.drivers.register_driver(AUTHORIZED_ID, "Alice Example", True, ALICE_PROFILE)
    system.drivers.register_driver(UNAUTHORIZED_ID, "Bob Example", authorized=False)
    return system


# ------------------------------------------------------------------ CAN bus
class BodyEcuTester:
    """Test node on the CAN bus, playing the Body ECU (like a CANoe test module).

    It sends ``AG_AccessRequest`` frames with a correctly advancing alive
    counter and waits for the ``AG_AccessStatus`` answer.
    """

    def __init__(self, bus: can.BusABC, codec: AccessCanCodec) -> None:
        self.bus = bus
        self.codec = codec
        self.counter = 0

    def send_raw(
        self, data: bytes, frame_id: int = REQUEST_FRAME_ID, is_extended_id: bool = False
    ) -> None:
        """Send arbitrary bytes (for fault injection)."""
        self.bus.send(
            can.Message(arbitration_id=frame_id, data=data, is_extended_id=is_extended_id)
        )

    def send_request(self) -> None:
        """Send a valid access request and advance the alive counter."""
        self.send_raw(self.codec.encode_request(self.counter))
        self.counter = (self.counter + 1) % 16

    def receive_status(self, timeout: float = 1.0) -> StatusFrame | None:
        """Wait for the next status frame; ``None`` if none arrives in time."""
        deadline = time.monotonic() + timeout
        while (remaining := deadline - time.monotonic()) > 0:
            message = self.bus.recv(remaining)
            if message is not None and message.arbitration_id == STATUS_FRAME_ID:
                return self.codec.decode_status(bytes(message.data))
        return None


@pytest.fixture
def can_channel() -> str:
    """A virtual CAN channel name unique to this test (isolation)."""
    return f"autoguard-test-{uuid.uuid4().hex}"


@pytest.fixture
def ecu_bus(can_channel: str) -> Iterator[can.BusABC]:
    """Bus connection used by the AutoGuard gateway."""
    bus = can.Bus(interface="virtual", channel=can_channel)
    yield bus
    bus.shutdown()


@pytest.fixture
def tester(can_channel: str) -> Iterator[BodyEcuTester]:
    """Body ECU test node on the same virtual channel as ``ecu_bus``."""
    bus = can.Bus(interface="virtual", channel=can_channel)
    yield BodyEcuTester(bus, AccessCanCodec())
    bus.shutdown()
