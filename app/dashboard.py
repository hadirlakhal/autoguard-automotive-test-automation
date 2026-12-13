"""AutoGuard Streamlit dashboard.

Run with::

    streamlit run app/dashboard.py

The dashboard is a thin presentation layer: all logic lives in the
``autoguard`` package and is shared with the CLI and the test suite.
The database location can be changed with the ``AUTOGUARD_DB`` environment
variable (the dashboard test suite uses this to work on a temp file).
"""

from __future__ import annotations

import os
import sys
from datetime import datetime
from pathlib import Path

import streamlit as st

PROJECT_ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT_ROOT / "src"))

from autoguard.camera_simulator import CameraScenario, SimulatedCamera  # noqa: E402
from autoguard.can_codec import STATUS_FRAME_ID, AccessCanCodec  # noqa: E402
from autoguard.config import load_config  # noqa: E402
from autoguard.exceptions import AutoGuardError  # noqa: E402
from autoguard.models import AccessResult, CameraStatus, DriverProfile, Severity  # noqa: E402
from autoguard.profile_manager import (  # noqa: E402
    CLIMATE_TEMPERATURE_RANGE,
    MIRROR_ANGLE_RANGE,
    SEAT_POSITION_RANGE,
)
from autoguard.system import AutoGuardSystem, build_system  # noqa: E402

DB_PATH = Path(os.environ.get("AUTOGUARD_DB", PROJECT_ROOT / "data" / "autoguard_dashboard.db"))
CONFIG_PATH = PROJECT_ROOT / "config" / "default_config.json"

SCENARIO_LABELS = {
    CameraScenario.KNOWN_PERSON: "Registered person in driver seat",
    CameraScenario.LOW_CONFIDENCE: "Registered person, poor recognition",
    CameraScenario.UNKNOWN_PERSON: "Unknown person (no match)",
    CameraScenario.DISCONNECTED: "Camera disconnected",
    CameraScenario.CORRUPTED_DATA: "Camera returns corrupted data",
}
SEVERITY_ICON = {Severity.INFO: "ℹ️", Severity.WARNING: "⚠️", Severity.CRITICAL: "🚨"}
CAMERA_STATUS_TEXT = {
    CameraStatus.CONNECTED: "🟢 Connected",
    CameraStatus.DISCONNECTED: "🔴 Disconnected",
    CameraStatus.FAULTY: "🟠 Faulty output",
}
DEMO_DRIVERS = [
    ("OWNER-01", "Lena Owner", True, DriverProfile(40, -4, 21.0)),
    ("PARTNER-02", "Max Partner", True, DriverProfile(65, 2, 23.5)),
    ("TEEN-03", "Sam Teen", False, DriverProfile(30, -8, 20.0)),
]


def fmt_time(value: datetime) -> str:
    """Format a timestamp in the local time zone."""
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def get_codec() -> AccessCanCodec:
    """Return the per-session CAN codec (loads the DBC once)."""
    if "can_codec" not in st.session_state:
        st.session_state.can_codec = AccessCanCodec()
    return st.session_state.can_codec


def render_can_frame(frame_bytes: bytes | None) -> None:
    """Show the AG_AccessStatus frame AutoGuard publishes for the last attempt."""
    if frame_bytes is None:
        return
    with st.expander(f"📡 CAN output: AG_AccessStatus (0x{STATUS_FRAME_ID:03X})"):
        st.code(bytes(frame_bytes).hex(" ").upper(), language=None)
        frame = get_codec().decode_status(frame_bytes)
        st.dataframe(
            [
                {"Signal": "AccessStatus", "Value": frame.status.value},
                {"Signal": "VehicleUnlock", "Value": "UNLOCKED" if frame.vehicle_unlock else "LOCKED"},
                {"Signal": "AlertLevel", "Value": frame.alert_level.value if frame.alert_level else "NONE"},
                {"Signal": "ProfileValid", "Value": str(frame.profile_valid)},
                {"Signal": "SeatPosition", "Value": f"{frame.seat_position} %"},
                {"Signal": "MirrorAngle", "Value": f"{frame.mirror_angle} °"},
                {"Signal": "ClimateTemperature", "Value": f"{frame.climate_temperature_c} °C"},
                {"Signal": "AliveCounter", "Value": str(frame.alive_counter)},
                {"Signal": "Checksum (CRC-8)", "Value": f"0x{frame_bytes[0]:02X}"},
            ],
            hide_index=True,
        )
        st.caption("Encoded with the project's DBC file; see `python can_demo.py` for live bus traffic.")


def get_system() -> AutoGuardSystem:
    """Return the per-session system, building it on first use."""
    if "system" not in st.session_state:
        st.session_state.system = build_system(DB_PATH, load_config(CONFIG_PATH))
    return st.session_state.system


