"""Driver enrolment: register, update, remove and look up drivers.

All user-supplied data is validated here before it reaches the database,
so the storage layer can assume well-formed values.
"""

from __future__ import annotations

import re
from typing import Any

from autoguard.database import Database
from autoguard.exceptions import (
    DriverNotFoundError,
    DuplicateDriverError,
    ValidationError,
)
from autoguard.models import Driver, DriverProfile
from autoguard.profile_manager import validate_profile

DRIVER_ID_PATTERN = re.compile(r"^[A-Za-z0-9_-]{3,32}$")
MAX_NAME_LENGTH = 100


def validate_driver_id(driver_id: Any) -> str:
    """Return ``driver_id`` if it is a well-formed identifier.

    Allowed: 3-32 characters, letters, digits, ``_`` and ``-``.

    Raises:
        ValidationError: If the id is missing, not a string or malformed.
    """
    if not isinstance(driver_id, str) or not driver_id:
        raise ValidationError("driver_id is required and must be a string")
    if not DRIVER_ID_PATTERN.fullmatch(driver_id):
        raise ValidationError(
            f"driver_id {driver_id!r} must be 3-32 characters of letters, digits, '_' or '-'"
        )
    return driver_id


def validate_name(name: Any) -> str:
    """Return the stripped name if it is non-empty and not too long.

    Raises:
        ValidationError: If the name is missing, blank or too long.
    """
    if not isinstance(name, str) or not name.strip():
        raise ValidationError("name is required and must be a non-empty string")
    cleaned = name.strip()
    if len(cleaned) > MAX_NAME_LENGTH:
        raise ValidationError(f"name must be at most {MAX_NAME_LENGTH} characters")
    return cleaned


def _validate_authorized(authorized: Any) -> bool:
    if not isinstance(authorized, bool):
        raise ValidationError("authorized must be True or False")
    return authorized


class DriverManager:
    """Business logic for the driver database.

    Args:
        database: Initialised :class:`Database` used for storage.
    """

    def __init__(self, database: Database) -> None:
        self._db = database

    def register_driver(
        self,
        driver_id: str,
        name: str,
        authorized: bool = True,
        profile: DriverProfile | None = None,
    ) -> Driver:
        """Enrol a new driver.

        Raises:
            ValidationError: If any field is invalid.
            DuplicateDriverError: If ``driver_id`` is already enrolled.
            DatabaseError: If storage is unavailable.
        """
        driver = Driver(
            driver_id=validate_driver_id(driver_id),
            name=validate_name(name),
            authorized=_validate_authorized(authorized),
            profile=validate_profile(profile if profile is not None else DriverProfile()),
        )
        if not self._db.insert_driver(driver):
            raise DuplicateDriverError(f"driver {driver_id!r} is already registered")
        return driver

    def update_driver(
        self,
        driver_id: str,
        *,
        name: str | None = None,
        authorized: bool | None = None,
        profile: DriverProfile | None = None,
    ) -> Driver:
        """Change selected fields of an enrolled driver.

        Only the arguments that are not ``None`` are changed.

        Raises:
            ValidationError: If a new value is invalid or nothing is changed.
            DriverNotFoundError: If the driver is not enrolled.
            DatabaseError: If storage is unavailable.
        """
        if name is None and authorized is None and profile is None:
            raise ValidationError("update_driver called without any field to update")
        current = self.get_driver(driver_id)
        updated = Driver(
            driver_id=current.driver_id,
            name=validate_name(name) if name is not None else current.name,
            authorized=(
                _validate_authorized(authorized)
                if authorized is not None
                else current.authorized
            ),
            profile=validate_profile(profile) if profile is not None else current.profile,
        )
        if not self._db.update_driver(updated):  # pragma: no cover - race condition
            raise DriverNotFoundError(f"driver {driver_id!r} was removed concurrently")
        return updated

    def remove_driver(self, driver_id: str) -> None:
        """Delete a driver. Past security events are kept for auditing.

        Raises:
            ValidationError: If ``driver_id`` is malformed.
            DriverNotFoundError: If the driver is not enrolled.
        """
        if not self._db.delete_driver(validate_driver_id(driver_id)):
            raise DriverNotFoundError(f"driver {driver_id!r} is not registered")

    def find_driver(self, driver_id: str) -> Driver | None:
        """Return the driver or ``None`` if not enrolled (no exception)."""
        return self._db.get_driver(validate_driver_id(driver_id))

    def get_driver(self, driver_id: str) -> Driver:
        """Return the driver.

        Raises:
            DriverNotFoundError: If the driver is not enrolled.
        """
        driver = self.find_driver(driver_id)
        if driver is None:
            raise DriverNotFoundError(f"driver {driver_id!r} is not registered")
        return driver

    def list_drivers(self) -> list[Driver]:
        """Return all enrolled drivers ordered by id."""
        return self._db.list_drivers()

    def count(self) -> int:
        """Return the number of enrolled drivers."""
        return len(self._db.list_drivers())
