"""What the window says about problems, times and numbers, in plain English.

The errors of the bot are for developers: each gets a sentence here that says what the user can
do. What is not known gets a general one, never the raw text.
"""

from dataclasses import dataclass, replace
from datetime import datetime

from cocbot.app_events import LOCKED, MINIMIZED, SCREEN_BUSY
from cocbot.panel_ends import NO_MODE_WIDE, no_mode_but_wide
from cocbot.panel_ranked import CRASHED, ENDED, is_past, last_at
from cocbot.panel_run import (
    NO_MODE,
    NOT_BACK,
    NOT_FIXED,
    NOT_READY,
    TOO_OFTEN,
    WRONG_SHAPE,
    RunStatus,
    RunView,
)
from cocbot.panel_run import SCREEN_BUSY as ENDED_BUSY

ERROR, WARN = "error", "warn"


@dataclass(frozen=True)
class Problem:
    level: str
    title: str
    text: str
    # The label of the button that puts it right; "": there is none.
    fix: str = ""


_NOT_OPEN = Problem(
    ERROR,
    "The game is not open",
    "Open Clash of Clans, then start the bot again.",
)
_LOCKED = Problem(
    WARN,
    "Windows is locked",
    "The bot cannot tap while the PC is locked. Unlock it and the bot carries on.",
)
_ENDED_LOCKED = Problem(
    WARN, "Windows was locked", "The bot cannot tap then, so it ended. Just start it again."
)
_MINIMIZED = Problem(
    WARN,
    "Waiting for the game",
    "The bot cannot see the game right now. It carries on as soon as it can.",
)
_SIZE = Problem(
    ERROR,
    "The bot could not set up the game window",
    "Close the game, open it again, then start the bot once more.",
)
_SHAPE = Problem(
    ERROR,
    "The game picture has the wrong shape",
    "The bot needs the game in the 16:10 shape. Click Fix it: the game restarts and your "
    "screen flickers for about 20 seconds. The game also comes to the front for a moment. This "
    "can happen again when the bot has to restart the game later. A single attack, ranked attacks "
    "and Clan War do not go on by themselves: start them again afterwards.",
    fix="Fix it",
)
_NO_MODE = Problem(
    ERROR,
    "The bot cannot use this screen",
    "The game needs a screen that can show a 16:10 size, for example 1920x1200 or 1680x1050, in "
    "landscape. This one cannot. Please connect another screen and make it the main one.",
)
_NO_MODE_WIDE = Problem(
    WARN,
    "This screen has no 16:10 size",
    "Ranked attacks and the bases of Clan War need one. Village care, normal attacks and Builder "
    "Base attacks work on this screen as it is. Just start one of them.",
)
_NOT_READY = Problem(
    WARN,
    "This is not ready for the 16:9 shape yet",
    "Ranked attacks and the bases of Clan War need the game in the 16:10 shape so far, so "
    "the bot did not go on. Village care, normal attacks and Builder Base attacks work as it is. "
    "Click Fix it to bring the game into the 16:10 shape: it restarts and your "
    "screen may flicker for about 20 seconds, also when the bot has to restart the game later. "
    "Then start this again.",
    fix="Fix it",
)
# A start that failed is not one that the button can repeat.
_NOT_READY_START = replace(
    _NOT_READY,
    text="Ranked attacks and the bases of Clan War need the game in the 16:10 shape so far. The "
    "bot has done nothing. Village care, normal attacks and Builder Base attacks work as it is.",
    fix="",
)
_NOT_FIXED = Problem(
    ERROR,
    "The bot could not set the game to 16:10",
    "Setting it up did not work this time. Start the bot again to give it another try. If that "
    "does not help, choose a 16:10 size yourself in the display settings of Windows, then close "
    "the game and open it again.",
)
_TOO_OFTEN = Problem(
    ERROR,
    "The game needed too many restarts",
    "Your screen flickered every time, so the bot stopped. Look at the game: close what is open "
    "there, then start the bot again.",
)
_FULL_SCREEN = Problem(
    WARN,
    "The bot cannot change your screen right now",
    "It has to do that for a moment to restart the game. Usually a full-screen program is in the "
    "way: please close it. If there is none, choose the size of your screen once more in the "
    "display settings of Windows. The bot tries again by itself.",
)
_ENDED_BUSY = Problem(
    WARN,
    "The bot could not change your screen",
    "It has to do that for a moment to start the game. Usually a full-screen program is in the "
    "way: please close it. If there is none, choose the size of your screen once more in the "
    "display settings of Windows. Then start the bot again.",
)
_NOT_BACK = Problem(
    ERROR,
    "The bot could not set your screen back",
    "If your screen still has the wrong size, please choose the size yourself in the display "
    "settings of Windows, or restart the PC.",
)
_BUSY = Problem(
    ERROR,
    "The game is already in use",
    "Another copy of the bot is using it. Please stop it there first.",
)
_CONFIG = Problem(
    ERROR,
    "Something is wrong in the settings",
    "The bot cannot start with them. Undo your last change to the settings file.",
)
_GAVE_UP = Problem(
    ERROR,
    "The bot gave up",
    "The game did not come back. Take a look at it, then start the bot again.",
)
_CRASHED = Problem(
    ERROR,
    "The bot ended unexpectedly",
    "It crashed or was closed from outside. Just start it again.",
)
_STUCK = Problem(
    ERROR,
    "The bot did not find the way home",
    "Go back to your village in the game before you start the bot again.",
)
_GAME = Problem(
    ERROR,
    "The game did not respond",
    "Check that Clash of Clans is open and running, then start the bot again.",
)
_FAILED = Problem(
    ERROR,
    "The bot ran into a problem and stopped",
    "Take a quick look at the game, then start the bot again.",
)
_NO_START = Problem(
    ERROR,
    "The bot could not start",
    "Check that Clash of Clans is open, then try again.",
)
_FOREIGN = Problem(
    WARN,
    "Another program is using the game",
    "A bot is running that cannot be controlled from here. Please stop it there first.",
)
_OVERDUE = Problem(
    ERROR,
    "The bot has not responded for a long time",
    "You can keep waiting or end it now.",
)
# Why a ranked run ended, by ``control_files.RANKED_ENDS``. The run may have made attacks before.
_RANKED = {
    "not_signed_up": Problem(
        WARN,
        "You are not signed up for ranked battles",
        "Sign up in the game yourself, then start Ranked again. The bot never does that for you.",
    ),
    "not_open": Problem(
        WARN,
        "The bot could not read the ranked battles",
        "The tournament may be over, or the game shows something the bot does not know. It started "
        "no further attack.",
    ),
    "not_ranked": Problem(
        WARN,
        "The ranked army window did not open",
        "The bot started no further attack. Take a look at the game, then start Ranked again.",
    ),
    "army_not_full": Problem(
        WARN,
        "Your army is not ready for a ranked attack",
        "Troops, spells and heroes all have to be ready. A hero that is being upgraded is missing, "
        "too. The bot started no further attack.",
    ),
    "no_battle": Problem(
        WARN,
        "The ranked attack did not start",
        "Your army could not be selected, or the battle did not open. As far as the bot could see, "
        "no attack was used up for it. Take a look at the game, then start Ranked again.",
    ),
    "interrupted": Problem(
        ERROR,
        "A ranked battle was interrupted",
        "Look at the game now: the battle may still be going on, and it counts. The bot does not "
        "start another one by itself.",
    ),
    "unsure": Problem(
        ERROR,
        "A ranked battle did not go as expected",
        "The bot stopped, so that no further attack is used up. Check in the game how it went "
        "before you start Ranked again.",
    ),
    "count_unread": Problem(
        WARN,
        "The bot could not check the count at the end",
        "The ranked battles are over. Only the number of used attacks could not be read "
        "afterwards. Check in the game how many are left.",
    ),
}

