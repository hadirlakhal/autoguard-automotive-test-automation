"""Exception hierarchy for AutoGuard.

Every error raised deliberately by the package derives from
:class:`AutoGuardError`, so callers can distinguish *expected* failures
(bad input, camera unplugged, database locked) from genuine programming
errors. The vehicle controller maps each family to an :class:`AccessStatus`.
"""


class AutoGuardError(Exception):
    """Base class for all AutoGuard errors."""


class ValidationError(AutoGuardError):
    """Input data (driver details, profile values, ...) is invalid."""


class DriverNotFoundError(AutoGuardError):
    """The requested driver id is not enrolled."""


class DuplicateDriverError(AutoGuardError):
    """A driver with the same id is already enrolled."""


class CameraError(AutoGuardError):
    """Base class for camera failures."""


class CameraDisconnectedError(CameraError):
    """The camera is not connected or does not respond."""


class InvalidCameraDataError(CameraError):
    """The camera delivered data that cannot be interpreted."""


class DatabaseError(AutoGuardError):
    """The local storage is unavailable or an operation on it failed."""


class NotificationError(AutoGuardError):
    """An owner notification could not be created or delivered."""


class ConfigurationError(AutoGuardError):
    """The configuration file is missing required values or is corrupted."""


class CanFrameError(AutoGuardError):
    """A CAN frame is malformed, fails its checksum, or has invalid values."""
