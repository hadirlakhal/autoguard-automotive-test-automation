"""SQLite persistence layer.

This is the only module that executes SQL. Every ``sqlite3`` failure is
translated into :class:`~autoguard.exceptions.DatabaseError`, so higher
layers never need to know which storage technology is used.

A short-lived connection is opened per operation. That keeps the class
thread-safe enough for Streamlit (which re-runs scripts on different
threads) and means a test can delete the file between operations.
"""

from __future__ import annotations

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import datetime
from pathlib import Path

from autoguard.exceptions import DatabaseError
from autoguard.models import (
    AccessStatus,
    Driver,
    DriverProfile,
    Notification,
    SecurityEvent,
    Severity,
)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS drivers (
    driver_id             TEXT PRIMARY KEY,
    name                  TEXT NOT NULL,
    authorized            INTEGER NOT NULL,
    seat_position         INTEGER NOT NULL,
    mirror_angle          INTEGER NOT NULL,
    climate_temperature_c REAL NOT NULL
);
CREATE TABLE IF NOT EXISTS security_events (
    event_id  INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp TEXT NOT NULL,
    status    TEXT NOT NULL,
    driver_id TEXT,
    message   TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS notifications (
    notification_id INTEGER PRIMARY KEY AUTOINCREMENT,
    timestamp       TEXT NOT NULL,
    severity        TEXT NOT NULL,
    title           TEXT NOT NULL,
    message         TEXT NOT NULL,
    event_id        INTEGER,
    is_read         INTEGER NOT NULL DEFAULT 0
);
"""


class Database:
    """Repository for drivers, security events and notifications.

    Args:
        path: Location of the SQLite file. Parent directories are created.
    """

    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)

    # ------------------------------------------------------------------ infra
    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        """Open a connection, commit on success, and map errors."""
        try:
            connection = sqlite3.connect(self.path, timeout=5)
        except sqlite3.Error as exc:
            raise DatabaseError(f"database unavailable at {self.path}: {exc}") from exc
        connection.row_factory = sqlite3.Row
        try:
            with connection:  # commits, or rolls back on exception
                yield connection
        except sqlite3.Error as exc:
            raise DatabaseError(f"database operation failed: {exc}") from exc
        finally:
            connection.close()

    def initialize(self) -> None:
        """Create the database file and tables if they do not exist.

        Raises:
            DatabaseError: If the location is not writable or not a database.
        """
        try:
            self.path.parent.mkdir(parents=True, exist_ok=True)
        except OSError as exc:
            raise DatabaseError(f"cannot create database directory: {exc}") from exc
        with self._connect() as conn:
            conn.executescript(_SCHEMA)

    # ---------------------------------------------------------------- drivers
    @staticmethod
    def _row_to_driver(row: sqlite3.Row) -> Driver:
        return Driver(
            driver_id=row["driver_id"],
            name=row["name"],
            authorized=bool(row["authorized"]),
            profile=DriverProfile(
                seat_position=row["seat_position"],
                mirror_angle=row["mirror_angle"],
                climate_temperature_c=row["climate_temperature_c"],
            ),
        )

    @staticmethod
    def _driver_params(driver: Driver) -> tuple[object, ...]:
        return (
            driver.name,
            int(driver.authorized),
            driver.profile.seat_position,
            driver.profile.mirror_angle,
            driver.profile.climate_temperature_c,
            driver.driver_id,
        )

    def insert_driver(self, driver: Driver) -> bool:
        """Insert a driver. Returns False if the id already exists."""
        try:
            with self._connect() as conn:
                conn.execute(
                    "INSERT INTO drivers (name, authorized, seat_position, mirror_angle,"
                    " climate_temperature_c, driver_id) VALUES (?, ?, ?, ?, ?, ?)",
                    self._driver_params(driver),
                )
        except DatabaseError as exc:
            if isinstance(exc.__cause__, sqlite3.IntegrityError):
                return False
            raise
        return True

    def update_driver(self, driver: Driver) -> bool:
        """Overwrite a driver record. Returns False if it does not exist."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE drivers SET name = ?, authorized = ?, seat_position = ?,"
                " mirror_angle = ?, climate_temperature_c = ? WHERE driver_id = ?",
                self._driver_params(driver),
            )
            return cursor.rowcount == 1

    def delete_driver(self, driver_id: str) -> bool:
        """Delete a driver. Returns False if it did not exist."""
        with self._connect() as conn:
            cursor = conn.execute("DELETE FROM drivers WHERE driver_id = ?", (driver_id,))
            return cursor.rowcount == 1

    def get_driver(self, driver_id: str) -> Driver | None:
        """Return the driver with ``driver_id`` or ``None``."""
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM drivers WHERE driver_id = ?", (driver_id,)
            ).fetchone()
        return self._row_to_driver(row) if row else None

    def list_drivers(self) -> list[Driver]:
        """Return all drivers ordered by id."""
        with self._connect() as conn:
            rows = conn.execute("SELECT * FROM drivers ORDER BY driver_id").fetchall()
        return [self._row_to_driver(row) for row in rows]

    # ----------------------------------------------------------------- events
    def insert_event(
        self,
        timestamp: datetime,
        status: AccessStatus,
        driver_id: str | None,
        message: str,
    ) -> int:
        """Persist a security event and return its id."""
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO security_events (timestamp, status, driver_id, message)"
                " VALUES (?, ?, ?, ?)",
                (timestamp.isoformat(), status.value, driver_id, message),
            )
            return int(cursor.lastrowid)  # type: ignore[arg-type]

    def list_events(self, limit: int | None = None) -> list[SecurityEvent]:
        """Return events, newest first, optionally limited."""
        query = "SELECT * FROM security_events ORDER BY event_id DESC"
        params: tuple[object, ...] = ()
        if limit is not None:
            query += " LIMIT ?"
            params = (limit,)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            SecurityEvent(
                event_id=row["event_id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                status=AccessStatus(row["status"]),
                driver_id=row["driver_id"],
                message=row["message"],
            )
            for row in rows
        ]

    # ---------------------------------------------------------- notifications
    def insert_notification(
        self,
        timestamp: datetime,
        severity: Severity,
        title: str,
        message: str,
        event_id: int | None,
    ) -> int:
        """Persist a notification and return its id."""
        with self._connect() as conn:
            cursor = conn.execute(
                "INSERT INTO notifications (timestamp, severity, title, message, event_id)"
                " VALUES (?, ?, ?, ?, ?)",
                (timestamp.isoformat(), severity.value, title, message, event_id),
            )
            return int(cursor.lastrowid)  # type: ignore[arg-type]

    def list_notifications(
        self, unread_only: bool = False, limit: int | None = None
    ) -> list[Notification]:
        """Return notifications, newest first."""
        query = "SELECT * FROM notifications"
        params: list[object] = []
        if unread_only:
            query += " WHERE is_read = 0"
        query += " ORDER BY notification_id DESC"
        if limit is not None:
            query += " LIMIT ?"
            params.append(limit)
        with self._connect() as conn:
            rows = conn.execute(query, params).fetchall()
        return [
            Notification(
                notification_id=row["notification_id"],
                timestamp=datetime.fromisoformat(row["timestamp"]),
                severity=Severity(row["severity"]),
                title=row["title"],
                message=row["message"],
                event_id=row["event_id"],
                read=bool(row["is_read"]),
            )
            for row in rows
        ]

    def mark_notification_read(self, notification_id: int) -> bool:
        """Mark one notification as read. Returns False if it does not exist."""
        with self._connect() as conn:
            cursor = conn.execute(
                "UPDATE notifications SET is_read = 1 WHERE notification_id = ?",
                (notification_id,),
            )
            return cursor.rowcount == 1