# --------------------------------------------------------------------- sidebar
def render_camera_panel(system: AutoGuardSystem) -> None:
    """Sidebar: configure the simulated camera and trigger an attempt."""
    camera = system.camera
    assert isinstance(camera, SimulatedCamera)
    st.sidebar.header("🎥 Camera simulation")
    st.sidebar.caption(
        "Simulated input only - no image processing or facial recognition is performed."
    )
    scenario = st.sidebar.selectbox(
        "Scenario",
        list(SCENARIO_LABELS),
        format_func=SCENARIO_LABELS.__getitem__,
        key="scenario",
    )
    subject_id: str | None = None
    if scenario in (CameraScenario.KNOWN_PERSON, CameraScenario.LOW_CONFIDENCE):
        driver_ids = [d.driver_id for d in system.drivers.list_drivers()]
        options = driver_ids + ["Other (type an identity)"]
        choice = st.sidebar.selectbox("Person in the driver seat", options, key="subject")
        if choice == options[-1]:
            subject_id = st.sidebar.text_input("Reported identity", "STRANGER-77", key="custom_id")
        else:
            subject_id = choice

    if st.sidebar.button("🚗 Simulate access attempt", type="primary", key="simulate"):
        try:
            camera.apply_scenario(scenario, subject_id)
        except ValueError as exc:
            st.sidebar.error(str(exc))
        else:
            result = system.controller.request_access()
            st.session_state.last_result = result
            counter = st.session_state.get("can_counter", 0)
            st.session_state.last_can_frame = get_codec().encode_status(result, counter)
            st.session_state.can_counter = (counter + 1) % 16

    st.sidebar.markdown(f"**Camera status:** {CAMERA_STATUS_TEXT[camera.status()]}")
    st.sidebar.markdown(f"**Active scenario:** {SCENARIO_LABELS[camera.scenario]}")
    st.sidebar.markdown(f"**Frames captured:** {camera.capture_count}")

    st.sidebar.divider()
    if st.sidebar.button("Load demo drivers", key="seed"):
        for driver_id, name, authorized, profile in DEMO_DRIVERS:
            if system.drivers.find_driver(driver_id) is None:
                system.drivers.register_driver(driver_id, name, authorized, profile)
        st.rerun()
    st.sidebar.caption(f"Database: `{DB_PATH.name}`")


# ------------------------------------------------------------------ main area
def render_last_result(result: AccessResult | None) -> None:
    """Show the outcome of the most recent attempt as a banner."""
    if result is None:
        st.info("Choose a scenario in the sidebar and simulate an access attempt.")
        return
    text = f"**{result.status.value}** - {result.message}"
    if result.access_granted:
        st.success(f"🔓 Access granted. {text}")
        if result.applied_settings:
            s = result.applied_settings
            st.caption(
                f"Simulated profile applied: seat {s.seat_position}% · mirror "
                f"{s.mirror_angle}° · climate {s.climate_temperature_c} °C"
            )
    else:
        st.error(f"🔒 Access denied. {text}")
    for warning in result.warnings:
        st.warning(f"System warning: {warning}")


def render_metrics(system: AutoGuardSystem) -> None:
    stats = system.events.statistics()
    cols = st.columns(5)
    cols[0].metric("Registered drivers", system.drivers.count())
    cols[1].metric("Access attempts", stats.total)
    cols[2].metric("Granted", stats.granted)
    cols[3].metric("Unauthorized", stats.unauthorized)
    cols[4].metric("Unread alerts", system.notifications.unread_count())


def render_history(system: AutoGuardSystem) -> None:
    events = system.events.get_history(limit=100)
    if not events:
        st.write("No access attempts recorded yet.")
        return
    st.dataframe(
        [
            {
                "Event": e.event_id,
                "Time": fmt_time(e.timestamp),
                "Result": ("✅ " if e.status.is_granted else "⛔ ") + e.status.value,
                "Identity": e.driver_id or "-",
                "Details": e.message,
            }
            for e in events
        ],
        hide_index=True,
    )


def render_alerts(system: AutoGuardSystem) -> None:
    notifications = system.notifications.get_notifications(limit=50)
    if not notifications:
        st.write("No security alerts. 🎉")
        return
    for note in notifications:
        with st.container(border=True):
            cols = st.columns([5, 1])
            status = "" if note.read else " · **NEW**"
            cols[0].markdown(
                f"{SEVERITY_ICON[note.severity]} **{note.title}** · "
                f"{note.severity.value} · {fmt_time(note.timestamp)}{status}"
            )
            cols[0].caption(note.message)
            if not note.read and cols[1].button("Mark read", key=f"read_{note.notification_id}"):
                system.notifications.mark_read(note.notification_id)
                st.rerun()


