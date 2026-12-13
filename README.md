# AutoGuard – Smart Automotive Driver Authentication & Automated Test Framework

![Tests](https://github.com/hadirlakhal/autoguard-automotive-test-automation/actions/workflows/test.yml/badge.svg)

AutoGuard is a **simulated** in-vehicle driver authentication system together with a
**Pytest-based automated test framework** that verifies it. A cabin camera (simulated in
this version) reports who is sitting in the driver seat; AutoGuard decides whether that
person may drive. It records every attempt in a security log and alerts the vehicle owner
about unauthorized access.

The project has two parts:

| Part | Content |
|------|---------|
| **A – Authentication system** | Driver management, simulated camera, identification, fail-safe access controller, security event log, owner notifications, simulated driver profiles, **CAN bus interface (DBC, CRC, alive counter)**, Streamlit dashboard, CLI and CAN demos |
| **B – Test framework** | 413 automated tests (unit, integration, negative/edge cases, CAN bus, dashboard UI), mocking, fixtures, parametrization, fault injection, **requirements traceability**, test plan, HTML test report, coverage report, JUnit XML, CI workflow |

> **Honesty note:** AutoGuard does **not** perform facial recognition or any image processing.
> The camera simulator directly reports an identity *as if* a recognition algorithm had
> produced it. Vehicle settings (seat, mirror, climate) are simulated as well; no real vehicle
> hardware is controlled. CAN communication runs on a **virtual bus** (python-can); it has not
> been tested with real CAN hardware or with Vector tools.

## Screenshots

**Dashboard – the owner is recognised:** the car unlocks, and the seat, mirror and climate
are set from the owner's profile.

![Dashboard: access granted](docs/images/dashboard-granted.png)

**Dashboard – repeated attempts by an unknown person:** the car stays locked, and a
CRITICAL alert is sent to the owner.

![Dashboard: critical alert](docs/images/dashboard-critical.png)

**CAN bus panel and security alerts:** the decision is sent as an 8-byte CAN frame,
protected by a checksum (CRC-8) and an alive counter.

![CAN bus panel and alerts](docs/images/can-bus-panel.png)

**Requirements traceability report:** every requirement is linked to the tests that check it.

![Traceability report](docs/images/traceability-report.png)

**CAN demo in the terminal:** eight access scenarios, plus a corrupted frame and a replay
attack, both rejected.

![CAN demo output](docs/images/can-demo.png)

---

## 1. Problem being solved

A stolen or misused car key is enough to drive most vehicles. AutoGuard explores a second
factor: **who is actually sitting in the driver seat?** If the person is not an authorized
driver, the vehicle stays locked, the attempt is logged, and the owner is notified.
Repeated attempts are escalated as a possible theft attempt.

Because this is safety- and security-relevant software, the project focuses on two things:

* **Fail-safe behaviour.** Any error (camera unplugged, corrupted data, database outage,
  unexpected bug) leads to a *denial*. The vehicle is never unlocked because of an error.
* **Systematic verification.** An automated test suite covers the normal flows, the error
  paths and the edge cases, and produces reports that can be reviewed.

---

## 2. Features

### Implemented (Phase 1 – MVP)

| Feature | Where |
|---|---|
| Register, update, remove and list drivers with input validation | `driver_manager.py` |
| Local persistence in SQLite (drivers, security events, notifications) | `database.py` |
| Camera abstraction plus simulator with 5 scenarios: known person, unknown person, low confidence, disconnected, corrupted data | `camera.py`, `camera_simulator.py` |
| Frame validation (the camera is treated as untrusted input) and a confidence threshold | `identifier.py` |
| Access decisions: `ACCESS_GRANTED`, `ACCESS_DENIED`, `UNKNOWN_DRIVER`, `CAMERA_ERROR`, `INVALID_INPUT`, `SYSTEM_ERROR` | `vehicle_controller.py`, `models.py` |
| Security event log for every attempt: timestamp, identity, result, reason | `event_manager.py` |
| In-app owner notifications (WARNING or CRITICAL), with read/unread state | `notification_manager.py` |
| Repeated-attempt detection: 3 unauthorized attempts within 5 min escalate to CRITICAL | `event_manager.py`, `notification_manager.py` |
| Simulated driver profiles (seat %, mirror angle, climate °C), applied on access | `profile_manager.py` |
| JSON configuration with strict validation (corrupted config refuses to start) | `config.py`, `config/default_config.json` |
| Streamlit dashboard: cockpit-style security console (vehicle view, decision pipeline, CAN bus panel, alerts) | `app/dashboard.py`, `.streamlit/config.toml` |
| CLI demo running all scenarios end to end | `main.py` |
| Automated test suite, HTML report, coverage report, JUnit XML | `tests/`, `pytest.ini` |
| GitHub Actions CI on Python 3.11 / 3.12 / 3.13 | `.github/workflows/test.yml` |

### Implemented (Phase 2 – CAN bus simulation)

| Feature | Where |
|---|---|
| CAN message definitions in **Vector DBC format** (`AG_AccessRequest` 0x3A1, `AG_AccessStatus` 0x3A0) | `src/autoguard/autoguard.dbc` |
| DBC-based encoding/decoding with `cantools` | `can_codec.py` |
| **E2E protection**, similar to AUTOSAR E2E: CRC-8 SAE J1850 checksum (covers the frame ID) and a 4-bit alive counter | `can_codec.py` |
| Gateway (the "AutoGuard ECU" on the bus): receives requests, validates them, runs the access check, publishes the decision | `can_gateway.py` |
| Rejection of corrupted, wrong-length, remote, masqueraded and **replayed** frames, without starting an access check | `can_gateway.py` |
| Bus traffic recorded as an **ASC trace** (Vector ASCII log format) | `can_demo.py` |
| CAN demo on a virtual bus with three nodes (ECU, Body ECU, logger) and fault injection | `can_demo.py` |
| Dashboard shows the CAN frame (raw bytes + decoded signals) for each attempt | `app/dashboard.py` |

### Implemented (Phase 3 – Test documentation and requirements traceability)

| Feature | Where |
|---|---|
| Requirements specification: 34 numbered requirements (`REQ-ACC-01`, `REQ-SAF-01`, …) | `docs/requirements.md` |
| Test plan: scope, test levels, design techniques, environment, exit criteria | `docs/test_plan.md` |
| Every test linked to the requirement(s) it verifies with `@pytest.mark.requirement(...)` | `tests/` |
| Traceability report after every run (HTML + JSON): status of each requirement and its tests | `src/reqtrace/`, `reports/traceability.html` |
| Automatic checks: a full run **fails** if a requirement has no test; a link to an unknown requirement stops the run | `src/reqtrace/plugin.py` |

### Planned (not implemented)

* Real webcam capture behind the existing `Camera` interface
* Face detection and, possibly, facial recognition (e.g. OpenCV / dedicated models)
* Liveness detection (photo/video spoofing protection) and stronger security
* Push/e-mail notification channels in addition to the in-app alerts
* Testing with **Vector CANoe / CANape** and real CAN hardware, model-based testing with
  **TPT**, and **Hardware-in-the-Loop (HiL)** test benches

None of the planned items exist in the code today.

---

## 3. System architecture

```
                 ┌────────────────────────────────────────────────────────┐
                 │              VehicleAccessController                   │
                 │                 request_access()                       │
                 └────────────────────────────────────────────────────────┘
                     │ 1             │ 2               │ 4          │ 5           │ 6
                     ▼               ▼                 ▼            ▼             ▼
            ┌────────────────┐ ┌──────────────────┐ ┌────────────┐ ┌───────────┐ ┌──────────────────┐
            │ Camera (ABC)   │ │ DriverIdentifier │ │ Profile    │ │ Event     │ │ Notification     │
            │ └ Simulated-   │ │ validate frame,  │ │ Manager    │ │ Manager   │ │ Manager          │
            │   Camera       │ │ threshold, lookup│ │ (simulated)│ │ audit log │ │ build_alert()    │
            └────────────────┘ └──────────────────┘ └────────────┘ └───────────┘ └──────────────────┘
                                       │ 3                                │              │
                                       ▼                                  ▼              ▼
                               ┌───────────────┐                  ┌──────────────────────────────┐
                               │ DriverManager │ ───────────────▶ │  Database (SQLite, data/*.db) │
                               └───────────────┘                  └──────────────────────────────┘
```

**Flow of one access attempt**

1. **Capture**: the camera returns a `CameraFrame` (identity + confidence).
2. **Identify**: the frame is validated, the confidence is checked against the threshold,
   and the identity is looked up.
3. **Decide**: the result is *not enrolled / low confidence* → `UNKNOWN_DRIVER`,
   *enrolled but not authorized* → `ACCESS_DENIED`, *enrolled and authorized* → `ACCESS_GRANTED`.
   A failure in steps 1–3 maps to `CAMERA_ERROR`, `INVALID_INPUT` or `SYSTEM_ERROR` (fail-safe).
4. **Apply profile** (granted only, simulated).
5. **Record** the security event.
6. **Notify** the owner, escalating to CRITICAL on repeated unauthorized attempts.

**Design decisions you can discuss**

* **Dependency injection.** The controller receives its camera, identifier, managers and
  even its clock. Every one of them can be replaced by a mock, so error paths can be tested
  without hardware and without `sleep()`.
* **Decision first, side effects second.** A failure *after* the decision (event log full,
  notification service down, invalid stored profile) never changes the decision. It is
  reported in `AccessResult.warnings` and logged.
* **The camera is untrusted.** NaN or out-of-range confidence, malformed identities and
  wrong types are rejected as `INVALID_INPUT`. This holds even if the raw data "mentions"
  an authorized driver.
* **Pure policy functions.** `build_alert()` and `_decision_from()` contain no I/O, so the
  rules are trivial to unit-test.
* **One exception hierarchy** (`exceptions.py`). Expected failures (`CameraError`,
  `DatabaseError`, …) are distinguished from programming bugs.
* **Composition root** (`system.py`). The CLI, the dashboard and the tests all wire the
  system the same way.
* **Unauthorized vs. unknown.** *Unauthorized* = enrolled but not permitted (e.g. revoked
  permission). *Unknown* = not enrolled, no match, or a match that is not confident enough.

### CAN bus interface (Phase 2)

```
 Body ECU (tester)                      AutoGuard ECU (AccessCanGateway)
 ─────────────────                      ────────────────────────────────
 AG_AccessRequest 0x3A1  ── CAN bus ──▶ 1. check ID, frame type, length
   RequestType = ACCESS_CHECK           2. check CRC-8 (corruption, masquerade)
   AliveCounter, Checksum               3. check alive counter (replay, lost frames)
                                        4. controller.request_access()
 AG_AccessStatus  0x3A0  ◀── CAN bus ── 5. publish decision
   AccessStatus, VehicleUnlock, AlertLevel, ProfileValid,
   SeatPosition, MirrorAngle, ClimateTemperature, AliveCounter, Checksum
```

| Byte | AG_AccessStatus content |
|---|---|
| 0 | Checksum: CRC-8 SAE J1850 over the frame ID (2 bytes) + bytes 1..7 |
| 1 | AliveCounter (bits 0–3), AccessStatus (bits 4–7) |
| 2 | VehicleUnlock (bit 0), AlertLevel (bits 1–2), ProfileValid (bit 3) |
| 3 | SeatPosition (0–100 %) |
| 4 | MirrorAngle (signed, −30…30°) |
| 5 | ClimateTemperature (0.5 °C per bit) |
| 6–7 | reserved |

Design choices:

* **Invalid frames are dropped, not answered.** Invalid frames are counted in
  `GatewayStatistics`. This matches common automotive practice: a receiver must never act on
  untrusted data.
* **The checksum includes the frame ID.** A valid payload sent under the wrong identifier
  (masquerading) is detected.
* **Alive counter.** `REPEATED` (same counter again, e.g. a replay attack) stays rejected.
  After `WRONG_SEQUENCE` (too many lost frames) the monitor re-synchronises, so the next
  correct frame is accepted again.
* **Consistency check.** The decoder rejects a frame whose `VehicleUnlock` bit contradicts its
  `AccessStatus`, even if the checksum is valid.
* **The codec is pure** (bytes in, objects out). It is unit-tested without any bus. The gateway
  works with any `python-can` bus object.

### Project structure

```
autoguard-automotive-test-automation/
├── src/autoguard/
│   ├── models.py               # dataclasses & enums (AccessStatus, Driver, CameraFrame, …)
│   ├── exceptions.py           # exception hierarchy
│   ├── config.py               # JSON config loading + validation
│   ├── database.py             # SQLite repository (only module with SQL)
│   ├── driver_manager.py       # driver CRUD + input validation
│   ├── profile_manager.py      # simulated seat/mirror/climate settings
│   ├── camera.py               # Camera interface (ABC)
│   ├── camera_simulator.py     # SimulatedCamera + scenarios
│   ├── identifier.py           # frame validation, confidence threshold, lookup
│   ├── event_manager.py        # security log, statistics, repeated-attempt counter
│   ├── notification_manager.py # alert policy + in-app notifications
│   ├── vehicle_controller.py   # the access pipeline (fail-safe)
│   ├── system.py               # composition root: build_system()
│   ├── autoguard.dbc           # CAN message definitions (Vector DBC format)
│   ├── can_codec.py            # DBC encode/decode, CRC-8, frame validation
│   └── can_gateway.py          # AutoGuard ECU on the CAN bus, alive-counter monitor
├── src/reqtrace/               # test tooling: requirements traceability pytest plugin
│   ├── spec.py                 # reads docs/requirements.md
│   ├── report.py               # requirement status, HTML/JSON report
│   └── plugin.py               # pytest hooks: links, results, checks
├── docs/
│   ├── requirements.md         # requirements specification (34 requirements)
│   └── test_plan.md            # test plan
├── app/dashboard.py            # Streamlit dashboard
├── main.py                     # CLI demo
├── can_demo.py                 # CAN bus demo (virtual bus, ASC trace, fault injection)
├── tests/                      # 413 automated tests (see section 7)
├── config/default_config.json
├── data/                       # databases and traces created at runtime (git-ignored)
├── reports/                    # generated test & coverage reports (git-ignored)
├── .github/workflows/test.yml  # CI workflow (GitHub Actions)
├── pyproject.toml              # package metadata + coverage settings
├── pytest.ini                  # pytest options, markers, report generation
└── requirements.txt
```

`camera_webcam.py` and `face_detector.py` from the original plan were **deliberately not
created**. They belong to a later phase (see *Planned*), and an untested placeholder would
suggest a feature that does not exist. A real webcam would be added as a new subclass of `Camera`; the controller
would not need to change.

---

## 4. Technologies

Python 3.11+ (developed on 3.13) · SQLite (`sqlite3`, standard library) · Pytest ·
pytest-cov / coverage.py · pytest-html · `unittest.mock` · `pytester` (testing a pytest plugin) ·
Streamlit (+ its `AppTest` harness) ·
**python-can** (virtual CAN bus, ASC logging) · **cantools** (DBC files) · GitHub Actions.

The access-control core uses **only the Python standard library**. The CAN modules
(`can_codec.py`, `can_gateway.py`) additionally need `python-can` and `cantools`.

---

## 5. Installation

Requirements: Python ≥ 3.11 and Git.

**1. Get the code**

```bash
git clone https://github.com/hadirlakhal/autoguard-automotive-test-automation.git
cd autoguard-automotive-test-automation
```

(Or use **Code → Download ZIP** on GitHub, unzip it, and open a terminal in the unzipped
folder. That folder is usually named `autoguard-automotive-test-automation-main`.)

**2. Create a virtual environment and install the dependencies**

Run these commands inside the project folder.

*Windows (PowerShell)*

```powershell
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

If PowerShell reports that running scripts is disabled, run
`Set-ExecutionPolicy -Scope Process Bypass` first. This applies only to the current window.

*Linux / macOS*

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
```

Optional: `pip install -e .` installs `autoguard` as an editable package. It is not required,
because `pytest.ini`, `main.py` and the dashboard add `src/` to the import path themselves.

---

## 6. Running the application

**CLI demo**: runs 8 scripted scenarios through the full pipeline:

```bash
python main.py                    # fresh demo database in data/autoguard_demo.db
python main.py --keep             # keep previous attempts (watch the counters grow)
python main.py --config config/default_config.json --db data/other.db
```

**CAN bus demo**: runs the same 8 scenarios over a virtual CAN bus, then injects a corrupted
frame and a replayed frame:

```bash
python can_demo.py                # trace written to data/can_trace.asc
```

Example output (shortened):

```
1. Owner sits in the driver seat
   TX 0x3A1 AG_AccessRequest  8D 10 00 00 00 00 00 00
   RX 0x3A0 AG_AccessStatus   88 00 09 28 FC 2A 00 00  -> ACCESS_GRANTED, UNLOCKED, alert=NONE, seat=40%, mirror=-4deg, climate=21.0C
2. Registered but unauthorized driver
   TX 0x3A1 AG_AccessRequest  D0 11 00 00 00 00 00 00
   RX 0x3A0 AG_AccessStatus   B0 11 04 00 00 00 00 00  -> ACCESS_DENIED, LOCKED, alert=WARNING
...
A. Corrupted frame (one bit flipped during transmission)
   -- no AG_AccessStatus (rejected: checksum mismatch: received 0x5F, expected 0xE6)
B. Replay attack (last valid request sent again)
   -- no AG_AccessStatus (rejected: alive counter 7: REPEATED)
```

The trace file uses the ASC format of Vector tools. Opening it in CANalyzer/CANoe together
with `autoguard.dbc` should show the decoded signals, but this has **not been verified**,
because no Vector license was available.

**Dashboard**

```bash
streamlit run app/dashboard.py
```

Then open http://localhost:8501. The dashboard is a dark, cockpit-style security console:

* **Status bar**: vehicle locked/unlocked, camera state, unread alerts (a CRITICAL alert
  pulses), number of drivers and camera frames.
* **Cockpit**: a top view of the (simulated) car. The doors light up when unlocked, the
  camera beam takes the colour of the decision, and the driver seat, mirror and cabin
  climate follow the applied profile. Next to it: the decision (green = granted,
  red = denied, orange = technical fault) and instrument gauges for seat, mirror and climate.
* **Pipeline**: the six steps of the attempt (Capture → Identify → Decide → Log → Notify →
  CAN) light up one after another, so you can see where an attempt stopped and why.
* **CAN bus panel**: the `AG_AccessStatus` frame travels from the AutoGuard ECU to the Body
  ECU; below, the 8 bytes are labelled and colour-grouped (checksum, decision, profile),
  with all decoded signals one click away.
* **Tabs**: security alerts (severity stripe, *Mark read*, *Mark all as read*), access
  history (with a colour timeline of recent attempts) and driver management.

Every status has an icon and a text label as well as a colour. Animations play once per new
attempt and are switched off when the operating system asks for reduced motion. Data shown
in the page (names, messages) is HTML-escaped.

Suggested demo:

1. Click **Load demo drivers** in the sidebar (Owner, Partner, and Teen, who is not authorized).
2. Scenario *Registered person in driver seat* → `OWNER-01` → **Simulate access attempt** → access granted, vehicle unlocked, profile applied.
3. Select `TEEN-03` → denied, a WARNING alert appears.
4. Simulate twice more with an unauthorized or unknown person → a **CRITICAL** "Repeated unauthorized access attempts" alert.
5. Choose *Camera disconnected* → `CAMERA_ERROR`, access blocked.
6. In the **Drivers** tab, revoke or restore authorization, or register a new driver.
7. Watch the **CAN output** card: the bytes change with every attempt (unlock bit, alert level, counter, CRC).

Set `AUTOGUARD_DB=<path>` to point the dashboard at a different database file.

---

## 7. Automated tests

```bash
python -m pytest                                # all tests + coverage + HTML report + JUnit XML
python -m pytest -m integration --no-cov        # only end-to-end pipeline tests
python -m pytest -m negative --no-cov           # only error-handling / edge-case tests
python -m pytest -m can --no-cov                # only CAN bus tests
python -m pytest -m "not dashboard" --no-cov    # skip the (slower) Streamlit UI tests
python -m pytest tests/test_vehicle_controller.py -v --no-cov
```

Use `--no-cov` when running only part of the suite. The 90 % coverage threshold is
measured over the whole package, so a subset of the tests always "fails" it even when every
selected test passes. Coverage is only meaningful for the full run.

### Requirements traceability

The requirements are in [docs/requirements.md](docs/requirements.md) and the test strategy
in [docs/test_plan.md](docs/test_plan.md). Each test states which requirement it verifies:

```python
@pytest.mark.requirement("REQ-SAF-01")   # camera unavailable -> CAMERA_ERROR, vehicle locked
def test_camera_failures(...):
```

After every run, `reports/traceability.html` shows each requirement with its linked tests and
a status: **PASSED**, **FAILED**, **INCOMPLETE** (some linked tests skipped or not selected)
or **NOT COVERED** (no test). The terminal prints a short summary:

```
------------------------- requirements traceability -------------------------
34 requirements: 34 passed, 0 failed, 0 incomplete, 0 not covered
report: reports/traceability.html
```

The HTML report is a single self-contained file (no internet needed). It shows an overall
verdict, the share of verified requirements, results per area, and a searchable, filterable
table. Failed requirements open automatically with the failing test listed first. Every
status has an icon and a label as well as a colour, so the report also works for
colour-blind readers and in print. It supports light and dark mode and small screens.

A full run **fails** if any requirement is NOT COVERED, even when every test passes, and a
typo in a requirement ID stops the run. A new requirement without a test is therefore
caught by CI. Current result: all 34 requirements PASSED; 3 of 413 tests (low-level
database helpers) are not linked to a requirement.

### Test suite overview (413 tests, all passing)

| File | Focus | Techniques |
|---|---|---|
| `test_driver_manager.py` | register / update / remove, input validation | parametrized invalid inputs |
| `test_camera_simulator.py` | all camera scenarios, frame validation, confidence boundary (0.79 / 0.80 / 0.81) | boundary-value analysis |
| `test_event_manager.py` | event log, statistics, repeated-attempt counter, time window | `FakeClock` (no `sleep`) |
| `test_notification_manager.py` | alert policy per status, escalation threshold, storage failure | pure-function tests, `MagicMock(spec=…)` |
| `test_profile_and_config.py` | profile ranges, corrupted / invalid configuration | parametrization |
| `test_database.py` | persistence, rollback, DB unavailable / corrupted / not initialised | `monkeypatch`, `tmp_path` |
| `test_vehicle_controller.py` | every decision rule, fail-safe on every failure, warnings, call order | full mocking, `side_effect`, `attach_mock` |
| `test_integration.py` | **camera → identification → decision → result → event → notification** with real components | end-to-end, persistence checks, restart |
| `test_edge_cases.py` | empty DB, junk camera output, DB lost at runtime, notification failure, unexpected exceptions, 25 repeated attempts, corrupted DB records | fault injection with `patch.object` |
| `test_main.py` | CLI demo end-to-end, exit codes | `capsys` |
| `test_dashboard.py` | console renders, simulates attempts, lock state, CRITICAL alert and *mark all read*, forms, CAN frame view, HTML escaping of driver data | Streamlit `AppTest` (headless) |
| `test_can_codec.py` | CRC reference value, DBC consistency, round trip for every status, pinned byte layout, **every single-bit flip detected (64 cases)**, forged frames | boundary values, fault injection |
| `test_can_gateway.py` | alive-counter sequences (wrap, replay, lost frames, resync), rejected frames never trigger an access check, bus-off handling | virtual bus, mocked controller |
| `test_can_integration.py` | request → real system → response on the bus, audit log matches bus answer, CRITICAL escalation on the bus, replay protection, **response time of a threaded ECU**, ASC trace | `BodyEcuTester` node (like a CANoe test module) |
| `test_can_demo.py` | CAN demo end-to-end, trace content | `can.ASCReader` |
| `test_reqtrace.py` | the traceability tool: spec parsing, status rules, HTML escaping, and the plugin on small sample projects (failures in setup/call/teardown, skipped and deselected tests, typos, missing files) | `pytester` |

Markers (`pytest.ini`): `unit`, `integration`, `negative`, `dashboard`, `can`, plus
`requirement(...)` for traceability.
Counts per marker (one test can carry several markers): unit 349 · negative 130 · can 134 ·
integration 34 · dashboard 11.

**Test engineering practices used**

* **Isolation**: each test gets its own SQLite file in `tmp_path`; no shared state.
* **Determinism**: an injected `FakeClock` controls time. No real camera, no network, no sleeps.
* **Fixtures** (`tests/conftest.py`): layered fixtures from `database` to a fully `enrolled_system`.
* **Mocking**: `MagicMock(spec=…)` keeps mocks in sync with real interfaces. The tests verify
  interactions (e.g. "no notification on a granted access", pipeline call order), not only
  return values.
* **Diagnosable failures**: descriptive test names, parametrize `ids`, a `match=` on every
  expected exception, and `filterwarnings = error` so that warnings are not silently ignored.
* **Bus-level testing.** CAN tests talk to the system only through the bus, like a CANoe test
  module talks to an ECU. Each test uses its own virtual channel, so there is no crosstalk.
* **Stability.** The threaded and timing-based CAN tests were run 15 times in a row without a
  failure. The response-time limit is deliberately generous so that it also holds on slower
  CI machines.
* **Tests found real bugs during development.** For example, the dashboard test
  `test_simulate_authorized_access` revealed that choosing a driver in the sidebar did not
  set the identity passed to the camera.

---

## 8. Test reports and coverage

Every `python -m pytest` run writes:

| Report | Path |
|---|---|
| Requirements traceability (HTML + JSON) | `reports/traceability.html`, `reports/traceability.json` |
| HTML test report (self-contained) | `reports/test_report.html` |
| HTML coverage report | `reports/coverage/index.html` |
| Coverage XML (Cobertura, for CI tools) | `reports/coverage.xml` |
| JUnit XML (for CI tools / Jenkins / GitLab) | `reports/junit.xml` |
| Coverage summary with missing lines | terminal |

**Current result:** 413 passed, all 34 requirements PASSED, **100 % statement and branch
coverage** of `src/autoguard` and `src/reqtrace`.
The build fails if coverage drops below 90 % (`fail_under` in `pyproject.toml`).

Notes on what the coverage number means:

* Two defensive branches are excluded with `# pragma: no cover`, each with a comment
  explaining why: a concurrent-deletion race in `update_driver`, and an unreachable
  `None` check in the controller.
* `main.py`, `can_demo.py` and `app/dashboard.py` are not part of the measured package. They
  are verified by the CLI, CAN demo and dashboard smoke tests instead.
* Most tests exist because of a requirement or a failure mode, not to raise the percentage.
  100 % coverage does not mean bug-free.

---

## 9. CI/CD (GitHub Actions)

`.github/workflows/test.yml` runs automatically on GitHub Actions (see the badge at the top
and the **Actions** tab). It needs no secrets. On every run it will:

1. run on every push to `main`, on every pull request, and on manual dispatch;
2. test on **Python 3.11, 3.12 and 3.13** (matrix);
3. install `requirements.txt` (with pip caching);
4. run `python -m pytest`, which **fails the job on any failing test, any requirement
   without a test, or coverage < 90 %**;
5. run the CLI demo and the CAN demo as smoke tests;
6. upload `reports/` (traceability report, HTML test report, coverage, JUnit XML, CAN trace)
   as a build artifact, also when tests fail.

---

## 10. Current limitations

* **No real computer vision.** Identities come from the simulator; there is no webcam
  capture, face detection, recognition or anti-spoofing.
* **CAN on a virtual bus only.** The CAN interface runs on python-can's in-process virtual
  bus. It has not been tested with real CAN hardware, with a real ECU, or with Vector tools.
  The E2E protection is a simplified version inspired by AUTOSAR E2E. It is not a certified
  implementation of an AUTOSAR profile, and it offers no cryptographic security (no SecOC).
* **Vehicle settings are simulated.**
* **Single-vehicle, single-user setup.** There is no authentication for the dashboard
  itself, and the database is not encrypted.
* **Notifications are in-app only.** There are no push, SMS or e-mail notifications.
* An authorized owner can still unlock the vehicle during a CRITICAL alert. This is
  deliberate, because there is no lockout feature yet.

---

## 11. Future improvements

* **Webcam + face detection** as a `WebcamCamera(Camera)` implementation (e.g. OpenCV),
  tested with recorded image fixtures and mocks for the device.
* **Recognition with enrolment images**, liveness detection, and confidence calibration.
* **Configurable lockout** after repeated unauthorized attempts, with an owner override.
* **Encrypted storage** and authentication for the dashboard.
* **Automotive tool chain (planned, not implemented):**
  * load `autoguard.dbc` into **Vector CANoe** and port the bus-level tests to CANoe test
    modules; measure the signals with **CANape**;
  * run the gateway on real CAN hardware (python-can supports Vector, PCAN and SocketCAN
    interfaces) instead of the virtual bus;
  * model-based / time-based test cases with **TPT**;
  * run the same test scenarios on a **HiL** bench against a real ECU, reusing the
    scenario definitions from the simulator.
* **Message authentication** (AUTOSAR SecOC-style MAC) against attackers who can compute
  a valid CRC.
* Property-based testing (Hypothesis) for frame validation, and mutation testing (mutmut)
  to measure how good the tests are beyond coverage.
