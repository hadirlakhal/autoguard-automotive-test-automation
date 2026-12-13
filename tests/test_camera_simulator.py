"""Tests for the simulated camera and for frame validation/identification."""

from __future__ import annotations

import math
from datetime import datetime, timezone

import pytest

from autoguard.camera_simulator import CameraScenario, SimulatedCamera
from autoguard.driver_manager import DriverManager
from autoguard.exceptions import CameraDisconnectedError, InvalidCameraDataError
from autoguard.identifier import DriverIdentifier
from autoguard.models import CameraFrame, CameraStatus

pytestmark = pytest.mark.unit

NOW = datetime(2026, 1, 15, 8, 0, tzinfo=timezone.utc)


@pytest.mark.requirement("REQ-SIM-01")
class TestSimulatedCamera:
    def test_default_scenario_is_unknown_person(self, camera: SimulatedCamera) -> None:
        frame = camera.capture()
        assert camera.scenario is CameraScenario.UNKNOWN_PERSON
        assert frame.subject_id is None
        assert camera.status() is CameraStatus.CONNECTED

    def test_present_person_reports_identity_and_timestamp(
        self, camera: SimulatedCamera, clock
    ) -> None:
        camera.present_person("ALICE-01", confidence=0.91)
        frame = camera.capture()
        assert (frame.subject_id, frame.confidence) == ("ALICE-01", 0.91)
        assert frame.captured_at == clock.now
        assert frame.camera_id == camera.camera_id

    @pytest.mark.requirement("REQ-ACC-04")
    def test_low_confidence_scenario(self, camera: SimulatedCamera) -> None:
        camera.present_low_confidence("ALICE-01")
        frame = camera.capture()
        assert camera.scenario is CameraScenario.LOW_CONFIDENCE
        assert frame.confidence < 0.8

    @pytest.mark.requirement("REQ-SAF-01")
    def test_disconnected_camera_raises(self, camera: SimulatedCamera) -> None:
        camera.disconnect()
        assert camera.status() is CameraStatus.DISCONNECTED
        with pytest.raises(CameraDisconnectedError):
            camera.capture()

    @pytest.mark.requirement("REQ-SAF-02")
    def test_corrupted_camera_returns_invalid_values(self, camera: SimulatedCamera) -> None:
        camera.inject_corrupted_data()
        frame = camera.capture()
        assert camera.status() is CameraStatus.FAULTY
        assert math.isnan(frame.confidence)

    def test_capture_counter(self, camera: SimulatedCamera) -> None:
        camera.capture()
        camera.disconnect()
        with pytest.raises(CameraDisconnectedError):
            camera.capture()
        assert camera.capture_count == 2

    def test_reconnect_after_disconnect(self, camera: SimulatedCamera) -> None:
        camera.disconnect()
        camera.present_person("ALICE-01")
        assert camera.capture().subject_id == "ALICE-01"

    @pytest.mark.parametrize(
        ("scenario", "subject", "expected_status"),
        [
            (CameraScenario.KNOWN_PERSON, "ALICE-01", CameraStatus.CONNECTED),
            (CameraScenario.LOW_CONFIDENCE, "ALICE-01", CameraStatus.CONNECTED),
            (CameraScenario.UNKNOWN_PERSON, None, CameraStatus.CONNECTED),
            (CameraScenario.DISCONNECTED, None, CameraStatus.DISCONNECTED),
            (CameraScenario.CORRUPTED_DATA, None, CameraStatus.FAULTY),
        ],
    )
    def test_apply_scenario(self, camera, scenario, subject, expected_status) -> None:
        camera.apply_scenario(scenario, subject)
        assert camera.scenario is scenario
        assert camera.status() is expected_status

    @pytest.mark.parametrize(
        "scenario", [CameraScenario.KNOWN_PERSON, CameraScenario.LOW_CONFIDENCE]
    )
    def test_apply_scenario_requires_subject(self, camera, scenario) -> None:
        with pytest.raises(ValueError, match="requires a subject_id"):
            camera.apply_scenario(scenario)


@pytest.mark.requirement("REQ-SAF-02")
class TestFrameValidation:
    """The camera is an untrusted input: every frame is validated."""

    def test_valid_frame_passes(self) -> None:
        frame = CameraFrame("ALICE-01", 0.9, NOW)
        assert DriverIdentifier.validate_frame(frame) is frame

    @pytest.mark.parametrize(
        "raw",
        [None, "ALICE-01", {"subject_id": "ALICE-01", "confidence": 0.9}, 42],
        ids=["none", "str", "dict", "int"],
    )
    def test_wrong_type_is_rejected(self, raw) -> None:
        with pytest.raises(InvalidCameraDataError, match="expected CameraFrame"):
            DriverIdentifier.validate_frame(raw)

    @pytest.mark.parametrize(
        "confidence",
        [float("nan"), float("inf"), -0.1, 1.01, "0.9", None, True],
        ids=["nan", "inf", "negative", "above-one", "string", "none", "bool"],
    )
    def test_invalid_confidence_is_rejected(self, confidence) -> None:
        with pytest.raises(InvalidCameraDataError, match="confidence"):
            DriverIdentifier.validate_frame(CameraFrame("ALICE-01", confidence, NOW))

    @pytest.mark.parametrize("subject", ["", "a b", "x" * 40, "\x00evil", 7])
    def test_malformed_identity_is_rejected(self, subject) -> None:
        with pytest.raises(InvalidCameraDataError, match="subject identity"):
            DriverIdentifier.validate_frame(CameraFrame(subject, 0.9, NOW))

    @pytest.mark.parametrize("confidence", [0.0, 1.0, 1])
    def test_boundary_confidence_values_are_valid(self, confidence) -> None:
        DriverIdentifier.validate_frame(CameraFrame("ALICE-01", confidence, NOW))


class TestIdentification:
    @pytest.fixture
    def identifier(self, driver_manager: DriverManager) -> DriverIdentifier:
        driver_manager.register_driver("ALICE-01", "Alice")
        return DriverIdentifier(driver_manager, min_confidence=0.8)

    @pytest.mark.requirement("REQ-ACC-01")
    def test_enrolled_identity_is_resolved(self, identifier) -> None:
        result = identifier.identify(CameraFrame("ALICE-01", 0.95, NOW))
        assert result.driver is not None and result.driver.name == "Alice"

    @pytest.mark.requirement("REQ-ACC-03")
    def test_no_face_match(self, identifier) -> None:
        result = identifier.identify(CameraFrame(None, 0.0, NOW))
        assert result.driver is None and result.reason == "no matching face"

    @pytest.mark.requirement("REQ-ACC-03")
    def test_not_enrolled(self, identifier) -> None:
        result = identifier.identify(CameraFrame("STRANGER-99", 0.95, NOW))
        assert result.driver is None and result.reason == "identity not enrolled"

    @pytest.mark.parametrize(
        ("confidence", "identified"), [(0.79, False), (0.80, True), (0.81, True)]
    )
    @pytest.mark.requirement("REQ-ACC-04")
    def test_confidence_threshold_boundary(self, identifier, confidence, identified) -> None:
        result = identifier.identify(CameraFrame("ALICE-01", confidence, NOW))
        assert (result.driver is not None) is identified
