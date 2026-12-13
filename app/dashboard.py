"""AutoGuard Streamlit dashboard - a cockpit-style vehicle security console.

Run with::

    streamlit run app/dashboard.py

The dashboard is a thin presentation layer: all logic lives in the
``autoguard`` package and is shared with the CLI and the test suite.
The database location can be changed with the ``AUTOGUARD_DB`` environment
variable (the dashboard test suite uses this to work on a temp file).

Design rules:

* The page answers three questions in order: *Is the vehicle locked?* (status
  bar), *What just happened, and why?* (cockpit: vehicle view, decision and the
  pipeline of steps) and *What went out on the bus?* (CAN panel). Details
  (alerts, history, drivers) live in tabs.
* Status colours have one meaning each: green = granted, red = denied,
  orange = technical fault, amber = warning; cyan is the brand accent and never
  means a status. A colour is never the only signal: every status also has an
  icon and a text label.
* Motion explains what happened (pipeline steps light up in order, the CAN frame
  travels to the receiver). It plays once per new attempt and is switched off
  for users who ask their system for reduced motion.
* Everything shown that comes from data (names, IDs, messages) is HTML-escaped.
"""

from __future__ import annotations

import html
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
from autoguard.models import (  # noqa: E402
    AccessResult,
    AccessStatus,
    CameraStatus,
    DriverProfile,
    Severity,
    VehicleSettings,
)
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
SCENARIO_HELP = {
    CameraScenario.KNOWN_PERSON: "The camera reports the selected person with high confidence.",
    CameraScenario.LOW_CONFIDENCE: "The camera reports the person, but with a confidence "
    "below the configured threshold.",
    CameraScenario.UNKNOWN_PERSON: "A face is seen, but it matches nobody.",
    CameraScenario.DISCONNECTED: "The camera does not respond (fault injection).",
    CameraScenario.CORRUPTED_DATA: "The camera sends invalid data (fault injection).",
}
# Per access status: colour role, icon, headline.
STATUS_STYLE = {
    AccessStatus.ACCESS_GRANTED: ("good", "🔓", "Access granted"),
    AccessStatus.ACCESS_DENIED: ("critical", "⛔", "Access denied"),
    AccessStatus.UNKNOWN_DRIVER: ("critical", "❓", "Unknown driver, access denied"),
    AccessStatus.CAMERA_ERROR: ("serious", "📷", "Camera error, access denied"),
    AccessStatus.INVALID_INPUT: ("serious", "⚠️", "Invalid camera data, access denied"),
    AccessStatus.SYSTEM_ERROR: ("serious", "🛠️", "System error, access denied"),
}
SEVERITY_STYLE = {
    Severity.INFO: ("info", "ℹ️"),
    Severity.WARNING: ("warning", "⚠️"),
    Severity.CRITICAL: ("critical", "🚨"),
}
CAMERA_STYLE = {
    CameraStatus.CONNECTED: ("good", "Connected"),
    CameraStatus.DISCONNECTED: ("critical", "Disconnected"),
    CameraStatus.FAULTY: ("serious", "Faulty output"),
}
# Byte layout of AG_AccessStatus (see autoguard.dbc / README): label, group.
CAN_BYTES = [
    ("CRC-8", "crc"), ("Counter · Status", "state"), ("Unlock · Alert", "state"),
    ("Seat", "profile"), ("Mirror", "profile"), ("Climate", "profile"),
    ("reserved", "unused"), ("reserved", "unused"),
]
DEMO_DRIVERS = [
    ("OWNER-01", "Lena Owner", True, DriverProfile(40, -4, 21.0)),
    ("PARTNER-02", "Max Partner", True, DriverProfile(65, 2, 23.5)),
    ("TEEN-03", "Sam Teen", False, DriverProfile(30, -8, 20.0)),
]

