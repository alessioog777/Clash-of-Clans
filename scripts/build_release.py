"""Builds the files of one release of Cocbot.exe (Windows only).

    python scripts/build_release.py 1.0.0 dist

``dist`` then holds what ``launcher/Cocbot.cs`` downloads: ``version.txt`` with the names and
SHA-256 sums, ``app.zip`` (src and config), ``runtime.zip`` (Python with its two packages)
and ``Cocbot.exe`` (from ``launcher``). ``.github/workflows/release.yml`` runs this for a
tag ``v*``.

The configuration in ``app.zip`` differs from the one in the repository: ``SETTINGS`` switches
on what is off by default. A user's own ``config/local.toml`` still wins over it.
"""

import argparse
import hashlib
import io
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.request
import zipfile
from pathlib import Path

from make_icon import write_icon

ROOT = Path(__file__).resolve().parents[1]
PYTHON_URL = "https://www.python.org/ftp/python/3.12.10/python-3.12.10-embed-amd64.zip"
PYTHON_SHA256 = "4acbed6dd1c744b0376e3b1cf57ce906f9dc9e95e68824584c8099a63025a3c3"
PACKAGES = ("numpy==2.5.5", "opencv-python==5.1.0.95")
SEARCH_PATH = ("python312.zip", ".", "Lib\\site-packages", "..\\bot\\src")
CSC = Path("C:/Windows/Microsoft.NET/Framework64/v4.0.30319/csc.exe")
# One date for every file, so that the same runtime is the same zip in every release.
ZIP_DATE = (2026, 1, 1, 0, 0, 0)

# File -> table -> key -> value.
SETTINGS: dict[str, dict[str, dict[str, str]]] = {
    "default.toml": {
        "bot": {"detect_account": "true"},
        "farm": {"full_interval_s": "3600"},
        "upgrade": {"resources": '["gold", "elixir"]'},
        "upgrade.menu": {
            "enabled": "true",
            "decide_only": "false",
            "supervised": "true",
            "menu_max_total": "50",
            "walls_first_when_full": "true",
            "walls_keep_builder": "true",
            "use_wall_rings": "true",
            "walls_select_row": "true",
        },
        "apprentice": {"enabled": "true"},
        "equipment": {"enabled": "true"},
        # Both count for town hall 12 only (``account.apply_account``).
        "opponent": {"mode": '"use"', "good_first": "61", "avoid_loaded_eagle": "true"},
        # Air defenses of town hall 14 too: with an earthquake each they take the same three
        # lightning spells as those of town hall 12.
        "zap": {"mode": '"use"', "air_defense_hitpoints": "1650"},
        "edge_points": {"mode": '"shadow"', "anchor": '"use"', "step_out": '"use"'},
        "rewards": {"enabled": "true", "dry_run": "false"},
        "night": {
            "enabled": "true",
            "dry_run": "false",
            "interval_s": "7200",
            "until_star_bonus": "false",
            "max_battles_per_day": "20",
            "ability_spread_s": "15",
            "hero_hold_s": "40",
            # A fresh copter for the second stage: 3.46 instead of 2.86 stars a battle.
            "swap_hero": "true",
            "swap_below": "1",
        },
    },
    "army.toml": {"": {"enabled": "true", "dry_run": "false"}},
    "items.toml": {
        "items": {"enabled": "true", "dry_run": "false", "builder_use_without_times": "true"}
    },
    "research.toml": {"research": {"enabled": "true", "dry_run": "false"}},
    "obstacles.toml": {
        "obstacles": {
            "enabled": "true",
            "dry_run": "false",
            "max_per_day": "60",
            "remove_event_trees": "true",
        }
    },
}


def with_settings(text: str, settings: dict[str, dict[str, str]]) -> str:
    """``text`` (TOML, one line per value) with the given values; every key must be there."""
    missing = {(table, key) for table, keys in settings.items() for key in keys}
    lines, table = [], ""
    for line in text.splitlines():
        header = re.fullmatch(r"\[([a-z_.]+)\]\s*", line)
        entry = re.match(r"([a-z_]+) = ", line)
        if header:
            table = header[1]
        elif entry and (table, entry[1]) in missing:
            missing.discard((table, entry[1]))
            line = f"{entry[1]} = {settings[table][entry[1]]}"
        lines.append(line)
    if missing:
        raise SystemExit(f"not in the configuration: {sorted(missing)}")
    return "\n".join(lines) + "\n"


