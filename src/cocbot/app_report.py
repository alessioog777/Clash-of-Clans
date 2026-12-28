"""The button "Report a problem": one zip on the user's Desktop, for whoever helps him.

It holds the end of the logs, the last pictures of ``captures/unknown`` and of troop bars that
could not be read, what this PC and the game window look like, and the settings that are not the
usual ones. Nothing is sent anywhere.
Only the files named here go in: never the folder of the window, whose address is a secret. The
name of the Windows user is taken out of every path. Files are opened only for the moment of
reading, so the bot can go on and turn its log over.
"""

import io
import json
import logging
import os
import platform
import re
import sys
import threading
import tomllib
import zipfile
from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from cocbot.account import FILE as ACCOUNT_FILE
from cocbot.account import apply_account, load_account
from cocbot.config import Config
from cocbot.control_files import STATE_FILE
from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.log_setup import LOG_FILE_NAME, PANEL_LOG_NAME
from cocbot.panel_log import MAX_BACKUPS
from cocbot.panel_run import OUTPUT_FILE
from cocbot.unknown_dump import BAR_SUBDIR, SUBDIR
from cocbot.win32 import Win32Api
from cocbot.win32_place import Win32Screens
from cocbot.window import CLASS_PREFIX
from cocbot.window_fit import shape_name

log = logging.getLogger("cocbot.panel")

# Of the bot's log with its backups together, and of each smaller file.
LOG_BYTES, SMALL_BYTES = 4_000_000, 250_000
PICTURES, PICTURE_BYTES = 6, 8_000_000
# Of Cocbot.exe, beside the folder of the bot.
START_LOG = "start.log"
_SHELL_FOLDERS = r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders"
# What Windows calls the two folders there, and where they are otherwise.
_PLACES = {"Desktop": "Desktop", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}
_USERS_RE = re.compile(r"""([\\/]+Users[\\/]+)[^\\/\s"'<>|:;,]+""", re.IGNORECASE)

SAVED = (
    "The report is on this PC in your {place} folder as {name}: nothing was sent, and its game "
    "pictures and notes can show player names."
)
FAILED = "The report could not be saved. Please check that your Desktop has room for it."


def without_user(text: str, home: Path | None = None) -> str:
    """``text`` without the name of the Windows user in its paths. His own is known also with
    a space in it; of any other one it is what stands behind ``Users``."""
    own = (home or Path.home()).name
    # The log writes a value with a space in it as JSON: there a letter like "ü" is \\u00fc.
    for name in {own, json.dumps(own)[1:-1]} - {""}:
        found = rf"([\\/]+Users[\\/]+){re.escape(name)}(?![^\\/\W])"
        text = re.sub(found, r"\1USER", text, flags=re.I)
    return _USERS_RE.sub(r"\1USER", text)


def user_folders() -> Iterator[tuple[str, Path]]:
    """Desktop and Downloads where Windows has them (a Desktop may be in OneDrive)."""
    for place, value in _PLACES.items():
        path = Path.home() / place
        if sys.platform == "win32":
            import winreg

            try:
                with winreg.OpenKey(winreg.HKEY_CURRENT_USER, _SHELL_FOLDERS) as key:
                    path = Path(os.path.expandvars(str(winreg.QueryValueEx(key, value)[0])))
            except OSError:
                pass  # never moved
        yield place, path


def _tail(path: Path, most: int) -> str:
    """The last ``most`` bytes from the start of a line on; "" without the file."""
    try:
        with path.open("rb") as handle:
            size = handle.seek(0, os.SEEK_END)
            handle.seek(max(0, size - most))
            data = handle.read(most)
    except OSError:
        return ""
    if size > most:
        data = data.partition(b"\n")[2]
    return data.decode("utf-8", "replace")


def _logs(config: Config) -> dict[str, str]:
    folder, left = config.logging.dir, LOG_BYTES
    texts: dict[str, str] = {}
    for name in (LOG_FILE_NAME, *(f"{LOG_FILE_NAME}.{n}" for n in range(1, MAX_BACKUPS + 1))):
        if left > 0 and (text := _tail(folder / name, left)):
            texts[f"logs/{name}"] = text
            left -= len(text.encode("utf-8"))
    small = [folder / name for name in (PANEL_LOG_NAME, OUTPUT_FILE, STATE_FILE, ACCOUNT_FILE)]
    if os.environ.get("COCBOT_LAUNCHER") == "1":
        small.append(config.root.parent / START_LOG)
    return texts | {f"logs/{p.name}": t for p in small if (t := _tail(p, SMALL_BYTES))}


def _pictures(folder: Path, names: str = "*.png") -> dict[str, bytes]:
    """The newest ones, as many as fit."""
    found = []
    for path in folder.glob(names):
        try:
            found.append((path.stat().st_mtime, path))
        except OSError:
            continue
    pictures: dict[str, bytes] = {}
    left = PICTURE_BYTES
    for _, path in sorted(found, reverse=True)[:PICTURES]:
        try:
            data = path.read_bytes()
        except OSError:
            continue
        if len(data) > left:
            break
        left -= len(data)
        pictures[f"pictures/{path.name}"] = data
    return pictures


