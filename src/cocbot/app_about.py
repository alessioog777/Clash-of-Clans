"""What the window says about this copy of Cocbot: its version and whether it is the newest."""

import time
from collections.abc import Callable
from datetime import datetime

from cocbot import __version__
from cocbot.account import load_account
from cocbot.app_text import clock
from cocbot.config import Config
from cocbot.updates import Updater


class About:
    """Called once per look. ``updater`` is None when Cocbot.exe did not start the panel."""

    def __init__(
        self, config: Config, updater: Updater | None, *, now: Callable[[], float] = time.time
    ) -> None:
        self._config = config
        self._updater = updater
        self._now = now
        try:
            released = (config.root / "version.txt").read_text(encoding="utf-8").strip()
        except (OSError, ValueError):
            released = ""
        self.version = released or __version__

    def __call__(self) -> dict[str, object]:
        state, text, more = self._newest()
        return {
            "version": self.version,
            "state": state,
            "text": text,
            "more": more,
            "town_hall": self._town_hall(),
            # What counts until the user has chosen in the window.
            "castle": self._config.castle.enabled,
        }

    def _town_hall(self) -> int:
        """0: not read."""
        if not self._config.bot.detect_account:
            return 0
        return load_account(self._config.logging.dir).town_hall

    def _newest(self) -> tuple[str, str, str]:
        updater = self._updater
        if updater is None:
            return (
                "off",
                "This copy is not updated by itself",
                "Only Cocbot.exe loads new versions.",
            )
        if updater.found:
            return (
                "found",
                f"Version {updater.found} is ready",
                "It is installed as soon as the bot has finished what it is doing.",
            )
        if updater.checked_at is None:
            return (
                "unknown",
                "Not checked yet",
                "Cocbot looks for a new version at every start and about once an hour.",
            )
        at = clock(datetime.fromtimestamp(updater.checked_at), datetime.fromtimestamp(self._now()))
        if updater.refused:
            return (
                "refused",
                f"Version {updater.refused} could not be installed",
                "Cocbot keeps the version that works and waits for the next one.",
            )
        return "newest", "You have the newest version", f"Last checked: {at}"
