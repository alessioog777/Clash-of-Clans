"""What the page of the clan war says, in English like the window. The lines about safety and
the results are short: they have to fit into the narrowest terminal."""

import unicodedata

from cocbot.app_english import MODE_NAMES, english
from cocbot.panel_run import Mode, RunStatus, RunView
from cocbot.panel_view import Line, Style
from cocbot.war_config import WarAttack
from cocbot.war_files import MAX_STARS, ListPhase, TargetCode, TargetResult, WarBase, WarList
from cocbot.war_status import NOT_IN_WAR, Part, WarNow, WarState, part_text, phase_text, span

NOT_BUILT = "It does not attack."
PREVIEW = "PREVIEW: the bot only finds the base."
CHOOSE = "BATTLE DAY: choose a target."
# What the bot does with it, by ``[war] attack``.
DOES = {
    WarAttack.OFF: NOT_BUILT,
    WarAttack.DRY: 'TEST: all but the tap on "Attack!".',
    WarAttack.ON: "The bot ATTACKS the one you pick.",
}
NO_WAR = "No war is running."
# Why no target can be chosen, by the line above it.
WHY_NOT = {
    NOT_IN_WAR: "You cannot choose a target.",
    NO_WAR: "There is no target to choose.",
}
# Shown while the page only repeats what was seen before: the file does not know the account.
OTHER_ACCOUNT = "Another account now? [R] reads it again."
# The bot stops for a new version while the page is open beside it.
UPDATE = ("New version: the bot finishes up,", "then everything carries on by itself.")
# A plan for a friend is being made (``war_friend``).
PLANNING = "Looking at our member and at the enemy base. Nothing is attacked ..."
PART_UNKNOWN = "Not certain if you are in this war: the map did not say it."
PHASES = {
    ListPhase.PREPARATION: "Preparation day",
    ListPhase.BATTLE: "Battle day",
    ListPhase.ENDED: "War ended",
    ListPhase.UNKNOWN: "Phase not recognised",
}
# The panel hands its messages over in German (``app_english``). This one names keys, which the
# window has not.
NO_REACTION = "Der Bot reagiert nicht. [Esc], dann [H] beendet ihn hart."
# How a refused choice begins there: the window knows these words only until it has its own.
_NO_RESULT = "Kein Ergebnis. "
_OWN = {NO_REACTION: "The bot does not react. [Esc], then [H] ends it."} | {
    _NO_RESULT + text: text for text in WHY_NOT.values()
}

# What became of the chosen base (after "No. 3", or alone), and what to do now.
_AGAIN = "Please choose again."
_READ = "Please read again with [R]."
_RESULTS = {
    TargetCode.FOUND: ("is found and open.", NOT_BUILT),
    TargetCode.NAME_UNSURE: ("is open, name not confirmed.", NOT_BUILT),
    TargetCode.NO_PICK: ("not checked: choice is gone.", _AGAIN),
    TargetCode.OTHER_LIST: ("not checked: the list is new.", _AGAIN),
    TargetCode.EXPIRED: ("not checked: choice too old.", _AGAIN),
    TargetCode.USED: ("not checked: already used up.", _AGAIN),
    TargetCode.NOT_CLAIMED: ("not checked: file is locked.", _AGAIN),
    TargetCode.OTHER_WAR: ("not checked: another war.", _READ),
    TargetCode.NOT_REACHED: ("was not found in the game.", "Nothing was attacked."),
    TargetCode.OTHER_NAME: ("has another name now.", _READ),
    TargetCode.UNKNOWN_SCREEN: ("cancelled: unknown screen.", "The picture is saved."),
    TargetCode.STOPPED: ("cancelled: you stopped it.", ""),
    TargetCode.FAILED: ("cancelled: an error.", "More is in the log."),
    TargetCode.ATTACKED: ("was attacked.", "The battle is over."),
    TargetCode.ATTACK_UNSURE: (
        "was perhaps attacked, not sure.",
        "Look at the game before you pick.",
    ),
    TargetCode.NO_TROOPS: ("was attacked, no troop placed.", "Please look at the game."),
    TargetCode.NOT_ATTACKED: ("not attacked, though found.", "Not all was certain: see the log."),
    TargetCode.ARMY_NOT_FULL: ("not attacked: army not full.", "Troops, spells, heroes?"),
}


def _cells(char: str) -> int:
    """How many columns ``char`` takes at most. Terminals differ outside the common
    scripts; a line that is one column too long would move all rows below it."""
    if unicodedata.combining(char):
        return 0
    return 1 if ord(char) < 0x0600 else 2


def clip(text: str, room: int) -> str:
    """``text`` in at most ``room`` columns, with "..." where something is missing."""
    if sum(map(_cells, text)) <= room:
        return text
    used, kept = 3, ""
    for char in text:
        used += _cells(char)
        if used > room:
            break
        kept += char
    return kept + "..."


def shown(text: str) -> str:
    """A message of the panel in English; one that is not known stays as it is."""
    return _OWN.get(text) or english(text) or text


def no_target(war: WarList | None, status: WarNow | None) -> str:
    """Why no base of ``war`` may be chosen, "" when one may be. The map may have said it to
    another job than the one that read the list, so either is enough."""
    if (war is not None and war.spectator is True) or (
        status is not None and status.part is Part.WATCHING
    ):
        return NOT_IN_WAR
    ended = war is not None and war.phase is ListPhase.ENDED
    return NO_WAR if ended or (status is not None and status.state is WarState.NO_WAR) else ""