def _flat(data: Mapping[str, object], before: str = "") -> dict[str, object]:
    flat: dict[str, object] = {}
    for key, value in data.items():
        if isinstance(value, Mapping):
            flat |= _flat(value, f"{before}{key}.")
        else:
            flat[before + key] = value
    return flat


def _changes(usual: Mapping[str, object], now: Mapping[str, object]) -> list[str]:
    old, new = _flat(usual), _flat(now)
    return [
        f"{key} = {value}  (usual: {old.get(key, 'none')})"
        for key, value in new.items()
        if key not in old or old[key] != value
    ]


def _settings(config: Config, path: Path | None, castle: bool | None) -> list[str]:
    own = path or config.root / "config" / "local.toml"
    lines = [f"From {own.name}:"]
    try:
        usual = tomllib.loads((config.root / "config" / "default.toml").read_text("utf-8"))
        given = tomllib.loads(own.read_text("utf-8")) if own.is_file() else {}
        lines += _changes(usual, given) or ["nothing"]
    except (OSError, ValueError) as exc:
        lines.append(f"not readable: {error_text(exc)}")
    lines += ["", "From what the bot read about the account:"]
    account = load_account(config.logging.dir)
    found = apply_account(config, account) if config.bot.detect_account else config
    lines += _changes(asdict(config), asdict(found)) or ["nothing"]
    choice = {None: "not chosen", True: "on", False: "off"}[castle]
    return [*lines, "", f"In the window: ask the clan for troops: {choice}"]


def look_at_pc(config: Config) -> list[str]:
    """Screens and game window. It only asks Windows and changes nothing."""
    lines = [f"Windows: {platform.version()}"]
    if sys.platform != "win32":
        return lines
    try:
        api = Win32Api()  # first: from here on Windows tells the real sizes
        for screen in Win32Screens().shown():
            size = f"{screen.mode.width}x{screen.mode.height} at {screen.mode.rate} Hz"
            lines.append(f"Screen: {size}{' (main)' if screen.main else ''}")
        windows = api.find_windows(CLASS_PREFIX, config.window.title_prefix)
        if not windows:
            lines.append("Game window: none")
        for window in windows:
            if api.is_minimized(window):
                lines.append("Game window: minimized")
                continue
            picture = api.surface_size(window)
            shown = "not found" if picture is None else f"{picture}, shape {shape_name(picture)}"
            lines.append(f"Game window: {api.client_size(window)}, game picture: {shown}")
    except (BotError, OSError) as exc:
        lines.append(f"not readable: {error_text(exc)}")
    return lines


class Report:
    """Called by the threads of the server; ``said`` is what the page shows about it."""

    def __init__(
        self,
        config: Config,
        config_path: Path | None,
        version: str,
        castle: Callable[[], bool | None] = lambda: None,
        *,
        folders: Callable[[], Iterator[tuple[str, Path]]] = user_folders,
        look: Callable[[Config], Sequence[str]] = look_at_pc,
        now: Callable[[], datetime] = datetime.now,
    ) -> None:
        self._config = config
        self._config_path = config_path
        self._version = version
        self._castle = castle
        self._folders = folders
        self._look = look
        self._now = now
        self._lock = threading.Lock()
        self.said = ""

    def __call__(self) -> None:
        """Never raises: whoever reports a problem is not to get another one."""
        if not self._lock.acquire(blocking=False):
            return  # a second click
        try:
            self.said = ""
            place, path = self._save(self._zip())
            self.said = SAVED.format(place=place, name=path.name)
            log.info(format_event("report_saved", place=place, name=path.name))
        except Exception as exc:
            self.said = FAILED
            log.exception(format_event("report_failed", error=error_text(exc)))
        finally:
            self._lock.release()

    def _zip(self) -> bytes:
        config = self._config
        about = [f"Cocbot {self._version}", f"Made: {self._now():%Y-%m-%d %H:%M:%S}"]
        texts = {
            "about.txt": "\n".join([*about, *self._look(config)]),
            "settings.txt": "\n".join(_settings(config, self._config_path, self._castle())),
            **_logs(config),
        }
        made = io.BytesIO()
        with zipfile.ZipFile(made, "w", zipfile.ZIP_DEFLATED) as archive:
            for name, text in texts.items():
                archive.writestr(name, without_user(text))
            shown = _pictures(config.capture.dir / SUBDIR)
            shown |= _pictures(config.capture.dir / BAR_SUBDIR, "*bar_*.png")
            for name, data in shown.items():
                archive.writestr(name, data)
        return made.getvalue()

    def _save(self, data: bytes) -> tuple[str, Path]:
        """In the first folder that is there and takes it: Windows can protect the Desktop."""
        name = f"cocbot-report-{self._now():%Y%m%d-%H%M%S}.zip"
        problem: OSError = FileNotFoundError("neither Desktop nor Downloads")
        for place, folder in self._folders():
            if not folder.is_dir():
                continue
            part = folder / f"{name}.part"
            try:
                part.write_bytes(data)
                os.replace(part, folder / name)
                return place, folder / name
            except OSError as exc:
                problem = exc
                try:
                    part.unlink(missing_ok=True)
                except OSError:
                    continue
        raise problem
