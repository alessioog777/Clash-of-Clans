"""How a run of ranked battles went, for the panel: its status file and the words for its end.

A battle that may still go on is never called an ordinary end: nothing may be started over it,
and the user has to look at the game first.
"""

from pathlib import Path

from cocbot.control_files import RANKED_REASON, Phase, RunState
from cocbot.ranked_status import RankedStatus, read_status

# By ``control_files.RANKED_ENDS``.
ENDED = {
    "done": "fertig: Die gewerteten Kämpfe sind gemacht",
    "none_left": "beendet: Es sind keine gewerteten Kämpfe mehr übrig",
    "not_signed_up": "beendet: Du bist für die gewerteten Kämpfe nicht angemeldet. Bitte im Spiel "
    "selbst anmelden, der Bot tut das nie",
    "not_open": "beendet: Die Karte der gewerteten Kämpfe war nicht zu lesen. Vielleicht ist das "
    "Turnier vorbei, bitte ins Spiel schauen",
    "not_ranked": "beendet: Das Armeefenster der gewerteten Kämpfe ging nicht auf",
    "army_not_full": "beendet: Für einen gewerteten Kampf fehlen Truppen, Zauber oder Helden",
    "no_battle": "beendet: Es kam kein gewerteter Kampf zustande",
    "interrupted": "beendet: Ein gewerteter Kampf wurde unterbrochen. Er läuft vielleicht noch, "
    "bitte ins Spiel schauen",
    "unsure": "beendet: Ein gewerteter Kampf lief nicht wie erwartet. Bitte ins Spiel schauen",
    "count_unread": "beendet: Die gewerteten Kämpfe sind vorbei, nur die Karte war danach nicht zu "
    "lesen. Bitte im Spiel schauen, wie viele Angriffe übrig sind",
}
CRASHED = "unerwartet beendet: Ein gewerteter Kampf läuft vielleicht noch, bitte ins Spiel schauen"
DRY_RUN = "fertig: Im Probelauf wird kein gewerteter Kampf begonnen"
# After these the user looks at the game before anything else is started.
CUT_OFF = (CRASHED, ENDED["interrupted"])
# A battle that was cut off, once it is over for sure.
CUT_OFF_OVER = (
    "beendet: Ein gewerteter Kampf wurde unterbrochen. Bitte im Spiel schauen, wie er ausging"
)
_NOT_CLEAN = ("interrupted", "unsure", "count_unread")
CLEAN = (*(text for end, text in ENDED.items() if end not in _NOT_CLEAN), DRY_RUN)
# So long after "Attack!" no battle goes on any more, in seconds: the clouds take up to half an
# hour, the battle a few minutes.
OVER_S = 2400.0
# From then on a result is shown with its time.
OLD_S = 600.0
# When the run ended so, the card was read after the last attack: its count is the newest.
_COUNTED = ("done", "none_left", "army_not_full", "not_ranked")


def is_ranked(state: RunState) -> bool:
    return "--ranked" in (state.args or "").split()


def status_of(directory: Path, state: RunState) -> RankedStatus | None:
    """What the run of ``state`` wrote; None for another kind of run, or an older file."""
    status = read_status(directory) if is_ranked(state) else None
    return status if status is not None and status.run_id == state.run_id else None


def in_battle(status: RankedStatus) -> bool:
    """The battle of the last "Attack!" may still go on."""
    if not status.attacks:
        return False
    last = status.attacks[-1]
    return last.stars is None and not last.finished


def last_at(status: RankedStatus) -> float:
    """When the last attack began, or when the run last wrote, without one."""
    return status.attacks[-1].at if status.attacks else status.at


def is_past(ended: str, status: RankedStatus | None, now: float) -> bool:
    """``ended`` speaks of a battle that was cut off, and it is over by ``now``."""
    known = status is not None and bool(status.attacks)
    return ended in CUT_OFF and known and now - last_at(status) >= OVER_S


def ended(state: RunState, status: RankedStatus | None) -> str:
    """Why this ranked run is over; "" when the words for every run fit."""
    if not is_ranked(state):
        return ""
    if state.phase is not Phase.STOPPED:
        return CRASHED if status is None or in_battle(status) else ""
    end = "" if status is None else status.end
    if state.reason.startswith(RANKED_REASON):
        end = state.reason.removeprefix(RANKED_REASON)
    elif end in ("", "unsure") and status is not None and in_battle(status):
        end = "interrupted"  # the village was not seen since
    elif end not in ("interrupted", "unsure") and state.reason != "control":
        return ""  # an error, which matters more, unless it happened to a battle
    if end == "no_battle" and state.dry_run:
        return DRY_RUN
    return ENDED.get(end, ENDED["unsure"]) if end else ""


def counted(status: RankedStatus) -> tuple[int, int] | None:
    """How many attacks of how many are used; None when that is not known for sure."""
    if status.end not in _COUNTED or status.used is None or status.total is None:
        return None
    return status.used, status.total


def unread(status: RankedStatus) -> int:
    """Attacks whose stars are not known."""
    return sum(attack.stars is None for attack in status.attacks)
