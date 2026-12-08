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
| **A – Authentication system** | Driver management, simulated camera, identification, fail-safe access controller, security event log, owner notifications, simulated driver profiles, Streamlit dashboard, CLI demo |
| **B – Test framework** | 225 automated tests (unit, integration, negative/edge cases, dashboard UI), mocking, fixtures, parametrization, HTML test report, coverage report, JUnit XML, CI workflow |

> **Honesty note:** AutoGuard does **not** perform facial recognition or any image processing.
> The camera simulator directly reports an identity *as if* a recognition algorithm had
> produced it. Vehicle settings (seat, mirror, climate) are simulated as well; no real vehicle
> hardware is controlled.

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
| Streamlit dashboard | `app/dashboard.py` |
| CLI demo running all scenarios end to end | `main.py` |
| Automated test suite, HTML report, coverage report, JUnit XML | `tests/`, `pytest.ini` |
| GitHub Actions CI on Python 3.11 / 3.12 / 3.13 | `.github/workflows/test.yml` |

### Planned (Phase 2 – not implemented)

* Real webcam capture behind the existing `Camera` interface
* Face detection and, possibly, facial recognition (e.g. OpenCV / dedicated models)
* Liveness detection (photo/video spoofing protection) and stronger security
* Push/e-mail notification channels in addition to the in-app alerts
* Automotive integration: CAN communication, and test integration with **Vector CANoe / CANape**,
  model-based testing with **TPT**, and **Hardware-in-the-Loop (HiL)** test benches

None of the Phase 2 items exist in the code today.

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

### Project structure

```
AUTOGUARD/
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
│   └── system.py               # composition root: build_system()
├── app/dashboard.py            # Streamlit dashboard
├── main.py                     # CLI demo
├── tests/                      # 225 automated tests (see section 6)
├── config/default_config.json
├── data/                       # SQLite databases created at runtime (git-ignored)
├── reports/                    # generated test & coverage reports (git-ignored)
├── .github/workflows/test.yml  # CI workflow (GitHub Actions)
├── pyproject.toml              # package metadata + coverage settings
├── pytest.ini                  # pytest options, markers, report generation
└── requirements.txt
```

`camera_webcam.py` and `face_detector.py` from the original plan were **deliberately not
created**. They belong to Phase 2, and an untested placeholder would suggest a feature that
does not exist. A real webcam would be added as a new subclass of `Camera`; the controller
would not need to change.

---

## 4. Technologies

Python 3.11+ (developed on 3.13) · SQLite (`sqlite3`, standard library) · Pytest ·
pytest-cov / coverage.py · pytest-html · `unittest.mock` · Streamlit (+ its `AppTest` harness) ·
GitHub Actions.

The core package `src/autoguard` uses **only the Python standard library**.

---

## 5. Installation

Requirements: Python ≥ 3.11.

**Windows (PowerShell)**

```powershell
cd AUTOGUARD
python -m venv .venv
.\.venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

**Linux / macOS**

```bash
cd AUTOGUARD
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

**Dashboard**

```bash
streamlit run app/dashboard.py
```

Then open http://localhost:8501. Suggested demo:

1. Click **Load demo drivers** in the sidebar (Owner, Partner, and Teen, who is not authorized).
2. Scenario *Registered person in driver seat* → `OWNER-01` → **Simulate access attempt** → access granted, profile applied.
3. Select `TEEN-03` → denied, a WARNING alert appears.
4. Simulate twice more with an unauthorized or unknown person → a **CRITICAL** "Repeated unauthorized access attempts" alert.
5. Choose *Camera disconnected* → `CAMERA_ERROR`, access blocked.
6. In **Driver management**, revoke or restore authorization, or register a new driver.

Set `AUTOGUARD_DB=<path>` to point the dashboard at a different database file.

---

## 7. Automated tests

```bash
python -m pytest                      # all tests + coverage + HTML report + JUnit XML
python -m pytest -m integration       # only end-to-end pipeline tests
python -m pytest -m negative          # only error-handling / edge-case tests
python -m pytest -m "not dashboard"   # skip the (slower) Streamlit UI tests
python -m pytest tests/test_vehicle_controller.py -v
```

### Test suite overview (225 tests, all passing)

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
| `test_dashboard.py` | dashboard renders, simulates attempts, forms, alerts | Streamlit `AppTest` (headless) |

Markers (`pytest.ini`): `unit`, `integration`, `negative`, `dashboard`.

**Test engineering practices used**

* **Isolation**: each test gets its own SQLite file in `tmp_path`; no shared state.
* **Determinism**: an injected `FakeClock` controls time. No real camera, no network, no sleeps.
* **Fixtures** (`tests/conftest.py`): layered fixtures from `database` to a fully `enrolled_system`.
* **Mocking**: `MagicMock(spec=…)` keeps mocks in sync with real interfaces. The tests verify
  interactions (e.g. "no notification on a granted access", pipeline call order), not only
  return values.
* **Diagnosable failures**: descriptive test names, parametrize `ids`, a `match=` on every
  expected exception, and `filterwarnings = error` so that warnings are not silently ignored.
* **Tests found real bugs during development.** For example, the dashboard test
  `test_simulate_authorized_access` revealed that choosing a driver in the sidebar did not
  set the identity passed to the camera.

---

## 8. Test reports and coverage

Every `python -m pytest` run writes:

| Report | Path |
|---|---|
| HTML test report (self-contained) | `reports/test_report.html` |
| HTML coverage report | `reports/coverage/index.html` |
| Coverage XML (Cobertura, for CI tools) | `reports/coverage.xml` |
| JUnit XML (for CI tools / Jenkins / GitLab) | `reports/junit.xml` |
| Coverage summary with missing lines | terminal |

**Current result:** 225 passed, **100 % statement and branch coverage** of `src/autoguard`.
The build fails if coverage drops below 90 % (`fail_under` in `pyproject.toml`).

Notes on what the coverage number means:

* Two defensive branches are excluded with `# pragma: no cover`, each with a comment
  explaining why: a concurrent-deletion race in `update_driver`, and an unreachable
  `None` check in the controller.
* `main.py` and `app/dashboard.py` are not part of the measured package. They are verified by
  the CLI and dashboard smoke tests instead.
* Most tests exist because of a requirement or a failure mode, not to raise the percentage.
  100 % coverage does not mean bug-free.

---

## 9. CI/CD (GitHub Actions)

`.github/workflows/test.yml` runs automatically on GitHub Actions (see the badge at the top
and the **Actions** tab). It needs no secrets. On every run it will:

1. run on every push to `main`, on every pull request, and on manual dispatch;
2. test on **Python 3.11, 3.12 and 3.13** (matrix);
3. install `requirements.txt` (with pip caching);
4. run `python -m pytest`, which **fails the job on any failing test or coverage < 90 %**;
5. run the CLI demo as a smoke test;
6. upload `reports/` (HTML report, coverage, JUnit XML) as a build artifact, also when tests fail.

---

## 10. Current limitations

* **No real computer vision.** Identities come from the simulator; there is no webcam
  capture, face detection, recognition or anti-spoofing.
* **No real vehicle integration.** There is no CAN or other bus communication, and the
  vehicle settings are simulated.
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
  * expose access decisions as CAN signals and test them with **Vector CANoe** (simulation /
    test modules) and **CANape** (measurement);
  * model-based / time-based test cases with **TPT**;
  * run the same test scenarios on a **HiL** bench against a real ECU, reusing the
    scenario definitions from the simulator.
* Property-based testing (Hypothesis) for frame validation, and mutation testing (mutmut)
  to measure how good the tests are beyond coverage.
