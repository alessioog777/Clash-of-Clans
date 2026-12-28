"""The clan war in the panel: the enemy page and the short jobs behind it.

Key 3 stops a bot that runs (cleanly), runs ``cocbot war --list`` and shows the page
(``panel_war``). When the last look at the war has already said that this account is not in
it, and that war still goes on, the page only says so: the bot goes on, and ``[R]`` reads
again, once the user has said that the bot may stop for it. The user's choice is written as a
pick, ``cocbot war --target`` looks for that base and stops there, or attacks it once when
``[war] attack`` says so and it is the Battle Day (``--attack``, with what the page has said).
The bot of before is never started again by itself: ``[W]`` does. After a ranked battle that was
cut off no job begins by itself either.
Leaving the page takes back a stop that has not happened yet, and ends a job that goes on (it
goes home first), also when that job has only just begun: leaving the panel waits for it up to
``START_WAIT_S``. A run that is not our job is never asked for anything after the page's own
stop: it belongs to somebody else.

"Plan for a friend" (``war_friend``) is a job too, for a member and an enemy that the user names;
without an enemy it only shows the last plan, and then nothing has to stop.
"""

import logging
import time
from collections.abc import Callable
from dataclasses import replace
from datetime import datetime
from enum import Enum
from pathlib import Path

from cocbot.control_files import ControlAction
from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.panel_input import Event
from cocbot.panel_run import Earlier, Mode, Runs, RunStatus, RunView
from cocbot.panel_view import Line, duration
from cocbot.panel_war import Act, PageOrder, WarPage
from cocbot.panel_war_text import NO_REACTION, PLANNING, shown
from cocbot.war_config import WarAttack
from cocbot.war_files import WarList, drop_pick, read_list, write_pick
from cocbot.war_friend import can_plan, friend_plan, saved_plan
from cocbot.war_status import WarNow, read_now

log = logging.getLogger("cocbot.panel")

STANDS = "Der Bot steht still. [W] lässt ihn weiterlaufen."
_NO_START = "Der Auftrag konnte nicht gestartet werden (siehe logs/panel.log)."
_BUSY = "Ein anderer Bot benutzt das Spiel."
# A job that was just started can be asked to stop only once it says who it is.
START_WAIT_S, START_LOOK_S = 15.0, 0.25
# The status of the war and the list of one visit are written so close together: the names of
# up to 50 enemies are read in between.
SAME_VISIT_S = 600.0
# The page of the window shows the status (``app_state``, ``war.js``), like the terminal.
WINDOW_SHOWS_STATUS = True
# The planner says that it has ended and keeps the game while it still thinks: that is no other
# bot. Not measured; longer than this counts as one.
THINK_S = 60.0
_READS = "Die Gegner werden gelesen, das dauert etwa eine Minute ..."


class Stage(Enum):
    # The bot of before finishes what it does.
    STOPPING = "stopping"
    LIST = "list"
    TARGET = "target"
    # A plan for a friend.
    PLAN = "plan"
    # No job: the user reads or chooses.
    READY = "ready"


