import sys
import time

import pytest

from cocbot.errors import CommandTimeout, ToolNotFoundError
from cocbot.proc import CommandResult, run_command


def test_stdout_bytes_are_returned_unmodified():
    payload = b"a\nb\r\nc\xff\x89PNG\r\n\x1a\n\x00"
    code = f"import sys; sys.stdout.buffer.write({payload!r})"
    result = run_command([sys.executable, "-c", code], 30)
    assert isinstance(result, CommandResult)
    assert result.stdout == payload
    assert result.returncode == 0
    assert result.argv == (sys.executable, "-c", code)
    assert result.duration_s >= 0


def test_stderr_is_captured_as_bytes():
    code = "import sys; sys.stderr.buffer.write(b'oops\\r\\n')"
    result = run_command([sys.executable, "-c", code], 30)
    assert result.stderr == b"oops\r\n"
    assert result.stdout == b""


def test_non_zero_exit_code_is_returned_not_raised():
    result = run_command([sys.executable, "-c", "raise SystemExit(7)"], 30)
    assert result.returncode == 7


def test_stdin_is_closed():
    code = "import sys; sys.stdout.write(repr(sys.stdin.read()))"
    result = run_command([sys.executable, "-c", code], 30)
    assert result.stdout == b"''"


def test_sleeping_child_raises_command_timeout():
    with pytest.raises(CommandTimeout) as info:
        run_command([sys.executable, "-c", "import time; time.sleep(30)"], 0.5)
    assert info.value.timeout_s == 0.5
    assert info.value.argv[0] == sys.executable
    assert info.value.transient is True


def test_missing_executable_raises_tool_not_found(tmp_path):
    missing = tmp_path / "no-such-tool.exe"
    with pytest.raises(ToolNotFoundError, match="no-such-tool"):
        run_command([str(missing), "list2"], 5)


@pytest.mark.parametrize(("argv", "timeout_s"), [([], 5), ([sys.executable], 0)])
def test_invalid_arguments_are_rejected(argv, timeout_s):
    with pytest.raises(ValueError):
        run_command(argv, timeout_s)


@pytest.mark.parametrize("kind", ["directory", "not a program"])
def test_existing_path_that_cannot_be_executed_raises_tool_not_found(tmp_path, kind):
    target = tmp_path / "tool.exe"
    if kind == "directory":
        target.mkdir()
    else:
        target.write_bytes(b"this is not an executable\n")
    with pytest.raises(ToolNotFoundError, match="cannot execute"):
        run_command([str(target), "list2"], 5)


# A child that starts a long-lived process which inherits its output handles, the way a
# console tool starts a daemon or an emulator.
_SPAWN_DESCENDANT = (
    "import subprocess, sys; "
    "subprocess.Popen([sys.executable, '-c', 'import time; time.sleep(8)'], close_fds=False); "
    "sys.stdout.write('started'); sys.stdout.flush(); "
)


def test_result_does_not_wait_for_a_descendant_that_keeps_the_output_open():
    began = time.monotonic()
    result = run_command([sys.executable, "-c", _SPAWN_DESCENDANT], 30)
    assert time.monotonic() - began < 6
    assert result.returncode == 0
    assert result.stdout == b"started"


def test_timeout_is_enforced_while_a_descendant_keeps_the_output_open():
    code = _SPAWN_DESCENDANT + "import time; time.sleep(60)"
    began = time.monotonic()
    with pytest.raises(CommandTimeout):
        run_command([sys.executable, "-c", code], 1.5)
    assert time.monotonic() - began < 6


def test_large_output_is_captured_completely():
    code = "import sys; sys.stdout.buffer.write(bytes(range(256)) * 20000)"
    result = run_command([sys.executable, "-c", code], 30)
    assert result.stdout == bytes(range(256)) * 20000
