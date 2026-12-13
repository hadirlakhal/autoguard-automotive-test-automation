"""Tests for the DBC-based CAN codec and its end-to-end (E2E) protection."""

from __future__ import annotations

from datetime import datetime, timezone

import pytest

from autoguard.can_codec import (
    ALERT_CODES,
    FRAME_LENGTH,
    REQUEST_FRAME_ID,
    STATUS_CODES,
    STATUS_FRAME_ID,
    AccessCanCodec,
    crc8_sae_j1850,
    frame_checksum,
)
from autoguard.exceptions import CanFrameError
from autoguard.models import AccessResult, AccessStatus, Severity, VehicleSettings

pytestmark = [pytest.mark.unit, pytest.mark.can]

NOW = datetime(2026, 1, 15, 8, 0, tzinfo=timezone.utc)
SETTINGS = VehicleSettings("ALICE-01", 35, -5, 21.5, NOW)


@pytest.fixture(scope="module")
def codec() -> AccessCanCodec:
    return AccessCanCodec()


def _result(status: AccessStatus, severity: Severity | None = None, settings=None) -> AccessResult:
    return AccessResult(status, "msg", NOW, alert_severity=severity, applied_settings=settings)


def _corrupt(data: bytes, index: int, mask: int = 0x01) -> bytes:
    changed = bytearray(data)
    changed[index] ^= mask
    return bytes(changed)


@pytest.mark.requirement("REQ-CAN-02")
class TestCrc:
    def test_standard_check_value(self) -> None:
        """Reference value of CRC-8/SAE-J1850 for the ASCII string '123456789'."""
        assert crc8_sae_j1850(b"123456789") == 0x4B

    def test_empty_input(self) -> None:
        assert crc8_sae_j1850(b"") == 0x00

    def test_frame_id_is_part_of_checksum(self) -> None:
        """The same payload sent with another identifier must not validate."""
        payload = bytes(8)
        assert frame_checksum(STATUS_FRAME_ID, payload) != frame_checksum(REQUEST_FRAME_ID, payload)


@pytest.mark.requirement("REQ-CAN-01")
class TestDbcDefinition:
    def test_messages_match_constants(self, codec: AccessCanCodec) -> None:
        status = codec.database.get_message_by_frame_id(STATUS_FRAME_ID)
        request = codec.database.get_message_by_frame_id(REQUEST_FRAME_ID)
        assert (status.name, status.length) == ("AG_AccessStatus", FRAME_LENGTH)
        assert (request.name, request.length) == ("AG_AccessRequest", FRAME_LENGTH)
        assert status.senders == ["AutoGuard"]
        assert request.senders == ["BodyECU"]

    def test_every_access_status_has_a_can_code(self) -> None:
        """Guard: adding a new AccessStatus without a CAN code must fail here."""
        assert set(STATUS_CODES) == set(AccessStatus)
        assert set(ALERT_CODES) == set(Severity) | {None}

    def test_dbc_value_tables_match_codes(self, codec: AccessCanCodec) -> None:
        signal = codec.database.get_message_by_frame_id(STATUS_FRAME_ID).get_signal_by_name(
            "AccessStatus"
        )
        assert {int(code): str(name) for code, name in signal.choices.items()} == {
            code: status.value for status, code in STATUS_CODES.items()
        }

    def test_custom_dbc_text(self) -> None:
        text = AccessCanCodec().database.as_dbc_string()
        assert AccessCanCodec(text).database.get_message_by_name("AG_AccessStatus")


