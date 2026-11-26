"""Tests for config.load_config (AC2)."""
from __future__ import annotations

import os

import pytest

import config
from config import ConfigError, load_config

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def test_defaults_with_empty_environ():
    cfg = load_config({})
    assert cfg["DATABASE"] == config.DEFAULT_DB_PATH
    assert os.path.isabs(cfg["DATABASE"])
    assert cfg["DATABASE"].endswith("calculator.db")
    assert cfg["HOST"] == "127.0.0.1"
    assert cfg["PORT"] == 5000
    assert isinstance(cfg["PORT"], int)
    assert cfg["LOG_LEVEL"] == "INFO"


def test_default_db_path_is_in_project_folder():
    assert os.path.dirname(config.DEFAULT_DB_PATH) == PROJECT_ROOT


def test_overrides_are_honoured(tmp_path):
    db = str(tmp_path / "custom.db")
    cfg = load_config(
        {
            "CALCULATOR_DB_PATH": db,
            "CALCULATOR_HOST": "0.0.0.0",
            "CALCULATOR_PORT": "8080",
            "CALCULATOR_LOG_LEVEL": "WARNING",
        }
    )
    assert cfg == {"DATABASE": db, "HOST": "0.0.0.0", "PORT": 8080, "LOG_LEVEL": "WARNING"}


def test_log_level_is_case_insensitive():
    assert load_config({"CALCULATOR_LOG_LEVEL": "debug"})["LOG_LEVEL"] == "DEBUG"


def test_values_are_stripped():
    cfg = load_config({"CALCULATOR_PORT": " 5001 ", "CALCULATOR_HOST": " localhost "})
    assert cfg["PORT"] == 5001
    assert cfg["HOST"] == "localhost"


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_blank_values_fall_back_to_defaults(blank):
    cfg = load_config(
        {
            "CALCULATOR_DB_PATH": blank,
            "CALCULATOR_HOST": blank,
            "CALCULATOR_PORT": blank,
            "CALCULATOR_LOG_LEVEL": blank,
        }
    )
    assert cfg["DATABASE"] == config.DEFAULT_DB_PATH
    assert cfg["HOST"] == "127.0.0.1"
    assert cfg["PORT"] == 5000
    assert cfg["LOG_LEVEL"] == "INFO"


@pytest.mark.parametrize("bad", ["abc", "0", "70000", "-1", "50.5"])
def test_invalid_port_raises(bad):
    with pytest.raises(ConfigError, match="CALCULATOR_PORT"):
        load_config({"CALCULATOR_PORT": bad})


@pytest.mark.parametrize("good", ["1", "65535"])
def test_port_boundaries_are_accepted(good):
    assert load_config({"CALCULATOR_PORT": good})["PORT"] == int(good)


def test_invalid_log_level_raises():
    with pytest.raises(ConfigError, match="CALCULATOR_LOG_LEVEL"):
        load_config({"CALCULATOR_LOG_LEVEL": "LOUD"})


def test_config_error_is_value_error():
    assert issubclass(ConfigError, ValueError)


def test_reads_os_environ_by_default(monkeypatch):
    monkeypatch.setenv("CALCULATOR_PORT", "6001")
    monkeypatch.setenv("CALCULATOR_LOG_LEVEL", "error")
    cfg = load_config()
    assert cfg["PORT"] == 6001
    assert cfg["LOG_LEVEL"] == "ERROR"


def test_env_example_documents_all_variables():
    path = os.path.join(PROJECT_ROOT, ".env.example")
    assert os.path.isfile(path)
    with open(path, encoding="utf-8") as handle:
        text = handle.read()
    for name in (
        "CALCULATOR_DB_PATH",
        "CALCULATOR_HOST",
        "CALCULATOR_PORT",
        "CALCULATOR_LOG_LEVEL",
    ):
        assert name in text
    assert "0.0.0.0" in text
