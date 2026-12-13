# AutoGuard – Test Plan

| | |
|---|---|
| **System under test** | AutoGuard 0.2.0: simulated driver authentication with a simulated CAN bus interface |
| **Requirements** | [requirements.md](requirements.md) (34 requirements) |
| **Test code** | `tests/` (pytest) |
| **Results** | Generated on every run in `reports/`; on GitHub as an artifact of each CI run |

## 1. Objective

Show, with automated and repeatable tests, that every requirement in
[requirements.md](requirements.md) is met, with special focus on the **fail-safe rule**:
an error must never unlock the vehicle.

## 2. Scope

**In scope**

* All functions of the `autoguard` package: driver management, identification, access
  decisions, fail-safe behaviour, profiles, event log, notifications, configuration,
  persistence, CAN codec and gateway.
* The user interfaces: Streamlit dashboard, CLI demo and CAN demo.
* The test tooling itself (requirements traceability, `src/reqtrace`).

**Out of scope** (not part of the project, see the README *Current limitations*)

* Real camera, face detection or face recognition.
* Real CAN hardware, real ECUs, Vector CANoe / CANape, HiL test benches.
* Performance on target hardware, load tests, security penetration tests.

## 3. Test levels

| Level | What is tested | How | Marker |
|---|---|---|---|
| Unit | One module at a time; collaborators replaced by mocks | `MagicMock(spec=…)`, `FakeClock`, pure functions | `unit` |
| Integration | Camera → identification → decision → event log → notification, with real components and a real SQLite file | `enrolled_system` fixture | `integration` |
| Bus level | The system as an ECU, tested only through CAN frames on a virtual bus | `BodyEcuTester` (python-can) | `can` |
| UI smoke | Dashboard and demos run and show the expected results | Streamlit `AppTest`, `capsys` | `dashboard` |

Negative tests (invalid input, failures, attacks) are marked `negative` at every level.

## 4. Test design techniques

| Technique | Example |
|---|---|
| Equivalence classes | valid / invalid driver IDs, names and profiles |
| Boundary values | confidence 0.79 / 0.80 / 0.81; profile range limits; alive counter 0 / 15 / wrap-around |
| Decision table | every combination of enrolled / authorized / confidence → expected `AccessStatus` |
| Fault injection | camera unplugged, corrupted data, database lost at runtime, notification service down, every single-bit flip in a CAN frame, replayed frames |
| State and time | repeated attempts inside and outside the 5-minute window, using a fake clock (no `sleep`) |
| End-to-end scenarios | the 8 demo scenarios, run through the CLI, the CAN bus and the dashboard |

## 5. Test environment

* Python 3.11, 3.12 and 3.13 (locally developed on 3.13, Windows; CI on Ubuntu).
* No hardware, no network. Each test uses its own temporary database and its own virtual
  CAN channel, so tests are independent and can run in any order.
* Warnings are treated as errors (`filterwarnings = error`).

## 6. Requirements traceability

Every test states which requirement it verifies:

```python
@pytest.mark.requirement("REQ-SAF-01")
def test_camera_failures(...):
```

On every run, the `reqtrace` plugin (`src/reqtrace`) combines the requirements file, these
links and the test results into `reports/traceability.html` (and `.json`):

| Status | Meaning |
|---|---|
| PASSED | every linked test ran and passed |
| FAILED | at least one linked test failed |
| INCOMPLETE | nothing failed, but some linked tests were skipped or not selected |
| NOT COVERED | no test is linked to the requirement |

Automatic checks:

* A link to an unknown requirement ID (e.g. a typo) stops the run.
* A **full run fails if any requirement is NOT COVERED**, even when all tests pass.
* A test can verify several requirements, and a requirement is usually verified by several
  tests. If one of them fails, the requirement is FAILED (conservative rule).

## 7. Entry and exit criteria

**Entry:** the code installs with `pip install -r requirements.txt` and the requirements
file is valid.

**Exit (release) criteria**, all checked automatically by `python -m pytest` and in CI:

1. All tests pass on Python 3.11, 3.12 and 3.13.
2. All requirements are PASSED in the traceability report (none FAILED or NOT COVERED).
3. Statement and branch coverage ≥ 90 % (currently 100 %).
4. The CLI demo and the CAN demo run without error.

## 8. Deliverables

| Report | Path |
|---|---|
| Requirements traceability | `reports/traceability.html`, `reports/traceability.json` |
| Test results | `reports/test_report.html`, `reports/junit.xml` |
| Code coverage | `reports/coverage/index.html`, `reports/coverage.xml` |
| CAN bus trace (CI only) | `reports/can_trace.asc` |

## 9. Risks and limitations

* Everything runs against simulations. Passing tests show that the **logic** is correct,
  not that it works with a real camera, real CAN hardware or real timing.
* The CAN response-time requirement (REQ-CAN-05) is measured on a virtual bus with a
  generous limit. It says nothing about timing on a real ECU.
* Coverage and traceability show that requirements are *tested*, not that the tests are
  *good*. Mutation testing would be the next step (see README, *Future improvements*).
