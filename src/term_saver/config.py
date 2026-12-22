"""Configuration loading and validation for term-saver."""

from __future__ import annotations

import math
import os
import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from . import log
from .animations import REGISTRY, resolve_pool

DEFAULT_CONFIG_DIR = "~/.config/term-saver"
MAX_SECONDS = 7 * 86400.0  # keep int(seconds * 1000) safely inside a GLib timeout (gint)
MIN_EVENT_SECONDS = 0.05


class ConfigError(Exception):
    """Raised when a configuration file or value is invalid."""


@dataclass
class Config:
    idle_seconds: float = 150.0
    frame_rate: int = 30
    font_family: str = "Iosevka SS15"
    font_size: int = 18
    dim: float = 0.2
    pixel_shift: bool = True
    pixel_shift_seconds: float = 60.0
    pixel_shift_margin: int = 8
    animation: str = "random"
    animations: list[str] = field(default_factory=list)
    exclude_animations: list[str] = field(default_factory=list)
    animation_seconds: float = 45.0
    wsl_backend: str = "auto"


_FIELDS = frozenset(Config.__dataclass_fields__)


def _is_number(value: object) -> bool:
    if not isinstance(value, (int, float)) or isinstance(value, bool):
        return False
    try:
        return math.isfinite(float(value))
    except (OverflowError, ValueError):
        return False


def _name_list(key: str, value: object) -> list[str]:
    if not isinstance(value, list) or not all(isinstance(item, str) for item in value):
        raise ConfigError(f"config: {key} must be a list of animation names")
    result: list[str] = []
    for item in value:
        name = item.strip()
        if not name:
            raise ConfigError(f"config: {key} contains an empty animation name")
        if name not in REGISTRY:
            known = ", ".join(REGISTRY)
            raise ConfigError(f"config: unknown animation {name!r} in {key} (available: {known})")
        if name not in result:
            result.append(name)
    return result


def _validate(key: str, value: object) -> object:
    if key == "idle_seconds":
        if not _is_number(value) or not (1.0 <= value <= MAX_SECONDS):
            raise ConfigError(
                f"config: idle_seconds must be a finite number between 1 and {int(MAX_SECONDS)} seconds (got {value!r})"
            )
        return float(value)
    if key == "frame_rate":
        if not isinstance(value, int) or isinstance(value, bool) or not (1 <= value <= 240):
            raise ConfigError(f"config: frame_rate must be an integer between 1 and 240 (got {value!r})")
        return value
    if key == "font_family":
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"config: font_family must be a non-empty string (got {value!r})")
        return value.strip()
    if key == "font_size":
        if not isinstance(value, int) or isinstance(value, bool) or not (4 <= value <= 512):
            raise ConfigError(f"config: font_size must be an integer between 4 and 512 (got {value!r})")
        return value
    if key == "dim":
        if not _is_number(value) or not (0.0 <= value <= 1.0):
            raise ConfigError(f"config: dim must be a finite number between 0.0 and 1.0 (got {value!r})")
        return float(value)
    if key == "pixel_shift":
        if not isinstance(value, bool):
            raise ConfigError(f"config: pixel_shift must be true or false (got {value!r})")
        return value
    if key == "pixel_shift_seconds":
        if not _is_number(value) or not (MIN_EVENT_SECONDS <= value <= MAX_SECONDS):
            raise ConfigError(
                f"config: pixel_shift_seconds must be a finite number between {MIN_EVENT_SECONDS} "
                f"and {int(MAX_SECONDS)} seconds (got {value!r})"
            )
        return float(value)
    if key == "pixel_shift_margin":
        if not isinstance(value, int) or isinstance(value, bool) or not (0 <= value <= 4096):
            raise ConfigError(f"config: pixel_shift_margin must be an integer between 0 and 4096 (got {value!r})")
        return value
    if key == "animation":
        if not isinstance(value, str) or not value.strip():
            raise ConfigError(f"config: animation must be \"random\" or an animation name (got {value!r})")
        name = value.strip()
        if name != "random" and name not in REGISTRY:
            known = ", ".join(["random", *REGISTRY])
            raise ConfigError(f"config: unknown animation {name!r} (available: {known})")
        return name
    if key in ("animations", "exclude_animations"):
        return _name_list(key, value)
    if key == "animation_seconds":
        if not _is_number(value) or not (MIN_EVENT_SECONDS <= value <= MAX_SECONDS):
            raise ConfigError(
                f"config: animation_seconds must be a finite number between {MIN_EVENT_SECONDS} "
                f"and {int(MAX_SECONDS)} seconds (got {value!r})"
            )
        return float(value)
    if key == "wsl_backend":
        if not isinstance(value, str):
            raise ConfigError(f"config: wsl_backend must be one of auto, wt, wslg, terminal (got {value!r})")
        choice = value.strip().lower()
        if choice not in ("auto", "wt", "wslg", "terminal"):
            raise ConfigError(f"config: wsl_backend must be one of auto, wt, wslg, terminal (got {value!r})")
        return choice
    raise ConfigError(f"config: unknown key {key!r}")


def default_config_path() -> Path:
    return Path(os.path.expanduser(f"{DEFAULT_CONFIG_DIR}/config.toml"))


def load_config(path: str | os.PathLike[str] | None = None) -> Config:
    """Load configuration from an explicit path, TERM_SAVER_CONFIG, the default path, or defaults."""
    cfg = Config()
    source: str | os.PathLike[str] | None = path
    if source is None:
        env_path = os.environ.get("TERM_SAVER_CONFIG")
        if env_path:
            source = env_path
        else:
            candidate = default_config_path()
            if candidate.is_file():
                source = candidate

    if source is not None:
        cfg_path = Path(os.path.expanduser(str(source)))
        if not cfg_path.is_file():
            raise ConfigError(f"config file not found: {cfg_path}")
        try:
            with cfg_path.open("rb") as fh:
                data = tomllib.load(fh)
        except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
            raise ConfigError(f"cannot read config {cfg_path}: {exc}") from exc
        for key, value in data.items():
            if key not in _FIELDS:
                log(f"config {cfg_path}: ignoring unknown key {key!r}")
                continue
            setattr(cfg, key, _validate(key, value))

    env_idle = os.environ.get("TERM_SAVER_IDLE_SECONDS")
    if env_idle is not None and env_idle.strip() != "":
        try:
            idle = float(env_idle)
        except ValueError as exc:
            raise ConfigError(f"TERM_SAVER_IDLE_SECONDS is not a number: {env_idle!r}") from exc
        cfg.idle_seconds = _validate("idle_seconds", idle)

    if cfg.animation == "random" and not resolve_pool(cfg.animations, cfg.exclude_animations):
        raise ConfigError("no animations remain after applying animations/exclude_animations")
    return cfg


def parse_name_list(value: str) -> list[str]:
    """Parse a comma-separated list of animation names (CLI form)."""
    result: list[str] = []
    for part in value.split(","):
        name = part.strip()
        if name and name not in result:
            result.append(name)
    return result