@pytest.mark.requirement("REQ-CAN-01")
class TestStatusFrame:
    @pytest.mark.parametrize("status", list(AccessStatus))
    def test_round_trip_every_status(self, codec: AccessCanCodec, status: AccessStatus) -> None:
        frame = codec.decode_status(codec.encode_status(_result(status), alive_counter=5))
        assert frame.status is status
        assert frame.vehicle_unlock is status.is_granted
        assert frame.alive_counter == 5

    @pytest.mark.parametrize("severity", [None, Severity.INFO, Severity.WARNING, Severity.CRITICAL])
    def test_alert_level(self, codec: AccessCanCodec, severity) -> None:
        data = codec.encode_status(_result(AccessStatus.UNKNOWN_DRIVER, severity), 0)
        assert codec.decode_status(data).alert_level is severity

    def test_profile_signals(self, codec: AccessCanCodec) -> None:
        frame = codec.decode_status(
            codec.encode_status(_result(AccessStatus.ACCESS_GRANTED, settings=SETTINGS), 0)
        )
        assert frame.profile_valid is True
        assert (frame.seat_position, frame.mirror_angle, frame.climate_temperature_c) == (35, -5, 21.5)

    def test_no_profile_means_profile_invalid(self, codec: AccessCanCodec) -> None:
        frame = codec.decode_status(codec.encode_status(_result(AccessStatus.ACCESS_DENIED), 0))
        assert frame.profile_valid is False
        assert (frame.seat_position, frame.mirror_angle, frame.climate_temperature_c) == (0, 0, 0.0)

    def test_known_byte_layout(self, codec: AccessCanCodec) -> None:
        """Pins the exact wire format, so an accidental DBC change is detected."""
        data = codec.encode_status(_result(AccessStatus.ACCESS_GRANTED, settings=SETTINGS), 3)
        assert data.hex(" ").upper() == "DD 03 09 23 FB 2B 00 00"

    @pytest.mark.parametrize("counter", [-1, 16])
    @pytest.mark.requirement("REQ-CAN-03")
    def test_alive_counter_range(self, codec: AccessCanCodec, counter: int) -> None:
        with pytest.raises(ValueError, match="alive counter"):
            codec.encode_status(_result(AccessStatus.ACCESS_DENIED), counter)


@pytest.mark.negative
@pytest.mark.requirement("REQ-CAN-02")
class TestStatusFrameValidation:
    @pytest.mark.parametrize("bit", range(8 * FRAME_LENGTH))
    def test_every_single_bit_flip_is_detected(self, codec: AccessCanCodec, bit: int) -> None:
        data = codec.encode_status(_result(AccessStatus.ACCESS_GRANTED, settings=SETTINGS), 3)
        with pytest.raises(CanFrameError, match="checksum"):
            codec.decode_status(_corrupt(data, bit // 8, 1 << (bit % 8)))

    @pytest.mark.parametrize("length", [0, 7, 9])
    def test_wrong_length(self, codec: AccessCanCodec, length: int) -> None:
        with pytest.raises(CanFrameError, match="data bytes"):
            codec.decode_status(bytes(length))

    def test_request_frame_is_not_accepted_as_status(self, codec: AccessCanCodec) -> None:
        with pytest.raises(CanFrameError, match="checksum"):
            codec.decode_status(codec.encode_request(0))

    def _forge(self, data: bytearray) -> bytes:
        """Recompute a valid checksum, as an attacker or a buggy ECU might."""
        data[0] = frame_checksum(STATUS_FRAME_ID, data)
        return bytes(data)

    def test_unknown_status_code_with_valid_checksum(self, codec: AccessCanCodec) -> None:
        data = bytearray(codec.encode_status(_result(AccessStatus.ACCESS_DENIED), 0))
        data[1] = (9 << 4) | (data[1] & 0x0F)  # AccessStatus = 9 (undefined)
        with pytest.raises(CanFrameError, match="unknown AccessStatus"):
            codec.decode_status(self._forge(data))

    def test_unlock_bit_inconsistent_with_status(self, codec: AccessCanCodec) -> None:
        """A 'denied' frame with the unlock bit set must never be trusted."""
        data = bytearray(codec.encode_status(_result(AccessStatus.ACCESS_DENIED), 0))
        data[2] |= 0x01  # VehicleUnlock = 1
        with pytest.raises(CanFrameError, match="inconsistent"):
            codec.decode_status(self._forge(data))


class TestRequestFrame:
    @pytest.mark.parametrize("counter", [0, 7, 15])
    @pytest.mark.requirement("REQ-CAN-01", "REQ-CAN-03")
    def test_round_trip(self, codec: AccessCanCodec, counter: int) -> None:
        request = codec.decode_request(codec.encode_request(counter))
        assert (request.request_type, request.alive_counter) == (1, counter)

    @pytest.mark.requirement("REQ-CAN-02")
    def test_unsupported_request_type(self, codec: AccessCanCodec) -> None:
        with pytest.raises(CanFrameError, match="RequestType 0"):
            codec.decode_request(codec.encode_request(0, request_type=0))

    @pytest.mark.requirement("REQ-CAN-02")
    def test_corrupted_request(self, codec: AccessCanCodec) -> None:
        with pytest.raises(CanFrameError, match="checksum"):
            codec.decode_request(_corrupt(codec.encode_request(0), 1))
