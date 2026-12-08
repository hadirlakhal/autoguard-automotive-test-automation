"""Configuration loading and validation.

Configuration is stored as JSON (see ``config/default_config.json``).
A corrupted or out-of-range configuration raises
:class:`~autoguard.exceptions.ConfigurationError` at start-up instead of
silently falling back to unsafe values.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from autoguard.exceptions import ConfigurationError


@dataclass(frozen=True)
class AutoGuardConfig:
    """Validated runtime configuration.

    Attributes:
        min_confidence: Minimum recognition confidence required to treat a
            camera identity as reliable. Lower values yield ``UNKNOWN_DRIVER``.
        repeated_attempt_threshold: Number of consecutive failed attempts
            (within the window) that triggers a CRITICAL owner alert.
        repeated_attempt_window_seconds: Time window for counting failures.
    """

    min_confidence: float = 0.80
    repeated_attempt_threshold: int = 3
    repeated_attempt_window_seconds: int = 300

    def __post_init__(self) -> None:
        if isinstance(self.min_confidence, bool) or not isinstance(
            self.min_confidence, (int, float)
        ):
            raise ConfigurationError("min_confidence must be a number")
        if not 0.0 < float(self.min_confidence) <= 1.0:
            raise ConfigurationError("min_confidence must be in the range (0, 1]")
        for name in ("repeated_attempt_threshold", "repeated_attempt_window_seconds"):
            value = getattr(self, name)
            if isinstance(value, bool) or not isinstance(value, int) or value < 1:
                raise ConfigurationError(f"{name} must be a positive integer")


_ALLOWED_KEYS = frozenset(AutoGuardConfig.__dataclass_fields__)


def config_from_dict(raw: dict[str, Any]) -> AutoGuardConfig:
    """Build a validated config from a dictionary.

    Unknown keys are rejected so that typos (e.g. ``min_confidance``) do not
    go unnoticed and leave a default value silently in effect.

    Raises:
        ConfigurationError: If ``raw`` is not a dict, has unknown keys, or
            contains invalid values.
    """
    if not isinstance(raw, dict):
        raise ConfigurationError("configuration root must be a JSON object")
    unknown = set(raw) - _ALLOWED_KEYS
    if unknown:
        raise ConfigurationError(f"unknown configuration keys: {sorted(unknown)}")
    return AutoGuardConfig(**raw)


def load_config(path: str | Path | None = None) -> AutoGuardConfig:
    """Load configuration from a JSON file.

    Args:
        path: Path to the JSON file. ``None`` returns the built-in defaults.

    Raises:
        ConfigurationError: If the file is missing, unreadable, not valid
            JSON, or contains invalid values.
    """
    if path is None:
        return AutoGuardConfig()
    config_path = Path(path)
    try:
        text = config_path.read_text(encoding="utf-8")
    except OSError as exc:
        raise ConfigurationError(f"cannot read config file {config_path}: {exc}") from exc
    try:
        raw = json.loads(text)
    except json.JSONDecodeError as exc:
        raise ConfigurationError(f"config file {config_path} is corrupted: {exc}") from exc
    return config_from_dict(raw)