# By the class of the error a run ended with.
_BY_CLASS = {
    "WindowNotFound": _NOT_OPEN,
    "WindowMinimized": _MINIMIZED,
    "SessionLocked": _LOCKED,
    "WrongResolutionError": _SIZE,
    "InputBusyError": _BUSY,
    "ConfigError": _CONFIG,
    "UpgradeConfigError": _CONFIG,
    "WatchdogGaveUp": _GAVE_UP,
    "WindowError": _GAME,
    "ScreenshotError": _GAME,
    "CorruptImageError": _GAME,
    "GameError": _GAME,
    "GameNotInstalled": _GAME,
    "GameLaunchTimeout": _GAME,
}
# By words of the error line of a run that did not get far.
_BY_WORDS = (
    ("could not be set back", _NOT_BACK),
    ("full-screen program", _ENDED_BUSY),
    ("another start of the game", _BUSY),
    ("still needs new starts", _TOO_OFTEN),
    ("no 16:10 mode", _NO_MODE),
    ("not ready on a 16:9 screen", _NOT_READY_START),
    ("not brought into the 16:10 shape", _NOT_FIXED),
    ("session is locked", _ENDED_LOCKED),
    ("minimized", _MINIMIZED),
    ("no game window", _NOT_OPEN),
    ("another cocbot command", _BUSY),
    ("wrong resolution", _SIZE),
    ("stays maximized", _SIZE),
    ("config", _CONFIG),
)
_ENDED_UNSEEN = Problem(
    WARN,
    "The bot could not see the game",
    "It waited for a while and then ended. Just start it again.",
)
# How ``RunView.ended`` begins when the bot did not end as it should.
_BY_END = (
    (CRASHED, _RANKED["interrupted"]),
    *((ENDED[end], problem) for end, problem in _RANKED.items()),
    ("unerwartet beendet", _CRASHED),
    ("aufgegeben", _GAVE_UP),
    ("beendet, weil Windows gesperrt", _ENDED_LOCKED),
    ("beendet, weil das Spielfenster minimiert", _ENDED_UNSEEN),
    ("Clankrieg: kein Heimweg", _STUCK),
    (WRONG_SHAPE, _SHAPE),
    (NO_MODE_WIDE, _NO_MODE_WIDE),
    (NO_MODE, _NO_MODE),
    (NOT_FIXED, _NOT_FIXED),
    (NOT_READY, _NOT_READY),
    (NOT_BACK, _NOT_BACK),
    (TOO_OFTEN, _TOO_OFTEN),
    (ENDED_BUSY, _ENDED_BUSY),
)
# What it waits for while it runs.
_WAITING = {LOCKED: _LOCKED, MINIMIZED: _MINIMIZED, SCREEN_BUSY: _FULL_SCREEN}
_ERROR_END = "mit einem Fehler beendet: "
_START_END = "Start fehlgeschlagen: "


