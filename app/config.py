"""Configuration, read from environment variables only."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import Mapping
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from croniter import croniter


class ConfigError(ValueError):
    """Raised when an environment variable has an unusable value."""


_DURATION = re.compile(r"^\s*(\d+)\s*([smhd]?)\s*$", re.IGNORECASE)
_UNITS = {"": 1, "s": 1, "m": 60, "h": 3600, "d": 86400}
_TRUE = {"1", "true", "yes", "on"}
_FALSE = {"0", "false", "no", "off"}


def parse_duration(text: str) -> int:
    """Parse '90s', '30m', '1h', '2d' (bare numbers are seconds) into seconds."""
    match = _DURATION.match(text)
    if not match or int(match.group(1)) <= 0:
        raise ConfigError(f"invalid duration {text!r} (use e.g. 30m, 1h, 2d)")
    return int(match.group(1)) * _UNITS[match.group(2).lower()]


def parse_bool(name: str, text: str) -> bool:
    value = text.strip().lower()
    if value in _TRUE:
        return True
    if value in _FALSE:
        return False
    raise ConfigError(f"{name}: invalid boolean {text!r} (use true or false)")


@dataclass(frozen=True)
class Config:
    telegram_token: str
    telegram_chat_id: str
    telegram_api_url: str

    check_cron: str
    tz: ZoneInfo

    notify_new: bool
    notify_missing: bool
    notify_crash_loop: bool
    notify_stopped: bool
    notify_health: bool
    notify_image: bool

    crash_loop_count: int
    crash_loop_window: int  # seconds

    ignore_patterns: tuple[str, ...]
    state_path: str
    host_name: str  # empty: ask the Docker daemon

    @classmethod
    def from_env(cls, env: Mapping[str, str] | None = None) -> "Config":
        env = os.environ if env is None else env

        def get(name: str, default: str = "") -> str:
            return env.get(name, default).strip()

        def flag(name: str, default: bool) -> bool:
            raw = get(name)
            return default if raw == "" else parse_bool(name, raw)

        tz_name = get("TZ", "UTC") or "UTC"
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError) as exc:
            raise ConfigError(f"TZ: unknown timezone {tz_name!r}") from exc

        cron = get("CHECK_CRON", "0 */4 * * *") or "0 */4 * * *"
        if not croniter.is_valid(cron):
            raise ConfigError(f"CHECK_CRON: invalid cron expression {cron!r}")

        try:
            count = int(get("CRASH_LOOP_COUNT", "3") or "3")
        except ValueError as exc:
            raise ConfigError("CRASH_LOOP_COUNT: must be a whole number") from exc
        if count < 2:
            raise ConfigError("CRASH_LOOP_COUNT: must be at least 2")

        try:
            window = parse_duration(get("CRASH_LOOP_WINDOW", "1h") or "1h")
        except ConfigError as exc:
            raise ConfigError(f"CRASH_LOOP_WINDOW: {exc}") from exc

        ignore = tuple(
            p.strip() for p in get("IGNORE_CONTAINERS").split(",") if p.strip()
        )

        return cls(
            telegram_token=get("TELEGRAM_BOT_TOKEN"),
            telegram_chat_id=get("TELEGRAM_CHAT_ID"),
            telegram_api_url=get("TELEGRAM_API_URL", "https://api.telegram.org").rstrip("/")
            or "https://api.telegram.org",
            check_cron=cron,
            tz=tz,
            notify_new=flag("NOTIFY_NEW", True),
            notify_missing=flag("NOTIFY_MISSING", True),
            notify_crash_loop=flag("NOTIFY_CRASH_LOOP", True),
            notify_stopped=flag("NOTIFY_STOPPED", False),
            notify_health=flag("NOTIFY_HEALTH", False),
            notify_image=flag("NOTIFY_IMAGE", False),
            crash_loop_count=count,
            crash_loop_window=window,
            ignore_patterns=ignore,
            state_path=get("STATE_PATH", "/data/state.json") or "/data/state.json",
            host_name=get("HOST_NAME"),
        )

    def require_telegram(self) -> None:
        missing = [
            name
            for name, value in (
                ("TELEGRAM_BOT_TOKEN", self.telegram_token),
                ("TELEGRAM_CHAT_ID", self.telegram_chat_id),
            )
            if not value
        ]
        if missing:
            raise ConfigError(f"{', '.join(missing)} must be set")
