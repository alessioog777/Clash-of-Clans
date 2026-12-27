import shutil
import subprocess
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[1]
MAX_LINES = 500
FORBIDDEN_IN_SRC = (
    "kill-server",
    "quitall",
    "--imei",
    "--androidid",
    "--mac",
    # The window backend never synthesizes hardware input and never takes the focus.
    "SendInput",
    "mouse_event",
    "keybd_event",
    "SetCursorPos",
    "SetForegroundWindow",
)
ALLOWED_TRACKED = {
    "src",
    "tests",
    "config",
    "scripts",
    "launcher",
    "pyproject.toml",
    "README.md",
    "AGENTS.md",
    "GEMINI.md",
    "NOTICE",
    ".gitignore",
    ".github",
}
TEXT_SUFFIXES = {".py", ".toml", ".txt", ".md", ".cfg", ".ini", ".json"}


def python_files() -> list[Path]:
    files: list[Path] = []
    for folder in ("src", "tests", "scripts"):
        files.extend(sorted((REPO_ROOT / folder).rglob("*.py")))
    return files


def source_text_files() -> list[Path]:
    return sorted(
        path
        for path in (REPO_ROOT / "src" / "cocbot").rglob("*")
        if path.is_file() and path.suffix in TEXT_SUFFIXES
    )


def test_the_file_lists_are_not_empty():
    assert len(python_files()) > 20
    assert len(source_text_files()) >= 15


@pytest.mark.parametrize("path", python_files(), ids=lambda p: p.relative_to(REPO_ROOT).as_posix())
def test_python_file_has_fewer_than_500_lines(path):
    line_count = len(path.read_text(encoding="utf-8").splitlines())
    assert line_count < MAX_LINES, f"{path} has {line_count} lines"


@pytest.mark.parametrize(
    "path", source_text_files(), ids=lambda p: p.relative_to(REPO_ROOT).as_posix()
)
def test_source_file_contains_no_forbidden_command(path):
    text = path.read_text(encoding="utf-8")
    for needle in FORBIDDEN_IN_SRC:
        assert needle not in text, f"{path} contains {needle!r}"


def test_subprocess_is_imported_only_by_proc():
    offenders = [
        path.name
        for path in sorted((REPO_ROOT / "src" / "cocbot").rglob("*.py"))
        if "subprocess" in path.read_text(encoding="utf-8") and path.name != "proc.py"
    ]
    assert offenders == []


def test_ctypes_is_imported_only_by_the_two_windows_modules():
    """``win32`` and ``win32_place`` for the game window, ``panel_input`` for the panel."""
    allowed = {"win32.py", "win32_place.py", "panel_input.py"}
    offenders = [
        path.name
        for path in sorted((REPO_ROOT / "src" / "cocbot").rglob("*.py"))
        if "ctypes" in path.read_text(encoding="utf-8") and path.name not in allowed
    ]
    assert offenders == []


def test_pictures_are_read_from_any_path():
    """``cv2.imread`` fails for a user called Jörg (``images.read_image``)."""
    offenders = [
        path.name
        for path in sorted((REPO_ROOT / "src" / "cocbot").glob("*.py"))
        if "cv2.imread(" in path.read_text(encoding="utf-8")
    ]
    assert offenders == []


def test_only_the_allowed_files_sit_in_the_repo_root():
    tracked_candidates = {
        path.name
        for path in REPO_ROOT.iterdir()
        if path.is_file() and not path.name.startswith(".")
    }
    assert tracked_candidates <= {"pyproject.toml", "README.md", "AGENTS.md", "GEMINI.md", "NOTICE"}


def test_git_tracks_nothing_outside_the_allowed_top_level_entries():
    """Catches tool state, databases or notes that were added to the index by accident."""
    git = shutil.which("git")
    if git is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    listed = subprocess.run(
        [git, "-C", str(REPO_ROOT), "ls-files", "-z"], capture_output=True, check=True, timeout=30
    ).stdout.decode("utf-8")
    top_level = {name.split("/", 1)[0] for name in listed.split("\0") if name}
    assert top_level <= ALLOWED_TRACKED
