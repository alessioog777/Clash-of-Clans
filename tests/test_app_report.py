"""The button "Report a problem": what is in the zip, and what never is."""

import os
import zipfile
from dataclasses import replace
from datetime import datetime
from pathlib import Path

import pytest
from test_app_run import Started

from cocbot import app_report
from cocbot.app_report import FAILED, LOG_BYTES, PICTURES, Report, without_user
from cocbot.control_files import read_request
from cocbot.events import format_event

NOW = datetime(2026, 12, 27, 12, 30, 5)
LOOK = ["Screen: 1920x1080 at 60 Hz (main)", "Game window: 1920x1080, game picture: 16:9"]


@pytest.fixture
def pc(tmp_path, config):
    logs, unknown = tmp_path / "logs", tmp_path / "captures" / "unknown"
    for folder in (logs / "window", unknown, tmp_path / "config", tmp_path / "Desktop"):
        folder.mkdir(parents=True, exist_ok=True)
    (logs / "cocbot.log").write_text("newest\n", encoding="utf-8")
    (logs / "window" / "address.json").write_text('{"token": "SECRET"}', encoding="utf-8")
    config = replace(
        config,
        root=tmp_path,
        logging=replace(config.logging, dir=logs),
        capture=replace(config.capture, dir=tmp_path / "captures"),
    )
    (tmp_path / "config" / "default.toml").write_text(
        "[castle]\nenabled = false\nretry_s = 600\n", encoding="utf-8"
    )
    return config


def report(config, *folders, look=lambda _config: LOOK) -> Report:
    places = folders or (("Desktop", config.root / "Desktop"),)
    return Report(
        config, None, "1.2.3", lambda: True,
        folders=lambda: iter(places), look=look, now=lambda: NOW,
    )  # fmt: skip


def opened(folder: Path) -> dict[str, bytes]:
    (path,) = folder.iterdir()
    with zipfile.ZipFile(path) as archive:
        return {name: archive.read(name) for name in archive.namelist()}


def test_one_zip_with_what_helps(pc):
    (pc.root / "config" / "local.toml").write_text(
        "[castle]\nenabled = true\nretry_s = 600\n", encoding="utf-8"
    )
    (pc.logging.dir / "cocbot.log.1").write_text("older\n", encoding="utf-8")
    (pc.logging.dir / "panel.log").write_text("panel\n", encoding="utf-8")
    (pc.capture.dir / "unknown" / "a.png").write_bytes(b"picture")
    (pc.capture.dir / "battle").mkdir()
    (pc.capture.dir / "battle" / "1_bar_unread.png").write_bytes(b"bar")
    (pc.capture.dir / "battle" / "village.png").write_bytes(b"other")
    asked = report(pc)
    asked()
    files = opened(pc.root / "Desktop")
    assert files["logs/cocbot.log"].strip() == b"newest"
    assert files["logs/cocbot.log.1"].strip() == b"older"
    assert files["logs/panel.log"].strip() == b"panel"
    assert files["pictures/a.png"] == b"picture"
    assert files["pictures/1_bar_unread.png"] == b"bar" and "pictures/village.png" not in files
    about, settings = files["about.txt"].decode(), files["settings.txt"].decode()
    assert "Cocbot 1.2.3" in about and LOOK[0] in about and LOOK[1] in about
    assert "castle.enabled = True  (usual: False)" in settings and "retry_s" not in settings
    assert "ask the clan for troops: on" in settings
    assert "Desktop" in asked.said and "cocbot-report-20261227-123005.zip" in asked.said
    assert "player names" in asked.said and "nothing was sent" in asked.said


def test_the_address_of_the_window_and_the_name_of_the_user_stay_out(pc, monkeypatch):
    monkeypatch.setattr(Path, "home", lambda: Path("C:/Users/Jane Doe"))
    lines = (
        "a C:\\Users\\Jane Doe\\AppData\\x", 'b "C:\\\\Users\\\\Jane Doe\\\\x"',
        "c c:/users/jane doe/x", "d D:\\Users\\someone\\x",
    )  # fmt: skip
    (pc.logging.dir / "cocbot.log").write_text("\n".join(lines), encoding="utf-8")
    report(pc)()
    files = opened(pc.root / "Desktop")
    everything = b"\n".join(files.values()).lower()
    assert b"secret" not in everything and not any("window" in name for name in files)
    assert b"jane" not in everything and b"doe" not in everything and b"someone" not in everything
    assert files["logs/cocbot.log"].decode().splitlines()[0] == "a C:\\Users\\USER\\AppData\\x"


