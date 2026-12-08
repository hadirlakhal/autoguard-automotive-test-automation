"""Composition root: wires all AutoGuard components together.

Both the CLI demo (``main.py``) and the Streamlit dashboard build the
system through :func:`build_system`, so they share exactly the same logic.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from autoguard.camera import Camera
from autoguard.camera_simulator import SimulatedCamera
from autoguard.config import AutoGuardConfig
from autoguard.database import Database
from autoguard.driver_manager import DriverManager
from autoguard.event_manager import EventManager
from autoguard.identifier import DriverIdentifier
from autoguard.notification_manager import NotificationManager
from autoguard.profile_manager import ProfileManager
from autoguard.vehicle_controller import VehicleAccessController


@dataclass
class AutoGuardSystem:
    """All wired components of a running AutoGuard instance."""

    config: AutoGuardConfig
    database: Database
    drivers: DriverManager
    events: EventManager
    notifications: NotificationManager
    profiles: ProfileManager
    camera: Camera
    controller: VehicleAccessController


def build_system(
    db_path: str | Path,
    config: AutoGuardConfig | None = None,
    camera: Camera | None = None,
    clock: Callable[[], datetime] | None = None,
) -> AutoGuardSystem:
    """Create and initialise a complete AutoGuard system.

    Args:
        db_path: SQLite file location (created if missing).
        config: Validated configuration; defaults are used if ``None``.
        camera: Camera implementation; a :class:`SimulatedCamera` if ``None``.
        clock: Optional shared clock for deterministic tests.

    Raises:
        DatabaseError: If the database cannot be initialised.
    """
    cfg = config or AutoGuardConfig()
    database = Database(db_path)
    database.initialize()
    drivers = DriverManager(database)
    events = EventManager(database, cfg.repeated_attempt_window_seconds, clock)
    notifications = NotificationManager(database, clock)
    profiles = ProfileManager(clock)
    cam = camera or SimulatedCamera(clock=clock)
    controller = VehicleAccessController(
        camera=cam,
        identifier=DriverIdentifier(drivers, cfg.min_confidence),
        event_manager=events,
        notification_manager=notifications,
        profile_manager=profiles,
        repeated_attempt_threshold=cfg.repeated_attempt_threshold,
        clock=clock,
    )
    return AutoGuardSystem(
        cfg, database, drivers, events, notifications, profiles, cam, controller
    )
