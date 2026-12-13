"""Tests for simulated driver profiles and configuration loading."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from autoguard.config import AutoGuardConfig, config_from_dict, load_config
from autoguard.exceptions import ConfigurationError, ValidationError
from autoguard.models import Driver, DriverProfile
from autoguard.profile_manager import ProfileManager, validate_profile

pytestmark = pytest.mark.unit

PROJECT_ROOT = Path(__file__).resolve().parents[1]


@pytest.mark.requirement("REQ-PRF-02")
class TestProfileValidation:
    @pytest.mark.parametrize(
        "profile",
        [
            DriverProfile(0, -30, 16.0),
            DriverProfile(100, 30, 30.0),
            DriverProfile(50, 0, 21),  # integer temperature is fine
        ],
        ids=["lower-bounds", "upper-bounds", "int-temperature"],
    )
    def test_valid_profiles(self, profile) -> None:
        assert validate_profile(profile) is profile

    @pytest.mark.parametrize(
        ("profile", "field"),
        [
            (DriverProfile(seat_position=-1), "seat_position"),
            (DriverProfile(seat_position=101), "seat_position"),
            (DriverProfile(seat_position=50.5), "seat_position"),
            (DriverProfile(seat_position=True), "seat_position"),
            (DriverProfile(mirror_angle=31), "mirror_angle"),
            (DriverProfile(mirror_angle="0"), "mirror_angle"),
            (DriverProfile(climate_temperature_c=15.9), "climate_temperature_c"),
            (DriverProfile(climate_temperature_c=None), "climate_temperature_c"),
        ],
    )
    def test_invalid_profiles(self, profile, field) -> None:
        with pytest.raises(ValidationError, match=field):
            validate_profile(profile)

    def test_non_profile_object_is_rejected(self) -> None:
        with pytest.raises(ValidationError, match="DriverProfile"):
            validate_profile({"seat_position": 50})  # type: ignore[arg-type]


class TestProfileManager:
    @pytest.mark.requirement("REQ-PRF-01")
    def test_apply_profile_sets_current_settings(self, clock) -> None:
        manager = ProfileManager(clock)
        driver = Driver("ALICE-01", "Alice", True, DriverProfile(35, -5, 21.5))

        settings = manager.apply_profile(driver)

        assert manager.current_settings == settings
        assert (settings.seat_position, settings.mirror_angle, settings.climate_temperature_c) == (
            35,
            -5,
            21.5,
        )
        assert settings.applied_at == clock.now

    @pytest.mark.requirement("REQ-PRF-02")
    def test_invalid_profile_keeps_previous_settings(self, clock) -> None:
        manager = ProfileManager(clock)
        previous = manager.apply_profile(Driver("ALICE-01", "Alice"))
        with pytest.raises(ValidationError):
            manager.apply_profile(Driver("BAD-01", "Bad", True, DriverProfile(seat_position=999)))
        assert manager.current_settings == previous

    @pytest.mark.requirement("REQ-PRF-01")
    def test_reset(self) -> None:
        manager = ProfileManager()
        manager.apply_profile(Driver("ALICE-01", "Alice"))
        manager.reset()
        assert manager.current_settings is None


class TestConfig:
    @pytest.mark.requirement("REQ-CFG-02")
    def test_defaults(self) -> None:
        assert load_config(None) == AutoGuardConfig()

    @pytest.mark.requirement("REQ-CFG-02")
    def test_shipped_config_file_is_valid(self) -> None:
        config = load_config(PROJECT_ROOT / "config" / "default_config.json")
        assert config.min_confidence == 0.8

    @pytest.mark.requirement("REQ-CFG-02")
    def test_load_custom_values(self, tmp_path: Path) -> None:
        path = tmp_path / "cfg.json"
        path.write_text(json.dumps({"min_confidence": 0.9, "repeated_attempt_threshold": 5}))
        config = load_config(path)
        assert (config.min_confidence, config.repeated_attempt_threshold) == (0.9, 5)

    @pytest.mark.requirement("REQ-CFG-01")
    def test_missing_file(self, tmp_path: Path) -> None:
        with pytest.raises(ConfigurationError, match="cannot read"):
            load_config(tmp_path / "missing.json")

    @pytest.mark.parametrize(
        "content",
        ['{"min_confidence": 0.8', "not json at all", "", '{"min_confidence": 0.8,}'],
        ids=["truncated", "garbage", "empty", "trailing-comma"],
    )
    @pytest.mark.requirement("REQ-CFG-01")
    def test_corrupted_file(self, tmp_path: Path, content: str) -> None:
        path = tmp_path / "cfg.json"
        path.write_text(content)
        with pytest.raises(ConfigurationError, match="corrupted"):
            load_config(path)

    @pytest.mark.parametrize(
        ("raw", "message"),
        [
            ([1, 2], "JSON object"),
            ({"min_confidance": 0.8}, "unknown configuration keys"),
            ({"min_confidence": 0}, "range"),
            ({"min_confidence": 1.5}, "range"),
            ({"min_confidence": "high"}, "number"),
            ({"min_confidence": True}, "number"),
            ({"repeated_attempt_threshold": 0}, "positive integer"),
            ({"repeated_attempt_window_seconds": 2.5}, "positive integer"),
            ({"repeated_attempt_threshold": False}, "positive integer"),
        ],
    )
    @pytest.mark.requirement("REQ-CFG-01")
    def test_invalid_values(self, raw, message) -> None:
        with pytest.raises(ConfigurationError, match=message):
            config_from_dict(raw)