CSS = """
<style>
:root {
  --ag-good: #22c55e; --ag-critical: #ef4444; --ag-serious: #f97316; --ag-warning: #fbbf24;
  --ag-info: #60a5fa; --ag-accent: #38bdf8; --ag-violet: #a78bfa;
  --ag-ring: rgba(148,163,184,.22); --ag-muted: rgba(148,163,184,.95);
  --ag-panel: rgba(148,163,184,.07); --ag-panel-2: rgba(148,163,184,.12);
}
/* page atmosphere */
[data-testid="stAppViewContainer"] {
  background-image:
    radial-gradient(900px 480px at 85% -10%, rgba(56,189,248,.16), transparent 60%),
    radial-gradient(700px 420px at -10% 30%, rgba(167,139,250,.10), transparent 60%);
}
[data-testid="stMainBlockContainer"] { padding-top: 2rem; max-width: 1320px; }
[data-testid="stSidebar"] { background-image: linear-gradient(180deg, rgba(56,189,248,.07), transparent 45%);
  border-right: 1px solid var(--ag-ring); }
h1 { letter-spacing: -.02em; }
[data-testid="stMetric"] { background: linear-gradient(180deg, var(--ag-panel-2), var(--ag-panel));
  border-radius: .9rem; padding: .7rem .9rem; box-shadow: inset 0 2px 0 rgba(56,189,248,.35); }
[data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; }

/* status roles */
.ag-good { --c: var(--ag-good); --c-bg: rgba(34,197,94,.13); }
.ag-critical { --c: var(--ag-critical); --c-bg: rgba(239,68,68,.14); }
.ag-serious { --c: var(--ag-serious); --c-bg: rgba(249,115,22,.15); }
.ag-warning { --c: var(--ag-warning); --c-bg: rgba(251,191,36,.14); }
.ag-info { --c: var(--ag-info); --c-bg: rgba(96,165,250,.13); }
.ag-neutral { --c: rgba(148,163,184,.75); --c-bg: var(--ag-panel); }
.ag-idle { --c: rgba(148,163,184,.45); --c-bg: transparent; }

.ag-sub { color: var(--ag-muted); margin: -.5rem 0 1rem; }
.ag-eyebrow { font-size: .74rem; font-weight: 700; letter-spacing: .09em; text-transform: uppercase;
  color: var(--ag-muted); }

/* status bar */
.ag-strip { display: flex; flex-wrap: wrap; gap: .5rem; margin: .1rem 0 1.1rem; }
.ag-pill { display: inline-flex; align-items: center; gap: .45rem; padding: .34rem .85rem;
  border: 1px solid var(--ag-ring); border-radius: 999px; font-size: .88rem; background: var(--c-bg); }
.ag-pill b { font-weight: 650; }
.ag-dot { width: .55rem; height: .55rem; border-radius: 50%; background: var(--c); flex: none;
  box-shadow: 0 0 8px var(--c); }
.ag-pill.ag-alarm { border-color: var(--c); animation: ag-alarm 1.6s ease-in-out infinite; }

/* cockpit */
.ag-hero { position: relative; border: 1px solid var(--ag-ring); border-radius: 1.2rem;
  padding: 1.2rem 1.3rem 1rem; margin-bottom: 1.1rem; overflow: hidden;
  background: linear-gradient(140deg, var(--c-bg) 0%, rgba(15,23,42,.25) 55%, var(--ag-panel) 100%);
  box-shadow: 0 24px 60px -36px var(--c); }
.ag-hero::before { content: ""; position: absolute; inset: 0 0 auto 0; height: 3px;
  background: linear-gradient(90deg, transparent, var(--c), transparent); }
.ag-cockpit { display: grid; grid-template-columns: minmax(300px, 1.15fr) 1fr; gap: 1.4rem;
  align-items: center; }
.ag-car { width: 100%; height: auto; display: block; color: inherit; }
.ag-headline { font-size: 1.7rem; font-weight: 750; line-height: 1.2; margin: .25rem 0 .2rem; }
.ag-code { display: inline-block; font: 600 .78rem ui-monospace, "Cascadia Mono", Consolas, monospace;
  padding: .15rem .55rem; border-radius: .4rem; border: 1px solid var(--c); color: inherit;
  background: var(--c-bg); }
.ag-msg { margin: .45rem 0 .7rem; font-size: 1.02rem; }
.ag-chips { display: flex; flex-wrap: wrap; gap: .4rem; }
.ag-chip { font-size: .8rem; padding: .18rem .65rem; border-radius: 999px;
  border: 1px solid var(--ag-ring); background: var(--ag-panel); }
.ag-steps-start { margin: .5rem 0 0; padding-left: 1.2rem; line-height: 1.8; }
.ag-gauges { display: grid; grid-template-columns: repeat(3, 1fr); gap: .6rem; margin-top: 1rem; }
.ag-gauge { text-align: center; padding: .4rem .3rem .5rem; border-radius: .8rem;
  background: var(--ag-panel); border: 1px solid var(--ag-ring); }
.ag-gauge svg { width: 100%; max-width: 130px; height: auto; display: block; margin: 0 auto; }
.ag-gauge .lbl { font-size: .74rem; color: var(--ag-muted); }
.ag-gauge .val { font-weight: 700; font-variant-numeric: tabular-nums; margin-top: -.3rem; }
.ag-gauge.off { opacity: .45; }

/* pipeline */
.ag-pipe { display: grid; grid-template-columns: repeat(6, minmax(0, 1fr)); margin-top: 1.1rem;
  padding-top: 1rem; border-top: 1px dashed var(--ag-ring); }
.ag-step { position: relative; text-align: center; padding: 0 .25rem; }
.ag-step::before { content: ""; position: absolute; top: 1.1rem; left: -50%; width: 100%; height: 2px;
  background: linear-gradient(90deg, var(--ag-ring), var(--c)); z-index: 0; }
.ag-step:first-child::before { display: none; }
.ag-node { position: relative; z-index: 1; width: 2.2rem; height: 2.2rem; margin: 0 auto .35rem;
  display: grid; place-items: center; border-radius: 50%; font-size: 1rem;
  background: var(--c-bg); border: 2px solid var(--c); box-shadow: 0 0 14px -2px var(--c); }
.ag-idle .ag-node { box-shadow: none; border-style: dashed; }
.ag-step b { display: block; font-size: .85rem; }
.ag-step small { display: block; font-size: .74rem; color: var(--ag-muted); line-height: 1.25; }

/* CAN panel */
.ag-can-head { display: flex; justify-content: space-between; align-items: baseline; gap: 1rem;
  flex-wrap: wrap; margin-bottom: .7rem; }
.ag-can-head b { font-size: 1.05rem; }
.ag-can-head span { font-size: .8rem; color: var(--ag-muted); }
.ag-bus { display: grid; grid-template-columns: auto 1fr auto; align-items: center; gap: .7rem;
  margin: .2rem 0 .9rem; }
.ag-ecu { padding: .45rem .8rem; border-radius: .7rem; border: 1px solid var(--ag-ring);
  background: var(--ag-panel-2); font-size: .85rem; white-space: nowrap; }
.ag-ecu small { display: block; color: var(--ag-muted); font-size: .7rem; }
.ag-wire { position: relative; height: 2.1rem; }
.ag-wire::before { content: ""; position: absolute; left: 0; right: 0; top: 50%; height: 2px;
  background: repeating-linear-gradient(90deg, var(--ag-accent) 0 10px, transparent 10px 16px);
  opacity: .6; }
.ag-packet { position: absolute; top: 50%; left: 50%; transform: translate(-50%, -50%);
  padding: .2rem .6rem; border-radius: .5rem; font: 600 .75rem ui-monospace, Consolas, monospace;
  background: #0b1220; color: var(--ag-accent); border: 1px solid var(--ag-accent);
  box-shadow: 0 0 16px -2px var(--ag-accent); white-space: nowrap; }
.ag-bytes { display: grid; grid-template-columns: repeat(8, minmax(0, 1fr)); gap: .4rem; }
.ag-byte { text-align: center; padding: .5rem .1rem .45rem; border-radius: .6rem;
  border: 1px solid var(--ag-ring); background: var(--ag-panel); border-top: 3px solid var(--g); }
.ag-byte b { display: block; font: 700 1.15rem ui-monospace, "Cascadia Mono", Consolas, monospace; }
.ag-byte span { display: block; font-size: .7rem; color: var(--ag-muted); line-height: 1.2; }
.ag-g-crc { --g: var(--ag-accent); } .ag-g-state { --g: var(--ag-violet); }
.ag-g-profile { --g: #94a3b8; } .ag-g-unused { --g: transparent; }
.ag-g-unused b { opacity: .35; }
.ag-legend { display: flex; flex-wrap: wrap; gap: .3rem 1rem; font-size: .75rem; color: var(--ag-muted);
  margin: .5rem 0 .2rem; }
.ag-legend i { display: inline-block; width: .7rem; height: .25rem; border-radius: 2px;
  background: var(--g); margin-right: .35rem; vertical-align: middle; }
.ag-signals { display: flex; flex-wrap: wrap; gap: .4rem; margin: .7rem 0 .4rem; }
.ag-empty { color: var(--ag-muted); padding: .6rem 0; }

/* alerts and history */
.ag-alert { display: flex; gap: .7rem; align-items: flex-start; padding-left: .8rem;
  border-left: 4px solid var(--c); }
.ag-alert-icon { font-size: 1.3rem; line-height: 1.2; }
.ag-tag { display: inline-block; font-size: .7rem; font-weight: 700; letter-spacing: .04em;
  padding: .05rem .45rem; border-radius: .3rem; border: 1px solid var(--c); background: var(--c-bg);
  margin-left: .35rem; vertical-align: middle; }
.ag-meta { font-size: .8rem; color: var(--ag-muted); }
.ag-timeline { display: flex; flex-wrap: wrap; gap: 4px; margin: .2rem 0 .3rem; }
.ag-timeline span { width: 16px; height: 24px; border-radius: 4px; background: var(--c);
  opacity: .9; }

/* motion: plays once per new attempt */
.ag-anim .ag-step { animation: ag-pop .45s cubic-bezier(.2,.8,.3,1.2) both; }
.ag-anim .ag-step:nth-child(2) { animation-delay: .25s; } .ag-anim .ag-step:nth-child(3) { animation-delay: .5s; }
.ag-anim .ag-step:nth-child(4) { animation-delay: .75s; } .ag-anim .ag-step:nth-child(5) { animation-delay: 1s; }
.ag-anim .ag-step:nth-child(6) { animation-delay: 1.25s; }
.ag-anim .ag-headline, .ag-anim .ag-msg { animation: ag-rise .5s ease-out both; }
.ag-anim .ag-packet { animation: ag-send 1.3s cubic-bezier(.4,0,.2,1) .2s both; }
.ag-anim .ag-byte { animation: ag-pop .35s ease-out both; }
.ag-anim .ag-gauge .arc { animation: ag-sweep 1.1s ease-out both; }
.ag-scan { animation: ag-scan 2.4s ease-in-out infinite; transform-origin: 388px 104px; }
@keyframes ag-pop { from { opacity: 0; transform: translateY(8px) scale(.85); } to { opacity: 1; transform: none; } }
@keyframes ag-rise { from { opacity: 0; transform: translateY(6px); } to { opacity: 1; transform: none; } }
@keyframes ag-send { from { left: 0%; opacity: 0; } 15% { opacity: 1; } to { left: 50%; } }
@keyframes ag-sweep { from { stroke-dasharray: 0 100; } }
@keyframes ag-scan { 0%, 100% { opacity: .18; } 50% { opacity: .5; } }
@keyframes ag-alarm { 0%, 100% { box-shadow: 0 0 0 0 rgba(239,68,68,.0); }
  50% { box-shadow: 0 0 0 5px rgba(239,68,68,.25); } }
@media (prefers-reduced-motion: reduce) {
  .ag-anim *, .ag-scan, .ag-alarm { animation: none !important; }
}
@media (max-width: 900px) {
  .ag-cockpit { grid-template-columns: 1fr; }
  .ag-pipe { grid-template-columns: repeat(3, minmax(0, 1fr)); row-gap: 1rem; }
  .ag-step:nth-child(4)::before { display: none; }
  .ag-bytes { grid-template-columns: repeat(4, minmax(0, 1fr)); }
}
</style>
"""


