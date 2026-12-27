"""How runs end because of the screen, in the words of the panel, and what kind of run it is."""

import re
from collections.abc import Collection

from cocbot.control_files import RunState
from cocbot.geometry import Size
from cocbot.window_fit import is_wide

# How runs end that the window has a banner for (``app_text``).
WRONG_SHAPE = (
    "beendet: Das Bild des Spiels hat nicht das Format 16:10, das der Bot braucht. [F] richtet "
    "das: Das Spiel startet neu und der Bildschirm flackert etwa 20 Sekunden lang, auch wenn der "
    "Bot das Spiel später neu starten muss"
)
NO_MODE = (
    "beendet: Dieser Bildschirm kennt keine Größe im Format 16:10, wie 1920x1200 oder 1680x1050. "
    "Der Bot braucht einen anderen Bildschirm, im Querformat"
)
NO_MODE_WIDE = (
    "beendet: Dieser Bildschirm kennt keine Größe im Format 16:10. Gewertete Kämpfe und die Dörfer "
    "im Clankrieg brauchen eine. Betreuen, Farmen und Nachtwelt gehen hier so, wie es ist"
)
NOT_READY = (
    "beendet: Das geht im Format 16:9 noch nicht, der Bot hat nicht weitergemacht. [F] bringt "
    "das Spiel ins Format 16:10: Es startet neu und der Bildschirm flackert etwa 20 Sekunden "
    "lang, auch wenn der Bot das Spiel später neu starten muss"
)
NOT_FIXED = (
    "beendet: Das Bild des Spiels liess sich nicht auf das Format 16:10 bringen. "
    "Bitte den Bot noch einmal starten"
)
TOO_OFTEN = (
    "beendet: Das Spiel musste zu oft neu gestartet werden, dabei hat jedes Mal der Bildschirm "
    "geflackert. Bitte ins Spiel schauen und den Bot dann neu starten"
)
SCREEN_BUSY = (
    "beendet: Der Bildschirm liess sich nicht umstellen, meist wegen eines Programms im Vollbild. "
    "Bitte dieses Programm schließen, oder die Größe in den Anzeigeeinstellungen von Windows noch "
    "einmal wählen. Dann den Bot neu starten"
)
NOT_BACK = (
    "beendet: Die Größe des Bildschirms liess sich nicht zurückstellen. Bitte in den "
    "Anzeigeeinstellungen von Windows selbst wählen"
)
SHAPE_READY = "fertig: Das Spiel hat jetzt das richtige Format"

_NO_MODE_RE = re.compile(r"the screen \(([0-9x, ]+)\) has no 16:10 mode")


def no_mode_but_wide(error: str) -> bool:
    """``error`` says that the screen has no 16:10 size, and it is a 16:9 one: the bot plays
    there, only not everything."""
    found = _NO_MODE_RE.search(error)
    sizes = re.findall(r"(\d+)x(\d+)", found[1]) if found else []
    return bool(sizes) and all(is_wide(Size(int(w), int(h))) for w, h in sizes)


def old_wide_end(error: str, args: str | None) -> bool:
    """A version before 16:9 was read ended every run on such a screen. That says nothing about
    this version, unless the run was asked for the 16:10 shape."""
    return "started on a 16:9 screen" in error and "--fix-screen" not in (args or "").split()


def kind_of(state: RunState) -> set[str]:
    """The switches that make up the mode; an older bot does not write its ``args``."""
    kind = {"--once", "--ranked", "--walls-only"} & set((state.args or "").split())
    if state.attack:
        kind.add("--attack")
    if state.night:
        kind.add("--night")
    return kind


def old_night(flags: Collection[str]) -> bool:
    return "--night" in flags and not {"--night-farm", "--once"} & set(flags)
