"""Tries the files of ``build_release.py`` in an empty folder, before anyone gets them:

    python scripts/try_release.py dist

first start, update, a broken download, no internet, a version that does not start, and a
bot that is running. Nothing here touches the game or the internet.
"""

import hashlib
import http.server
import io
import os
import shutil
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
        self.pc = temp / "Mein PC"  # a space and more is normal in a user's folder
        self.pc.mkdir()
        self.exe = self.pc / "Cocbot.exe"
        shutil.copy(dist / "Cocbot.exe", self.exe)
        self.bot = self.pc / "Cocbot-Daten" / "bot"
        server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), partial(Quiet, directory=str(self.web))
        )
        threading.Thread(target=server.serve_forever, daemon=True).start()
        self.url = f"http://127.0.0.1:{server.server_port}/"

    def start(self, *args: str, url: str | None = None) -> tuple[int, str]:
        env = {**os.environ, "COCBOT_RELEASES": url or self.url}
        env.pop("PYTHONPATH", None)
        done = subprocess.run(
            [str(self.exe), *(args or ("--version",))], env=env, cwd=self.pc,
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


def changed_app(app: bytes, name: str, text: str) -> bytes:
    out = io.BytesIO()
    with zipfile.ZipFile(io.BytesIO(app)) as old, zipfile.ZipFile(out, "w") as new:
        for item in old.namelist():
            new.writestr(item, text if item == name else old.read(item))
    return out.getvalue()


def check(what: str, good: bool) -> None:
    print(f"{'ok  ' if good else 'FAIL'} {what}", flush=True)
    if not good:
        raise SystemExit(1)


def main() -> None:
    dist = Path(sys.argv[1]).resolve()
    with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as temp:
        trial = Trial(dist, Path(temp))
        app = (dist / "app.zip").read_bytes()
        code, text = trial.start()
        first = trial.version()
        check("first start", code == 0 and "cocbot " in text)
        config = trial.bot / "config"
        check(
            "own settings", "detect_account = true" in (config / "default.toml").read_text("utf-8")
        )
        code, text = trial.start()
        check("second start loads nothing", code == 0 and "wird geladen" not in text)

        (config / "local.toml").write_text("[farm]\nmax_attacks = 7\n", "utf-8")
        (trial.bot / "logs").mkdir(exist_ok=True)
        (trial.bot / "logs" / "bot.log").write_text("mine", "utf-8")
        trial.publish("9.0.1", exe_version="2.0.0.0")
        code, text = trial.start()
        check("update", code == 0 and trial.version() == "9.0.1")
        check("the user's files stay", (config / "local.toml").is_file()
              and (trial.bot / "logs" / "bot.log").read_text("utf-8") == "mine")  # fmt: skip
        check("the exe was renewed", (trial.pc / "Cocbot.exe.alt").is_file())
        trial.publish("9.0.1", exe_version="1.0.0.0")

        trial.publish("9.0.2", app_sha256="0" * 64)
        code, text = trial.start()
        check("broken download", code == 0 and trial.version() == "9.0.1")
        code, text = trial.start(url="http://127.0.0.1:9/")
        check("no internet", code == 0 and trial.version() == "9.0.1")

        broken = changed_app(app, "src/cocbot/cli.py", "raise SystemExit(3)\n")
        trial.publish("9.0.3", broken)
        code, text = trial.start()
        check("a version that does not start", code == 0 and trial.version() == "9.0.1")

        trial.publish("9.0.4", app)
        hold = (
            "import sys, time; from pathlib import Path; from cocbot.lock import InputLock\n"
            "with InputLock(Path('logs'), 'a test'):\n print('held', flush=True); sys.stdin.read()"
        )
        python = trial.pc / "Cocbot-Daten" / "runtime" / "python.exe"
        holder = subprocess.Popen(
            [str(python), "-c", hold], cwd=trial.bot, stdin=subprocess.PIPE, stdout=subprocess.PIPE
        )
        assert holder.stdout is not None
        check("a bot holds the lock", holder.stdout.readline().strip() == b"held")
        trial.start()
        check("no update under a running bot", trial.version() == "9.0.1")
        holder.communicate(b"")
        trial.start()
        check("the update afterwards", trial.version() == "9.0.4")
        check("versions were different", first != "9.0.4")


if __name__ == "__main__":
    main()
