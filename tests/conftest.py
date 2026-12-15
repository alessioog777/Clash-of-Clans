"""Shared fixtures. Every test runs offline: no emulator, no real adb or ldconsole."""

import logging
import shutil
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from fakes import FakeClock, FakeRunner, textured_patch

from cocbot.config import Config, parse_config
from cocbot.geometry import Region
from cocbot.state import Screen
from cocbot.vision import Anchor, ScreenClassifier, ScreenDefinition, template_from_array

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


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def supervisor_logs(caplog, monkeypatch):
    """caplog that sees the supervisor's log lines, whatever configured logging before."""
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot.supervisor")
    return caplog


@pytest.fixture
def patch():
    return textured_patch(60, 40, seed=1)


@pytest.fixture
def village_classifier(patch) -> ScreenClassifier:
    """Classifier with one synthetic definition: ``patch`` in the lower left corner."""
    anchor = Anchor(
        "attack_button", template_from_array("a", patch), Region(20, 590, 150, 120), 0.9
    )
    return ScreenClassifier([ScreenDefinition(Screen.VILLAGE, (anchor,))])


@pytest.fixture
def fast(config: Config) -> Config:
    """Configuration with short watchdog thresholds (5 supervisor ticks of 2 s each)."""
    watchdog = replace(
        config.watchdog, unknown_screen_s=10, frozen_s=10, not_foreground_s=10, device_lost_s=10
    )
    return replace(config, watchdog=watchdog)