def esc(value: object) -> str:
    return html.escape(str(value), quote=True)


def fmt_time(value: datetime) -> str:
    """Format a timestamp in the local time zone."""
    return value.astimezone().strftime("%Y-%m-%d %H:%M:%S")


def html_block(markup: str) -> None:
    """Render trusted HTML built by this module (all data inside is escaped)."""
    st.markdown(markup, unsafe_allow_html=True)


def get_codec() -> AccessCanCodec:
    """Return the per-session CAN codec (loads the DBC once)."""
    if "can_codec" not in st.session_state:
        st.session_state.can_codec = AccessCanCodec()
    return st.session_state.can_codec


def get_system() -> AutoGuardSystem:
    """Return the per-session system, building it on first use."""
    if "system" not in st.session_state:
        st.session_state.system = build_system(DB_PATH, load_config(CONFIG_PATH))
    return st.session_state.system


def _share(value: float, bounds: tuple[float, float]) -> float:
    """Position of value inside bounds, 0..100."""
    low, high = bounds
    return max(0.0, min(100.0, 100 * (value - low) / (high - low)))


# --------------------------------------------------------------------- sidebar
def render_sidebar(system: AutoGuardSystem) -> None:
    """Simulation controls: camera scenario, the attempt button, demo data."""
    camera = system.camera
    assert isinstance(camera, SimulatedCamera)
    sb = st.sidebar
    sb.markdown("## 🛡️ AutoGuard")
    sb.caption("Driver authentication · simulation console")

    sb.markdown("#### 1 · Who sits in the driver seat?")
    scenario = sb.selectbox(
        "Scenario",
        list(SCENARIO_LABELS),
        format_func=SCENARIO_LABELS.__getitem__,
        key="scenario",
    )
    sb.caption(SCENARIO_HELP[scenario])

    subject_id: str | None = None
    if scenario in (CameraScenario.KNOWN_PERSON, CameraScenario.LOW_CONFIDENCE):
        driver_ids = [d.driver_id for d in system.drivers.list_drivers()]
        options = driver_ids + ["Other (type an identity)"]
        choice = sb.selectbox("Person in the driver seat", options, key="subject")
        if choice == options[-1]:
            subject_id = sb.text_input("Reported identity", "STRANGER-77", key="custom_id")
        else:
            subject_id = choice

    sb.markdown("#### 2 · Try to start the car")
    if sb.button("🚗 Simulate access attempt", type="primary", key="simulate", width="stretch"):
        try:
            camera.apply_scenario(scenario, subject_id)
        except ValueError as exc:
            sb.error(str(exc))
        else:
            result = system.controller.request_access()
            st.session_state.last_result = result
            counter = st.session_state.get("can_counter", 0)
            st.session_state.last_can_frame = get_codec().encode_status(result, counter)
            st.session_state.can_counter = (counter + 1) % 16
            st.session_state.fresh = True  # play the animations once

    sb.markdown("#### Demo data")
    if sb.button("Load demo drivers", key="seed", width="stretch"):
        for driver_id, name, authorized, profile in DEMO_DRIVERS:
            if system.drivers.find_driver(driver_id) is None:
                system.drivers.register_driver(driver_id, name, authorized, profile)
        st.rerun()
    sb.caption("Owner and Partner are authorized; Teen is registered but not authorized.")
    sb.divider()
    sb.caption(
        "Simulation only: no image processing, face recognition or vehicle hardware. "
        f"Database: `{DB_PATH.name}`"
    )


