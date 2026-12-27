"""Structured log lines and the split of bot errors into fatal and recoverable ones."""

import json

from cocbot.errors import (
    BotError,
    ConfigError,
    DeviceUnauthorized,
    GameNotInstalled,
    InputError,
    InstanceNotFound,
    ProtectedInstanceError,
    ScreenFixError,
    ShapeNotReadyError,
    ToolNotFoundError,
    VisionError,
    WatchdogGaveUp,
    WrongResolutionError,
)

# Errors that no restart can cure: wrong setup, wrong input or a bug.
_FATAL = (
    ConfigError,
    ToolNotFoundError,
    ProtectedInstanceError,
    InstanceNotFound,
    WrongResolutionError,
    DeviceUnauthorized,
    GameNotInstalled,
    VisionError,
    InputError,
    WatchdogGaveUp,
    ScreenFixError,
    ShapeNotReadyError,
)


def format_event(event: str, **fields: object) -> str:
    """Format one structured log line: ``event=<name> key=value ...`` in keyword order."""
    parts = [f"event={event}"]
    for key, value in fields.items():
        text = f"{value:.1f}" if isinstance(value, float) else str(value)
        if text == "" or any(char.isspace() or char in '"=' for char in text):
            text = json.dumps(text)
        parts.append(f"{key}={text}")
    return " ".join(parts)


def is_fatal(exc: BotError) -> bool:
    """Whether ``exc`` ends the run at once instead of being handed to the watchdog."""
    return isinstance(exc, _FATAL)


def error_text(exc: BaseException) -> str:
    """One line of at most 300 characters for ``exc``, for a log field."""
    return " ".join(str(exc).split())[:300]
