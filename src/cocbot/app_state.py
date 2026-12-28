"""The state of the panel as the window shows it: one JSON object about every second.

Everything is decided here, with the same rules as for the keys (``panel_keys.press``): which
card is active, which button exists, what a click would do. The page only draws it.
"""

from collections.abc import Mapping
from datetime import datetime, timedelta

from cocbot.app_english import MODE_NAMES, english, mode_title
from cocbot.app_events import RESOURCES, number
from cocbot.app_history import AppStatus
from cocbot.app_ranked import QUESTION, TRIAL_QUESTION, TRIAL_TEXT, progress, question, result
from cocbot.app_ranked import TEXT as RANKED_TEXT
from cocbot.app_stats import stats
from cocbot.app_text import Problem, clock, duration, problem
from cocbot.control_files import ControlAction
from cocbot.panel import Panel
from cocbot.panel_clan import Stage
from cocbot.panel_keys import Ask, Do, Order, press
from cocbot.panel_run import Mode, RunStatus, RunView
from cocbot.panel_status import Status, Totals
from cocbot.panel_war import OLD_S
from cocbot.panel_war_text import PLANNING, WHY_NOT, lost_single, refusal, too_early
from cocbot.war_files import ListPhase, TargetCode, TargetResult, WarList
from cocbot.war_friend import newest_hall
from cocbot.war_status import status_text

# Values older than this are shown with their time.
_FRESH = timedelta(minutes=5)
# How long the bot has been finishing is shown from here on.
_WORTH_SAYING_S = 5.0
# The cards from left to right, with what the mode does.
MODES: Mapping[str, tuple[Mode, str]] = {
    "care": (Mode.CARE, "Collects, upgrades, researches and tidies up. No attacks."),
    "farm": (
        Mode.FARM,
        "Village Care, plus one attack after another until your storages are full.",
    ),
    "walls": (Mode.WALLS, "Attacks at home, and full storages go into walls only."),
    "night": (Mode.NIGHT, "Village Care, plus Builder Base battles up to the daily limit."),
    "both": (Mode.BOTH, "Attacks at home, and boat trips in the breaks between."),
    "single": (Mode.SINGLE, "One attack from your home village, then the bot stops."),
    "night_single": (Mode.NIGHT_SINGLE, "One battle at the Builder Base, then the bot stops."),
    "war": (Mode.WAR, "Shows every enemy and you pick the target."),
    # One card for both ways: its question asks which.
    "ranked": (Mode.RANKED, RANKED_TEXT),
}
_NAMES = {mode: name for name, (mode, _text) in MODES.items()} | {Mode.RANKED_ONE: "ranked"}
_PHASES = {
    ListPhase.PREPARATION: "Preparation day",
    ListPhase.BATTLE: "Battle day",
    ListPhase.ENDED: "War ended",
    ListPhase.UNKNOWN: "Phase not recognised",
}
_NOT_BUILT = "It does not attack."
_AGAIN = "Please choose again."
_RELOAD = "Please read the enemies again."
# What became of the chosen enemy (after "No. 3", or alone), and what to do now.
_RESULTS = {
    TargetCode.FOUND: ("is found and open in the game.", _NOT_BUILT),
    TargetCode.NAME_UNSURE: ("is open, but the name could not be confirmed.", _NOT_BUILT),
    TargetCode.NO_PICK: ("was not checked: the choice got lost.", _AGAIN),
    TargetCode.OTHER_LIST: ("was not checked: the list is new.", _AGAIN),
    TargetCode.EXPIRED: ("was not checked: the choice was too old.", _AGAIN),
    TargetCode.USED: ("was not checked: the choice was used up.", _AGAIN),
    TargetCode.NOT_CLAIMED: ("was not checked.", _AGAIN),
    TargetCode.OTHER_WAR: ("was not checked: this is another war.", _RELOAD),
    TargetCode.NOT_REACHED: ("was not found in the game.", "Nothing was attacked."),
    TargetCode.OTHER_NAME: ("has another name now.", _RELOAD),
    TargetCode.UNKNOWN_SCREEN: ("was cancelled: the screen was not recognised.", ""),
    TargetCode.STOPPED: ("was cancelled by you.", ""),
    TargetCode.FAILED: ("was cancelled because of a problem.", "Please try again."),
    TargetCode.ATTACKED: ("was attacked.", "The battle is over."),
    TargetCode.ATTACK_UNSURE: (
        "was perhaps attacked: it is not certain.",
        "Look at the game before you choose again.",
    ),
    TargetCode.NO_TROOPS: (
        "used up an attack, but no troop was placed.",
        "Please look at the game.",
    ),
    TargetCode.NOT_ATTACKED: (
        "is found, but was not attacked: not everything was certain.",
        "More is in the log.",
    ),
    TargetCode.ARMY_NOT_FULL: (
        "was not attacked: the army is not full.",
        "Check troops, spells and heroes.",
    ),
}


