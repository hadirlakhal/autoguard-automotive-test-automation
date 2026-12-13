"""Functional and validation tests for driver enrolment."""

from __future__ import annotations

import pytest

from autoguard.driver_manager import DriverManager
from autoguard.exceptions import (
    DriverNotFoundError,
    DuplicateDriverError,
    ValidationError,
)
from autoguard.models import Driver, DriverProfile

pytestmark = pytest.mark.unit


class TestRegistration:
    @pytest.mark.requirement("REQ-DRV-01")
    def test_register_driver_stores_all_fields(self, driver_manager: DriverManager) -> None:
        profile = DriverProfile(seat_position=40, mirror_angle=3, climate_temperature_c=22.0)

        created = driver_manager.register_driver("ALICE-01", "Alice", True, profile)

        assert created == Driver("ALICE-01", "Alice", True, profile)
        assert driver_manager.get_driver("ALICE-01") == created

    @pytest.mark.requirement("REQ-DRV-01")
    def test_register_uses_default_profile(self, driver_manager: DriverManager) -> None:
        driver = driver_manager.register_driver("ALICE-01", "Alice")
        assert driver.profile == DriverProfile()
        assert driver.authorized is True

    @pytest.mark.requirement("REQ-DRV-01")
    def test_register_strips_whitespace_from_name(self, driver_manager: DriverManager) -> None:
        assert driver_manager.register_driver("ALICE-01", "  Alice  ").name == "Alice"

    @pytest.mark.requirement("REQ-DRV-03")
    def test_duplicate_id_is_rejected(self, driver_manager: DriverManager) -> None:
        driver_manager.register_driver("ALICE-01", "Alice")
        with pytest.raises(DuplicateDriverError, match="already registered"):
            driver_manager.register_driver("ALICE-01", "Another Alice")
        assert driver_manager.count() == 1

    @pytest.mark.requirement("REQ-DRV-01")
    def test_list_and_count(self, driver_manager: DriverManager) -> None:
        driver_manager.register_driver("ZOE-03", "Zoe")
        driver_manager.register_driver("ALICE-01", "Alice")
        assert [d.driver_id for d in driver_manager.list_drivers()] == ["ALICE-01", "ZOE-03"]
        assert driver_manager.count() == 2


@pytest.mark.requirement("REQ-DRV-02")
class TestInputValidation:
    @pytest.mark.parametrize(
        "driver_id",
        ["", "ab", "x" * 33, "has space", "bad/char", "ünïcode", None, 123],
        ids=["empty", "too-short", "too-long", "space", "slash", "unicode", "none", "int"],
    )
    def test_invalid_driver_id_is_rejected(self, driver_manager: DriverManager, driver_id) -> None:
        with pytest.raises(ValidationError, match="driver_id"):
            driver_manager.register_driver(driver_id, "Valid Name")
        assert driver_manager.count() == 0

    @pytest.mark.parametrize(
        "name", ["", "   ", None, 42, "n" * 101], ids=["empty", "blank", "none", "int", "too-long"]
    )
    def test_invalid_name_is_rejected(self, driver_manager: DriverManager, name) -> None:
        with pytest.raises(ValidationError, match="name"):
            driver_manager.register_driver("ALICE-01", name)

    @pytest.mark.parametrize("authorized", ["yes", 1, None])
    def test_authorized_must_be_bool(self, driver_manager: DriverManager, authorized) -> None:
        with pytest.raises(ValidationError, match="authorized"):
            driver_manager.register_driver("ALICE-01", "Alice", authorized)

    @pytest.mark.requirement("REQ-PRF-02")
    def test_invalid_profile_is_rejected(self, driver_manager: DriverManager) -> None:
        with pytest.raises(ValidationError, match="seat_position"):
            driver_manager.register_driver("ALICE-01", "Alice", True, DriverProfile(seat_position=150))


@pytest.mark.requirement("REQ-DRV-04")
class TestUpdate:
    def test_update_name_keeps_other_fields(self, driver_manager: DriverManager) -> None:
        original = driver_manager.register_driver("ALICE-01", "Alice", True)

        updated = driver_manager.update_driver("ALICE-01", name="Alice Smith")

        assert updated.name == "Alice Smith"
        assert updated.authorized == original.authorized
        assert updated.profile == original.profile
        assert driver_manager.get_driver("ALICE-01") == updated

    def test_revoke_authorization(self, driver_manager: DriverManager) -> None:
        driver_manager.register_driver("ALICE-01", "Alice", True)
        assert driver_manager.update_driver("ALICE-01", authorized=False).authorized is False
        assert driver_manager.get_driver("ALICE-01").authorized is False

    def test_update_profile(self, driver_manager: DriverManager) -> None:
        driver_manager.register_driver("ALICE-01", "Alice")
        new_profile = DriverProfile(seat_position=80, mirror_angle=-10, climate_temperature_c=19.0)
        assert driver_manager.update_driver("ALICE-01", profile=new_profile).profile == new_profile

    def test_update_unknown_driver_raises(self, driver_manager: DriverManager) -> None:
        with pytest.raises(DriverNotFoundError):
            driver_manager.update_driver("NOBODY-00", name="X")

    def test_update_without_fields_raises(self, driver_manager: DriverManager) -> None:
        driver_manager.register_driver("ALICE-01", "Alice")
        with pytest.raises(ValidationError, match="without any field"):
            driver_manager.update_driver("ALICE-01")

    @pytest.mark.requirement("REQ-DRV-02")
    def test_update_with_invalid_value_keeps_stored_record(
        self, driver_manager: DriverManager
    ) -> None:
        original = driver_manager.register_driver("ALICE-01", "Alice")
        with pytest.raises(ValidationError):
            driver_manager.update_driver("ALICE-01", name="   ")
        assert driver_manager.get_driver("ALICE-01") == original


@pytest.mark.requirement("REQ-DRV-04")
class TestRemoval:
    def test_remove_driver(self, driver_manager: DriverManager) -> None:
        driver_manager.register_driver("ALICE-01", "Alice")
        driver_manager.remove_driver("ALICE-01")
        assert driver_manager.find_driver("ALICE-01") is None
        assert driver_manager.count() == 0

    def test_remove_unknown_driver_raises(self, driver_manager: DriverManager) -> None:
        with pytest.raises(DriverNotFoundError):
            driver_manager.remove_driver("NOBODY-00")

    def test_get_unknown_driver_raises_but_find_returns_none(
        self, driver_manager: DriverManager
    ) -> None:
        assert driver_manager.find_driver("NOBODY-00") is None
        with pytest.raises(DriverNotFoundError):
            driver_manager.get_driver("NOBODY-00")
