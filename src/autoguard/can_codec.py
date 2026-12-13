"""CAN frame encoding and decoding for AutoGuard.

The message layout is defined in ``autoguard.dbc`` (Vector DBC format) and
encoded with ``cantools``. On top of the DBC layout, every frame carries an
end-to-end (E2E) protection similar in spirit to AUTOSAR E2E profiles:

* **Checksum** (byte 0): CRC-8 SAE J1850 over the frame identifier and
  data bytes 1..7. Detects corrupted frames and frames sent with the
  wrong identifier.
* **AliveCounter** (byte 1, low nibble): incremented by the sender for each
  frame. Checked by the receiver (see ``can_gateway.AliveCounterMonitor``)
  to detect repeated (replayed) or lost frames.

This module is pure: it only converts between Python objects and ``bytes``
and has no dependency on a CAN bus.
"""

from __future__ import annotations

from dataclasses import dataclass
from importlib.resources import files
from typing import Any

import cantools
from cantools.database.can import Database as DbcDatabase

from autoguard.exceptions import CanFrameError
from autoguard.models import AccessResult, AccessStatus, Severity

STATUS_FRAME_ID = 0x3A0  # AG_AccessStatus, AutoGuard -> Body ECU
REQUEST_FRAME_ID = 0x3A1  # AG_AccessRequest, Body ECU -> AutoGuard
FRAME_LENGTH = 8
REQUEST_ACCESS_CHECK = 1

STATUS_CODES: dict[AccessStatus, int] = {
    AccessStatus.ACCESS_GRANTED: 0,
    AccessStatus.ACCESS_DENIED: 1,
    AccessStatus.UNKNOWN_DRIVER: 2,
    AccessStatus.CAMERA_ERROR: 3,
    AccessStatus.INVALID_INPUT: 4,
    AccessStatus.SYSTEM_ERROR: 5,
}
ALERT_CODES: dict[Severity | None, int] = {
    None: 0,
    Severity.INFO: 1,
    Severity.WARNING: 2,
    Severity.CRITICAL: 3,
}
_STATUS_BY_CODE = {code: status for status, code in STATUS_CODES.items()}
_ALERT_BY_CODE = {code: severity for severity, code in ALERT_CODES.items()}


def crc8_sae_j1850(data: bytes) -> int:
    """Compute CRC-8 SAE J1850 (poly 0x1D, init 0xFF, final XOR 0xFF).

    This is the CRC used by AUTOSAR E2E Profile 1/2. Check value:
    ``crc8_sae_j1850(b"123456789") == 0x4B``.
    """
    crc = 0xFF
    for byte in data:
        crc ^= byte
        for _ in range(8):
            crc = ((crc << 1) ^ 0x1D) & 0xFF if crc & 0x80 else (crc << 1) & 0xFF
    return crc ^ 0xFF


def frame_checksum(frame_id: int, data: bytes) -> int:
    """Checksum for byte 0: CRC over the 2-byte identifier and bytes 1..7."""
    return crc8_sae_j1850(frame_id.to_bytes(2, "little") + bytes(data[1:]))


@dataclass(frozen=True)
class StatusFrame:
    """Decoded content of an ``AG_AccessStatus`` frame."""

    status: AccessStatus
    vehicle_unlock: bool
    alert_level: Severity | None
    profile_valid: bool
    seat_position: int
    mirror_angle: int
    climate_temperature_c: float
    alive_counter: int


@dataclass(frozen=True)
class RequestFrame:
    """Decoded content of an ``AG_AccessRequest`` frame."""

    request_type: int
    alive_counter: int


