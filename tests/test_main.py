"""Smoke tests for the command-line demo (``main.py``)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

import main

pytestmark = pytest.mark.integration


@pytest.mark.requirement("REQ-UI-03")
def test_demo_runs_and_reports_all_scenarios(tmp_path: Path, capsys) -> None:
    db = tmp_path / "demo.db"

    exit_code = main.main(["--db", str(db)])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output.count("[UNLOCK]") == 2
    assert output.count("[LOCKED]") == 6
    for status in ("ACCESS_DENIED", "UNKNOWN_DRIVER", "CAMERA_ERROR", "INVALID_INPUT"):
        assert status in output
    assert "Repeated unauthorized access attempts" in output


@pytest.mark.requirement("REQ-UI-03")
def test_demo_resets_database_unless_keep(tmp_path: Path, capsys) -> None:
    db = tmp_path / "demo.db"
    main.main(["--db", str(db)])
    main.main(["--db", str(db)])
    assert "Total attempts: 8 " in capsys.readouterr().out

    main.main(["--db", str(db), "--keep"])
    assert "Total attempts: 16 " in capsys.readouterr().out


@pytest.mark.requirement("REQ-UI-03", "REQ-CFG-01")
def test_demo_reports_corrupted_config(tmp_path: Path, capsys) -> None:
    config = tmp_path / "bad.json"
    config.write_text("{ not json")

    exit_code = main.main(["--db", str(tmp_path / "x.db"), "--config", str(config)])

    assert exit_code == 1
    assert "AutoGuard error" in capsys.readouterr().err


@pytest.mark.requirement("REQ-CFG-02")
def test_demo_honours_config(tmp_path: Path, capsys) -> None:
    config = tmp_path / "strict.json"
    config.write_text(json.dumps({"min_confidence": 0.99}))  # 0.97 matches now fail

    main.main(["--db", str(tmp_path / "x.db"), "--config", str(config)])

    assert "[UNLOCK]" not in capsys.readouterr().out
