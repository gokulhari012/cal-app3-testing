"""Configuration loading for the Student Calculator.

Reads ``CALCULATOR_*`` environment variables and validates them. This module
uses only the standard library and never imports Flask.
"""
from __future__ import annotations

import os
from typing import Mapping, Optional

DEFAULT_DB_PATH = os.path.join(
    os.path.dirname(os.path.abspath(__file__)), "calculator.db"
)
DEFAULT_HOST = "127.0.0.1"
DEFAULT_PORT = 5000
DEFAULT_LOG_LEVEL = "INFO"
VALID_LOG_LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")

ENV_DB_PATH = "CALCULATOR_DB_PATH"
ENV_HOST = "CALCULATOR_HOST"
ENV_PORT = "CALCULATOR_PORT"
ENV_LOG_LEVEL = "CALCULATOR_LOG_LEVEL"


class ConfigError(ValueError):
    """Raised when a configuration value is invalid."""


def _get(environ: Mapping[str, str], name: str) -> Optional[str]:
    """Return the stripped value of ``name``, or None if unset or blank."""
    value = environ.get(name)
    if value is None:
        return None
    value = str(value).strip()
    return value or None


def _parse_port(raw: Optional[str]) -> int:
    if raw is None:
        return DEFAULT_PORT
    try:
        port = int(raw)
    except ValueError:
        raise ConfigError(
            "{} must be an integer between 1 and 65535, got {!r}".format(ENV_PORT, raw)
        ) from None
    if not 1 <= port <= 65535:
        raise ConfigError(
            "{} must be an integer between 1 and 65535, got {!r}".format(ENV_PORT, raw)
        )
    return port


def _parse_log_level(raw: Optional[str]) -> str:
    if raw is None:
        return DEFAULT_LOG_LEVEL
    level = raw.upper()
    if level not in VALID_LOG_LEVELS:
        raise ConfigError(
            "{} must be one of {}, got {!r}".format(
                ENV_LOG_LEVEL, ", ".join(VALID_LOG_LEVELS), raw
            )
        )
    return level


def load_config(environ: Optional[Mapping[str, str]] = None) -> dict:
    """Build the application configuration from environment variables.

    :param environ: mapping to read from; defaults to ``os.environ``.
    :returns: dict with keys ``DATABASE``, ``HOST``, ``PORT``, ``LOG_LEVEL``.
    :raises ConfigError: if a value is invalid.
    """
    if environ is None:
        environ = os.environ

    return {
        "DATABASE": _get(environ, ENV_DB_PATH) or DEFAULT_DB_PATH,
        "HOST": _get(environ, ENV_HOST) or DEFAULT_HOST,
        "PORT": _parse_port(_get(environ, ENV_PORT)),
        "LOG_LEVEL": _parse_log_level(_get(environ, ENV_LOG_LEVEL)),
    }
