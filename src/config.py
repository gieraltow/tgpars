"""Application configuration and Telegram credentials loading."""

from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml
from dotenv import load_dotenv


class ConfigError(Exception):
    """Raised when application configuration is missing or invalid."""


@dataclass(frozen=True)
class AppConfig:
    channels: list[str]
    days_back: int = 30
    db_path: str = "data/posts.sqlite"
    pause_between_channels_sec: float = 3.0
    pause_between_batches_sec: float = 0.5


@dataclass(frozen=True)
class TelegramCredentials:
    api_id: int
    api_hash: str
    session_name: str = "news_session"


def _positive_int(value: Any, name: str) -> int:
    if type(value) is not int or value < 1:
        raise ConfigError(f"Parameter '{name}' must be an integer greater than zero.")
    return value


def _non_negative_float(value: Any, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        raise ConfigError(f"Parameter '{name}' must be a non-negative number.")
    return float(value)


def load_config(
    config_path: str | Path = "config.yaml",
    env_path: str | Path | None = None,
) -> AppConfig:
    """Load YAML settings and make values from the .env file available."""
    dotenv_file = Path(env_path) if env_path is not None else Path(".env")
    load_dotenv(dotenv_path=dotenv_file, override=False)

    path = Path(config_path)
    if not path.is_file():
        raise ConfigError(
            f"Config file '{path}' not found. Copy config.example.yaml "
            "to config.yaml and fill in the channel list."
        )

    try:
        with path.open("r", encoding="utf-8") as file:
            raw = yaml.safe_load(file) or {}
    except yaml.YAMLError as exc:
        raise ConfigError(f"Failed to parse YAML file '{path}': {exc}") from exc
    except OSError as exc:
        raise ConfigError(f"Failed to open config file '{path}': {exc}") from exc

    if not isinstance(raw, dict):
        raise ConfigError("The root of config.yaml must be a YAML mapping.")

    channels_raw = raw.get("channels")
    if not isinstance(channels_raw, list) or not channels_raw:
        raise ConfigError("config.yaml must contain a non-empty 'channels' list.")

    channels: list[str] = []
    for item in channels_raw:
        if not isinstance(item, str) or not item.strip():
            raise ConfigError("Each item in 'channels' must be a non-empty username.")
        username = item.strip().lstrip("@").strip()
        if not username:
            raise ConfigError("A channel username in 'channels' cannot be empty.")
        channels.append(username)

    days_back = _positive_int(raw.get("days_back", 30), "days_back")
    db_path = raw.get("db_path", "data/posts.sqlite")
    if not isinstance(db_path, str) or not db_path.strip():
        raise ConfigError("Parameter 'db_path' must be a non-empty string.")

    return AppConfig(
        channels=channels,
        days_back=days_back,
        db_path=db_path,
        pause_between_channels_sec=_non_negative_float(
            raw.get("pause_between_channels_sec", 3), "pause_between_channels_sec"
        ),
        pause_between_batches_sec=_non_negative_float(
            raw.get("pause_between_batches_sec", 0.5), "pause_between_batches_sec"
        ),
    )


def load_telegram_credentials() -> TelegramCredentials:
    """Load Telegram API credentials from environment variables."""
    api_id_raw = os.getenv("TG_API_ID", "").strip()
    api_hash = os.getenv("TG_API_HASH", "").strip()

    missing: list[str] = []
    if not api_id_raw:
        missing.append("TG_API_ID")
    if not api_hash:
        missing.append("TG_API_HASH")
    if missing:
        names = ", ".join(missing)
        raise ConfigError(
            f"Missing environment variables: {names}. Create .env from .env.example "
            "and fill in your Telegram API credentials."
        )

    try:
        api_id = int(api_id_raw)
    except ValueError as exc:
        raise ConfigError("TG_API_ID must be an integer.") from exc
    if api_id <= 0:
        raise ConfigError("TG_API_ID must be greater than zero.")

    session_name = os.getenv("TG_SESSION_NAME", "news_session").strip() or "news_session"
    return TelegramCredentials(api_id=api_id, api_hash=api_hash, session_name=session_name)
