"""AutoGuard command-line demo.

Runs a scripted sequence of access attempts through the complete pipeline
and prints each decision, the resulting security log and owner alerts.

Usage::

    python main.py                       # demo with a fresh database
    python main.py --db data/demo.db     # choose the database file
    python main.py --keep                # keep existing data in the database
    python main.py --config config/default_config.json
"""

from __future__ import annotations

import argparse
import sys
from collections.abc import Callable
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from autoguard.camera_simulator import SimulatedCamera  # noqa: E402
from autoguard.config import load_config  # noqa: E402
from autoguard.exceptions import AutoGuardError  # noqa: E402
from autoguard.models import DriverProfile  # noqa: E402
from autoguard.system import AutoGuardSystem, build_system  # noqa: E402

DEFAULT_DB = PROJECT_ROOT / "data" / "autoguard_demo.db"
DEFAULT_CONFIG = PROJECT_ROOT / "config" / "default_config.json"


def seed_demo_drivers(system: AutoGuardSystem) -> None:
    """Enrol the demo drivers if they are not registered yet."""
    demo = [
        ("OWNER-01", "Lena Owner", True, DriverProfile(40, -4, 21.0)),
        ("PARTNER-02", "Max Partner", True, DriverProfile(65, 2, 23.5)),
        ("TEEN-03", "Sam Teen", False, DriverProfile(30, -8, 20.0)),
    ]
    for driver_id, name, authorized, profile in demo:
        if system.drivers.find_driver(driver_id) is None:
            system.drivers.register_driver(driver_id, name, authorized, profile)


def demo_scenarios(camera: SimulatedCamera) -> list[tuple[str, Callable[[], None]]]:
    """The scripted scenarios, as (description, camera setup) pairs."""
    return [
        ("Owner sits in the driver seat", lambda: camera.present_person("OWNER-01")),
        ("Registered but unauthorized driver", lambda: camera.present_person("TEEN-03")),
        ("Unknown person (no face match)", camera.present_unknown_person),
        ("Recognised but not enrolled", lambda: camera.present_person("STRANGER-77")),
        ("Owner, but poor recognition confidence", lambda: camera.present_low_confidence("OWNER-01")),
        ("Camera disconnected", camera.disconnect),
        ("Camera returns corrupted data", camera.inject_corrupted_data),
        ("Partner sits in the driver seat", lambda: camera.present_person("PARTNER-02")),
    ]


def run_demo(system: AutoGuardSystem) -> int:
    """Run all scenarios and print a report. Returns the number of grants."""
    if not isinstance(system.camera, SimulatedCamera):
        raise TypeError("the demo requires the simulated camera")
    granted = 0
    print("\n=== AutoGuard demo: access attempts (simulated camera) ===\n")
    for number, (description, setup) in enumerate(demo_scenarios(system.camera), start=1):
        setup()
        result = system.controller.request_access()
        granted += result.access_granted
        icon = "UNLOCK" if result.access_granted else "LOCKED"
        print(f"{number}. {description}")
        print(f"   [{icon}] {result.status.value}: {result.message}")
        if result.applied_settings:
            s = result.applied_settings
            print(
                f"   Profile applied (simulated): seat {s.seat_position}%, "
                f"mirror {s.mirror_angle} deg, climate {s.climate_temperature_c} C"
            )
        for warning in result.warnings:
            print(f"   WARNING: {warning}")
        print()

    stats = system.events.statistics()
    print("=== Security log summary ===")
    print(
        f"Total attempts: {stats.total} | granted: {stats.granted} | "
        f"unauthorized: {stats.unauthorized} | technical errors: {stats.errors}"
    )
    print("\n=== Owner notifications (newest first) ===")
    for note in system.notifications.get_notifications(limit=10):
        print(f"[{note.severity.value:8}] {note.title}: {note.message}")
    return granted


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="AutoGuard command-line demo")
    parser.add_argument("--db", type=Path, default=DEFAULT_DB, help="SQLite database file")
    parser.add_argument("--config", type=Path, default=DEFAULT_CONFIG, help="JSON config file")
    parser.add_argument("--keep", action="store_true", help="keep existing database content")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    """Entry point. Returns a process exit code (0 = success)."""
    args = parse_args(argv)
    try:
        config = load_config(args.config)
        if not args.keep and args.db.exists():
            args.db.unlink()
        system = build_system(args.db, config)
        seed_demo_drivers(system)
        run_demo(system)
    except AutoGuardError as exc:
        print(f"AutoGuard error: {exc}", file=sys.stderr)
        return 1
    print(f"\nDatabase: {args.db}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
