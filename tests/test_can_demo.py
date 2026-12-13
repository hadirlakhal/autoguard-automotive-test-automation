"""Smoke test for the CAN demo script (``can_demo.py``)."""

from __future__ import annotations

from pathlib import Path

import can
import pytest

import can_demo
from autoguard.can_codec import REQUEST_FRAME_ID, STATUS_FRAME_ID

pytestmark = [pytest.mark.integration, pytest.mark.can]


@pytest.mark.requirement("REQ-UI-03", "REQ-CAN-06")
def test_can_demo_runs_and_writes_trace(tmp_path: Path, capsys) -> None:
    trace = tmp_path / "trace.asc"

    exit_code = can_demo.main(["--db", str(tmp_path / "demo.db"), "--trace", str(trace)])

    output = capsys.readouterr().out
    assert exit_code == 0
    assert output.count("RX 0x3A0") == 8  # one answer per scenario
    assert output.count("no AG_AccessStatus") == 2  # both injected faults rejected
    assert "accepted=8 rejected=2" in output

    frames = list(can.ASCReader(trace))
    ids = [f.arbitration_id for f in frames]
    assert ids.count(REQUEST_FRAME_ID) == 10  # 8 valid + 2 faulty requests
    assert ids.count(STATUS_FRAME_ID) == 8


@pytest.mark.requirement("REQ-UI-03", "REQ-CFG-01")
def test_can_demo_reports_corrupted_config(tmp_path: Path, capsys) -> None:
    config = tmp_path / "bad.json"
    config.write_text("{ broken")

    exit_code = can_demo.main(
        ["--db", str(tmp_path / "x.db"), "--trace", str(tmp_path / "t.asc"), "--config", str(config)]
    )

    assert exit_code == 1
    assert "AutoGuard error" in capsys.readouterr().err