def test_another_name_that_begins_alike_is_cut_whole():
    home = Path("C:/Users/al")
    assert (
        without_user("C:\\Users\\alex\\x C:\\Users\\al", home)
        == "C:\\Users\\USER\\x C:\\Users\\USER"
    )


def test_a_name_with_an_umlaut_is_removed_from_the_log_too():
    home = Path("C:/Users/Jürgen Müller")
    line = format_event("saved", path="C:\\Users\\Jürgen Müller\\a b.png")
    assert "u00fc" in line
    assert without_user(line, home) == format_event("saved", path="C:\\Users\\USER\\a b.png")


def test_logs_and_pictures_have_a_limit(pc, monkeypatch):
    line = b"x" * 99 + b"\n"
    (pc.logging.dir / "cocbot.log").write_bytes(line * (LOG_BYTES // 100 + 50))
    (pc.logging.dir / "cocbot.log.1").write_bytes(line * 1000)
    for number in range(PICTURES + 3):
        path = pc.capture.dir / "unknown" / f"{number}.png"
        path.write_bytes(b"p" * 10)
        os.utime(path, (1000 + number, 1000 + number))
    report(pc)()
    files = opened(pc.root / "Desktop")
    kept = sum(len(data) for name, data in files.items() if "cocbot.log" in name)
    assert LOG_BYTES - 200 < kept <= LOG_BYTES
    assert files["logs/cocbot.log"].startswith(line)  # no half line
    pictures = {name for name in files if name.startswith("pictures/")}
    assert pictures == {f"pictures/{n}.png" for n in range(3, PICTURES + 3)}
    monkeypatch.setattr(app_report, "PICTURE_BYTES", 25)
    assert len(app_report._pictures(pc.capture.dir / "unknown")) == 2


def test_downloads_when_there_is_no_desktop(pc):
    downloads = pc.root / "Downloads"
    downloads.mkdir()
    asked = report(pc, ("Desktop", pc.root / "nowhere"), ("Downloads", downloads))
    asked()
    assert opened(downloads) and "Downloads" in asked.said


def test_a_folder_that_refuses_is_passed_over(pc, monkeypatch):
    downloads = pc.root / "Downloads"
    downloads.mkdir()
    write = Path.write_bytes

    def refused(path: Path, data: bytes) -> int:
        if path.parent.name == "Desktop":
            raise PermissionError("protected")
        return write(path, data)

    monkeypatch.setattr(Path, "write_bytes", refused)
    asked = report(pc, ("Desktop", pc.root / "Desktop"), ("Downloads", downloads))
    asked()
    assert opened(downloads) and "Downloads" in asked.said


def test_a_failure_is_said_and_never_raised(pc):
    asked = report(pc, ("Desktop", pc.root / "nowhere"))
    asked()
    assert asked.said == FAILED

    def broken(_config):
        raise RuntimeError("x")

    asked = report(pc, look=broken)
    asked()
    assert asked.said == FAILED and not list((pc.root / "Desktop").iterdir())


def test_a_broken_settings_file_is_no_obstacle(pc):
    (pc.root / "config" / "local.toml").write_text("[castle", encoding="utf-8")
    report(pc)()
    assert b"not readable" in opened(pc.root / "Desktop")["settings.txt"]


def test_the_button_works_while_the_bot_plays_and_the_page_says_where_it_is(pc, tmp_path):
    started = Started(tmp_path, report=report(pc))
    started.rig.bot()
    started.start()
    assert started.page.ask("api/state")["report"] == ""
    seen = started.page.ask("api/order", {"do": "report"})
    assert "in your Desktop folder" in seen["report"] and seen["mode"] == "farm"
    assert opened(pc.root / "Desktop")
    assert read_request(tmp_path) is None  # no order for the bot
    started.page.ask("api/bye", post=True)
    started.page.alive = False
    assert started.ends() == 0
