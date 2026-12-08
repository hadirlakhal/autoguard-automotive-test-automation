"""Camera abstraction.

The vehicle controller depends only on this interface, never on a concrete
camera. Today the only implementation is
:class:`~autoguard.camera_simulator.SimulatedCamera`; a real webcam-based
implementation can be added later without changing the controller
(dependency inversion).
"""

from __future__ import annotations

from abc import ABC, abstractmethod

from autoguard.models import CameraFrame, CameraStatus


class Camera(ABC):
    """Interface every in-cabin camera implementation must provide."""

    camera_id: str

    @abstractmethod
    def status(self) -> CameraStatus:
        """Report the current health of the camera."""

    @abstractmethod
    def capture(self) -> CameraFrame:
        """Capture one frame and run identification on it.

        Raises:
            CameraDisconnectedError: If the camera is not reachable.
            InvalidCameraDataError: If the implementation itself detects
                that the captured data is unusable.
        """
