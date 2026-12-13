"""Vehicle access controller - the heart of AutoGuard.

One call to :meth:`VehicleAccessController.request_access` runs the full
pipeline::

    camera capture -> identification -> access decision
        -> (simulated) profile -> security event -> owner notification

Safety principles
-----------------
* **Fail-safe**: any failure *before* the decision (camera, invalid data,
  database, unexpected bug) results in a denial. The vehicle is never
  unlocked because of an error.
* **Decision first**: failures *after* the decision (event log,
  notification, profile) never change it. They are reported in
  ``AccessResult.warnings`` and logged.
* **Always audited**: every attempt is recorded when the log is available.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, timezone

from autoguard.camera import Camera
from autoguard.event_manager import UNAUTHORIZED_STATUSES, EventManager
from autoguard.exceptions import (
    AutoGuardError,
    CameraError,
    DatabaseError,
    InvalidCameraDataError,
    NotificationError,
    ValidationError,
)
from autoguard.identifier import DriverIdentifier, Identification
from autoguard.models import AccessResult, AccessStatus, Driver, Severity, VehicleSettings
from autoguard.notification_manager import NotificationManager, build_alert
from autoguard.profile_manager import ProfileManager

logger = logging.getLogger(__name__)


class VehicleAccessController:
    """Decides whether the person in the driver seat may drive.

    All collaborators are injected, so each can be replaced by a mock in
    tests (e.g. a camera that raises, a database that is down).

    Args:
        camera: Source of frames.
        identifier: Validates frames and resolves identities.
        event_manager: Audit log.
        notification_manager: Owner alerts.
        profile_manager: Simulated vehicle settings.
        repeated_attempt_threshold: Unauthorized attempts that escalate to
            a CRITICAL alert.
        clock: Returns "now"; injectable for deterministic tests.
    """

    def __init__(
        self,
        camera: Camera,
        identifier: DriverIdentifier,
        event_manager: EventManager,
        notification_manager: NotificationManager,
        profile_manager: ProfileManager,
        repeated_attempt_threshold: int = 3,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        self.camera = camera
        self._identifier = identifier
        self._events = event_manager
        self._notifications = notification_manager
        self._profiles = profile_manager
        self._threshold = repeated_attempt_threshold
        self._clock = clock or (lambda: datetime.now(timezone.utc))

    # ---------------------------------------------------------------- public
    def request_access(self) -> AccessResult:
        """Run one complete access attempt and return its outcome.

        This method never raises: every failure is converted into a
        denying :class:`AccessStatus`.
        """
        timestamp = self._clock()
        status, message, subject_id, driver = self._decide()
        warnings: list[str] = []

        settings = self._apply_profile(driver, warnings) if status.is_granted else None
        if not status.is_granted:
            self._profiles.reset()

        event_id = self._record_event(status, subject_id, message, timestamp, warnings)
        alert_severity, notification_id = self._notify(
            status, subject_id, message, event_id, timestamp, warnings
        )

        logger.info("access attempt: %s (%s) - %s", status.value, subject_id, message)
        return AccessResult(
            status=status,
            message=message,
            timestamp=timestamp,
            driver_id=subject_id,
            driver_name=driver.name if driver else None,
            applied_settings=settings,
            event_id=event_id,
            notification_id=notification_id,
            alert_severity=alert_severity,
            warnings=tuple(warnings),
        )

    # -------------------------------------------------------------- decision
    def _decide(self) -> tuple[AccessStatus, str, str | None, Driver | None]:
        """Capture, identify and decide. Returns (status, message, id, driver)."""
        try:
            frame = self.camera.capture()
            identification = self._identifier.identify(frame)
        except InvalidCameraDataError as exc:
            return AccessStatus.INVALID_INPUT, f"Invalid camera data: {exc}", None, None
        except CameraError as exc:
            return AccessStatus.CAMERA_ERROR, f"Camera failure: {exc}", None, None
        except DatabaseError as exc:
            logger.error("driver database unavailable: %s", exc)
            return AccessStatus.SYSTEM_ERROR, f"Driver database unavailable: {exc}", None, None
        except Exception as exc:  # noqa: BLE001 - fail-safe for unknown bugs
            logger.exception("unexpected error during identification")
            return (
                AccessStatus.SYSTEM_ERROR,
                f"Unexpected error: {type(exc).__name__}: {exc}",
                None,
                None,
            )
        return self._decision_from(identification)

    @staticmethod
    def _decision_from(
        ident: Identification,
    ) -> tuple[AccessStatus, str, str | None, Driver | None]:
        """Map an identification to an access decision (pure logic)."""
        if ident.driver is None:
            return (
                AccessStatus.UNKNOWN_DRIVER,
                f"Driver not identified ({ident.reason})",
                ident.subject_id,
                None,
            )
        if not ident.driver.authorized:
            return (
                AccessStatus.ACCESS_DENIED,
                f"{ident.driver.name} is registered but not authorized to drive",
                ident.driver.driver_id,
                ident.driver,
            )
        return (
            AccessStatus.ACCESS_GRANTED,
            f"Welcome, {ident.driver.name}",
            ident.driver.driver_id,
            ident.driver,
        )

    # ------------------------------------------------------- post-decision
    def _apply_profile(
        self, driver: Driver | None, warnings: list[str]
    ) -> VehicleSettings | None:
        if driver is None:  # pragma: no cover - granted always has a driver
            return None
        try:
            return self._profiles.apply_profile(driver)
        except ValidationError as exc:
            warnings.append(f"profile not applied: {exc}")
            logger.warning("profile for %s not applied: %s", driver.driver_id, exc)
            return None

    def _record_event(
        self,
        status: AccessStatus,
        subject_id: str | None,
        message: str,
        timestamp: datetime,
        warnings: list[str],
    ) -> int | None:
        try:
            return self._events.record_attempt(status, subject_id, message, timestamp).event_id
        except AutoGuardError as exc:
            warnings.append(f"security event not recorded: {exc}")
            logger.error("could not record security event: %s", exc)
            return None

    def _notify(
        self,
        status: AccessStatus,
        subject_id: str | None,
        message: str,
        event_id: int | None,
        timestamp: datetime,
        warnings: list[str],
    ) -> tuple[Severity | None, int | None]:
        """Alert the owner if needed. Returns (alert severity, notification id)."""
        unauthorized_count = 0
        if status in UNAUTHORIZED_STATUSES:
            try:
                unauthorized_count = self._events.recent_unauthorized_count(timestamp)
            except AutoGuardError as exc:
                warnings.append(f"repeated-attempt check unavailable: {exc}")
            if event_id is None:
                # The current attempt is not in the log; count it ourselves.
                unauthorized_count += 1

        alert = build_alert(status, subject_id, message, unauthorized_count, self._threshold)
        if alert is None:
            return None, None
        try:
            return alert.severity, self._notifications.send(alert, event_id).notification_id
        except NotificationError as exc:
            warnings.append(f"owner notification failed: {exc}")
            logger.error("owner notification failed: %s", exc)
            return alert.severity, None