# ------------------------------------------------------------------ status bar
def render_header(system: AutoGuardSystem) -> None:
    st.title("AutoGuard Security Console")
    html_block('<p class="ag-sub">Simulated in-vehicle driver authentication · '
               "every decision is logged, alerted and published on the CAN bus</p>")

    unlocked = system.profiles.current_settings is not None
    camera = system.camera
    assert isinstance(camera, SimulatedCamera)
    camera_css, camera_text = CAMERA_STYLE[camera.status()]
    unread = [n for n in system.notifications.get_notifications(limit=200) if not n.read]
    critical = any(n.severity is Severity.CRITICAL for n in unread)
    alert_css = "critical ag-alarm" if critical else "warning" if unread else "good"
    html_block(
        '<div class="ag-strip">'
        f'<span class="ag-pill ag-{"good" if unlocked else "neutral"}"><span class="ag-dot"></span>'
        f'Vehicle <b>{"🔓 Unlocked" if unlocked else "🔒 Locked"}</b></span>'
        f'<span class="ag-pill ag-{camera_css}"><span class="ag-dot"></span>'
        f"Camera <b>{camera_text}</b></span>"
        f'<span class="ag-pill ag-{alert_css}"><span class="ag-dot"></span>'
        f"Unread alerts <b>{len(unread)}{' · CRITICAL' if critical else ''}</b></span>"
        f'<span class="ag-pill ag-neutral">Drivers <b>{system.drivers.count()}</b></span>'
        f'<span class="ag-pill ag-neutral">Camera frames <b>{camera.capture_count}</b></span>'
        "</div>"
    )


