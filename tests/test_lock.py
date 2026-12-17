"""The input lock: one command at a time sends input to the game."""

import pytest

from cocbot.errors import InputBusyError, InputError
from cocbot.lock import LOCK_FILE_NAME, InputLock


def test_a_second_holder_is_refused_until_the_first_is_done(tmp_path):
    directory = tmp_path / "logs"
    with InputLock(directory, "scouting") as lock:
        assert lock.path == directory / LOCK_FILE_NAME and lock.path.exists()
        with pytest.raises(InputBusyError, match="stop it before tapping") as caught:
            InputLock(directory, "tapping").__enter__()
        assert caught.value.exit_code == 3
    with InputLock(directory, "tapping"):
        pass


def test_the_lock_is_released_when_the_block_raises(tmp_path):
    with pytest.raises(KeyboardInterrupt), InputLock(tmp_path, "scouting"):
        raise KeyboardInterrupt
    with InputLock(tmp_path, "scouting"):
        pass


def test_another_directory_is_another_lock(tmp_path):
    with InputLock(tmp_path / "a", "x"), InputLock(tmp_path / "b", "y"):
        pass


def test_a_lock_file_that_cannot_be_opened_is_an_input_error(tmp_path):
    (tmp_path / "logs").write_text("a file, not a directory", encoding="utf-8")
    with pytest.raises(InputError, match="cannot open the lock file"):
        InputLock(tmp_path / "logs", "scouting").__enter__()