class AccessCanCodec:
    """Encodes and decodes AutoGuard CAN frames using the DBC definition.

    Args:
        dbc_text: DBC file content. Defaults to the packaged ``autoguard.dbc``.
    """

    def __init__(self, dbc_text: str | None = None) -> None:
        if dbc_text is None:
            dbc_text = files("autoguard").joinpath("autoguard.dbc").read_text(encoding="utf-8")
        self.database: DbcDatabase = cantools.database.load_string(dbc_text, "dbc")  # type: ignore[assignment]
        self._status_msg = self.database.get_message_by_frame_id(STATUS_FRAME_ID)
        self._request_msg = self.database.get_message_by_frame_id(REQUEST_FRAME_ID)

    # ------------------------------------------------------------ helpers
    @staticmethod
    def _check_counter(alive_counter: int) -> None:
        if not 0 <= alive_counter <= 15:
            raise ValueError(f"alive counter must be 0..15, got {alive_counter}")

    @staticmethod
    def _seal(frame_id: int, payload: bytes) -> bytes:
        """Write the checksum into byte 0 of an encoded payload."""
        data = bytearray(payload)
        data[0] = frame_checksum(frame_id, data)
        return bytes(data)

    @staticmethod
    def _verify(frame_id: int, data: bytes) -> None:
        if len(data) != FRAME_LENGTH:
            raise CanFrameError(f"expected {FRAME_LENGTH} data bytes, got {len(data)}")
        expected = frame_checksum(frame_id, data)
        if data[0] != expected:
            raise CanFrameError(
                f"checksum mismatch: received 0x{data[0]:02X}, expected 0x{expected:02X}"
            )

    # ------------------------------------------------------------ status
    def encode_status(self, result: AccessResult, alive_counter: int) -> bytes:
        """Encode an access decision as an ``AG_AccessStatus`` payload."""
        self._check_counter(alive_counter)
        settings = result.applied_settings
        signals: dict[str, Any] = {
            "Checksum": 0,
            "AliveCounter": alive_counter,
            "AccessStatus": STATUS_CODES[result.status],
            "VehicleUnlock": int(result.access_granted),
            "AlertLevel": ALERT_CODES[result.alert_severity],
            "ProfileValid": int(settings is not None),
            "SeatPosition": settings.seat_position if settings else 0,
            "MirrorAngle": settings.mirror_angle if settings else 0,
            "ClimateTemperature": settings.climate_temperature_c if settings else 0,
        }
        payload = self._status_msg.encode(signals, strict=True)
        return self._seal(STATUS_FRAME_ID, payload)

    def decode_status(self, data: bytes) -> StatusFrame:
        """Validate and decode an ``AG_AccessStatus`` payload.

        Raises:
            CanFrameError: Wrong length, checksum mismatch, unknown status or
                alert code, or an unlock bit inconsistent with the status.
        """
        self._verify(STATUS_FRAME_ID, data)
        raw = self._status_msg.decode(data, decode_choices=False)
        status = _STATUS_BY_CODE.get(int(raw["AccessStatus"]))
        if status is None:
            raise CanFrameError(f"unknown AccessStatus code {raw['AccessStatus']}")
        alert_code = int(raw["AlertLevel"])
        unlock = bool(raw["VehicleUnlock"])
        if unlock != status.is_granted:
            raise CanFrameError(f"VehicleUnlock={int(unlock)} is inconsistent with {status.value}")
        return StatusFrame(
            status=status,
            vehicle_unlock=unlock,
            alert_level=_ALERT_BY_CODE[alert_code],
            profile_valid=bool(raw["ProfileValid"]),
            seat_position=int(raw["SeatPosition"]),
            mirror_angle=int(raw["MirrorAngle"]),
            climate_temperature_c=float(raw["ClimateTemperature"]),
            alive_counter=int(raw["AliveCounter"]),
        )

    # ------------------------------------------------------------ request
    def encode_request(self, alive_counter: int, request_type: int = REQUEST_ACCESS_CHECK) -> bytes:
        """Encode an ``AG_AccessRequest`` payload (used by the Body ECU / tests)."""
        self._check_counter(alive_counter)
        payload = self._request_msg.encode(
            {"Checksum": 0, "AliveCounter": alive_counter, "RequestType": request_type},
            strict=True,
        )
        return self._seal(REQUEST_FRAME_ID, payload)

    def decode_request(self, data: bytes) -> RequestFrame:
        """Validate and decode an ``AG_AccessRequest`` payload.

        Raises:
            CanFrameError: Wrong length, checksum mismatch or unsupported
                request type.
        """
        self._verify(REQUEST_FRAME_ID, data)
        raw = self._request_msg.decode(data, decode_choices=False)
        request_type = int(raw["RequestType"])
        if request_type != REQUEST_ACCESS_CHECK:
            raise CanFrameError(f"unsupported RequestType {request_type}")
        return RequestFrame(request_type, int(raw["AliveCounter"]))