# --------------------------------------------------------------------- cockpit
def vehicle_svg(result: AccessResult | None, settings: VehicleSettings | None,
                camera_status: CameraStatus) -> str:
    """Top view of the car: doors, camera beam, driver seat, mirror and cabin climate."""
    unlocked = settings is not None
    beam = STATUS_STYLE[result.status][0] if result else "idle"
    door = "#22c55e" if unlocked else "#64748b"
    seat = settings.seat_position if settings else 50
    mirror = settings.mirror_angle if settings else 0
    seat_dx = (seat - 50) * 0.5  # the driver seat slides along its track
    if settings:
        t = _share(settings.climate_temperature_c, CLIMATE_TEMPERATURE_RANGE) / 100
        cabin = f"rgb({int(56 + t * 193)},{int(189 - t * 74)},{int(248 - t * 226)})"
        cabin_opacity = 0.18
    else:
        cabin, cabin_opacity = "#94a3b8", 0.05
    camera_ok = camera_status is CameraStatus.CONNECTED
    beam_shape = (
        f'<polygon class="ag-scan ag-{beam}" points="382,104 296,80 296,128" '
        'style="fill:var(--c)"/>'
        if camera_ok else ""
    )
    camera_dot = (
        '<circle cx="388" cy="104" r="7" fill="#38bdf8" stroke="#0b1220" stroke-width="2"/>'
        if camera_ok else
        '<g><circle cx="388" cy="104" r="8" fill="#ef4444"/>'
        '<path d="M384 100 L392 108 M392 100 L384 108" stroke="#fff" stroke-width="2"/></g>'
    )
    lock = "🔓" if unlocked else "🔒"
    label = (
        f"Vehicle {'unlocked' if unlocked else 'locked'}; camera {camera_status.value.lower()}"
    )
    return (
        f'<svg class="ag-car" viewBox="62 14 450 220" role="img" aria-label="{esc(label)}">'
        '<defs><linearGradient id="agBody" x1="0" y1="0" x2="1" y2="1">'
        '<stop offset="0" stop-color="#1e293b"/><stop offset="1" stop-color="#0f172a"/>'
        "</linearGradient></defs>"
        # wheels
        '<g fill="#020617" stroke="#334155" stroke-width="2">'
        '<rect x="118" y="30" width="58" height="18" rx="6"/><rect x="384" y="30" width="58" height="18" rx="6"/>'
        '<rect x="118" y="202" width="58" height="18" rx="6"/><rect x="384" y="202" width="58" height="18" rx="6"/></g>'
        # body
        '<rect x="70" y="42" width="430" height="166" rx="70" fill="url(#agBody)" '
        'stroke="#475569" stroke-width="2"/>'
        '<path d="M470 80 Q492 125 470 170" stroke="#334155" stroke-width="2" fill="none"/>'
        # cabin (tinted by the climate setting)
        f'<rect x="150" y="62" width="246" height="126" rx="20" fill="{cabin}" '
        f'fill-opacity="{cabin_opacity}" stroke="#334155"/>'
        '<path d="M396 66 Q426 125 396 184" stroke="#64748b" stroke-width="4" fill="none" '
        'stroke-linecap="round"/>'
        '<path d="M150 68 Q126 125 150 182" stroke="#64748b" stroke-width="4" fill="none" '
        'stroke-linecap="round"/>'
        # doors
        f'<g stroke="{door}" stroke-width="5" stroke-linecap="round">'
        '<line x1="170" y1="43" x2="250" y2="43"/><line x1="262" y1="43" x2="350" y2="43"/>'
        '<line x1="170" y1="207" x2="250" y2="207"/><line x1="262" y1="207" x2="350" y2="207"/></g>'
        # mirrors (driver mirror follows the profile)
        f'<g transform="rotate({mirror * 1.5:.1f} 372 40)"><rect x="364" y="22" width="30" height="12" '
        'rx="5" fill="#94a3b8"/></g>'
        '<rect x="364" y="216" width="30" height="12" rx="5" fill="#64748b"/>'
        # seats
        '<rect x="168" y="76" width="50" height="98" rx="12" fill="#334155"/>'
        '<rect x="282" y="134" width="48" height="44" rx="11" fill="#334155"/>'
        '<line x1="252" y1="104" x2="338" y2="104" stroke="#475569" stroke-width="2" '
        'stroke-dasharray="4 4"/>'
        f'<rect x="{271 + seat_dx:.1f}" y="80" width="48" height="48" rx="11" '
        f'fill="{"#38bdf8" if unlocked else "#475569"}" fill-opacity="{0.85 if unlocked else 1}"/>'
        f'<text x="{295 + seat_dx:.1f}" y="108" text-anchor="middle" font-size="10" '
        f'fill="{"#0b1220" if unlocked else "#cbd5e1"}" font-weight="700">DRIVER</text>'
        # steering wheel, camera and its beam
        '<circle cx="356" cy="104" r="15" fill="none" stroke="#94a3b8" stroke-width="4"/>'
        f"{beam_shape}{camera_dot}"
        # lock badge in the boot
        f'<circle cx="112" cy="125" r="22" fill="{door}" fill-opacity=".22" stroke="{door}" '
        'stroke-width="2"/>'
        f'<text x="112" y="133" text-anchor="middle" font-size="20">{lock}</text>'
        # labels
        '<text x="400" y="132" font-size="10.5" fill="#94a3b8">camera</text>'
        '<text x="292" y="196" text-anchor="middle" font-size="10.5" fill="#94a3b8">front →</text>'
        "</svg>"
    )


