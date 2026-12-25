"""Tries the files of ``build_release.py`` in an empty folder, before anyone gets them:

    python scripts/try_release.py dist

first start, update, a broken download, no internet, a version that does not start, and a
bot that is running. Then a stand-in for the bot's window: started without a console, asked
for an update, ending with an error. Nothing here touches the game or the internet, and no
window opens (``COCBOT_QUIET``).
"""

import hashlib
import http.server
import io
import os
import shutil
import stat
import struct
import subprocess
import sys
import tempfile
import threading
import zipfile
from functools import partial
from pathlib import Path


class Quiet(http.server.SimpleHTTPRequestHandler):
    def log_message(self, format: str, *args: object) -> None:
        return None


class Trial:
    def __init__(self, dist: Path, temp: Path) -> None:
        self.web = temp / "web"
        shutil.copytree(dist, self.web)
        self.pc = temp / "Jörgs PC"  # a space and an umlaut are normal in a user's folder
        self.pc.mkdir()
        self.exe = self.pc / "Cocbot.exe"
        shutil.copy(dist / "Cocbot.exe", self.exe)
        self.home = self.pc / "AppData" / "Cocbot"
        self.bot = self.home / "bot"
        self.python = self.home / "runtime" / "python.exe"
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(Quiet, directory=str(self.web))
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}/"

    def start(self, *args: str, url: str | None = None) -> tuple[int, str]:
        return self.click(*(args or ("--version",)), url=url)

    def click(self, *args: str, url: str | None = None) -> tuple[int, str]:
        """Without arguments: what a double click starts."""
        env = {**os.environ, "COCBOT_RELEASES": url or self.url, "COCBOT_HOME": str(self.home)}
        env["COCBOT_QUIET"] = "1"
        env.pop("PYTHONPATH", None)
        done = subprocess.run(
            [str(self.exe), *args], env=env, cwd=self.pc,
            stdin=subprocess.DEVNULL, capture_output=True, timeout=300,
        )  # fmt: skip
        text = (done.stdout + done.stderr).decode("utf-8", "replace")
        print(f"--- code {done.returncode}\n{text.strip()}")
        return done.returncode, text

    def publish(self, version: str, app: bytes | None = None, **other: str) -> None:
        if app is not None:
            (self.web / "app.zip").write_bytes(app)
            other["app_sha256"] = hashlib.sha256(app).hexdigest()
        path = self.web / "version.txt"
        lines = dict(line.split("=", 1) for line in path.read_text("utf-8").splitlines())
        lines |= {"version": version, **other}
        path.write_text("".join(f"{k}={v}\n" for k, v in lines.items()), "utf-8", newline="\n")

    def version(self) -> str:
        return (self.bot / "version.txt").read_text("utf-8").strip()

    def exe_version(self) -> str:
        lines = (self.web / "version.txt").read_text("utf-8").splitlines()
        return dict(line.split("=", 1) for line in lines)["exe_version"]


def is_windows_program(exe: Path) -> bool:
    """Not a console program: Windows opens no console for it."""
    data = exe.read_bytes()
    header = struct.unpack_from("<I", data, 0x3C)[0]
    return struct.unpack_from("<H", data, header + 24 + 68)[0] == 2


def changed_app(app: bytes, name: str, text: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(app)) as old, zipfile.ZipFile(out, "w") as new:
        for item in old.namelist():
            new.writestr(item, text if item == name else old.read(item))
    return out.getvalue()


# Everything a run builds before its first look at the game.
LOAD = """
import time
import numpy as np
from cocbot import account
from cocbot.cli import build_parser
from cocbot.config import load_config
from cocbot.control import make_control
from cocbot.run_cli import _run_registry, build_classifier
config = account.apply_account(load_config(), account.Account(12, 14_000_000, 14_000_000, 1000))
flags = ["--attack", "--upgrade", "--items", "--army", "--research", "--night"]
args = build_parser().parse_args(["run", *flags])
control = make_control(config.logging.dir, args)
_run_registry(args, config, build_classifier(config), control, time.sleep, time.monotonic)
assert not account.tip_open(np.zeros((750, 1200, 3), np.uint8), "gold")
"""


# In place of cocbot/cli.py: notes how it was started, then asks once for an update.
PANEL = """
import ctypes, os, sys
from pathlib import Path
console = ctypes.windll.kernel32.GetConsoleWindow()
skip = os.environ["COCBOT_SKIP_UPDATE"]
Path("logs").mkdir(exist_ok=True)
with Path("logs/panel.txt").open("a", encoding="utf-8") as notes:
    notes.write(f"{sys.argv[1:]} {console} {os.environ['COCBOT_LAUNCHER']} {skip == '*'}\\n")
    if len(sys.argv) > 2:
        raise SystemExit(0)
proof = Path(os.environ["COCBOT_PROOF"])
if skip != "*" and not proof.exists():
    Path("logs/proven.txt").touch()
proof.unlink(missing_ok=True)
raise SystemExit(0 if skip == "*" else 75)
"""


def check(what: str, good: bool) -> None:
    print(f"{'ok  ' if good else 'FAIL'} {what}", flush=True)
    if not good:
        raise SystemExit(1)


