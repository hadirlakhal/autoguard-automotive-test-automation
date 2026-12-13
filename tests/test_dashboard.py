"""Headless smoke tests of the Streamlit dashboard.

Uses Streamlit's official ``AppTest`` harness: the script runs in-process
without a browser, and widgets are driven programmatically. The database
is redirected to a temp file via the ``AUTOGUARD_DB`` environment variable.
"""

from __future__ import annotations

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

from autoguard.camera_simulator import CameraScenario  # noqa: E402

pytestmark = pytest.mark.dashboard

REGISTER_BUTTON = "FormSubmitter:register_form-Register"
DASHBOARD = str(Path(__file__).resolve().parents[1] / "app" / "dashboard.py")


@pytest.fixture
def app(tmp_path: Path, monkeypatch) -> AppTest:
    monkeypatch.setenv("AUTOGUARD_DB", str(tmp_path / "dashboard.db"))
    at = AppTest.from_file(DASHBOARD, default_timeout=30)
    at.run()
    assert not at.exception, at.exception
    return at


def _metric(at: AppTest, label: str) -> str:
    return next(m.value for m in at.metric if m.label == label)


def _html(at: AppTest, css_class: str) -> str:
    """The first custom HTML block of the console that contains the class."""
    return next(m.value for m in at.markdown if f'class="{css_class}' in m.value)


@pytest.mark.requirement("REQ-UI-01")
def test_dashboard_starts_with_empty_state(app: AppTest) -> None:
    assert "AutoGuard" in app.title[0].value
    assert _metric(app, "Registered drivers") == "0"
    assert _metric(app, "Access attempts") == "0"
    assert "Waiting for a driver" in _html(app, "ag-hero")
    assert "🔒 Locked" in _html(app, "ag-strip")


@pytest.mark.requirement("REQ-UI-02")
def test_load_demo_drivers(app: AppTest) -> None:
    app.button(key="seed").click().run()
    assert not app.exception
    assert _metric(app, "Registered drivers") == "3"


@pytest.mark.requirement("REQ-UI-01", "REQ-ACC-01")
def test_simulate_authorized_access(app: AppTest) -> None:
    app.button(key="seed").click().run()
    app.selectbox(key="scenario").set_value(CameraScenario.KNOWN_PERSON).run()
    app.selectbox(key="subject").set_value("OWNER-01").run()

    app.button(key="simulate").click().run()

    assert not app.exception
    decision = _html(app, "ag-hero")
    assert "ag-good" in decision and "Access granted" in decision
    assert "OWNER-01 · Lena Owner" in decision
    assert "🔓 Unlocked" in _html(app, "ag-strip")
    assert "Seat position" in decision and "40 %" in decision  # gauges show the profile
    assert "event #" in decision and "WARNING sent" not in decision  # pipeline steps
    assert _metric(app, "Granted") == "1"


@pytest.mark.requirement("REQ-UI-01", "REQ-SAF-01", "REQ-NOT-01")
def test_simulate_camera_failure_creates_alert(app: AppTest) -> None:
    app.selectbox(key="scenario").set_value(CameraScenario.DISCONNECTED).run()

    app.button(key="simulate").click().run()

    assert not app.exception
    decision = _html(app, "ag-hero")
    assert "ag-serious" in decision and "CAMERA_ERROR" in decision
    assert "WARNING alert sent to owner" in decision
    assert "Camera <b>Disconnected</b>" in _html(app, "ag-strip")
    assert _metric(app, "Unread alerts") == "1"


@pytest.mark.requirement("REQ-UI-02", "REQ-DRV-01")
def test_register_driver_through_form(app: AppTest) -> None:
    app.text_input(key="new_id").input("CARL-04")
    app.text_input(key="new_name").input("Carl")
    app.button(key=REGISTER_BUTTON).click().run()

    assert not app.exception
    assert _metric(app, "Registered drivers") == "1"


@pytest.mark.requirement("REQ-UI-02", "REQ-DRV-02")
def test_invalid_registration_shows_error(app: AppTest) -> None:
    app.text_input(key="new_id").input("x")  # too short
    app.text_input(key="new_name").input("Carl")
    app.button(key=REGISTER_BUTTON).click().run()

    assert not app.exception
    assert any("Registration failed" in e.value for e in app.error)
    assert _metric(app, "Registered drivers") == "0"


@pytest.mark.requirement("REQ-UI-02", "REQ-DRV-04")
def test_revoke_and_remove_driver_through_edit_form(app: AppTest) -> None:
    app.button(key="seed").click().run()
    app.selectbox(key="edit_select").set_value("OWNER-01").run()

    app.checkbox(key="edit_auth_OWNER-01").uncheck()
    app.button(key="FormSubmitter:edit_form_OWNER-01-Save changes").click().run()
    assert not app.exception
    drivers_table = app.dataframe[-1].value
    owner_row = drivers_table[drivers_table["Driver ID"] == "OWNER-01"]
    assert owner_row["Authorized"].item() == "⛔ no"

    app.button(key="FormSubmitter:edit_form_OWNER-01-Remove driver").click().run()
    assert not app.exception
    assert _metric(app, "Registered drivers") == "2"


@pytest.mark.requirement("REQ-UI-01", "REQ-NOT-03")
def test_mark_alert_as_read(app: AppTest) -> None:
    app.selectbox(key="scenario").set_value(CameraScenario.UNKNOWN_PERSON).run()
    app.button(key="simulate").click().run()
    assert _metric(app, "Unread alerts") == "1"

    app.button(key="read_1").click().run()

    assert not app.exception
    assert _metric(app, "Unread alerts") == "0"


@pytest.mark.can
@pytest.mark.requirement("REQ-UI-01", "REQ-CAN-01")
def test_can_frame_shown_after_attempt(app: AppTest) -> None:
    assert not any("CAN output" in e.label for e in app.expander)  # nothing before an attempt

    app.button(key="seed").click().run()
    app.selectbox(key="scenario").set_value(CameraScenario.KNOWN_PERSON).run()
    app.selectbox(key="subject").set_value("OWNER-01").run()
    app.button(key="simulate").click().run()

    assert not app.exception
    assert any("AG_AccessStatus (0x3A0)" in e.label for e in app.expander)
    signals = app.dataframe[0].value
    unlock = signals[signals["Signal"] == "VehicleUnlock"]["Value"].item()
    assert unlock == "UNLOCKED"


@pytest.mark.requirement("REQ-UI-01", "REQ-NOT-02", "REQ-NOT-03")
def test_critical_alert_and_mark_all_read(app: AppTest) -> None:
    app.selectbox(key="scenario").set_value(CameraScenario.UNKNOWN_PERSON).run()
    for _ in range(3):
        app.button(key="simulate").click().run()
    assert "Unread alerts <b>3 · CRITICAL</b>" in _html(app, "ag-strip")

    app.button(key="read_all").click().run()

    assert not app.exception
    assert _metric(app, "Unread alerts") == "0"


@pytest.mark.negative
@pytest.mark.requirement("REQ-UI-01")
def test_driver_data_is_escaped_in_the_console(app: AppTest) -> None:
    app.text_input(key="new_id").input("EVIL-01")
    app.text_input(key="new_name").input("<img src=x onerror=alert(1)>")
    app.button(key=REGISTER_BUTTON).click().run()
    app.selectbox(key="scenario").set_value(CameraScenario.KNOWN_PERSON).run()
    app.selectbox(key="subject").set_value("EVIL-01").run()
    app.button(key="simulate").click().run()

    decision = _html(app, "ag-hero")
    assert "<img" not in decision
    assert "&lt;img src=x onerror=alert(1)&gt;" in decision