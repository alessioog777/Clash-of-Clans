"""The enemy page of the panel: all bases of the enemy clan, and the user's choice.

Pure: no game, no files, no console. ``WarPage.render`` returns lines together with the map
from painted row to base, ``handle`` returns what the panel has to do. The bot never
chooses: nothing is marked beforehand, a click or a number only asks a question, and only
Y (or a click on it) after that question was on the screen makes a pick. Who is not in the war
gets no question at all. "Plan for a friend" is for everybody: it names one of our own members.
"""

import textwrap
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from cocbot.panel_input import CTRL_C, ESC, Click, Event, Nav, Wheel
from cocbot.panel_view import WIDTH, Line, Style
from cocbot.panel_war_text import (
    CHOOSE,
    DOES,
    PREVIEW,
    WHY_NOT,
    busy_lines,
    clip,
    friend_lines,
    known_lines,
    news,
    no_target,
    question,
    refusal,
    stars_text,
)
from cocbot.war_config import WarAttack
from cocbot.war_files import MAX_BASES, MAX_STARS, ListPhase, WarBase, WarList
from cocbot.war_status import WarNow, span

# A second click of the hand that chose the row must not answer the question.
CLICK_GUARD_S = 0.5
# So long after the rows have moved a click was aimed at where they were before.
MOVED_GUARD_S = 0.4
# A question nobody answers is taken back.
QUESTION_S = 30.0
# Rows per notch of the wheel.
WHEEL_ROWS = 3
# An older list is shown with a hint to read it again.
OLD_S = 900.0
MIN_WIDTH = 40
_TOP = 8
# Between the bases and the edge of the window: always as many lines, so that a question
# never appears where a base was painted a moment ago.
_BOTTOM = 6
MIN_HEIGHT = _TOP + _BOTTOM + 1
_BACKSPACE = ("\x08", "\x7f")
_ENTER = ("\r", "\n")
# In the place of a number: the question whether the bot may stop so that the enemies are read.
_READ_AGAIN = 0


class Act(Enum):
    NOTHING = "nothing"
    # The user confirmed ``PageOrder.number`` of ``WarPage.war_list``.
    PICK = "pick"
    # Read the enemies again.
    RELOAD = "reload"
    # Leave the page. Nothing was chosen.
    BACK = "back"
    # Leave the page and let the bot of before go on.
    GO_ON = "go_on"
    # A plan for ``PageOrder.number``, a member of our own clan, against ``PageOrder.enemy``;
    # without an enemy only the plan that was made last is shown. Attacks nothing.
    FRIEND = "friend"


@dataclass(frozen=True)
class PageOrder:
    act: Act = Act.NOTHING
    number: int | None = None
    enemy: int | None = None
    # The town hall of that member, when the user has stated it.
    hall: int | None = None


class Answer(Enum):
    YES = "y"
    NO = "n"


@dataclass(frozen=True)
class Spot:
    """A part of a painted row that can be clicked: columns ``left`` up to before ``right``."""

    left: int
    right: int
    target: int | Answer


@dataclass(frozen=True)
class Painted:
    lines: tuple[Line, ...]
    # Painted row (0 is the top line) to what can be clicked in it.
    hits: dict[int, tuple[Spot, ...]]

    def at(self, x: int, y: int) -> int | Answer | None:
        return next((s.target for s in self.hits.get(y, ()) if s.left <= x < s.right), None)


_NOTHING = Painted((), {})
# "Ja" on the German pages of the panel.
_YES = (Answer.YES.value, "j")