def try_panel(trial: Trial, app: bytes) -> None:
    trial.publish("9.1.0", changed_app(app, "src/cocbot/cli.py", PANEL))
    code, _ = trial.click()
    notes = trial.bot / "logs" / "panel.txt"
    expected = ["['panel'] 0 1 False", "['panel'] 0 1 True"]
    check("the window of the bot, twice, without a console",
          code == 0 and notes.read_text("utf-8").splitlines() == expected)  # fmt: skip

    check("it was new until it had shown its window", not (trial.bot / "logs/proven.txt").exists()
          and not (trial.home / "ungeprueft.txt").exists())  # fmt: skip
    trial.start("C:\\my cfg\\", 'a "b"', "panel")
    check("arguments arrive as they were given",
          notes.read_text("utf-8").splitlines()[-1].startswith(
              str(["C:\\my cfg\\", 'a "b"', "panel"])))  # fmt: skip

    notes.unlink()
    trial.publish("9.1.1", changed_app(app, "src/cocbot/cli.py", "raise SystemExit('broken')\n"))
    code, _ = trial.click()
    check("a window that does not start", code == 0 and trial.version() == "9.1.0")
    check("the one before opened", notes.read_text("utf-8").splitlines() == expected)
    # Later than right after the start, and with a second start in between.
    head = "import sys, time\nif 'panel' in sys.argv:\n    "
    second = f"{head}raise SystemExit(77)\n"
    late = f"{head}time.sleep(35)\n    raise SystemExit(76)\n"
    trial.publish("9.1.2", changed_app(app, "src/cocbot/cli.py", second))
    code, _ = trial.click()
    unproven = (trial.home / "ungeprueft.txt").exists()
    check("only a second window: nothing is proven",
          code == 0 and trial.version() == "9.1.2" and unproven)  # fmt: skip
    (trial.bot / "src" / "cocbot" / "cli.py").write_text(late, "utf-8")
    notes.unlink()
    code, _ = trial.click()
    check("a window that never comes up", code == 0 and trial.version() == "9.1.0")
    check("why is written down", "broken" in (trial.home / "start.log").read_text("utf-8"))

    (trial.bot / "src" / "cocbot" / "cli.py").write_text("raise SystemExit(7)\n", "utf-8")
    code, text = trial.click()
    check("an error waits for nobody", code == 1 and "code 7" in text)


def main() -> None:
    dist = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        trial = Trial(dist, Path(temp))
        check("no console for the exe", is_windows_program(trial.exe))
        exe_version = trial.exe_version()
        app = (dist / "app.zip").read_bytes()
        code, text = trial.start()
        first = trial.version()
        check("first start", code == 0 and "cocbot " in text)
        config = trial.bot / "config"
        check(
            "own settings", "detect_account = true" in (config / "default.toml").read_text("utf-8")
        )
        loaded = subprocess.run([str(trial.python), "-c", LOAD], cwd=trial.bot, timeout=300)
        check("templates and settings load", loaded.returncode == 0)
        code, text = trial.start()
        check("second start loads nothing", code == 0 and "Downloading" not in text)

        (config / "local.toml").write_text("[farm]\nmax_attacks = 7\n", "utf-8")
        (trial.bot / "logs").mkdir(exist_ok=True)
        (trial.bot / "logs" / "bot.log").write_text("mine", "utf-8")
        trial.publish("9.0.1", exe_version="99.0.0.0")
        code, text = trial.start()
        check("update", code == 0 and trial.version() == "9.0.1")
        check("the user's files stay", (config / "local.toml").is_file()
              and (trial.bot / "logs" / "bot.log").read_text("utf-8") == "mine")  # fmt: skip
        check("the exe was renewed", (trial.pc / "Cocbot.exe.alt").is_file())
        trial.publish("9.0.1", exe_version=exe_version)

        trial.publish("9.0.2", app_sha256="0" * 64)
        code, text = trial.start()
        check("broken download", code == 0 and trial.version() == "9.0.1")
        code, text = trial.start(url="http://127.0.0.1:9/")
        check("no internet", code == 0 and trial.version() == "9.0.1")

        broken = changed_app(app, "src/cocbot/cli.py", "raise SystemExit(3)\n")
        trial.publish("9.0.3", broken)
        code, text = trial.start()
        check("a version that does not start", code == 0 and trial.version() == "9.0.1")

        code, text = trial.start()
        check("it is not tried again", code == 0 and "Downloading" not in text)

        for path in (trial.home / "alt").rglob("*"):
            path.chmod(stat.S_IREAD)  # OneDrive and old backups mark files like this
        runtime = (trial.web / "runtime.zip").read_bytes()
        bad = changed_app(runtime, "Lib/site-packages/cv2/__init__.py", "raise SystemExit(4)\n")
        (trial.web / "runtime.zip").write_bytes(bad)
        good_sum = hashlib.sha256(runtime).hexdigest()
        trial.publish("9.0.31", app, runtime_sha256=hashlib.sha256(bad).hexdigest())
        code, text = trial.start()
        check("a Python that does not work", code == 0 and trial.version() == "9.0.1")
        (trial.web / "runtime.zip").write_bytes(runtime)

        trial.publish("9.0.4", app, runtime_sha256=good_sum)
        hold = (
            "import sys, time; from pathlib import Path; from cocbot.lock import InputLock\n"
            "with InputLock(Path('logs'), 'a test'):\n print('held', flush=True); sys.stdin.read()"
        )
        holder = subprocess.Popen(
            [str(trial.python), "-c", hold],
            cwd=trial.bot,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
        )
        assert holder.stdout is not None
        check("a bot holds the lock", holder.stdout.readline().strip() == b"held")
        trial.start()
        check("no update under a running bot", trial.version() == "9.0.1")
        holder.communicate(b"")
        trial.start()
        check("the update afterwards", trial.version() == "9.0.4")
        check("versions were different", first != "9.0.4")
        try_panel(trial, app)


if __name__ == "__main__":
    main()