def refusal(why: str) -> str:
    """The message of the page when an enemy is chosen although ``why`` forbids it."""
    return _NO_RESULT + WHY_NOT[why]


def known_lines(war: WarList | None, status: WarNow | None, at: float) -> list[Line]:
    """The phase and the part in it, on two lines. That we are not in the war is said above."""
    refused = no_target(war, status)
    if status is None:
        if war is None:
            return [Line("Clan war: not looked at yet.", Style.DIM), Line("")]
        return [Line(PHASES[war.phase]), Line("" if refused else PART_UNKNOWN, Style.WARN)]
    phase = f"{phase_text(status, at)}  (seen {span(at - status.at)} ago)"
    part = "" if refused else part_text(status)
    if part and status.part is Part.UNKNOWN:
        part = PART_UNKNOWN
    return [Line(phase), Line(part, Style.WARN)]


def lost_single(view: RunView) -> Mode | None:
    """A run of one attack or of ranked ones: once it stops, nothing makes those that have not
    begun."""
    single = view.mode in (Mode.SINGLE, Mode.NIGHT_SINGLE, Mode.RANKED, Mode.RANKED_ONE)
    return view.mode if single and view.status is not RunStatus.STOPPED else None


def dropped(view: RunView, next_mode: Mode | None) -> str:
    """What a stop for the page takes away for good, in the narrowest line; "" when nothing."""
    if next_mode is not None:
        return f"Dropped: {MODE_NAMES[next_mode]}."
    single = lost_single(view)
    return "" if single is None else f"Dropped if not begun: {MODE_NAMES[single]}."


def too_early(status: WarNow | None) -> bool:
    """Preparation Day: no picture has shown the panel of one of our own bases then."""
    return status is not None and status.state is WarState.PREPARATION


def stars_text(base: WarBase) -> str:
    return f"{'?' if base.stars is None else base.stars}/{MAX_STARS}"


def question(
    base: WarBase | None, drops: str = "", attack: WarAttack = WarAttack.OFF
) -> tuple[list[Line], str, str]:
    """The question about ``base``, or whether the bot may stop so that the enemies are read
    again (None), which loses ``drops``. With its two answers."""
    if base is None:
        return (
            [
                Line("Read again? The bot stops for it.", Style.WARN),
                Line("It finishes what it is doing first."),
                Line(drops, Style.WARN),
            ],
            "[Y] yes, read",
            "[N] no",
        )
    name = f' "{clip(base.name, 16)}"' if base.name else ""
    if attack is WarAttack.ON:
        return (
            [
                Line(f"ATTACK no. {base.number}{name} ({stars_text(base)})?", Style.WARN),
                Line("Full army, but the castle may be empty."),
                Line("It cannot be taken back.", Style.WARN),
            ],
            "[Y] yes, attack",
            "[N] no, another",
        )
    return (
        [
            Line(f"Look at no. {base.number}{name} ({stars_text(base)})?", Style.WARN),
            Line("It only opens this base and stops." if attack is WarAttack.OFF
                 else DOES[attack]),
            Line("Nothing is attacked.", Style.WARN),
        ],
        "[Y] yes, look",
        "[N] no, another",
    )  # fmt: skip


def busy_lines(busy: str, drops: str) -> list[Line]:
    return [Line(shown(busy), Style.WARN), Line(drops, Style.WARN), Line(""), Line("[Esc] back")]


def friend_lines(
    member: int | None, typed: str, status: WarNow | None, drops: str = ""
) -> list[Line]:
    """The two questions of "Plan for a friend". After the second one the bot stops, which
    loses ``drops``."""
    if member is None:
        return [
            Line("Plan for a friend: which army, how to attack."),
            Line("His number on OUR war map?"),
            Line(f"Number + Enter: {typed}_"),
            Line("[Esc] cancel", Style.DIM),
        ]
    asked = [
        Line(f"No. {member} against which ENEMY number?"),
        Line(f"Number + Enter: {typed}_"),
    ]
    if drops:
        asked = [
            Line(drops, Style.WARN),
            Line(f"No. {member} against ENEMY number + Enter: {typed}_"),
        ]
    return [
        Line("Bot stops; may fail before battle day." if too_early(status)
             else "The bot stops for it and only looks.", Style.WARN),
        *asked,
        Line("Enter alone: the last plan  [Esc] back", Style.DIM),
    ]  # fmt: skip


def result_text(result: TargetResult) -> tuple[str, str]:
    """The end of the last target job, on two lines."""
    what, then = _RESULTS[result.code]
    if result.number is None:  # a pick that was refused before it was read
        return what[0].upper() + what[1:], then
    if result.stars is not None and result.code is TargetCode.ATTACKED:
        percent = "" if result.percent is None else f", {result.percent}%"
        what = f"attacked: {result.stars} of {MAX_STARS} stars{percent}."
    return f"No. {result.number} {what}", then


def news(message: str, update: bool, beside: bool, result: TargetResult | None) -> tuple[str, str]:
    """The two lines above the keys: the answer to the last order comes first."""
    if message:
        return shown(message), UPDATE[0].rstrip(",") if update else ""
    if update:
        return UPDATE
    if beside:
        return OTHER_ACCOUNT, ""
    return ("", "") if result is None else result_text(result)
