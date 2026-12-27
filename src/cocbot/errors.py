"""Exception hierarchy of the bot.

Every class carries two class attributes:

* ``transient``: a retry of the same operation may succeed.
* ``exit_code``: process exit code used by the command line interface.
"""

from collections.abc import Sequence


class BotError(Exception):
    """Base class for all errors raised on purpose by the bot."""

    transient: bool = False
    exit_code: int = 1


class ConfigError(BotError):
    """The configuration is missing, unreadable or invalid."""

    exit_code = 2


class ToolNotFoundError(BotError):
    """An external executable (ldconsole, adb) does not exist or cannot be executed."""

    exit_code = 3


class CommandTimeout(BotError):
    """An external command did not finish in time."""

    transient = True
    exit_code = 3

    def __init__(self, argv: Sequence[str], timeout_s: float) -> None:
        self.argv = tuple(argv)
        self.timeout_s = timeout_s
        super().__init__(f"command timed out after {timeout_s:g} s: {' '.join(self.argv)}")


class CommandFailed(BotError):
    """An external command returned a non-zero exit code."""

    exit_code = 3

    def __init__(self, argv: Sequence[str], returncode: int, stderr: bytes | str = b"") -> None:
        self.argv = tuple(argv)
        self.returncode = returncode
        if isinstance(stderr, bytes):
            stderr = stderr.decode("utf-8", errors="replace")
        self.stderr = stderr
        detail = " ".join(stderr.split())[:300]
        message = f"command failed with exit code {returncode}: {' '.join(self.argv)}"
        if detail:
            message = f"{message}: {detail}"
        super().__init__(message)


class EmulatorError(BotError):
    """A problem with the LDPlayer instance or with ldconsole."""

    exit_code = 3


class MalformedToolOutput(EmulatorError):
    """ldconsole printed something that is not the expected format."""


class InstanceNotFound(EmulatorError):
    """The dedicated instance does not exist."""


class InstanceNotRunning(EmulatorError):
    """The dedicated instance is stopped or has not finished booting."""

    transient = True


class ProtectedInstanceError(EmulatorError):
    """The configured instance is on the list of protected instances."""


class EmulatorBootTimeout(EmulatorError):
    """The instance did not finish booting before the deadline."""


class WrongResolutionError(EmulatorError):
    """An instance or a frame does not have the configured size."""

    def __init__(self, expected: object, actual: object, detail: str = "") -> None:
        self.expected = expected
        self.actual = actual
        message = f"wrong resolution: expected {expected}, got {actual}"
        if detail:
            message = f"{message} ({detail})"
        super().__init__(message)


class WrongShapeError(WrongResolutionError):
    """The game was started on a screen of another shape: it has to be started anew
    (``window_format``)."""


class AdbError(BotError):
    """A problem reported by adb."""

    exit_code = 3


class DeviceNotFound(AdbError):
    """adb does not know the device."""

    transient = True


class DeviceOffline(AdbError):
    """adb lists the device as offline."""

    transient = True


class DeviceUnauthorized(AdbError):
    """The device refuses the adb connection."""


class AdbServerError(AdbError):
    """The adb server is not reachable or misbehaves."""

    transient = True


class WindowError(BotError):
    """A problem with the game window or a Win32 call."""

    exit_code = 3


class WindowNotFound(WindowError):
    """No visible game window matches the configured class and title prefix."""

    transient = True


class WindowResizing(WindowError):
    """The size of the game window changed at this moment: the user pulls at its edge."""

    transient = True


class ShapeNotReadyError(WindowError):
    """This part of the bot is not known to work on a screen of this shape yet: it was asked
    for, and nothing was done."""

    def __init__(self, what: str) -> None:
        super().__init__(
            f"{what}: not ready on a 16:9 screen yet, nothing was done; "
            "cocbot start --fix-screen gives the game the 16:10 shape"
        )


class WindowMinimized(WindowError):
    """The game window is minimized and could not be restored: no input is sent.

    ``PrintWindow`` may still return normal frames then, but the game ignores every posted
    input. Not a failure of a routine: the supervisor pauses until the window is back.
    """

    transient = True


class ScreenBusyError(WindowError):
    """The size of the screen belongs to another program at this moment, so it must not be
    changed: the start of the game has to wait."""

    transient = True


class ScreenFixError(WindowError):
    """The game could not be brought into the shape the bot reads. Another try does not help."""


class ScreenChangesError(ScreenFixError):
    """The screen was changed so often lately that something else must be wrong."""


class NoScreenModeError(ScreenFixError):
    """No screen the game may use has a mode of that shape."""


class ScreenNotRestoredError(ScreenFixError):
    """The screen still has the size it was given for the start of the game."""


class ScreenshotError(BotError):
    """A screenshot could not be taken."""

    transient = True
    exit_code = 3


class CorruptImageError(ScreenshotError):
    """The screenshot bytes are not a complete PNG image."""


class GameError(BotError):
    """A problem with the game app: it cannot be launched, stopped or found."""

    exit_code = 3


class GameNotInstalled(GameError):
    """The game package is not installed in the instance."""


class GameLaunchTimeout(GameError):
    """The game did not reach the foreground before the deadline."""

    transient = True


class WatchdogGaveUp(BotError):
    """Every recovery step of the watchdog was used up without success."""

    exit_code = 5


class InputError(BotError):
    """Invalid input values such as coordinates outside the screen."""

    exit_code = 1


class VisionError(BotError):
    """Invalid screen definitions, templates or frames."""

    exit_code = 1


class ScoutError(BotError):
    """The scout routine refused a tap: wrong screen, forbidden point or tap budget used up."""

    exit_code = 3


class AttackError(BotError):
    """The attack routine refused an input: unknown target, point outside its area or a
    budget of the run used up."""

    exit_code = 3


class SessionLocked(BotError):
    """The Windows session is locked: the game ignores posted input, so none is sent.

    Not a failure of a routine: the step it interrupts is ended and resumed after the
    session is unlocked.
    """

    transient = True
    exit_code = 6


class InputBusyError(BotError):
    """Another cocbot process holds the input lock of the game."""

    exit_code = 3


class UpgradeError(BotError):
    """The upgrade routine refused an input: a point in a forbidden area, an unknown
    target or a budget of the call used up."""

    exit_code = 3


class UpgradeConfigError(ConfigError, ValueError):
    """The ``[upgrade]`` section or ``config/upgrade.toml`` is invalid; names the field."""
