"""Domain models for AutoGuard.

All objects that move between modules are defined here as small, typed,
mostly immutable dataclasses. Keeping them free of I/O makes them trivial
to construct in tests and easy to reason about in an interview setting.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from enum import Enum


class AccessStatus(str, Enum):
    """Outcome of a single vehicle access attempt.

    Only ``ACCESS_GRANTED`` unlocks the vehicle. Every other state is a
    *denial*; the different values exist so that the reason for the denial is
    visible in logs, notifications and test assertions.
    """

    ACCESS_GRANTED = "ACCESS_GRANTED"
    ACCESS_DENIED = "ACCESS_DENIED"  # Known person, but not authorized to drive.
    UNKNOWN_DRIVER = "UNKNOWN_DRIVER"  # Person not enrolled / not recognised.
    CAMERA_ERROR = "CAMERA_ERROR"  # Camera disconnected or failed (fail-safe).
    INVALID_INPUT = "INVALID_INPUT"  # Camera delivered malformed data.
    SYSTEM_ERROR = "SYSTEM_ERROR"  # Unexpected internal failure (fail-safe).

    @property
    def is_granted(self) -> bool:
        """Return True only for the single state that unlocks the vehicle."""
        return self is AccessStatus.ACCESS_GRANTED


class Severity(str, Enum):
    """Severity level of an owner notification."""

    INFO = "INFO"
    WARNING = "WARNING"
    CRITICAL = "CRITICAL"


class CameraStatus(str, Enum):
    """Health state reported by a camera implementation."""

    CONNECTED = "CONNECTED"
    DISCONNECTED = "DISCONNECTED"
    FAULTY = "FAULTY"  # Connected, but producing corrupted output.


@dataclass(frozen=True)
class DriverProfile:
    """Simulated personal vehicle settings for a driver.

    These values are *simulations only*; AutoGuard does not control any
    real vehicle hardware.

    Attributes:
        seat_position: Seat slider position in percent (0 = fully forward).
        mirror_angle: Side-mirror angle in degrees (negative = inwards).
        climate_temperature_c: Preferred cabin temperature in degrees Celsius.
    """

    seat_position: int = 50
    mirror_angle: int = 0
    climate_temperature_c: float = 21.0


@dataclass(frozen=True)
class Driver:
    """A person enrolled in the AutoGuard driver database.

    Attributes:
        driver_id: Unique identifier, also the identity reported by the
            (simulated) camera recognition step.
        name: Human-readable name shown on the dashboard.
        authorized: Whether the person is currently allowed to drive.
            An enrolled but unauthorized person is *known* but still denied.
        profile: Simulated vehicle preferences applied on successful access.
    """

    driver_id: str
    name: str
    authorized: bool = True
    profile: DriverProfile = field(default_factory=DriverProfile)


@dataclass(frozen=True)
class CameraFrame:
    """Result of one camera capture after the (simulated) recognition step.

    In this MVP the camera simulator directly reports *who* it "sees" via
    ``subject_id``; no image processing takes place. A real implementation
    would derive ``subject_id`` and ``confidence`` from an image.

    Attributes:
        subject_id: Identity reported by recognition, or ``None`` when a
            person is visible but could not be matched to anyone.
        confidence: Recognition confidence in the range ``[0.0, 1.0]``.
        captured_at: Timestamp of the capture.
        camera_id: Identifier of the capturing camera.
    """

    subject_id: str | None
    confidence: float
    captured_at: datetime
    camera_id: str = "cabin-cam-0"


@dataclass(frozen=True)
class VehicleSettings:
    """Snapshot of simulated vehicle settings after applying a profile."""

    driver_id: str
    seat_position: int
    mirror_angle: int
    climate_temperature_c: float
    applied_at: datetime


@dataclass(frozen=True)
class AccessResult:
    """Full outcome of one access attempt, returned by the controller.

    Attributes:
        status: Final access decision.
        message: Human-readable explanation of the decision.
        timestamp: When the decision was made.
        driver_id: Identity involved in the attempt, if one was reported.
        driver_name: Name of the enrolled driver, if known.
        applied_settings: Simulated settings applied on ``ACCESS_GRANTED``.
        event_id: Database id of the recorded security event, if recorded.
        notification_id: Id of the owner notification, if one was created.
        alert_severity: Severity of the owner alert this attempt triggered,
            or ``None`` if no alert was due. Set even if delivery failed.
        warnings: Non-fatal problems (e.g. notification delivery failed).
            Warnings never change the access decision.
    """

    status: AccessStatus
    message: str
    timestamp: datetime
    driver_id: str | None = None
    driver_name: str | None = None
    applied_settings: VehicleSettings | None = None
    event_id: int | None = None
    notification_id: int | None = None
    alert_severity: Severity | None = None
    warnings: tuple[str, ...] = ()

    @property
    def access_granted(self) -> bool:
        """Convenience flag: True only when the vehicle was unlocked."""
        return self.status.is_granted


@dataclass(frozen=True)
class SecurityEvent:
    """A persisted record of one access attempt."""

    event_id: int
    timestamp: datetime
    status: AccessStatus
    driver_id: str | None
    message: str


@dataclass(frozen=True)
class Notification:
    """An in-app alert addressed to the vehicle owner."""

    notification_id: int
    timestamp: datetime
    severity: Severity
    title: str
    message: str
    event_id: int | None = None
    read: bool = False