class WarPage:
    """The state of the open page. ``at`` is always the panel's monotonic clock, ``size`` the
    columns and rows it paints with. ``clicks``: the console reports clicks and the lines
    are painted in place (never true for ``PlainPainter``)."""

    def __init__(self, *, clicks: bool) -> None:
        self._clicks = clicks
        # A bot was stopped for this page: [W] starts it again.
        self.can_go_on = False
        self.war_list: WarList | None = None
        # ``[war] attack``; what it means for the list that is shown: ``attack``.
        self.allowed = WarAttack.OFF
        # The last thing known about the war, also from before this page was opened. Its part
        # counts as said now: whoever sets it has dropped what is over (``WarNow.settled``).
        self.status: WarNow | None = None
        # The page only repeats what was seen before, and the bot goes on.
        self.beside = False
        # A bot goes on now: beside it, reading again is asked for first.
        self.bot_runs = False
        # The bot stops for a new version and goes on after it (``updates``).
        self.update = False
        # What a stop for this page takes away for good, "" when nothing.
        self.drops = ""
        self._busy = "Reading all enemies ..."
        self._message = ""
        self._typed = ""
        # The number that is typed is one of our members, or the enemy for ``_member``.
        self._friend = False
        self._member: int | None = None
        # The plan on the screen in the place of the bases, and whose it is.
        self._plan: tuple[str, ...] = ()
        self._plan_for: int | None = None
        self._asked: int | None = None
        # When the question was painted for the first time.
        self._asked_at: float | None = None
        self._top = 0
        self._room = 1
        # Lines of the plan at the width of the window.
        self._plan_rows = 0
        self._painted = _NOTHING
        # The bases on the screen from top to bottom, and when they came to stand there.
        self._rows: tuple[int, ...] = ()
        self._moved_at: float | None = None
        self._size: tuple[int, int] | None = None

    @property
    def asking(self) -> int | None:
        """The number the open question is about."""
        return self._asked

    @property
    def busy(self) -> str:
        """What goes on while nothing can be chosen."""
        return self._busy

    @property
    def message(self) -> str:
        return self._message

    @property
    def attack(self) -> WarAttack:
        """What the bot does with a base that is picked now: only the Battle Day has attacks."""
        war = self.war_list
        return self.allowed if war and war.phase is ListPhase.BATTLE else WarAttack.OFF

    @property
    def no_target(self) -> str:
        """Why no enemy can be chosen, "" when one can be."""
        return no_target(self.war_list, self.status)

    @property
    def plan(self) -> tuple[str, ...]:
        """The lines of the plan for a friend that is shown; empty when none is."""
        return self._plan

    def show_plan(self, number: int, lines: tuple[str, ...]) -> None:
        self._forget()
        self._plan, self._plan_for, self._top, self._message = lines, number, 0, ""

    def close_plan(self) -> None:
        self._forget()
        self._plan, self._plan_for, self._top = (), None, 0

    def refuse(self) -> None:
        """An enemy was chosen although none can be."""
        self._forget()
        self._message = refusal(self.no_target)

    def wait(self, text: str) -> None:
        """A job goes on: show ``text``; nothing can be chosen until ``show``."""
        self.close_plan()
        self._busy, self._message = text, ""

    def show(self, war_list: WarList | None, message: str = "") -> None:
        """The job has ended: show its list (None: there is none) and ``message``."""
        same = (
            war_list is not None
            and self.war_list is not None
            and war_list.list_id == self.war_list.list_id
        )
        top = 0 if self._plan or not same else self._top
        self.close_plan()
        self._top = top
        self.war_list, self._busy, self._message = war_list, "", message

    def _forget(self) -> None:
        """No question, no digits, and what is on the screen cannot be clicked any more."""
        self._asked = self._asked_at = None
        self._typed, self._friend, self._member = "", False, None
        self._painted = _NOTHING

    # -- input -----------------------------------------------------------------------------

    def handle(self, event: Event, at: float, size: tuple[int, int]) -> PageOrder:
        self._expire(at)
        if isinstance(event, Click):
            return self._click(event, at, size)
        if isinstance(event, Wheel):
            self._scroll(event.notches * WHEEL_ROWS)
        elif isinstance(event, Nav):
            self._move(event)
        elif self._asked is not None:
            return self._answer(event.lower())
        else:
            return self._key(event.lower())
        return PageOrder()

    def _click(self, click: Click, at: float, size: tuple[int, int]) -> PageOrder:
        # After a resize the rows are somewhere else until the page is painted again.
        if not self._clicks or size != self._size:
            return PageOrder()
        target = self._painted.at(click.x, click.y)
        if isinstance(target, Answer):
            if self._asked_at is None or at - self._asked_at < CLICK_GUARD_S:
                return PageOrder()
            return self._answer(target.value)
        moved = self._moved_at is not None and at - self._moved_at < MOVED_GUARD_S
        if target is not None and self._asked is None and not moved:
            self._ask(target)
        return PageOrder()

    def _answer(self, key: str) -> PageOrder:
        number = self._asked
        if key in _YES and self._asked_at is not None:
            self._forget()
            return PageOrder(Act.PICK, number) if number else PageOrder(Act.RELOAD)
        if key in (Answer.NO.value, ESC, CTRL_C):
            self._forget()
            self._message = "OK, nothing was chosen." if number else "OK, the bot goes on."
        return PageOrder()

    def _key(self, key: str) -> PageOrder:
        if key == ESC and self._plan:
            self.close_plan()
            return PageOrder()
        if key == CTRL_C or (key == ESC and not self._typed and not self._friend):
            self._forget()
            return PageOrder(Act.BACK)
        if key in ("+", "-"):
            self._move(Nav.PAGE_DOWN if key == "+" else Nav.PAGE_UP)
            return PageOrder()
        if self._busy or self._plan:
            return PageOrder()
        if key == ESC:
            # One step back: the digits, the member, the question.
            if not self._typed:
                self._friend, self._member = self._member is not None, None
            self._typed = ""
        elif key == "f" and not self._friend:
            self._forget()
            self._friend, self._message = True, ""
        elif key in _BACKSPACE:
            self._typed = self._typed[:-1]
        elif key == "r" and not self._friend:
            self._forget()
            if not (self.beside and self.bot_runs):
                return PageOrder(Act.RELOAD)
            self._asked, self._message = _READ_AGAIN, ""
        elif key == "w" and self.can_go_on and not self._friend:
            self._forget()
            return PageOrder(Act.GO_ON)
        elif key in _ENTER and self._friend and (self._typed or self._member is not None):
            return self._for_friend(int(self._typed) if self._typed else None)
        elif key in _ENTER and self._typed:
            return self._enter(int(self._typed))
        elif len(key) == 1 and key in "0123456789":
            if len(self._typed) < 2 and (self._typed or key != "0"):
                self._typed += key
                self._message = ""
        return PageOrder()

    def _for_friend(self, number: int | None) -> PageOrder:
        """The two numbers of a plan, one after the other. Only the first one is needed."""
        if self._member is None and number is not None:
            if number > MAX_BASES:
                self._forget()
                self._message = f"There is no member no. {number}."
            else:
                self._member, self._typed = number, ""
            return PageOrder()
        member, war = self._member, self.war_list
        known = war is None or not war.complete or number is None or war.base(number) is not None
        self._forget()
        if known and (number is None or number <= MAX_BASES):
            return PageOrder(Act.FRIEND, member, number)
        self._message = f"There is no enemy no. {number}."
        return PageOrder()

    def _enter(self, number: int) -> PageOrder:
        self._forget()
        if self.war_list is None or self.war_list.base(number) is None:
            self._message = f"No. {number} is not in the list."
        elif self.no_target:
            self.refuse()
        else:
            self._ask(number)
        return PageOrder()

    def _ask(self, number: int) -> None:
        self._asked, self._asked_at = number, None
        self._typed = self._message = ""
        assert self.war_list is not None
        row = [base.number for base in self.war_list.bases].index(number)
        self._top = min(max(self._top, row - self._room + 1), row)

    def _expire(self, at: float) -> None:
        if self._asked_at is not None and at - self._asked_at >= QUESTION_S:
            self._forget()
            self._message = "No answer: nothing was chosen."

    def _move(self, nav: Nav) -> None:
        self._scroll(
            {
                Nav.UP: -1,
                Nav.DOWN: 1,
                Nav.PAGE_UP: -self._room,
                Nav.PAGE_DOWN: self._room,
                Nav.HOME: -self._length,
                Nav.END: self._length,
            }[nav]
        )

    def _scroll(self, rows: int) -> None:
        self._top = max(0, min(self._top + rows, self._length - self._room))
        # The rows on the screen are the old ones until the page is painted again.
        self._painted = _NOTHING

    @property
    def _bases(self) -> tuple[WarBase, ...]:
        return () if self.war_list is None or self._plan else self.war_list.bases

    @property
    def _length(self) -> int:
        """How many lines can be scrolled."""
        return self._plan_rows if self._plan else len(self._bases)

    # -- screen ----------------------------------------------------------------------------

    def render(self, at: float, now: datetime, size: tuple[int, int]) -> Painted:
        """The whole screen. ``size`` as for ``handle``; the last column stays empty."""
        if self._size not in (None, size) and self._asked is not None:
            self._forget()
            self._message = "The window has a new size: please choose again."
        self._expire(at)
        self._size = size
        width, height = min(size[0] - 1, WIDTH), size[1]
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            # Nothing can be answered here either: the question would not be visible.
            self._forget()
            line = Line("Please make the window larger. [Esc] back"[: max(0, width)])
            return Painted((line,), {})
        self._room = height - _TOP - _BOTTOM
        plan = [row for line in self._plan for row in textwrap.wrap(line, width) or [""]]
        self._plan_rows = len(plan)
        self._top = max(0, min(self._top, self._length - self._room))
        view = slice(self._top, self._top + self._room)
        bases = self._bases[view]
        rows = tuple(base.number for base in bases)
        if self._rows and rows != self._rows:
            self._moved_at = at
        self._rows = rows
        lines = self._head(now, width)
        hits: dict[int, tuple[Spot, ...]] = {}
        lines += [Line(row) for row in plan[view]]
        free = not (self._busy or self._friend or self.no_target)
        for base in bases:
            if self._clicks and free and self._asked is None:
                hits[len(lines)] = (Spot(0, width, base.number),)
            lines.append(self._row(base, width))
        lines.append(self._range(len(plan[view]) or len(bases)))
        lines.append(Line("-" * width, Style.DIM))
        lines += self._foot(hits, len(lines))
        if self._asked is not None and self._asked_at is None:
            self._asked_at = at
        cut = tuple(Line(clip(line.text, width), line.style) for line in lines)
        self._painted = Painted(cut, hits)
        return self._painted

    def _head(self, now: datetime, width: int) -> list[Line]:
        """Always ``_TOP`` lines."""
        title = "CLAN WAR - " + ("plan for a friend" if self._plan else "enemies")
        war, at, why = self.war_list, now.timestamp(), self.no_target
        if why:
            safety = [Line(why, Style.WARN), Line(WHY_NOT[why], Style.WARN)]
        else:
            armed = self.attack is not WarAttack.OFF or (war is not None and war.armed)
            first = Line(CHOOSE, Style.GOOD) if armed else Line(PREVIEW, Style.WARN)
            safety = [first, Line(DOES[self.attack], Style.WARN)]
        lines = [
            Line(f"{title}{now.strftime('%H:%M:%S'):>{width - len(title)}}", Style.TITLE),
            Line("-" * width, Style.DIM),
            *safety,
            *known_lines(war, self.status, at),
        ]
        if self._plan:
            return [*lines, Line(""), Line(f"Our member no. {self._plan_for}", Style.DIM)]
        if war is None:
            return [*lines, Line(""), Line("")]
        age = at - war.at
        old = age >= OLD_S
        hint = ": better read again with [R]" if old else ""
        return [
            *lines,
            Line(f"Enemies read {span(age)} ago{hint}", Style.WARN if old else Style.DIM),
            Line("    No.  Stars   Name", Style.DIM),
        ]

    def _row(self, base: WarBase, width: int) -> Line:
        chosen = base.number == self._asked
        mark = ">" if chosen else " "
        done = "  (3 stars already)" if base.stars == MAX_STARS else ""
        front = f" {mark} {base.number:>2}.   {stars_text(base)}   "
        name = clip(base.name or "(name not readable)", width - len(front) - len(done))
        # The name last: how wide its characters are is up to the terminal.
        style = Style.TITLE if chosen else Style.DIM if done else Style.PLAIN
        return Line(front + name + done, style)

    def _range(self, on_screen: int) -> Line:
        war = self.war_list
        text, style = "", Style.DIM
        if not self._plan:
            if war is None or not war.bases:
                return Line("" if self._busy else "No enemies were read.", Style.WARN)
            if not war.complete:
                text, style = "The list is not complete! ", Style.WARN
        if on_screen < self._length:
            text += f"Line {self._top + 1}-{self._top + on_screen} of {self._length}: scroll"
        return Line(text, style)

    def _foot(self, hits: dict[int, tuple[Spot, ...]], row: int) -> list[Line]:
        """Always ``_BOTTOM`` - 2 lines."""
        if self._plan:
            return [Line(""), Line(""), Line(""), Line("[Esc] close the plan", Style.DIM)]
        if self._busy:
            return busy_lines(self._busy, self.drops)
        if self._asked is not None:
            return self._question(self._asked, hits, row)
        result = None if self.war_list is None else self.war_list.result
        first, second = news(self._message, self.update, self.beside, result)
        if self._friend:
            return friend_lines(self._member, self._typed, self.status, self.drops)
        how = "Click an enemy, or type a number" if self._clicks else "Type a number"
        turn = "wheel, arrows or [+] [-]" if self._clicks else "[+] [-]"
        if self.no_target or self.war_list is None:
            how = ""
        keys = f"[F] plan for a friend  [R] read again  [Esc] back  {turn}: scroll"
        if self.can_go_on:
            keys = "[W] let the bot carry on  [F] plan for a friend  [R] read again  [Esc] back"
        if self._size is None or len(keys) >= self._size[0]:
            keys = ("[W] bot  " if self.can_go_on else "") + "[F] friend  [R] read  [Esc] back"
        return [
            Line(first, Style.WARN),
            Line(second, Style.WARN),
            Line(f"{how} + Enter: {self._typed}_" if how else ""),
            Line(keys, Style.DIM),
        ]

    def _question(self, number: int, hits: dict[int, tuple[Spot, ...]], row: int) -> list[Line]:
        base = None if self.war_list is None else self.war_list.base(number)
        assert base is not None or number == _READ_AGAIN
        lines, yes, no = question(base, self.drops, self.attack)
        if self._clicks:
            start = len(yes) + 4
            hits[row + 3] = (
                Spot(0, len(yes), Answer.YES),
                Spot(start, start + len(no), Answer.NO),
            )
        return [*lines, Line(f"{yes}    {no}", Style.TITLE)]