def _headline(view: RunView, status: Status, now: datetime) -> tuple[str, str]:
    """What the bot does right now, and since when."""
    if view.status is RunStatus.STOPPED:
        title, sub = "What should the bot do?", ""
        if view.ranked is not None:
            title, sub = result(view.ranked, now)
        return title, sub or "Pick a card and it gets going."
    if view.status is RunStatus.FOREIGN:
        return "Another bot is playing", ""
    if view.status is RunStatus.STARTING:
        return ("The bot is starting" if view.mode else "One moment"), ""
    ranked = "" if view.ranked is None else progress(view.ranked)
    if view.status is RunStatus.PAUSED:
        return "Taking a break", f"The bot waits until you let it carry on. {ranked}".strip()
    old = status.last_at is None or status.last_at.timestamp() < (view.since or 0.0) - 1
    if old or status.activity is None or status.activity_since is None:
        return "Getting ready", ranked
    since = f"For {duration((now - status.activity_since).total_seconds())}"
    return status.activity, f"{since}. {ranked}" if ranked else since


def _for_update(panel: Panel) -> bool:
    """The stop that is waiting was ordered by the updater, not by the user."""
    return panel.view.waiting is ControlAction.STOP and bool(panel.update_note)


def _pending(panel: Panel) -> str:
    """The order the bot has not carried out yet."""
    view = panel.view
    if view.waiting is None:
        return ""
    if view.waiting is ControlAction.RESUME:
        return "Carrying on in a moment."
    busy = "The bot is finishing up"
    if view.waiting_s >= _WORTH_SAYING_S:
        busy += f" (for {duration(view.waiting_s)} so far)"
    if view.waiting is ControlAction.PAUSE:
        return f"{busy}, then it takes a break."
    if _for_update(panel):
        return f"A new version is here. {busy}, then everything carries on by itself."
    if panel.next_mode is not None:
        return f"{busy}, then it switches to {MODE_NAMES[panel.next_mode]}."
    return f"{busy}, then it stops."


def _message(panel: Panel, pending: str) -> str:
    """The answer to the last click, unless the line about the order says the same."""
    text = english(panel.message)
    said = text == english(panel.update_note) or text.startswith("The bot finishes up")
    return "" if pending and said else text


