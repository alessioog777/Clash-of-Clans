"""Cocbot.exe: it compiles, is a Windows program with an own icon, and proves that it runs.

What it does with a release is tried by ``scripts/try_release.py`` before every release.
"""

import os
import struct
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parents[1]


@pytest.fixture(scope="module")
def scripts():
    with pytest.MonkeyPatch.context() as patch:
        patch.syspath_prepend(str(ROOT / "scripts"))
        import build_release
        import make_icon
        import try_release

        yield build_release, make_icon, try_release


@pytest.fixture(scope="module")
def exe(scripts, tmp_path_factory):
    build_release = scripts[0]
    if not build_release.CSC.exists():
        pytest.skip("needs the C# compiler of Windows")
    path = tmp_path_factory.mktemp("exe") / "Cocbot.exe"
    build_release.build_exe(path)
    return path


def test_the_icon_has_every_size(scripts):
    make_icon = scripts[1]
    data = make_icon.icon()
    kind, count = struct.unpack_from("<HH", data, 2)
    assert (kind, count) == (1, len(make_icon.SIZES))
    end = 6 + 16 * count
    for i, size in enumerate(make_icon.SIZES):
        width, _, _, _, _, bits, length, at = struct.unpack_from("<BBBBHHII", data, 6 + 16 * i)
        assert (width, bits, at) == (size % 256, 32, end)
        end += length
    assert end == len(data)


def test_a_double_click_opens_no_console(scripts, exe):
    assert scripts[2].is_windows_program(exe)


def test_the_check_before_a_renewal_passes_without_a_window(exe, tmp_path):
    """The exe that is replaced runs the new one like this and waits for the exit code."""
    env = {**os.environ, "COCBOT_HOME": str(tmp_path / "home")}
    done = subprocess.run([str(exe), "--selbsttest"], env=env, timeout=60, capture_output=True)
    assert (done.returncode, done.stdout, done.stderr) == (0, b"", b"")
    assert not (tmp_path / "home").exists()


def test_every_file_of_the_launcher_is_short():
    files = sorted((ROOT / "launcher").glob("*.cs"))
    assert files
    for path in files:
        assert len(path.read_text(encoding="utf-8").splitlines()) < 500, path.name