def _gauge(label: str, value_text: str, share: float, on: bool, centered: bool = False) -> str:
    """Half-circle instrument gauge (share = 0..100)."""
    if centered:  # mirror: fill from the middle towards the value
        start, length = min(50.0, share), abs(share - 50)
    else:
        start, length = 0.0, share
    arc = "M10 62 A52 52 0 0 1 114 62"
    value_arc = (
        f'<path class="arc" d="{arc}" pathLength="100" fill="none" stroke="#38bdf8" '
        f'stroke-width="9" stroke-linecap="round" stroke-dasharray="{length:.1f} 100" '
        f'stroke-dashoffset="{-start:.1f}"/>'
        if on else ""
    )
    tick = '<line x1="62" y1="6" x2="62" y2="16" stroke="#94a3b8" stroke-width="2"/>' if centered else ""
    return (
        f'<div class="ag-gauge{"" if on else " off"}">'
        f'<svg viewBox="0 0 124 70" aria-hidden="true"><path d="{arc}" fill="none" '
        f'stroke="rgba(148,163,184,.25)" stroke-width="9" stroke-linecap="round"/>{value_arc}{tick}</svg>'
        f'<div class="val">{value_text}</div><div class="lbl">{label}</div></div>'
    )


def _gauges(settings: VehicleSettings | None) -> str:
    if settings is None:
        return (
            '<div class="ag-gauges">'
            + _gauge("Seat position", "—", 0, False)
            + _gauge("Mirror angle", "—", 50, False, centered=True)
            + _gauge("Climate", "—", 0, False)
            + "</div>"
        )
    return (
        '<div class="ag-gauges">'
        + _gauge("Seat position", f"{settings.seat_position} %",
                 _share(settings.seat_position, SEAT_POSITION_RANGE), True)
        + _gauge("Mirror angle", f"{settings.mirror_angle:+d}°",
                 _share(settings.mirror_angle, MIRROR_ANGLE_RANGE), True, centered=True)
        + _gauge("Climate", f"{settings.climate_temperature_c:.1f} °C",
                 _share(settings.climate_temperature_c, CLIMATE_TEMPERATURE_RANGE), True)
        + "</div>"
    )


def _pipeline(result: AccessResult | None, frame_sent: bool) -> str:
    """The six processing steps of one attempt and how each one ended."""
    if result is None:
        steps = [("📷", "Capture", "waiting", "idle"), ("🔎", "Identify", "waiting", "idle"),
                 ("⚖️", "Decide", "waiting", "idle"), ("🗂️", "Log", "waiting", "idle"),
                 ("🔔", "Notify", "waiting", "idle"), ("📡", "CAN", "waiting", "idle")]
    else:
        status = result.status
        if status is AccessStatus.CAMERA_ERROR:
            capture, identify = ("no response", "critical"), ("skipped", "idle")
        elif status is AccessStatus.INVALID_INPUT:
            capture, identify = ("frame received", "good"), ("invalid data", "critical")
        elif status is AccessStatus.SYSTEM_ERROR:
            capture, identify = ("frame received", "good"), ("internal error", "critical")
        elif status is AccessStatus.UNKNOWN_DRIVER:
            capture, identify = ("frame received", "good"), ("no confident match", "warning")
        else:
            capture, identify = ("frame received", "good"), (esc(result.driver_id), "good")
        decide = ("granted", "good") if result.access_granted else ("denied", "critical")
        log = (f"event #{result.event_id}", "good") if result.event_id else ("not stored", "serious")
        if result.alert_severity is None:
            notify = ("not needed", "idle")
        elif result.notification_id is None:
            notify = ("failed", "serious")
        else:
            notify = (f"{result.alert_severity.value} sent", SEVERITY_STYLE[result.alert_severity][0])
        can = (f"0x{STATUS_FRAME_ID:03X} sent", "good") if frame_sent else ("not sent", "idle")
        steps = [("📷", "Capture", *capture), ("🔎", "Identify", *identify), ("⚖️", "Decide", *decide),
                 ("🗂️", "Log", *log), ("🔔", "Notify", *notify), ("📡", "CAN", *can)]
    return '<div class="ag-pipe" aria-label="Processing steps">' + "".join(
        f'<div class="ag-step ag-{css}"><div class="ag-node">{icon}</div>'
        f"<b>{title}</b><small>{detail}</small></div>"
        for icon, title, detail, css in steps
    ) + "</div>"


def render_cockpit(system: AutoGuardSystem, result: AccessResult | None, frame_sent: bool,
                   fresh: bool) -> None:
    """Vehicle view, the last decision, the applied profile and the processing steps."""
    settings = system.profiles.current_settings
    car = vehicle_svg(result, settings, system.camera.status())
    anim = " ag-anim" if fresh else ""
    if result is None:
        info = (
            '<div class="ag-eyebrow">Last access decision</div>'
            '<div class="ag-headline">Waiting for a driver</div>'
            '<ol class="ag-steps-start"><li>Click <b>Load demo drivers</b> in the sidebar.</li>'
            "<li>Choose who sits in the driver seat.</li>"
            "<li>Click <b>Simulate access attempt</b> and watch the steps below.</li></ol>"
        )
        css = "neutral"
    else:
        css, icon, headline = STATUS_STYLE[result.status]
        chips = []
        if result.driver_id:
            who = esc(result.driver_id) + (f" · {esc(result.driver_name)}" if result.driver_name else "")
            chips.append(f"👤 {who}")
        if result.alert_severity is not None:
            chips.append(f"🔔 {result.alert_severity.value} alert sent to owner")
        elif result.access_granted:
            chips.append("No alert needed")
        chips.append(f"🕒 {esc(fmt_time(result.timestamp))}")
        info = (
            '<div class="ag-eyebrow">Last access decision</div>'
            f'<div class="ag-headline">{icon} {headline}</div>'
            f'<span class="ag-code">{result.status.value}</span>'
            f'<div class="ag-msg">{esc(result.message)}</div>'
            f'<div class="ag-chips">{"".join(f"<span class=ag-chip>{c}</span>" for c in chips)}</div>'
        )
    html_block(
        f'<div class="ag-hero ag-{css}{anim}"><div class="ag-cockpit">'
        f"<div>{car}</div><div>{info}{_gauges(settings)}</div></div>"
        f"{_pipeline(result, frame_sent)}</div>"
    )
    for warning in (result.warnings if result else ()):
        st.warning(f"System warning: {warning}")


