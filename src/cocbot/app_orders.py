"""What a click in the window does: the same orders as the keys of the panel.

A click was aimed at what the page showed up to a second ago. So a button that means two
things (pause and go on) says which one the user saw, and the choice of an enemy names the list
it was made in: what does not fit any more is refused with a message, never guessed.
"""

from collections.abc import Callable, Mapping

from cocbot.app_english import LATE, NEW_LIST, REACTS
from cocbot.app_state import MODES, stops_for_reading
from cocbot.panel import Panel
from cocbot.panel_clan import Stage
from cocbot.panel_keys import ESC, RANKED_ANSWERS, Ask, Do, press
from cocbot.panel_run import Mode
from cocbot.panel_war import Act, PageOrder
from cocbot.war_files import MAX_BASES
from cocbot.war_friend import newest_hall


class BadOrder(ValueError):
    """Not an order of the page."""


def _mode(panel: Panel, order: Mapping[str, object]) -> None:
    name = order.get("mode")
    if not isinstance(name, str) or name not in MODES:
        raise BadOrder("mode")
    if name == "ranked":
        _ranked(panel, order.get("count"))
        return
    panel.press(MODES[name][0].key)


_RANKED = {"all": Mode.RANKED, "one": Mode.RANKED_ONE}


def _ranked(panel: Panel, count: object) -> None:
    """The page has asked already, and the answer says how many: without one nothing starts."""
    if not isinstance(count, str) or count not in _RANKED:
        raise BadOrder("count")
    mode = _RANKED[count]
    panel.press(mode.key)
    if panel.ask is Ask.RANKED:
        panel.press(next(key for key, each in RANKED_ANSWERS.items() if each is mode))


def _toggle(wanted: Do) -> Callable[[Panel, Mapping[str, object]], None]:
    def carry_out(panel: Panel, _order: Mapping[str, object]) -> None:
        now = press("p", Ask.NONE, panel.view)
        if now.do in (Do.PAUSE, Do.RESUME) and now.do is not wanted:
            panel.say(LATE)
        else:
            panel.press("p")

    return carry_out


def _stop(panel: Panel, _order: Mapping[str, object]) -> None:
    panel.press("s")


def _go_on(panel: Panel, _order: Mapping[str, object]) -> None:
    if panel.desk is not None and panel.desk.page is not None:
        if _ready(panel):
            panel.war(PageOrder(Act.GO_ON))
    else:
        panel.press("w")


def _hard_stop(panel: Panel, _order: Mapping[str, object]) -> None:
    """The page has asked already; the panel asks once more whether it is still overdue."""
    if panel.desk is not None and panel.desk.page is not None:
        if not panel.view.overdue:
            return  # it stopped after all, and the page goes on with its own job
        # Back first: with the page still open the end of the bot would start that job, in a
        # game that nobody has looked at. The answer is shown on the main page only, too.
        panel.war(PageOrder(Act.BACK))
    panel.press("h")
    if panel.ask is Ask.HARD_STOP:
        panel.press("j")
    else:
        panel.say(REACTS)
    if panel.ask is not Ask.NONE:
        panel.press(ESC)


def _fix_screen(panel: Panel, _order: Mapping[str, object]) -> None:
    if not panel.view.wrong_shape:
        return  # a second click
    if panel.desk is not None and panel.desk.page is not None:
        panel.war(PageOrder(Act.BACK))  # nothing can be read before the game is right
    panel.press("f")


def _war_back(panel: Panel, _order: Mapping[str, object]) -> None:
    panel.war(PageOrder(Act.BACK))


def _war_reload(panel: Panel, order: Mapping[str, object]) -> None:
    if not _ready(panel):
        return
    assert panel.desk is not None and panel.desk.page is not None
    if stops_for_reading(panel) and order.get("asked") is not True:
        # The page showed no bot yet, so it did not ask whether it may stop.
        panel.desk.page.show(panel.desk.page.war_list, LATE)
        return
    panel.war(PageOrder(Act.RELOAD))


def _war_plan_close(panel: Panel, _order: Mapping[str, object]) -> None:
    if panel.desk is not None and panel.desk.page is not None:
        panel.desk.page.close_plan()


def _war_pick(panel: Panel, order: Mapping[str, object]) -> None:
    """The enemy the user clicked and then confirmed. It is never filled in here."""
    number, list_id = order.get("number"), order.get("list_id")
    if type(number) is not int or not isinstance(list_id, str):
        raise BadOrder("number")
    if not _ready(panel):
        return
    assert panel.desk is not None and panel.desk.page is not None
    war = panel.desk.page.war_list
    if war is None or war.list_id != list_id or war.base(number) is None:
        panel.desk.page.show(war, NEW_LIST)
        return
    panel.war(PageOrder(Act.PICK, number))


def _war_friend(panel: Panel, order: Mapping[str, object]) -> None:
    """A plan for a member of ours against an enemy; without one the last plan is shown."""
    number, enemy, hall = (order.get(key) for key in ("number", "enemy", "hall"))
    for each in (number, 1 if enemy is None else enemy):
        if type(each) is not int or not 1 <= each <= MAX_BASES:
            raise BadOrder("number")
    if hall is not None and (type(hall) is not int or not 1 <= hall <= newest_hall()):
        raise BadOrder("hall")
    if _ready(panel):
        panel.war(PageOrder(Act.FRIEND, number, enemy, hall))  # type: ignore[arg-type]


def _ready(panel: Panel) -> bool:
    desk = panel.desk
    return desk is not None and desk.page is not None and desk.stage is Stage.READY


_ORDERS: Mapping[str, Callable[[Panel, Mapping[str, object]], None]] = {
    "mode": _mode,
    "pause": _toggle(Do.PAUSE),
    "resume": _toggle(Do.RESUME),
    "stop": _stop,
    "go_on": _go_on,
    "hard_stop": _hard_stop,
    "fix_screen": _fix_screen,
    "war_back": _war_back,
    "war_reload": _war_reload,
    "war_pick": _war_pick,
    "war_friend": _war_friend,
    "war_plan_close": _war_plan_close,
}
# While the enemy page is open the others are not on the screen, as in the terminal.
_ON_WAR_PAGE = {
    "go_on", "hard_stop", "fix_screen", "war_back", "war_reload", "war_pick", "war_friend",
    "war_plan_close",
}  # fmt: skip


def carry_out(panel: Panel, order: Mapping[str, object]) -> None:
    """Raises ``BadOrder`` for anything the page never sends."""
    name = order.get("do")
    if not isinstance(name, str) or name not in _ORDERS:
        raise BadOrder("do")
    open_page = panel.desk is not None and panel.desk.page is not None
    if open_page and name not in _ON_WAR_PAGE:
        return
    if name.startswith("war_") and not open_page:
        return  # a second click on a page that is closed by now
    _ORDERS[name](panel, order)