class ClanDesk:
    """``page`` is None while the page is closed. ``mouse`` switches the reports of clicks."""

    def __init__(
        self,
        runs: Runs,
        directory: Path,
        *,
        mouse: Callable[[bool], bool] = lambda _on: False,
        wall: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        attack: Callable[[], WarAttack] = lambda: WarAttack.OFF,
    ) -> None:
        # Reads ``[war] attack``: a picked base is attacked, on the Battle Day only. Asked with
        # every new list, so that it does not change under a question about a base of it.
        self._read_attack = attack
        self._attack = WarAttack.OFF
        self._runs = runs
        self._directory = directory
        self._mouse = mouse
        self._wall = wall
        self._sleep = sleep
        self.page: WarPage | None = None
        self.stage = Stage.READY
        # The run that was stopped for the page, until a run goes on again.
        self.earlier: Earlier | None = None
        # What takes back our stop: "resume", or "pause" for a bot that was paused. None: the
        # user had ordered the stop before.
        self._undo: ControlAction | None = None
        self._since = 0.0
        self._pick_id = ""
        self._number: int | None = None
        # The member and the enemy of the plan that is made next, or right now, and the town
        # hall of the member when the user has stated it.
        self._plan: tuple[int, int] | None = None
        self._hall: int | None = None
        self._foreign_at: float | None = None
        # The page was opened beside a bot that goes on: [R] has to stop it first.
        self._beside = False
        # The page was left while a job goes on that has not been asked to stop yet.
        self._ending = False

    @property
    def takes_back(self) -> bool:
        """Leaving the page now takes back the stop that was ordered for it."""
        return self.stage is Stage.STOPPING and self._undo is not None

    @property
    def looking_for(self) -> int | None:
        """The number of the base the bot looks for right now."""
        return self._number if self.stage is Stage.TARGET else None

    @property
    def beside(self) -> bool:
        """The page was opened without touching the run, and has not asked for the game since."""
        return self._beside

    @property
    def at_work(self) -> bool:
        """The page waits for the bot to stop, or its own job goes on."""
        return self.stage is not Stage.READY

    @property
    def in_use(self) -> bool:
        """The page is open for more than a look beside the bot: a job, or a question."""
        page = self.page
        return page is not None and (not self._beside or self.at_work or page.asking is not None)

    # -- opening and leaving --------------------------------------------------------------
    def open(self, view: RunView) -> str:
        """Open the page. Returns what to tell the user when that did not work."""
        self._plan = None
        seen = self.watched
        if seen is not None:
            clicks = self._mouse(True)
            if clicks or WINDOW_SHOWS_STATUS:
                self._beside, self.page = True, WarPage(clicks=clicks)
                self._ready(self._list_of(seen))
                return ""
        self._beside = False
        trouble = self._stop_first(view)
        if trouble:
            self._mouse(False)
            return trouble
        self.page = WarPage(clicks=self._mouse(True))
        self._go_after(view)
        return ""

    @property
    def watched(self) -> WarNow | None:
        """The last look, when it said that this account is not in the war that goes on: there
        is nothing to stop the bot for, and the page opens beside it."""
        seen = read_now(self._directory)
        return seen if seen is not None and seen.watching(self._wall()) else None

    def _list_of(self, seen: WarNow) -> WarList | None:
        """The enemies read in the same visit as ``seen``."""
        war_list = read_list(self._directory)
        if war_list is None or abs(war_list.at - seen.at) > SAME_VISIT_S:
            return None
        return war_list

    def _stop_first(self, view: RunView) -> str:
        """Ask a bot that goes on to stop. Returns what to tell the user when that failed."""
        if view.status is not RunStatus.STOPPED:
            earlier = self._runs.earlier()
            held = view.status is RunStatus.PAUSED or view.waiting is ControlAction.PAUSE
            self._undo = ControlAction.PAUSE if held else ControlAction.RESUME
            if view.waiting is ControlAction.STOP:
                self._undo = None
            elif not self._request(ControlAction.STOP):
                return "Der Bot konnte nicht gestoppt werden. Bitte noch einmal."
            self.earlier = earlier
            self.stage = Stage.STOPPING
        return ""

    def _go_after(self, view: RunView) -> None:
        """Begin the job, once the bot stands still."""
        self._know()
        if view.status is RunStatus.STOPPED:
            self._go()
        else:
            self._say_stopping(view)

    def _know(self) -> None:
        """Tell the page what is known about the war."""
        assert self.page is not None
        seen = read_now(self._directory)
        self.page.status = None if seen is None else seen.settled(self._wall())
        self.page.beside = self._beside
        self.page.allowed = self._attack

    def _close(self, view: RunView) -> str:
        """Back to the menu; whatever goes on is put right."""
        stage, self.stage, self.page = self.stage, Stage.READY, None
        self._mouse(False)
        if stage is Stage.STOPPING:
            if view.overdue or self._undo is None:
                return "Der gewünschte Stopp bleibt bestellt."
            if view.status is not RunStatus.STOPPED and self._request(self._undo):
                return "Gut, der Bot macht weiter wie vorher."
        elif stage in (Stage.LIST, Stage.TARGET, Stage.PLAN):
            self._ending = True
            if stage is Stage.TARGET:
                self._take_back()
            return "Der Clankrieg hört auf, der Bot geht noch ins Dorf zurück."
        return STANDS if self.earlier is not None else ""

    def close(self) -> None:
        """The panel ends, however: as if the page had been left before."""
        if self.page is not None:
            self._close(self._runs.look())
        for _ in range(int(START_WAIT_S / START_LOOK_S)):
            self._end_job(self._runs.look())
            if not self._ending:
                return
            try:
                self._sleep(START_LOOK_S)
            except KeyboardInterrupt:
                break
        log.warning(format_event("panel_job_not_stopped"))

    def _take_back(self) -> None:
        """The pick of a job that may not have begun yet."""
        try:
            drop_pick(self._directory, self._pick_id)
        except OSError as exc:
            log.warning(format_event("panel_pick_kept", error=error_text(exc)))

    # -- every second -----------------------------------------------------------------------
    def tick(self, view: RunView) -> bool:
        """Go on when the run or the job has ended. True: the page shows something new."""
        self._end_job(view)
        if self.page is None:
            going = view.status in (RunStatus.RUNNING, RunStatus.PAUSED)
            # An open request may still turn out to be too late: that bot may be ending.
            if going and view.mode is not Mode.WAR and view.waiting is None:
                self.earlier = None  # a bot goes on: there is nothing to take up again
            return False
        self.page.can_go_on = self.earlier is not None
        if self.stage is Stage.READY:
            return False
        if self.stage is Stage.STOPPING and view.status is RunStatus.FOREIGN:
            self._ready(None, "Das Spiel ist von einem anderen Befehl belegt.")
            return True
        if self.stage is Stage.STOPPING:
            if view.status is not RunStatus.STOPPED:
                self._say_stopping(view)
                return False
            if view.cut_off:
                # Nothing over a ranked battle that may go on: the user looks at the game first,
                # and a job would replace the state that says so.
                self._plan = None
                self._ready(None, view.ended)
                return True
            self._go()
            return True
        # A run of somebody else: our job has ended, or it never got the game.
        if view.status is not RunStatus.STOPPED and (not _taken(view) or self._thinks(view)):
            return False
        if self.stage is Stage.LIST:
            self._listed(view)
        elif self.stage is Stage.PLAN:
            self._planned(view)
        else:
            self._looked(view)
        return True

    def _thinks(self, view: RunView) -> bool:
        """The planner may still be at work, although nobody says who has the game."""
        if self.stage is not Stage.PLAN or view.status is not RunStatus.FOREIGN:
            return False
        if self._foreign_at is None:
            self._foreign_at = self._wall()
        return self._wall() - self._foreign_at < THINK_S

    def _end_job(self, view: RunView) -> None:
        if not self._ending:
            return
        if view.status is RunStatus.STOPPED or _taken(view):
            self._ending = False
        elif view.mode is Mode.WAR and view.controllable:
            # Before that it has not said who it is, so it cannot be asked.
            self._ending = not self._request(ControlAction.STOP)

    def _say_stopping(self, view: RunView) -> None:
        assert self.page is not None
        text = f"Der Bot macht noch fertig (seit {duration(view.waiting_s)}), dann wird gelesen."
        if self._plan is not None:
            text = f"Der Bot macht noch fertig (seit {duration(view.waiting_s)}), dann der Plan."
        if view.overdue:
            text = NO_REACTION
        self.page.wait(text)

    # -- the jobs -----------------------------------------------------------------------------
    def _begin(self, stage: Stage, text: str, *job: str) -> None:
        assert self.page is not None
        try:
            self._since = self._runs.start_war(*job)
        except (BotError, OSError) as exc:
            log.error(format_event("panel_start_failed", error=error_text(exc)))
            self._ready(self.page.war_list, _NO_START)
            return
        self.stage, self.page.drops = stage, ""
        self.page.wait(text)

    def _go(self) -> None:
        """What the bot was stopped for: a plan, or the list of the enemies."""
        self._foreign_at = None
        if self._plan is None:
            self._ask_attack()
            self._begin(Stage.LIST, _READS, "--list")
            return
        assert self.page is not None
        if self.page.war_list is not None:
            # The job leaves the base that was found before, so nothing may say it is open.
            self.page.war_list = replace(self.page.war_list, result=None)
        member, enemy = map(str, self._plan)
        hall = () if self._hall is None else ("--hall", str(self._hall))
        self._begin(Stage.PLAN, PLANNING, "--friend", member, "--target", enemy, *hall)

    def _ask_attack(self) -> None:
        try:
            self._attack = self._read_attack()
        except (BotError, OSError) as exc:
            log.error(format_event("panel_war_config", error=error_text(exc)))
            self._attack = WarAttack.OFF

    def _ready(self, war_list: WarList | None, message: str = "") -> None:
        assert self.page is not None
        self.stage, self.page.drops = Stage.READY, ""
        self._know()
        self.page.show(war_list, message)

    def _listed(self, view: RunView) -> None:
        war_list = read_list(self._directory)
        if war_list is None or war_list.at < self._since:
            # An older list would look like the answer to this reading.
            self._ready(None, _why(view) or "Es wurde keine Liste gelesen.")
            return
        self._ready(war_list, _lost(view))

    def _looked(self, view: RunView) -> None:
        war_list = read_list(self._directory)
        result = None if war_list is None else war_list.result
        if result is None or result.pick_id != self._pick_id:
            self._ready(war_list, f"Kein Ergebnis. {_why(view)}".strip())
            return
        self._ready(war_list, _lost(view))

    def _planned(self, view: RunView) -> None:
        assert self.page is not None and self._plan is not None
        (member, enemy), self._plan = self._plan, None
        lines = saved_plan(
            self._directory, member, self._wall(), enemy=enemy, since=self._since
        )  # fmt: skip
        if not lines:
            self._ready(self.page.war_list, f"Kein Ergebnis. {_why(view)}".strip())
            return
        self._ready(self.page.war_list)
        lost = _lost(view)
        self.page.show_plan(member, (*((shown(lost),) if lost else ()), *lines))

    def _choose(self, number: int | None) -> None:
        assert self.page is not None and self.page.war_list is not None and number is not None
        war_list = self.page.war_list
        try:
            pick = write_pick(self._directory, war_list, number, self._wall())
        except (OSError, ValueError) as exc:
            log.error(format_event("panel_pick_failed", error=error_text(exc)))
            self._ready(war_list, "Die Auswahl konnte nicht gespeichert werden.")
            return
        self._pick_id, self._number = pick.id, number
        text = f"Nr. {number} wird im Spiel gesucht, es wird nicht angegriffen ..."
        if self.page.attack is WarAttack.ON:
            text = f"Nr. {number} wird im Spiel gesucht und angegriffen ..."
        flags = () if self.page.attack is WarAttack.OFF else ("--attack", self.page.attack.value)
        self._begin(Stage.TARGET, text, "--target", pick.id, *flags)

    def _request(self, action: ControlAction) -> bool:
        try:
            return self._runs.request(action)
        except OSError as exc:
            log.warning(format_event("panel_request_failed", error=error_text(exc)))
            return False

    # -- the page -----------------------------------------------------------------------------
    def handle(self, event: Event, at: float, size: tuple[int, int], view: RunView) -> (
        tuple[Act, str]
    ):  # fmt: skip
        """Hand ``event`` to the page and carry its order out. Returns the act and what to tell
        the user in the menu."""
        assert self.page is not None
        self.page.bot_runs = view.status is not RunStatus.STOPPED
        return self.carry_out(self.page.handle(event, at, size), view)

    def carry_out(self, order: PageOrder, view: RunView) -> tuple[Act, str]:
        """The order of the page, or of the window in its place. Returns like ``handle``."""
        assert self.page is not None
        if order.act is Act.BACK:
            return order.act, self._close(view)
        if order.act is Act.FRIEND:
            if self.stage is not Stage.READY or order.number is None:
                return Act.NOTHING, ""
            if order.enemy is None or not can_plan():
                lines = friend_plan(self._directory, order.number, self._wall())
                self.page.show_plan(order.number, lines)
                return order.act, ""
        if order.act is Act.PICK and self.page.no_target:
            # The page asks nobody then; the window may have sent it all the same.
            self.page.refuse()
            return Act.NOTHING, ""
        jobs = (Act.RELOAD, Act.FRIEND)
        if order.act in jobs:
            self._plan = None
            if order.number is not None and order.enemy is not None:
                self._plan, self._hall = (order.number, order.enemy), order.hall
        if order.act in jobs and self._beside:
            self._beside = False
            trouble = self._stop_first(view)
            if trouble:
                self._beside = True
                self._ready(self.page.war_list, trouble)
                return Act.NOTHING, ""
            self._go_after(view)
            return order.act, ""
        if order.act in (Act.PICK, Act.GO_ON, *jobs):
            if view.status is not RunStatus.STOPPED:
                self._ready(self.page.war_list, "Das Spiel ist gerade belegt: bitte kurz warten.")
                return Act.NOTHING, ""
            if order.act is Act.GO_ON:
                return order.act, self._close(view)
            if order.act is Act.PICK:
                self._choose(order.number)
            else:
                self._go()
        return order.act, ""

    def lines(self, at: float, now: datetime, size: tuple[int, int]) -> list[Line]:
        assert self.page is not None
        return list(self.page.render(at, now, size).lines)


def _taken(view: RunView) -> bool:
    """Whether something else than a job of the clan war has the game."""
    return view.status is RunStatus.FOREIGN or (view.controllable and view.mode is not Mode.WAR)


def _why(view: RunView) -> str:
    return _BUSY if _taken(view) else view.ended


def _lost(view: RunView) -> str:
    """The end of a job that did not get home matters more than what it found."""
    return view.ended if "Heimweg" in view.ended else ""
