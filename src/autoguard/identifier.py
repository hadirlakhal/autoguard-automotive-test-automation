"""Driver identification: turn a camera frame into an enrolled driver.

This step sits between the camera and the access decision. It

1. validates the frame (the camera is an external input and is not trusted),
2. rejects identities below the configured confidence threshold, and
3. looks the identity up in the driver database.
"""

from __future__ import annotations

import math
from dataclasses import dataclass

from autoguard.driver_manager import DRIVER_ID_PATTERN, DriverManager
from autoguard.exceptions import InvalidCameraDataError
from autoguard.models import CameraFrame, Driver


@dataclass(frozen=True)
class Identification:
    """Result of identifying the person in a frame.

    Attributes:
        subject_id: Identity reported by the camera (may be ``None``).
        confidence: Recognition confidence reported by the camera.
        driver: Enrolled driver record, or ``None`` if not identified.
        reason: Short explanation when ``driver`` is ``None``.
    """

    subject_id: str | None
    confidence: float
    driver: Driver | None
    reason: str = ""


class DriverIdentifier:
    """Validates camera output and resolves it to a :class:`Driver`.

    Args:
        driver_manager: Source of enrolled drivers.
        min_confidence: Minimum confidence for a trusted identity.
    """

    def __init__(self, driver_manager: DriverManager, min_confidence: float) -> None:
        self._drivers = driver_manager
        self._min_confidence = min_confidence

    @staticmethod
    def validate_frame(frame: object) -> CameraFrame:
        """Check that ``frame`` is a well-formed :class:`CameraFrame`.

        Raises:
            InvalidCameraDataError: For wrong types, non-finite or
                out-of-range confidence, or malformed identities.
        """
        if not isinstance(frame, CameraFrame):
            raise InvalidCameraDataError(
                f"expected CameraFrame, camera returned {type(frame).__name__}"
            )
        confidence = frame.confidence
        if (
            isinstance(confidence, bool)
            or not isinstance(confidence, (int, float))
            or not math.isfinite(confidence)
            or not 0.0 <= confidence <= 1.0
        ):
            raise InvalidCameraDataError(f"invalid confidence value: {confidence!r}")
        subject_id = frame.subject_id
        if subject_id is not None and (
            not isinstance(subject_id, str) or not DRIVER_ID_PATTERN.fullmatch(subject_id)
        ):
            raise InvalidCameraDataError(f"malformed subject identity: {subject_id!r}")
        return frame

    def identify(self, frame: object) -> Identification:
        """Identify the person in ``frame``.

        Returns:
            An :class:`Identification`; ``driver`` is ``None`` when the
            person is unknown or the match is not confident enough.

        Raises:
            InvalidCameraDataError: If the frame is malformed.
            DatabaseError: If the driver database is unavailable.
        """
        valid = self.validate_frame(frame)
        if valid.subject_id is None:
            return Identification(None, valid.confidence, None, "no matching face")
        if valid.confidence < self._min_confidence:
            return Identification(
                valid.subject_id,
                valid.confidence,
                None,
                f"confidence {valid.confidence:.2f} below threshold {self._min_confidence:.2f}",
            )
        driver = self._drivers.find_driver(valid.subject_id)
        if driver is None:
            return Identification(
                valid.subject_id, valid.confidence, None, "identity not enrolled"
            )
        return Identification(valid.subject_id, valid.confidence, driver)
