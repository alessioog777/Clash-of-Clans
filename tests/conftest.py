"""Shared fixtures. Every test runs offline: no emulator, no real adb or ldconsole."""

import shutil
import tomllib
from pathlib import Path

import pytest
from fakes import FakeRunner

from cocbot.config import Config, parse_config

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOML = REPO_ROOT / "config" / "default.toml"
SCREENS_TOML = REPO_ROOT / "config" / "screens.toml"


@pytest.fixture
def default_data() -> dict:
    """The committed default configuration as plain data (a fresh copy per test)."""
    with DEFAULT_TOML.open("rb") as handle:
        return tomllib.load(handle)


@pytest.fixture
def config(tmp_path: Path, default_data: dict) -> Config:
    """Default configuration rooted in ``tmp_path`` with fake (empty) tool executables."""
    tools = tmp_path / "tools"
    tools.mkdir()
    for name in ("ldconsole.exe", "adb.exe"):
        (tools / name).write_bytes(b"")
    (tmp_path / "config").mkdir()
    shutil.copyfile(SCREENS_TOML, tmp_path / "config" / "screens.toml")
    default_data["emulator"]["ldconsole_path"] = str(tools / "ldconsole.exe")
    default_data["emulator"]["adb_path"] = str(tools / "adb.exe")
    return parse_config(default_data, tmp_path)


@pytest.fixture
def runner() -> FakeRunner:
    return FakeRunner()
