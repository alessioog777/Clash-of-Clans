"""Shared fixtures. Every test runs offline: no game window, emulator, adb or ldconsole."""

import logging
import shutil
import tomllib
from dataclasses import replace
from pathlib import Path

import pytest
from fakes import FakeClock, FakeRunner, textured_patch
from match_cache import MatchCache, PeaksCache

from cocbot import collect, scaled, vision
from cocbot.config import Config, parse_config
from cocbot.geometry import Region
from cocbot.state import Screen
from cocbot.vision import Anchor, ScreenClassifier, ScreenDefinition, template_from_array

REPO_ROOT = Path(__file__).resolve().parents[1]
DEFAULT_TOML = REPO_ROOT / "config" / "default.toml"
SCREENS_TOML = REPO_ROOT / "config" / "screens.toml"
VILLAGE_TOML = REPO_ROOT / "config" / "village.toml"
SCOUT_TOML = REPO_ROOT / "config" / "scout.toml"
ATTACK_TOML = REPO_ROOT / "config" / "attack.toml"
UPGRADE_TOML = REPO_ROOT / "config" / "upgrade.toml"


def pytest_addoption(parser):
    parser.addoption("--part", metavar="K/N", help="only the K-th of N equal parts of the tests")


def pytest_collection_modifyitems(config, items):
    """The machines of ci.yml share the tests. They are dealt out like cards, so that the slow
    ones of a file do not all go to one machine."""
    part = config.getoption("--part")
    if part is None:
        return
    number, count = (int(text) for text in part.split("/"))
    if not 1 <= number <= count:
        raise pytest.UsageError(f"--part {part}: there is no such part")
    dealt = [item for at, item in enumerate(items) if at % count == number - 1]
    kept = set(dealt)
    config.hook.pytest_deselected(items=[item for item in items if item not in kept])
    items[:] = dealt


@pytest.fixture(scope="session", autouse=True)
def cached_template_matching():
    """Memoise ``vision.match_in_region`` and ``collect._peaks`` by their exact inputs (see
    ``match_cache``): the simulation tests look at the same frames over and over. Modules
    that imported a function by name (and ``test_vision``) keep calling the real one.
    """
    match = MatchCache(vision.match_in_region)
    peaks = PeaksCache(collect._peaks)
    with pytest.MonkeyPatch.context() as patcher:
        patcher.setattr(vision, "match_in_region", match)
        patcher.setattr(collect, "_peaks", peaks)
        yield match, peaks


@pytest.fixture(autouse=True)
def no_real_window_api(monkeypatch, tmp_path_factory):
    """Safety net: a test that forgets to inject a fake must never reach a real window, nor
    the file about the screen of the bot that plays on this PC."""
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path_factory.getbasetemp() / "localappdata"))

    def refuse():
        raise AssertionError("tests must inject a fake window API")

    monkeypatch.setattr("cocbot.window_game.Win32Api", refuse)
    monkeypatch.setattr("cocbot.doctor.Win32Api", refuse)
    for module in ("window_game", "screen_guard", "cli"):
        monkeypatch.setattr(f"cocbot.{module}.Win32Screens", refuse)
    # The tests must not slow down the bot that plays on this PC.
    for module in ("cli", "run_cli"):
        monkeypatch.setattr(f"cocbot.{module}.go_first", lambda: None)


@pytest.fixture(autouse=True)
def exact_pictures():
    """No test leaves behind that its pictures were scaled (``WindowDevice`` says so)."""
    yield
    scaled.set_active(False)
    scaled.set_wide(False)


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
    shutil.copyfile(VILLAGE_TOML, tmp_path / "config" / "village.toml")
    shutil.copyfile(SCOUT_TOML, tmp_path / "config" / "scout.toml")
    shutil.copyfile(UPGRADE_TOML, tmp_path / "config" / "upgrade.toml")
    # The committed default places FREE "New" rows first; the captured lists carry the
    # Crafting Station's FREE row, which would take every menu test's place. The tests of
    # the free rows switch it on (``new_free=True``).
    default_data["upgrade"]["menu"]["new_free"] = False
    default_data["bot"]["backend"] = "emulator"
    default_data["emulator"]["ldconsole_path"] = str(tools / "ldconsole.exe")
    default_data["emulator"]["adb_path"] = str(tools / "adb.exe")
    return parse_config(default_data, tmp_path)


@pytest.fixture
def window_config(tmp_path: Path, default_data: dict) -> Config:
    """Configuration for the window backend with a fake (empty) launcher executable."""
    tools = tmp_path / "tools"
    tools.mkdir(exist_ok=True)
    (tools / "Bootstrapper.exe").write_bytes(b"")
    (tmp_path / "config").mkdir(exist_ok=True)
    shutil.copyfile(SCREENS_TOML, tmp_path / "config" / "screens.toml")
    shutil.copyfile(VILLAGE_TOML, tmp_path / "config" / "village.toml")
    shutil.copyfile(SCOUT_TOML, tmp_path / "config" / "scout.toml")
    shutil.copyfile(UPGRADE_TOML, tmp_path / "config" / "upgrade.toml")
    # The committed default places FREE "New" rows first; the captured lists carry the
    # Crafting Station's FREE row, which would take every menu test's place. The tests of
    # the free rows switch it on (``new_free=True``).
    default_data["upgrade"]["menu"]["new_free"] = False
    default_data["bot"]["backend"] = "window"
    default_data["window"]["launcher_path"] = str(tools / "Bootstrapper.exe")
    return parse_config(default_data, tmp_path)


@pytest.fixture
def runner() -> FakeRunner:
    return FakeRunner()


@pytest.fixture
def clock() -> FakeClock:
    return FakeClock()


@pytest.fixture
def home_wait(monkeypatch) -> float:
    """A shorter hard cap of the scout routine's way home (still above home_timeout_s): a
    test that sits out the cap does not look at the model two thousand times.
    """
    monkeypatch.setattr("cocbot.scout_home.MAX_HOME_WAIT_S", 120.0)
    return 120.0


def logged(caplog):
    """The messages of ``caplog``, each record once: with logging configured by an earlier test
    one record can reach its handler twice."""
    return [record.getMessage() for record in {id(one): one for one in caplog.records}.values()]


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
