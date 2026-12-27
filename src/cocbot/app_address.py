"""The address of the window that is open, for a second start and for the panel after an update."""

import json
import logging
import urllib.request
from dataclasses import dataclass
from http.client import HTTPException
from pathlib import Path

from cocbot.app_server import HEADER, HOST
from cocbot.control_files import write_json
from cocbot.events import error_text, format_event

log = logging.getLogger("cocbot.panel")

ADDRESS_FILE = "address.json"
_ASK_S = 5.0


@dataclass(frozen=True)
class Address:
    port: int
    token: str
    window: int
    # When the panel ended for an update; 0 while it runs.
    left_at: float = 0.0


def read_address(folder: Path) -> Address | None:
    try:
        data = json.loads((folder / ADDRESS_FILE).read_text(encoding="utf-8"))
        address = Address(**data)
    except (OSError, ValueError, TypeError, RecursionError):
        return None
    good = type(address.port) is int and 0 < address.port < 65536 and type(address.window) is int
    good = good and isinstance(address.token, str) and address.token.isascii()
    return address if good and type(address.left_at) in (int, float) else None


def write_address(folder: Path, address: Address) -> None:
    try:
        write_json(folder / ADDRESS_FILE, {**address.__dict__})
    except OSError as exc:
        # Only a second start does not find us then; it opens a panel of its own.
        log.warning(format_event("window_address_failed", error=error_text(exc)))


def ask_for_window(address: Address) -> bool:
    """Ask the panel that runs already to open its window once more."""
    request = urllib.request.Request(
        f"http://{HOST}:{address.port}/{address.token}/api/show",
        data=b"", headers={HEADER: "0"}, method="POST",
    )  # fmt: skip
    # Never through a proxy of this PC.
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(request, timeout=_ASK_S):
            return True
    except (OSError, ValueError, HTTPException):  # also another program at this address
        return False