def profile_inputs(prefix: str, profile: DriverProfile) -> DriverProfile:
    """Render inputs for a simulated driver profile and return the values."""
    cols = st.columns(3)
    seat = cols[0].slider("Seat position (%)", *SEAT_POSITION_RANGE, profile.seat_position,
                          key=f"{prefix}_seat")
    mirror = cols[1].slider("Mirror angle (°)", *MIRROR_ANGLE_RANGE, profile.mirror_angle,
                            key=f"{prefix}_mirror")
    temp = cols[2].slider("Climate (°C)", *CLIMATE_TEMPERATURE_RANGE,
                          float(profile.climate_temperature_c), step=0.5, key=f"{prefix}_temp")
    return DriverProfile(seat, mirror, temp)


def render_driver_management(system: AutoGuardSystem) -> None:
    drivers = system.drivers.list_drivers()
    if drivers:
        st.dataframe(
            [
                {
                    "Driver ID": d.driver_id,
                    "Name": d.name,
                    "Authorized": "✅ yes" if d.authorized else "⛔ no",
                    "Seat %": d.profile.seat_position,
                    "Mirror °": d.profile.mirror_angle,
                    "Climate °C": d.profile.climate_temperature_c,
                }
                for d in drivers
            ],
            hide_index=True,
        )
    else:
        st.write("No drivers registered. Use the form below or *Load demo drivers*.")

    with st.expander("➕ Register a driver", expanded=not drivers):
        with st.form("register_form", clear_on_submit=True):
            driver_id = st.text_input("Driver ID (3-32 chars: letters, digits, - _)", key="new_id")
            name = st.text_input("Name", key="new_name")
            authorized = st.checkbox("Authorized to drive", value=True, key="new_auth")
            profile = profile_inputs("new", DriverProfile())
            if st.form_submit_button("Register"):
                try:
                    system.drivers.register_driver(driver_id, name, authorized, profile)
                    st.rerun()
                except AutoGuardError as exc:
                    st.error(f"Registration failed: {exc}")

    if not drivers:
        return
    with st.expander("✏️ Update or remove a driver"):
        selected_id = st.selectbox("Driver", [d.driver_id for d in drivers], key="edit_select")
        driver = system.drivers.get_driver(selected_id)
        with st.form(f"edit_form_{selected_id}"):
            name = st.text_input("Name", driver.name, key=f"edit_name_{selected_id}")
            authorized = st.checkbox(
                "Authorized to drive", driver.authorized, key=f"edit_auth_{selected_id}"
            )
            profile = profile_inputs(f"edit_{selected_id}", driver.profile)
            cols = st.columns(2)
            save = cols[0].form_submit_button("Save changes")
            remove = cols[1].form_submit_button("Remove driver")
        if save or remove:
            try:
                if save:
                    system.drivers.update_driver(
                        selected_id, name=name, authorized=authorized, profile=profile
                    )
                else:
                    system.drivers.remove_driver(selected_id)
                st.rerun()
            except AutoGuardError as exc:
                st.error(f"Operation failed: {exc}")


def render_profiles(system: AutoGuardSystem) -> None:
    st.caption("Vehicle settings are simulated; no real vehicle hardware is controlled.")
    current = system.profiles.current_settings
    if current is None:
        st.write("Vehicle locked - no driver profile currently applied.")
    else:
        st.markdown(f"**Currently applied profile:** `{current.driver_id}` "
                    f"(since {fmt_time(current.applied_at)})")
        cols = st.columns(3)
        cols[0].metric("Seat position", f"{current.seat_position} %")
        cols[1].metric("Mirror angle", f"{current.mirror_angle} °")
        cols[2].metric("Climate", f"{current.climate_temperature_c} °C")


def main() -> None:
    st.set_page_config(page_title="AutoGuard", page_icon="🚗", layout="wide")
    st.title("🚗 AutoGuard - Driver Authentication Dashboard")
    try:
        system = get_system()
    except AutoGuardError as exc:
        st.error(f"AutoGuard could not start: {exc}")
        st.stop()
        return

    render_camera_panel(system)
    render_last_result(st.session_state.get("last_result"))
    render_can_frame(st.session_state.get("last_can_frame"))
    render_metrics(system)

    tabs = st.tabs(["📜 Access history", "🚨 Security alerts", "👤 Driver management",
                    "⚙️ Driver profile"])
    with tabs[0]:
        render_history(system)
    with tabs[1]:
        render_alerts(system)
    with tabs[2]:
        render_driver_management(system)
    with tabs[3]:
        render_profiles(system)


main()