def app_files(root: Path) -> dict[str, bytes]:
    """The tracked files of src and config, the latter with ``SETTINGS``."""
    listed = subprocess.run(
        ["git", "ls-files", "-z", "src", "config"], cwd=root, check=True, capture_output=True
    ).stdout.decode()
    names = [name for name in listed.split("\0") if name]
    files = {name: (root / name).read_bytes() for name in names}
    if "config/local.toml" in files:
        raise SystemExit("config/local.toml belongs to one PC only")
    for name, settings in SETTINGS.items():
        path = f"config/{name}"
        files[path] = with_settings(files[path].decode("utf-8"), settings).encode("utf-8")
    return files


def write_zip(target: Path, files: dict[str, bytes]) -> None:
    with zipfile.ZipFile(target, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as archive:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, ZIP_DATE)
            info.compress_type = zipfile.ZIP_DEFLATED
            archive.writestr(info, files[name])


def runtime_files() -> dict[str, bytes]:
    with urllib.request.urlopen(PYTHON_URL, timeout=120) as answer:
        python = answer.read()
    if hashlib.sha256(python).hexdigest() != PYTHON_SHA256:
        raise SystemExit("the Python download has another checksum")
    with zipfile.ZipFile(io.BytesIO(python)) as archive:
        files = {name: archive.read(name) for name in archive.namelist()}
    files["python312._pth"] = "\r\n".join(SEARCH_PATH).encode() + b"\r\n"
    with tempfile.TemporaryDirectory() as temp:
        target = Path(temp) / "packages"
        command = [
            sys.executable, "-m", "pip", "install", "--quiet", "--no-deps", "--no-compile",
            "--only-binary", ":all:", "--platform", "win_amd64", "--python-version", "3.12",
            "--target", str(target), *PACKAGES,
        ]  # fmt: skip
        subprocess.run(command, check=True)
        shutil.rmtree(target / "bin", ignore_errors=True)
        for path in target.rglob("*"):
            inner = path.relative_to(target).as_posix()
            if path.name == "RECORD":
                continue  # sums of generated files: another runtime.zip with every build
            if path.is_file() and "/tests/" not in inner and "__pycache__" not in inner:
                files[f"Lib/site-packages/{inner}"] = path.read_bytes()
    return files


def launcher_version(source: str) -> str:
    match = re.search(r'AssemblyFileVersion\("([0-9.]+)"\)', source)
    if match is None:
        raise SystemExit("launcher/Cocbot.cs has no AssemblyFileVersion")
    return match[1]


def build_exe(target: Path) -> None:
    references = (
        "System.IO.Compression.dll",
        "System.IO.Compression.FileSystem.dll",
        "System.Drawing.dll",
        "System.Windows.Forms.dll",
    )
    with tempfile.TemporaryDirectory() as temp:
        icon = Path(temp) / "cocbot.ico"
        write_icon(icon)
        # winexe: a double click opens no console.
        command = [
            str(CSC), "/nologo", "/optimize", "/target:winexe", "/codepage:65001",
            f"/out:{target}", f"/win32icon:{icon}",
            *(f"/reference:{name}" for name in references),
            *(str(path) for path in sorted((ROOT / "launcher").glob("*.cs"))),
        ]  # fmt: skip
        subprocess.run(command, check=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("version")
    parser.add_argument("out", type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"\d+\.\d+\.\d+", args.version):
        raise SystemExit("the version must look like 1.2.3")
    args.out.mkdir(parents=True, exist_ok=True)
    write_zip(args.out / "app.zip", app_files(ROOT))
    write_zip(args.out / "runtime.zip", runtime_files())
    build_exe((args.out / "Cocbot.exe").resolve())
    lines = [f"version={args.version}"]
    for key, name in (("app", "app.zip"), ("runtime", "runtime.zip"), ("exe", "Cocbot.exe")):
        data = (args.out / name).read_bytes()
        lines += [f"{key}={name}", f"{key}_sha256={hashlib.sha256(data).hexdigest()}"]
    source = (ROOT / "launcher" / "Cocbot.cs").read_text(encoding="utf-8")
    lines.append(f"exe_version={launcher_version(source)}")
    (args.out / "version.txt").write_text("\n".join(lines) + "\n", encoding="utf-8", newline="\n")
    print("\n".join(lines))


if __name__ == "__main__":
    main()
