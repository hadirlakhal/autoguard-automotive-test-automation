"""Tests for the SQLite layer, focusing on persistence and failure handling."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest

from autoguard.database import Database
from autoguard.exceptions import DatabaseError
from autoguard.models import Driver

pytestmark = pytest.mark.unit


@pytest.mark.requirement("REQ-PER-01")
def test_initialize_creates_file_and_parent_dirs(tmp_path: Path) -> None:
    db = Database(tmp_path / "nested" / "dir" / "ag.db")
    db.initialize()
    assert db.path.exists()


@pytest.mark.requirement("REQ-PER-01")
def test_initialize_is_idempotent(database: Database) -> None:
    database.insert_driver(Driver("ALICE-01", "Alice"))
    database.initialize()
    assert len(database.list_drivers()) == 1


@pytest.mark.requirement("REQ-PER-01")
def test_data_survives_new_instance(db_path: Path, database: Database) -> None:
    """Data is persisted on disk, not only held in memory."""
    database.insert_driver(Driver("ALICE-01", "Alice"))
    assert Database(db_path).get_driver("ALICE-01") == Driver("ALICE-01", "Alice")


@pytest.mark.requirement("REQ-DRV-03")
def test_insert_duplicate_returns_false(database: Database) -> None:
    assert database.insert_driver(Driver("ALICE-01", "Alice")) is True
    assert database.insert_driver(Driver("ALICE-01", "Alice")) is False


@pytest.mark.requirement("REQ-PER-02")
def test_insert_failure_is_not_mistaken_for_duplicate(db_path: Path) -> None:
    """Only a uniqueness conflict means 'duplicate'; real outages must raise."""
    uninitialised = Database(db_path)
    with pytest.raises(DatabaseError, match="no such table"):
        uninitialised.insert_driver(Driver("ALICE-01", "Alice"))


@pytest.mark.parametrize(
    "operation",
    [
        lambda db: db.update_driver(Driver("NOBODY-0", "X")),
        lambda db: db.delete_driver("NOBODY-0"),
        lambda db: db.mark_notification_read(1),
    ],
    ids=["update", "delete", "mark-read"],
)
def test_operations_on_missing_rows_return_false(database: Database, operation) -> None:
    assert operation(database) is False


@pytest.mark.negative
@pytest.mark.requirement("REQ-PER-02")
class TestDatabaseUnavailable:
    def test_path_is_a_directory(self, tmp_path: Path) -> None:
        with pytest.raises(DatabaseError, match="unavailable|failed"):
            Database(tmp_path).initialize()

    def test_parent_is_a_file(self, tmp_path: Path) -> None:
        blocker = tmp_path / "not_a_dir"
        blocker.write_text("x")
        with pytest.raises(DatabaseError, match="cannot create database directory"):
            Database(blocker / "ag.db").initialize()

    def test_file_is_not_a_database(self, tmp_path: Path) -> None:
        path = tmp_path / "corrupt.db"
        path.write_bytes(b"this is definitely not an sqlite file" * 100)
        with pytest.raises(DatabaseError):
            Database(path).initialize()

    def test_tables_missing(self, db_path: Path) -> None:
        """A database file that was never initialised behaves like an outage."""
        with pytest.raises(DatabaseError, match="no such table"):
            Database(db_path).list_drivers()

    def test_connection_failure_is_wrapped(self, database: Database, monkeypatch) -> None:
        def refuse(*_args, **_kwargs):
            raise sqlite3.OperationalError("unable to open database file")

        monkeypatch.setattr(sqlite3, "connect", refuse)
        with pytest.raises(DatabaseError, match="unavailable") as excinfo:
            database.list_events()
        assert isinstance(excinfo.value.__cause__, sqlite3.OperationalError)

    def test_failed_write_is_rolled_back(self, database: Database) -> None:
        """A failure inside a transaction must not leave partial data behind."""
        with pytest.raises(DatabaseError):
            with database._connect() as conn:  # noqa: SLF001 - testing internals
                conn.execute(
                    "INSERT INTO drivers VALUES ('ALICE-01', 'Alice', 1, 50, 0, 21.0)"
                )
                conn.execute("INSERT INTO no_such_table VALUES (1)")
        assert database.list_drivers() == []