def _of_ended(ended: str) -> Problem | None:
    for start, problem in _BY_END:
        if ended.startswith(start):
            return problem
    if ended.startswith(_ERROR_END):
        name = ended.removeprefix(_ERROR_END).partition(":")[0]
        return _BY_CLASS.get(name, _FAILED)
    if ended.startswith(_START_END):
        if no_mode_but_wide(ended):
            return _NO_MODE_WIDE
        lower = ended.lower()
        return next((problem for words, problem in _BY_WORDS if words in lower), _NO_START)
    return None


def _cut_off(at: datetime, now: datetime) -> Problem:
    """A ranked battle was cut off, long enough ago to be over. The title stays the same: the page
    tells the user about every new one."""
    return Problem(
        WARN,
        _RANKED["interrupted"].title,
        f"The attack began at {clock(at, now)}, so it is over by now, and it counted. Check in the "
        "game how it went. The bot does not start another one by itself.",
    )


def problem(view: RunView, activity: str | None, now: datetime) -> Problem | None:
    """What the user should know or do something about; None when all is well."""
    if view.overdue:
        return _OVERDUE
    if view.status is RunStatus.FOREIGN:
        return _FOREIGN
    if view.status is RunStatus.STOPPED:
        if view.ranked is not None and is_past(view.ended, view.ranked, now.timestamp()):
            return _cut_off(datetime.fromtimestamp(last_at(view.ranked)), now)
        return _of_ended(view.ended)
    if view.status is RunStatus.RUNNING:
        return _WAITING.get(activity or "")
    return None


# -- times and numbers -----------------------------------------------------------------------


def duration(seconds: float) -> str:
    """12 s, 4 min, 2 h 5 min, 3 days 4 h."""
    whole = max(0, int(seconds))
    if whole < 60:
        return f"{whole} s"
    minutes = whole // 60
    if minutes < 60:
        return f"{minutes} min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} h {minutes} min"
    days, hours = divmod(hours, 24)
    return f"{days} {'day' if days == 1 else 'days'} {hours} h"


def clock(at: datetime, now: datetime) -> str:
    """14:05 today, Dec 23 14:05 before."""
    time = f"{at:%H:%M}"
    return time if at.date() == now.date() else f"{day(at)}, {time}"


# Not the names of Windows, which speaks the language of the user.
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")


def day(at: datetime) -> str:
    return f"{_MONTHS[at.month - 1]} {at.day}"


def weekday(at: datetime) -> str:
    return _WEEKDAYS[at.weekday()]