# ------------------------------------------------------------------- CAN panel
def render_can_panel(frame_bytes: bytes | None, fresh: bool) -> None:
    """The AG_AccessStatus frame AutoGuard published for the last attempt."""
    with st.container(border=True):
        html_block(
            '<div class="ag-can-head"><b>📡 CAN bus · AG_AccessStatus</b>'
            f"<span>ID 0x{STATUS_FRAME_ID:03X} · 8 data bytes · CRC-8 + alive counter · "
            "virtual bus</span></div>"
        )
        if frame_bytes is None:
            html_block('<div class="ag-empty">No frame sent yet. Every access attempt '
                       "publishes one AG_AccessStatus frame.</div>")
            return
        data = bytes(frame_bytes)
        frame = get_codec().decode_status(data)
        tiles = "".join(
            f'<div class="ag-byte ag-g-{group}"><b>{byte:02X}</b><span>{label}</span></div>'
            for byte, (label, group) in zip(data, CAN_BYTES)
        )
        alert = frame.alert_level.value if frame.alert_level else "NONE"
        html_block(
            f'<div class="{"ag-anim" if fresh else ""}">'
            '<div class="ag-bus"><div class="ag-ecu">🛡️ AutoGuard ECU<small>sender</small></div>'
            f'<div class="ag-wire"><span class="ag-packet">0x{STATUS_FRAME_ID:03X} · '
            f'{data.hex(" ").upper()}</span></div>'
            '<div class="ag-ecu">🚪 Body ECU<small>receiver</small></div></div>'
            f'<div class="ag-bytes">{tiles}</div>'
            '<div class="ag-legend"><span><i class="ag-g-crc"></i>checksum</span>'
            '<span><i class="ag-g-state"></i>decision &amp; counter</span>'
            '<span><i class="ag-g-profile"></i>driver profile</span></div>'
            '<div class="ag-signals">'
            f'<span class="ag-pill ag-{"good" if frame.vehicle_unlock else "neutral"}">'
            f'<span class="ag-dot"></span>VehicleUnlock <b>{"1" if frame.vehicle_unlock else "0"}</b></span>'
            f'<span class="ag-pill ag-neutral">AlertLevel <b>{alert}</b></span>'
            f'<span class="ag-pill ag-neutral">AliveCounter <b>{frame.alive_counter}</b></span>'
            f'<span class="ag-pill ag-neutral">CRC <b>0x{data[0]:02X}</b></span>'
            "</div></div>"
        )
        with st.expander(f"📡 CAN output: AG_AccessStatus (0x{STATUS_FRAME_ID:03X}), all signals"):
            st.code(data.hex(" ").upper(), language=None)
            st.dataframe(
                [
                    {"Signal": "AccessStatus", "Value": frame.status.value},
                    {"Signal": "VehicleUnlock", "Value": "UNLOCKED" if frame.vehicle_unlock else "LOCKED"},
                    {"Signal": "AlertLevel", "Value": alert},
                    {"Signal": "ProfileValid", "Value": str(frame.profile_valid)},
                    {"Signal": "SeatPosition", "Value": f"{frame.seat_position} %"},
                    {"Signal": "MirrorAngle", "Value": f"{frame.mirror_angle} °"},
                    {"Signal": "ClimateTemperature", "Value": f"{frame.climate_temperature_c} °C"},
                    {"Signal": "AliveCounter", "Value": str(frame.alive_counter)},
                    {"Signal": "Checksum (CRC-8)", "Value": f"0x{data[0]:02X}"},
                ],
                hide_index=True,
            )
            st.caption("Decoded with the project's DBC file. Run `python can_demo.py` to see "
                       "the request/response traffic and the fault-injection tests.")


def render_metrics(system: AutoGuardSystem) -> None:
    stats = system.events.statistics()
    cols = st.columns(5)
    cols[0].metric("Registered drivers", system.drivers.count())
    cols[1].metric("Access attempts", stats.total)
    cols[2].metric("Granted", stats.granted)
    cols[3].metric("Unauthorized", stats.unauthorized,
                   help="Denied attempts by registered-but-not-authorized or unknown persons")
    cols[4].metric("Unread alerts", system.notifications.unread_count())


