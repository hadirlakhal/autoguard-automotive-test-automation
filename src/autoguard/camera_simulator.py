"""Simulated in-cabin camera.

IMPORTANT: this module performs **no image processing and no facial
recognition**. It simply reports a pre-configured identity, as if a
recognition algorithm had produced it. This lets the rest of the system
(and the test suite) be developed and verified without camera hardware.

Supported scenarios (see :class:`CameraScenario`):

* ``KNOWN_PERSON``      - an identity with high confidence. Whether that person
                          is *authorized* is decided later from the database.
* ``UNKNOWN_PERSON``    - a person is visible but matches no enrolled driver.
* ``LOW_CONFIDENCE``    - an identity is reported, but with low confidence.
* ``DISCONNECTED``      - the camera does not respond.
* ``CORRUPTED_DATA``    - the camera responds with corrupted values.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from enum import Enum

from autoguard.camera import Camera
from autoguard.exceptions import CameraDisconnectedError
from autoguard.models import CameraFrame, CameraStatus

DEFAULT_MATCH_CONFIDENCE = 0.97
DEFAULT_LOW_CONFIDENCE = 0.45


class CameraScenario(str, Enum):
    """Pre-defined behaviours of the simulated camera."""

    KNOWN_PERSON = "KNOWN_PERSON"
    UNKNOWN_PERSON = "UNKNOWN_PERSON"
    LOW_CONFIDENCE = "LOW_CONFIDENCE"
    DISCONNECTED = "DISCONNECTED"
    CORRUPTED_DATA = "CORRUPTED_DATA"


class SimulatedCamera(Camera):
    """A camera whose output is controlled by the caller.

    Args:
        camera_id: Identifier reported in each frame.
        clock: Returns "now"; injectable for deterministic tests.

    Example:
        >>> cam = SimulatedCamera()
        >>> cam.present_person("ALICE-01")
        >>> cam.capture().subject_id
        'ALICE-01'
    """

    def __init__(
        self,
        camera_id: str = "sim-cam-0",
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.camera_id = camera_id
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._scenario = CameraScenario.UNKNOWN_PERSON
        self._subject_id: str | None = None
        self._confidence = 0.0
        self.capture_count = 0

    # ----------------------------------------------------------- scenarios
    @property
    def scenario(self) -> CameraScenario:
        """The scenario the camera is currently simulating."""
        return self._scenario

    def present_person(
        self, subject_id: str, confidence: float = DEFAULT_MATCH_CONFIDENCE
    ) -> None:
        """Simulate a recognised person sitting in the driver seat."""
        self._scenario = CameraScenario.KNOWN_PERSON
        self._subject_id = subject_id
        self._confidence = confidence

    def present_unknown_person(self) -> None:
        """Simulate a person who matches no enrolled driver."""
        self._scenario = CameraScenario.UNKNOWN_PERSON
        self._subject_id = None
        self._confidence = 0.0

    def present_low_confidence(
        self, subject_id: str, confidence: float = DEFAULT_LOW_CONFIDENCE
    ) -> None:
        """Simulate a poor match (bad lighting, partially covered face, ...)."""
        self._scenario = CameraScenario.LOW_CONFIDENCE
        self._subject_id = subject_id
        self._confidence = confidence

    def disconnect(self) -> None:
        """Simulate an unplugged or unresponsive camera."""
        self._scenario = CameraScenario.DISCONNECTED

    def inject_corrupted_data(self) -> None:
        """Simulate a camera that responds with garbage values."""
        self._scenario = CameraScenario.CORRUPTED_DATA

    def apply_scenario(self, scenario: CameraScenario, subject_id: str | None = None) -> None:
        """Switch to ``scenario`` in one call (used by the dashboard).

        Raises:
            ValueError: If the scenario needs a ``subject_id`` and none is given.
        """
        if scenario is CameraScenario.KNOWN_PERSON:
            if not subject_id:
                raise ValueError("KNOWN_PERSON scenario requires a subject_id")
            self.present_person(subject_id)
        elif scenario is CameraScenario.LOW_CONFIDENCE:
            if not subject_id:
                raise ValueError("LOW_CONFIDENCE scenario requires a subject_id")
            self.present_low_confidence(subject_id)
        elif scenario is CameraScenario.UNKNOWN_PERSON:
            self.present_unknown_person()
        elif scenario is CameraScenario.DISCONNECTED:
            self.disconnect()
        else:
            self.inject_corrupted_data()

    # ------------------------------------------------------ Camera interface
    def status(self) -> CameraStatus:
        """Report health based on the active scenario."""
        if self._scenario is CameraScenario.DISCONNECTED:
            return CameraStatus.DISCONNECTED
        if self._scenario is CameraScenario.CORRUPTED_DATA:
            return CameraStatus.FAULTY
        return CameraStatus.CONNECTED

    def capture(self) -> CameraFrame:
        """Return a frame according to the active scenario.

        Raises:
            CameraDisconnectedError: In the ``DISCONNECTED`` scenario.
        """
        self.capture_count += 1
        if self._scenario is CameraScenario.DISCONNECTED:
            raise CameraDisconnectedError(f"camera {self.camera_id} is not responding")
        if self._scenario is CameraScenario.CORRUPTED_DATA:
            # Deliberately invalid values: downstream validation must catch them.
            return CameraFrame(
                subject_id="\x00\x7f#corrupt",
                confidence=float("nan"),
                captured_at=self._clock(),
                camera_id=self.camera_id,
            )
        return CameraFrame(
            subject_id=self._subject_id,
            confidence=self._confidence,
            captured_at=self._clock(),
            camera_id=self.camera_id,
        )
