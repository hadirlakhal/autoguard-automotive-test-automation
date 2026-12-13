# AutoGuard – Requirements Specification

This document lists what AutoGuard **shall** do. Each requirement has a unique ID.
Automated tests are linked to these IDs with `@pytest.mark.requirement("REQ-...")`.
After each test run, the report `reports/traceability.html` shows which requirements are
proven by passing tests. See the [test plan](test_plan.md) for how this works.

Rules for this file:

* One table row per requirement. The first cell is the ID, the second the requirement.
* IDs have the form `REQ-<AREA>-<number>` and are never reused once deleted.
* A full test run **fails** if a requirement has no linked test.

All requirements describe the **simulated** system. There is no real camera, face
recognition, vehicle or CAN hardware (see the README, section *Current limitations*).

## Driver management

| ID | Requirement |
|----|-------------|
| REQ-DRV-01 | The system shall register a driver with a unique ID, a name, an authorization flag and a vehicle profile, and store all fields. |
| REQ-DRV-02 | Invalid driver data (badly formed ID, empty or too long name, non-boolean authorization, out-of-range profile) shall be rejected with a validation error and shall not be stored. |
| REQ-DRV-03 | Registering a driver ID that already exists shall be rejected. |
| REQ-DRV-04 | A driver's data, including the authorization, shall be updatable, and a driver shall be removable. Changes shall take effect on the next access attempt. |

## Access decisions

| ID | Requirement |
|----|-------------|
| REQ-ACC-01 | An enrolled and authorized driver identified with sufficient confidence shall be granted access (`ACCESS_GRANTED`). |
| REQ-ACC-02 | An enrolled driver without authorization shall be denied (`ACCESS_DENIED`). |
| REQ-ACC-03 | A person who is not enrolled, or whose face cannot be matched, shall be denied as unknown (`UNKNOWN_DRIVER`). |
| REQ-ACC-04 | An identification with a confidence below the configured threshold (default 0.80) shall be treated as unknown (`UNKNOWN_DRIVER`), even for an authorized driver. |

## Fail-safe behaviour

| ID | Requirement |
|----|-------------|
| REQ-SAF-01 | If the camera is unavailable, access shall be denied with `CAMERA_ERROR`. |
| REQ-SAF-02 | Invalid or corrupted camera data (wrong type, invalid confidence, malformed identity) shall be rejected with `INVALID_INPUT`, and access shall be denied. |
| REQ-SAF-03 | Any unexpected internal error during the decision (e.g. database failure) shall deny access with `SYSTEM_ERROR`. An access request shall never raise an exception to the caller. |
| REQ-SAF-04 | A failure after the decision (event log, notification, profile) shall not change the decision. It shall be reported as a warning in the result. |

## Driver profiles (simulated vehicle settings)

| ID | Requirement |
|----|-------------|
| REQ-PRF-01 | On granted access, the driver's profile (seat, mirror, climate) shall be applied. On denial, no driver profile shall remain applied. |
| REQ-PRF-02 | Profile values outside the allowed ranges (seat 0–100 %, mirror −30…30°, climate 16–30 °C) shall be rejected. |

## Security event log

| ID | Requirement |
|----|-------------|
| REQ-LOG-01 | Every access attempt, granted or not, shall be recorded with timestamp, identity (if any), result and reason. |
| REQ-LOG-02 | The event history (newest first) and statistics per result shall be available. |

## Owner notifications

| ID | Requirement |
|----|-------------|
| REQ-NOT-01 | Every denied or failed access attempt shall notify the owner with a WARNING. A granted access shall not create a notification. |
| REQ-NOT-02 | Three or more unauthorized or unknown attempts within 5 minutes shall escalate the notification to CRITICAL. |
| REQ-NOT-03 | Notifications shall be stored as unread and can be marked as read. |

## Configuration

| ID | Requirement |
|----|-------------|
| REQ-CFG-01 | A missing, corrupted or invalid configuration file shall prevent the system from starting, with a clear error. |
| REQ-CFG-02 | The confidence threshold and the repeated-attempt limit and window shall be configurable, with documented defaults. |

## Persistence

| ID | Requirement |
|----|-------------|
| REQ-PER-01 | Drivers, events and notifications shall be stored persistently and survive a restart. |
| REQ-PER-02 | Storage failures (database unavailable, not a database, write error) shall be reported as a database error, without partial writes. |

## CAN bus interface (simulated, virtual bus)

| ID | Requirement |
|----|-------------|
| REQ-CAN-01 | On each valid `AG_AccessRequest` (0x3A1), the decision shall be published as `AG_AccessStatus` (0x3A0), encoded as defined in `autoguard.dbc`. |
| REQ-CAN-02 | Every frame shall carry a CRC-8 SAE J1850 checksum over the frame ID and data. Frames with a wrong checksum, wrong length or invalid content shall be rejected. |
| REQ-CAN-03 | Every frame shall carry a 4-bit alive counter. A repeated (replayed) counter shall be rejected. |
| REQ-CAN-04 | A rejected frame shall not trigger an access check and shall not be answered. Other bus traffic shall be ignored, and bus errors shall not stop the gateway. |
| REQ-CAN-05 | The gateway shall answer a valid request within 500 ms (measured on the virtual bus). |
| REQ-CAN-06 | CAN bus traffic shall be recordable as an ASC trace file. |

## User interfaces

| ID | Requirement |
|----|-------------|
| REQ-UI-01 | The dashboard shall let the user simulate an access attempt and shall show the result, the owner alerts and the CAN frame. |
| REQ-UI-02 | The dashboard shall let the user register, edit and remove drivers, and load demo drivers. |
| REQ-UI-03 | The CLI demo and the CAN demo shall run all scenarios end to end and exit with an error code on invalid configuration. |

## Test infrastructure

| ID | Requirement |
|----|-------------|
| REQ-SIM-01 | The camera simulator shall provide the scenarios known person, unknown person, low confidence, disconnected and corrupted data, so that every decision path can be tested without hardware. |
| REQ-TRC-01 | Every test run shall report, per requirement, whether its linked tests passed. A full run shall fail if a requirement has no linked test, and a link to an unknown requirement shall stop the run. |
