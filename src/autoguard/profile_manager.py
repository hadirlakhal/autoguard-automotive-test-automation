"""Simulated personalised vehicle settings.

When a driver is granted access, AutoGuard "applies" their stored profile
(seat, mirror, climate). This is a pure software simulation; nothing is
sent to real vehicle hardware. The manager keeps the currently applied
settings in memory so the dashboard and tests can inspect them.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timezone
from typing import Any

from autoguard.exceptions import ValidationError
from autoguard.models import Driver, DriverProfile, VehicleSettings

SEAT_POSITION_RANGE = (0, 100)  # percent
MIRROR_ANGLE_RANGE = (-30, 30)  # degrees
CLIMATE_TEMPERATURE_RANGE = (16.0, 30.0)  # degrees Celsius


def _check_number(
    name: str, value: Any, bounds: tuple[float, float], integer: bool
) -> None:
    """Validate that ``value`` is a number (int if ``integer``) within bounds."""
    allowed_types: tuple[type, ...] = (int,) if integer else (int, float)
    if isinstance(value, bool) or not isinstance(value, allowed_types):
        kind = "an integer" if integer else "a number"
        raise ValidationError(f"{name} must be {kind}, got {value!r}")
    low, high = bounds
    if not low <= value <= high:
        raise ValidationError(f"{name} must be between {low} and {high}, got {value}")


def validate_profile(profile: DriverProfile) -> DriverProfile:
    """Check that every profile value is plausible.

    Returns:
        The same profile, to allow ``x = validate_profile(x)`` style use.

    Raises:
        ValidationError: If ``profile`` is not a DriverProfile or any value
            is outside the supported range.
    """
    if not isinstance(profile, DriverProfile):
        raise ValidationError("profile must be a DriverProfile instance")
    _check_number("seat_position", profile.seat_position, SEAT_POSITION_RANGE, True)
    _check_number("mirror_angle", profile.mirror_angle, MIRROR_ANGLE_RANGE, True)
    _check_number(
        "climate_temperature_c",
        profile.climate_temperature_c,
        CLIMATE_TEMPERATURE_RANGE,
        False,
    )
    return profile


class ProfileManager:
    """Applies a driver's profile to the simulated vehicle.

    Args:
        clock: Returns "now"; injectable so tests get deterministic times.
    """

    def __init__(self, clock: Callable[[], datetime] | None = None) -> None:
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._current: VehicleSettings | None = None

    @property
    def current_settings(self) -> VehicleSettings | None:
        """Settings currently applied to the simulated vehicle, if any."""
        return self._current

    def apply_profile(self, driver: Driver) -> VehicleSettings:
        """Simulate adjusting seat, mirrors and climate for ``driver``.

        Raises:
            ValidationError: If the stored profile is invalid. The vehicle
                keeps its previous settings in that case.
        """
        profile = validate_profile(driver.profile)
        settings = VehicleSettings(
            driver_id=driver.driver_id,
            seat_position=profile.seat_position,
            mirror_angle=profile.mirror_angle,
            climate_temperature_c=float(profile.climate_temperature_c),
            applied_at=self._clock(),
        )
        self._current = settings
        return settings

    def reset(self) -> None:
        """Forget the applied settings (e.g. when the vehicle is locked)."""
        self._current = None
