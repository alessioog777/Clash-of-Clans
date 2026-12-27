"""How the user likes the window: the open page, the filter, compact, sound. And one choice for
the bot, which every run started from the panel gets: whether it asks the clan for troops.

The address of the page is another one at every start, so the browser forgets what it keeps for
a page. The choices are in ``<logs>/window/view.json`` instead.
"""

import json
import logging
import threading
from collections.abc import Mapping
from pathlib import Path

from cocbot.control_files import write_json
from cocbot.events import error_text, format_event

log = logging.getLogger("cocbot.panel")

FILE = "view.json"
# Every choice with what it may be; the first is what a new user sees.
CHOICES: Mapping[str, tuple[object, ...]] = {
    "tab": ("overview", "stats", "activity", "about"),
    "compact": (False, True),
    "sound": (False, True),
    "filter": ("all", "battle", "upgrade", "problem"),
    "range": ("today", "week"),
    "metric": ("gold", "elixir", "dark_elixir", "attacks"),
    # None: nothing chosen yet, ``[castle] enabled`` counts.
    "castle": (None, False, True),
}


def _allowed(name: object, value: object) -> bool:
    if not isinstance(name, str) or name not in CHOICES:
        return False
    return any(type(value) is type(each) and value == each for each in CHOICES[name])


class ViewChoices:
    """Read once; written at every change. Used by the threads of the server."""

    def __init__(self, path: Path | None = None) -> None:
        self._path = path
        self._lock = threading.Lock()
        self._values = {name: values[0] for name, values in CHOICES.items()}
        try:
            data = {} if path is None else json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, RecursionError):
            data = {}
        if isinstance(data, dict):
            self._values |= {k: v for k, v in data.items() if _allowed(k, v)}

    @property
    def values(self) -> dict[str, object]:
        with self._lock:
            return dict(self._values)

    def castle(self) -> bool | None:
        value = self.values["castle"]
        return value if isinstance(value, bool) else None

    def choose(self, order: Mapping[str, object]) -> bool:
        """False: not a choice of the page."""
        name, value = order.get("name"), order.get("value")
        if not _allowed(name, value):
            return False
        with self._lock:
            self._values[str(name)] = value
            if self._path is not None:
                try:
                    write_json(self._path, dict(self._values))
                except OSError as exc:
                    log.warning(format_event("window_view_failed", error=error_text(exc)))
        return True
