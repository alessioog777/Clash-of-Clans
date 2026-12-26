"""What the window says about the ranked battles: the question before them and the result."""

from datetime import datetime

from cocbot.app_text import clock
from cocbot.panel_ranked import OLD_S, counted, in_battle, last_at, unread
from cocbot.ranked_status import RankedStatus

TEXT = "Real attacks for your league. You have to be signed up."
TRIAL_TEXT = "A trial run: it only writes down its taps. No attack is made."
QUESTION = "Play ranked attacks?"
TRIAL_QUESTION = "Try out Ranked?"
RULES = (
    "These are real attacks: each one counts for your league, the opponent cannot be skipped and "
    "nothing can be taken back. The bot needs your full army and all heroes, goes for three stars "
    "and plays every battle to its end. It never signs up for you."
)
TRIAL_RULES = (
    "This is a trial run: the bot only writes down what it would tap. No attack is started, and "
    "nothing counts for your league."
)


def _attacks(count: int) -> str:
    return f"{count} ranked {'attack' if count == 1 else 'attacks'}"


def _stars(count: int) -> str:
    return f"{count} {'star' if count == 1 else 'stars'}"


def question(stops: bool, name: str, drops: str, *, trial: bool = False) -> str:
    """The text of the question. ``stops``: a bot goes on and has to stop for it. ``name``: its
    mode, when that one would go on otherwise. ``drops``: what else gets lost.
    ``trial``: the run only logs its taps."""
    rules = TRIAL_RULES if trial else RULES
    if not stops:
        return rules
    text = f"{rules} The bot finishes what it is doing first."
    if name:
        text += f" {name} does not start again afterwards."
    return f"{text} {drops}".strip()


def result(status: RankedStatus, now: datetime) -> tuple[str, str]:
    """The headline and the line below it once the run is over."""
    count = len(status.attacks)
    if not count:
        title = "No ranked attack was made"
    elif unread(status) == count:
        title = f"{_attacks(count)} made"
    else:
        title = f"{_attacks(count)}, {_stars(status.stars)}"
    more = []
    if (used := counted(status)) is not None:
        more.append(f"{used[0]} of {used[1]} attacks of this tournament are used.")
    if missing := unread(status):
        more.append(f"The stars of {_attacks(missing)} were not read.")
    at = last_at(status)
    if now.timestamp() - at >= OLD_S:
        what = "Last attack" if count else "Last look"
        more.append(f"{what}: {clock(datetime.fromtimestamp(at), now)}.")
    return title, " ".join(more)


def progress(status: RankedStatus) -> str:
    """How far a run is that goes on."""
    count = len(status.attacks)
    if in_battle(status):
        so_far = f", {_stars(status.stars)} so far" if count > 1 else ""
        return f"Ranked attack no. {count} of this run{so_far}."
    if not count:
        return ""
    known = "" if unread(status) == count else f", {_stars(status.stars)}"
    return f"{_attacks(count)} made{known}."