def _storages(panel: Panel) -> list[dict[str, object]]:
    """Those that were read: a small village has no dark elixir."""
    status, most = panel.status, panel.capacity()
    rows: list[dict[str, object]] = []
    for key, name in RESOURCES.items():
        value, size = status.resources.get(key), most.get(key, 0)
        if value is None:
            continue
        rows.append(
            {
                "key": key,
                "name": name,
                "value": f"{value:,}",
                "max": number(size) if size > 0 else "",
                # The capacity may be the one of before an upgrade: never more than full.
                "share": min(100, value * 100 // size) if size > 0 else None,
            }
        )
    return rows


def _read_at(at: datetime | None, now: datetime) -> str:
    return f"at {clock(at, now)}" if at is not None and now - at > _FRESH else ""


def _builders(status: Status) -> dict[str, int] | None:
    free, _, total = (status.builders or "").partition(" von ")
    if not free.isdigit():
        return None
    return {"free": int(free), "total": int(total) if total.isdigit() else 0}


def _totals(totals: Totals) -> dict[str, str]:
    loot = {key: number(totals.loot.get(key, 0)) for key in RESOURCES}
    return {"attacks": str(totals.attacks), **loot}


def _activity(status: AppStatus, now: datetime) -> list[dict[str, str]]:
    return [
        {
            "at": clock(line.at, now),
            "text": line.note.text + (f" ({line.count} times)" if line.count > 1 else ""),
            "kind": line.note.kind,
            "group": line.note.group,
        }
        for line in status.lines
    ]


def _cards(panel: Panel, now: datetime) -> list[dict[str, object]]:
    view, night = panel.view, panel.night()
    watched = None if panel.desk is None else panel.desk.watched
    cards: list[dict[str, object]] = []
    for name, (mode, text) in MODES.items():
        order = press(mode.key, Ask.NONE, view, night=night)
        active = _card(view.mode) == name and view.status is not RunStatus.STOPPED
        locked = ""
        # Why this card alone cannot be used. Otherwise all of them are locked together.
        own = (mode is Mode.WAR and panel.desk is None) or (mode.night and not night)
        if mode is Mode.WAR and panel.desk is None:
            locked = "Clan War is not part of a trial run."
        elif order == Order(message=order.message) and not active:
            locked = english(order.message)
        if mode is Mode.WAR and watched is not None:
            text = status_text(watched, now.timestamp())  # there is no target to pick
        if mode.ranked and panel.dry_run:
            text = TRIAL_TEXT
        cards.append(
            {
                "mode": name,
                "key": mode.key,
                "title": MODE_NAMES[mode],
                "text": text,
                "active": active,
                "next": _card(panel.next_mode) == name,
                "locked": locked,
                "own": own and bool(locked),
                # A bot that runs has to stop for it: the page asks first.
                "ask": view.status is not RunStatus.STOPPED
                and (order.do is Do.SWITCH or (order.do is Do.WAR and watched is None)),
                # What the page asks before every start, whatever goes on.
                "question": _ranked_question(panel) if order.ask is Ask.RANKED else None,
            }
        )
    return cards


def _card(mode: Mode | None) -> str:
    return "" if mode is None else _NAMES[mode]


def _ranked_question(panel: Panel) -> dict[str, str]:
    view, following, trial = panel.view, panel.next_mode, panel.dry_run
    # A farm would go on for ever. The others end by themselves or are being left already.
    forever = view.mode is not None and view.mode is not Mode.WAR and lost_single(view) is None
    name = MODE_NAMES[view.mode] if forever and view.mode is not None else ""
    ranked = view.mode if following is None else following
    drops = "" if ranked is None or ranked.ranked else _drops(panel)
    return {
        "title": TRIAL_QUESTION if trial else QUESTION,
        "text": question(view.status is not RunStatus.STOPPED, name, drops, trial=trial),
    }


def _drops(panel: Panel) -> str:
    """What a stop takes away for good: nothing starts it again afterwards."""
    view = panel.view
    if panel.next_mode is not None:
        return f"{MODE_NAMES[panel.next_mode]} does not start then."
    if (single := lost_single(view)) is not None and single.ranked:
        return "Ranked attacks that have not begun by then are not made."
    if single is not None:
        return f"If the {MODE_NAMES[single]} has not started yet, it does not happen."
    return ""


def stops_for_reading(panel: Panel) -> bool:
    """The page stands beside a bot that goes on, which has to stop for "Read again"."""
    page = None if panel.desk is None else panel.desk.page
    return page is not None and page.beside and panel.view.status is not RunStatus.STOPPED


def _controls(panel: Panel) -> dict[str, object]:
    view = panel.view
    toggle = press("p", Ask.NONE, view).do
    label = "Carry on"
    if view.waiting is ControlAction.STOP:
        label = "Keep running"
    ordered = view.waiting is ControlAction.STOP and panel.next_mode is None
    if _for_update(panel):
        # It goes on by itself afterwards; the user can only say that it should not.
        ordered, toggle = False, Do.NOTHING
    return {
        "toggle": {Do.PAUSE: "pause", Do.RESUME: "resume"}.get(toggle),
        "toggle_label": "Pause" if toggle is Do.PAUSE else label,
        "stop": press("s", Ask.NONE, view).do is Do.STOP and not ordered,
        "stop_label": "Just stop" if panel.next_mode is not None else "Stop",
        "hard_stop": view.overdue,
        "go_on": "" if panel.earlier is None else mode_title(panel.earlier.title),
    }


def _result(result: TargetResult) -> str:
    what, then = _RESULTS[result.code]
    # A pick that was refused before it was read has no number.
    who = "The enemy" if result.number is None else f"No. {result.number}"
    if result.stars is not None and result.code is TargetCode.ATTACKED:
        percent = "" if result.percent is None else f", {result.percent}%"
        what = f"was attacked: {result.stars} of 3 stars{percent}."
    return f"{who} {what} {then}".strip()


def _war(panel: Panel, now: datetime, trouble: Problem | None) -> dict[str, object] | None:
    desk = panel.desk
    if desk is None or desk.page is None:
        return None
    war, busy = desk.page.war_list, desk.stage is not Stage.READY
    ended = panel.view.ended
    # The banner says it better.
    failed = trouble is not None and bool(ended) and ended in desk.page.message
    said = "" if failed else _page_text(desk.page.message)
    if desk.page.beside and not busy:
        # The main page has a line of its own for it.
        said = f"{said} {_pending(panel)}".strip()
    state: dict[str, object] = {
        "busy": (_page_text(desk.page.busy) or "One moment ...") if busy else "",
        "message": said,
        "status": status_text(desk.page.status, now.timestamp()),
        # Why no enemy can be chosen, "" when one can be.
        "no_target": WHY_NOT.get(desk.page.no_target, ""),
        # What happens to an enemy that is chosen now: "off" (found only), "dry" or "on".
        "attack": desk.page.attack.value,
        "beside": desk.page.beside,
        "ask_reload": stops_for_reading(panel),
        "too_early": too_early(desk.page.status),
        "newest_hall": newest_hall(),
        "plan": list(desk.page.plan),
        "looking_for": desk.looking_for,
        "go_on": "" if desk.earlier is None else mode_title(desk.earlier.title),
        "list_id": "",
        "bases": [],
    }
    if war is None:
        return state
    if war.result is not None and not (state["message"] or busy or failed or desk.page.beside):
        state["message"] = _result(war.result)
    return state | _enemies(war, now)


def _page_text(text: str) -> str:
    """The page of the clan war has some words in English already."""
    return {PLANNING: PLANNING, **{refusal(w): t for w, t in WHY_NOT.items()}}.get(text) or english(
        text
    )


def _enemies(war: WarList, now: datetime) -> dict[str, object]:
    age = now.timestamp() - war.at
    return {
        "list_id": war.list_id,
        "bases": [{"number": b.number, "name": b.name or "", "stars": b.stars} for b in war.bases],
        "phase": _PHASES[war.phase],
        "watching": war.spectator is True,
        "complete": war.complete,
        "age": f"Read {duration(age)} ago",
        "old": age >= OLD_S,
    }


def _footer(panel: Panel) -> str:
    """What happens to the bot when the window is closed now."""
    view, desk = panel.view, panel.desk
    if desk is not None and desk.page is not None and desk.takes_back and not view.overdue:
        return "If you close this window, the bot carries on as before."
    if view.mode is Mode.WAR:
        return "If you close this window, the bot goes back to the village and stops there."
    if panel.next_mode is not None:
        return "You can close this window. The switch still happens."
    if _for_update(panel):
        return "If you close this window, the bot keeps running and the new version waits."
    if view.waiting is ControlAction.STOP:
        return "You can close this window. The bot finishes up and then stops."
    if view.status is RunStatus.PAUSED:
        return "If you close this window, the bot stays paused."
    if view.status is RunStatus.STOPPED and panel.earlier is not None:
        return "The bot stays stopped, also when you close this window."
    if view.status is RunStatus.STOPPED and panel.update_note:
        return "If you close this window, the bot carries on when you open Cocbot again."
    if view.status is RunStatus.STOPPED:
        return "No bot is running. You can simply close this window."
    if view.status is RunStatus.FOREIGN:
        return "You can close this window. It changes nothing for the other bot."
    return "You can close this window. The bot keeps running in the background."


def _shown(trouble: Problem | None) -> dict[str, object] | None:
    if trouble is None:
        return None
    return {
        "level": trouble.level,
        "title": trouble.title,
        "text": trouble.text,
        "fix": trouble.fix,
    }


def snapshot(panel: Panel, now: datetime) -> dict[str, object]:
    """Everything the page shows. Only plain JSON values."""
    view, status = panel.view, panel.status
    assert isinstance(status, AppStatus)
    trouble = problem(view, status.activity, now)
    title, sub = _headline(view, status, now)
    pending = _pending(panel)
    gems = status.resources.get("gems")
    began = status.started_at
    if view.since is not None:
        began = datetime.fromtimestamp(view.since).replace(microsecond=0)
    running = view.status in (RunStatus.RUNNING, RunStatus.PAUSED) and view.since is not None
    return {
        "updating": panel.updating,
        "status": view.status.value,
        "mode": _NAMES.get(view.mode) if view.mode else None,
        "mode_title": MODE_NAMES[view.mode] if view.mode else "",
        "dry_run": view.dry_run,
        "running_for": duration(now.timestamp() - (view.since or 0.0)) if running else "",
        "title": title,
        "sub": sub,
        # A problem has its banner, which says it better.
        "last": english(view.ended) if trouble is None else "",
        "pending": pending,
        "problem": _shown(trouble),
        "message": _message(panel, pending),
        "cards": _cards(panel, now),
        "drops": _drops(panel),
        "controls": _controls(panel),
        "storages": _storages(panel),
        "gems": "" if gems is None else f"{gems:,}",
        "storages_at": _read_at(status.resources_at, now),
        "builders": _builders(status),
        "builders_at": _read_at(status.builders_at, now),
        "run": None if began is None else _totals(status.totals(began)),
        "stats": stats(status.history, now),
        "activity": _activity(status, now),
        "war": _war(panel, now, trouble),
        "footer": _footer(panel),
    }
