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


@pytest.mark.requirement("REQ-UI-01")
def test_dashboard_starts_with_empty_state(app: AppTest) -> None:
    assert "AutoGuard" in app.title[0].value
    assert _metric(app, "Registered drivers") == "0"
    assert _metric(app, "Access attempts") == "0"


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
    assert "Access granted" in app.success[0].value
    assert _metric(app, "Granted") == "1"


@pytest.mark.requirement("REQ-UI-01", "REQ-SAF-01", "REQ-NOT-01")
def test_simulate_camera_failure_creates_alert(app: AppTest) -> None:
    app.selectbox(key="scenario").set_value(CameraScenario.DISCONNECTED).run()

    app.button(key="simulate").click().run()

    assert not app.exception
    assert "CAMERA_ERROR" in app.error[0].value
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