# ------------------------------------------------------------------------ tabs
def render_alerts(system: AutoGuardSystem) -> None:
    notifications = system.notifications.get_notifications(limit=50)
    if not notifications:
        st.success("No security alerts. Everything is quiet. 🎉")
        return
    unread = [n for n in notifications if not n.read]
    if unread and st.button(f"Mark all {len(unread)} as read", key="read_all"):
        for note in unread:
            system.notifications.mark_read(note.notification_id)
        st.rerun()
    for note in notifications:
        css, icon = SEVERITY_STYLE[note.severity]
        with st.container(border=True):
            cols = st.columns([6, 1], vertical_alignment="center")
            new = '<span class="ag-tag ag-info">NEW</span>' if not note.read else ""
            event = f" · event #{note.event_id}" if note.event_id is not None else ""
            cols[0].markdown(
                f'<div class="ag-alert ag-{css}"><span class="ag-alert-icon">{icon}</span><div>'
                f"<b>{esc(note.title)}</b>"
                f'<span class="ag-tag ag-{css}">{note.severity.value}</span>{new}'
                f"<div>{esc(note.message)}</div>"
                f'<div class="ag-meta">{esc(fmt_time(note.timestamp))}{event}</div></div></div>',
                unsafe_allow_html=True,
            )
            if not note.read and cols[1].button("Mark read", key=f"read_{note.notification_id}"):
                system.notifications.mark_read(note.notification_id)
                st.rerun()


def render_history(system: AutoGuardSystem) -> None:
    events = system.events.get_history(limit=100)
    if not events:
        st.info("No access attempts recorded yet.")
        return
    stats = system.events.statistics()
    timeline = "".join(
        f'<span class="ag-{STATUS_STYLE[e.status][0]}" '
        f'title="#{e.event_id} · {esc(fmt_time(e.timestamp))} · {e.status.value}"></span>'
        for e in reversed(events[:40])
    )
    html_block(
        '<div class="ag-eyebrow">Recent attempts, oldest → newest (hover for details)</div>'
        f'<div class="ag-timeline">{timeline}</div>'
        '<div class="ag-strip">'
        f'<span class="ag-pill ag-good"><span class="ag-dot"></span>Granted <b>{stats.granted}</b></span>'
        f'<span class="ag-pill ag-critical"><span class="ag-dot"></span>Unauthorized '
        f"<b>{stats.unauthorized}</b></span>"
        f'<span class="ag-pill ag-serious"><span class="ag-dot"></span>Technical errors '
        f"<b>{stats.errors}</b></span></div>"
    )
    st.dataframe(
        [
            {
                "Time": fmt_time(e.timestamp),
                "Result": f"{STATUS_STYLE[e.status][1]} {e.status.value}",
                "Identity": e.driver_id or "-",
                "Details": e.message,
                "Event": e.event_id,
            }
            for e in events
        ],
        hide_index=True,
        column_config={
            "Time": st.column_config.TextColumn(width="medium"),
            "Result": st.column_config.TextColumn(width="medium"),
            "Details": st.column_config.TextColumn(width="large"),
            "Event": st.column_config.NumberColumn("#", width="small"),
        },
    )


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
            column_config={
                "Seat %": st.column_config.ProgressColumn(
                    min_value=SEAT_POSITION_RANGE[0], max_value=SEAT_POSITION_RANGE[1], format="%d %%"
                ),
                "Climate °C": st.column_config.NumberColumn(format="%.1f"),
            },
        )
    else:
        st.info("No drivers registered. Use the form below or **Load demo drivers** in the sidebar.")

    cols = st.columns(2, gap="medium")
    with cols[0], st.container(border=True):
        st.markdown("**➕ Register a driver**")
        with st.form("register_form", clear_on_submit=True, border=False):
            driver_id = st.text_input("Driver ID", key="new_id", placeholder="e.g. CARL-04",
                                      help="3-32 characters: letters, digits, - and _")
            name = st.text_input("Name", key="new_name")
            authorized = st.checkbox("Authorized to drive", value=True, key="new_auth")
            profile = profile_inputs("new", DriverProfile())
            if st.form_submit_button("Register", type="primary"):
                try:
                    system.drivers.register_driver(driver_id, name, authorized, profile)
                    st.rerun()
                except AutoGuardError as exc:
                    st.error(f"Registration failed: {exc}")

    if not drivers:
        return
    with cols[1], st.container(border=True):
        st.markdown("**✏️ Update or remove a driver**")
        selected_id = st.selectbox("Driver", [d.driver_id for d in drivers], key="edit_select")
        driver = system.drivers.get_driver(selected_id)
        with st.form(f"edit_form_{selected_id}", border=False):
            name = st.text_input("Name", driver.name, key=f"edit_name_{selected_id}")
            authorized = st.checkbox(
                "Authorized to drive", driver.authorized, key=f"edit_auth_{selected_id}"
            )
            profile = profile_inputs(f"edit_{selected_id}", driver.profile)
            buttons = st.columns(2)
            save = buttons[0].form_submit_button("Save changes", type="primary")
            remove = buttons[1].form_submit_button("Remove driver")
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


def main() -> None:
    st.set_page_config(page_title="AutoGuard Security Console", page_icon="🛡️", layout="wide")
    html_block(CSS)
    try:
        system = get_system()
    except AutoGuardError as exc:
        st.title("AutoGuard Security Console")
        st.error(f"AutoGuard could not start: {exc}")
        st.stop()
        return

    render_sidebar(system)
    fresh = st.session_state.pop("fresh", False)
    frame = st.session_state.get("last_can_frame")
    render_header(system)
    render_cockpit(system, st.session_state.get("last_result"), frame is not None, fresh)
    render_can_panel(frame, fresh)
    render_metrics(system)

    unread = system.notifications.unread_count()
    tabs = st.tabs([
        f"🚨 Security alerts ({unread} new)" if unread else "🚨 Security alerts",
        "📜 Access history",
        "👤 Drivers",
    ])
    with tabs[0]:
        render_alerts(system)
    with tabs[1]:
        render_history(system)
    with tabs[2]:
        render_driver_management(system)


main()
