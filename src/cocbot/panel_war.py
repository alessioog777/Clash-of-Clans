"""The enemy page of the panel: all bases of the enemy clan, and the user's choice.

Pure: no game, no files, no console. ``WarPage.render`` returns lines together with the map
from painted row to base, ``handle`` returns what the panel has to do. The bot never
chooses: nothing is marked beforehand, a click or a number only asks a question, and only
J (or a click on it) after that question was on the screen makes a pick.
"""

import unicodedata
from dataclasses import dataclass
from datetime import datetime
from enum import Enum

from cocbot.panel_input import CTRL_C, ESC, Click, Event, Nav, Wheel
from cocbot.panel_view import WIDTH, Line, Style, duration
from cocbot.war_files import MAX_STARS, ListPhase, TargetCode, TargetResult, WarBase, WarList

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
_TOP = 7
# Between the bases and the edge of the window: always as many lines, so that a question
# never appears where a base was painted a moment ago.
_BOTTOM = 6
MIN_HEIGHT = _TOP + _BOTTOM + 1
_BACKSPACE = ("\x08", "\x7f")
_ENTER = ("\r", "\n")

# The lines about safety are short: they have to fit into the narrowest window.
NOT_BUILT = "Greift nicht an: noch nicht eingebaut."
PHASES = {
    ListPhase.PREPARATION: "Vorbereitungstag",
    ListPhase.BATTLE: "Kampftag",
    ListPhase.ENDED: "Krieg beendet",
    ListPhase.UNKNOWN: "nicht erkannt",
}
_PART = {None: "nicht sicher gelesen", False: "ja", True: "nein, nur Zuschauer"}
# What became of the chosen base (after "Nr. 3", or alone), and what to do now.
_AGAIN = "Bitte noch einmal wählen."
_RESULTS = {
    TargetCode.FOUND: ("wiedergefunden und geöffnet.", NOT_BUILT),
    TargetCode.NAME_UNSURE: ("offen, Name nicht bestätigt.", NOT_BUILT),
    TargetCode.NO_PICK: ("nicht geprüft: Auswahl fehlt.", _AGAIN),
    TargetCode.OTHER_LIST: ("nicht geprüft: Liste ist neu.", _AGAIN),
    TargetCode.EXPIRED: ("nicht geprüft: Auswahl zu alt.", _AGAIN),
    TargetCode.USED: ("nicht geprüft: schon verbraucht.", _AGAIN),
    TargetCode.NOT_CLAIMED: ("nicht geprüft: Datei gesperrt.", _AGAIN),
    TargetCode.OTHER_WAR: ("nicht geprüft: anderer Krieg.", "Bitte [R] neu lesen."),
    TargetCode.NOT_REACHED: ("im Spiel nicht gefunden.", "Es wurde nichts angegriffen."),
    TargetCode.OTHER_NAME: ("hat jetzt einen anderen Namen.", "Bitte [R] neu lesen."),
    TargetCode.UNKNOWN_SCREEN: ("abgebrochen: Bild nicht erkannt.", "Das Bild ist gespeichert."),
    TargetCode.STOPPED: ("abgebrochen: du hast gestoppt.", ""),
    TargetCode.FAILED: ("abgebrochen: Fehler.", "Näheres steht im Protokoll."),
}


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


@dataclass(frozen=True)
class PageOrder:
    act: Act = Act.NOTHING
    number: int | None = None


class Answer(Enum):
    YES = "j"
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


def _stars(base: WarBase) -> str:
    return f"{'?' if base.stars is None else base.stars}/{MAX_STARS}"


class WarPage:
    """The state of the open page. ``at`` is always the panel's monotonic clock, ``size`` the
    columns and rows it paints with. ``clicks``: the console reports clicks and the lines
    are painted in place (never true for ``PlainPainter``)."""

    def __init__(self, *, clicks: bool) -> None:
        self._clicks = clicks
        # A bot was stopped for this page: [W] starts it again.
        self.can_go_on = False
        self.war_list: WarList | None = None
        self._busy = "Die Gegner werden gelesen ..."
        self._message = ""
        self._typed = ""
        self._asked: int | None = None
        # When the question was painted for the first time.
        self._asked_at: float | None = None
        self._top = 0
        self._room = 1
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

    def wait(self, text: str) -> None:
        """A job goes on: show ``text``; nothing can be chosen until ``show``."""
        self._forget()
        self._busy, self._message = text, ""

    def show(self, war_list: WarList | None, message: str = "") -> None:
        """The job has ended: show its list (None: there is none) and ``message``."""
        same = (
            war_list is not None
            and self.war_list is not None
            and war_list.list_id == self.war_list.list_id
        )
        self._forget()
        if not same:
            self._top = 0
        self.war_list, self._busy, self._message = war_list, "", message

    def _forget(self) -> None:
        """No question, no digits, and what is on the screen cannot be clicked any more."""
        self._asked = self._asked_at = None
        self._typed = ""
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
        if key == Answer.YES.value and self._asked_at is not None:
            self._forget()
            return PageOrder(Act.PICK, number)
        if key in (Answer.NO.value, ESC, CTRL_C):
            self._forget()
            self._message = "Gut, nichts gewählt."
        return PageOrder()

    def _key(self, key: str) -> PageOrder:
        if key == CTRL_C or (key == ESC and not self._typed):
            self._forget()
            return PageOrder(Act.BACK)
        if self._busy:
            return PageOrder()
        if key == ESC:
            self._typed = ""
        elif key in _BACKSPACE:
            self._typed = self._typed[:-1]
        elif key == "r":
            self._forget()
            return PageOrder(Act.RELOAD)
        elif key == "w" and self.can_go_on:
            self._forget()
            return PageOrder(Act.GO_ON)
        elif key in ("+", "-"):
            self._move(Nav.PAGE_DOWN if key == "+" else Nav.PAGE_UP)
        elif key in _ENTER and self._typed:
            number, self._typed = int(self._typed), ""
            if self.war_list is None or self.war_list.base(number) is None:
                self._message = f"Nr. {number} steht nicht in der Liste."
            else:
                self._ask(number)
        elif len(key) == 1 and key in "0123456789":
            if len(self._typed) < 2 and (self._typed or key != "0"):
                self._typed += key
                self._message = ""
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
            self._message = "Keine Antwort: nichts gewählt."

    def _move(self, nav: Nav) -> None:
        self._scroll(
            {
                Nav.UP: -1,
                Nav.DOWN: 1,
                Nav.PAGE_UP: -self._room,
                Nav.PAGE_DOWN: self._room,
                Nav.HOME: -len(self._bases),
                Nav.END: len(self._bases),
            }[nav]
        )

    def _scroll(self, rows: int) -> None:
        self._top = max(0, min(self._top + rows, len(self._bases) - self._room))
        # The rows on the screen are the old ones until the page is painted again.
        self._painted = _NOTHING

    @property
    def _bases(self) -> tuple[WarBase, ...]:
        return () if self.war_list is None else self.war_list.bases

    # -- screen ----------------------------------------------------------------------------

    def render(self, at: float, now: datetime, size: tuple[int, int]) -> Painted:
        """The whole screen. ``size`` as for ``handle``; the last column stays empty."""
        if self._size not in (None, size) and self._asked is not None:
            self._forget()
            self._message = "Fenstergröße geändert: bitte noch einmal wählen."
        self._expire(at)
        self._size = size
        width, height = min(size[0] - 1, WIDTH), size[1]
        if width < MIN_WIDTH or height < MIN_HEIGHT:
            # Nothing can be answered here either: the question would not be visible.
            self._forget()
            line = Line("Bitte das Fenster größer ziehen. [Esc] zurück"[: max(0, width)])
            return Painted((line,), {})
        self._room = height - _TOP - _BOTTOM
        self._top = max(0, min(self._top, len(self._bases) - self._room))
        shown = self._bases[self._top : self._top + self._room]
        rows = tuple(base.number for base in shown)
        if self._rows and rows != self._rows:
            self._moved_at = at
        self._rows = rows
        lines = self._head(now, width)
        hits: dict[int, tuple[Spot, ...]] = {}
        for base in shown:
            if self._clicks and not self._busy and self._asked is None:
                hits[len(lines)] = (Spot(0, width, base.number),)
            lines.append(self._row(base, width))
        lines.append(self._range(len(shown)))
        lines.append(Line("-" * width, Style.DIM))
        lines += self._foot(hits, len(lines))
        if self._asked is not None and self._asked_at is None:
            self._asked_at = at
        cut = tuple(Line(clip(line.text, width), line.style) for line in lines)
        self._painted = Painted(cut, hits)
        return self._painted

    def _head(self, now: datetime, width: int) -> list[Line]:
        title = "CLANKRIEG - Gegner"
        lines = [
            Line(f"{title}{now.strftime('%H:%M:%S'):>{width - len(title)}}", Style.TITLE),
            Line("-" * width, Style.DIM),
        ]
        war = self.war_list
        lines.append(
            Line("KAMPFTAG: Ziel wählen.", Style.GOOD)
            if war is not None and war.armed
            else Line("VORSCHAU: Der Bot sucht das Ziel nur.", Style.WARN)
        )
        lines.append(Line(NOT_BUILT, Style.WARN))
        if war is None:
            return [*lines, Line(""), Line(""), Line("")]
        age = now.timestamp() - war.at
        old = age >= OLD_S
        lines.append(
            Line(
                f"Phase: {PHASES[war.phase]}   Aufgeboten: {_PART[war.spectator]}",
                Style.PLAIN,
            )
        )
        lines.append(
            Line(
                f"Gelesen vor {duration(age)}" + (": besser neu lesen mit [R]" if old else ""),
                Style.WARN if old else Style.DIM,
            )
        )
        lines.append(Line("    Nr.  Sterne  Name", Style.DIM))
        return lines

    def _row(self, base: WarBase, width: int) -> Line:
        chosen = base.number == self._asked
        mark = ">" if chosen else " "
        done = "  (schon 3 Sterne)" if base.stars == MAX_STARS else ""
        front = f" {mark} {base.number:>2}.   {_stars(base)}   "
        name = clip(base.name or "(Name nicht lesbar)", width - len(front) - len(done))
        # The name last: how wide its characters are is up to the terminal.
        style = Style.TITLE if chosen else Style.DIM if done else Style.PLAIN
        return Line(front + name + done, style)

    def _range(self, shown: int) -> Line:
        war = self.war_list
        if war is None or not war.bases:
            return Line("" if self._busy else "Keine Gegner gelesen.", Style.WARN)
        text = "" if war.complete else "Liste unvollständig! "
        if shown < len(war.bases):
            text += f"Zeile {self._top + 1}-{self._top + shown} von {len(war.bases)}: blättern"
        return Line(text, Style.DIM if war.complete else Style.WARN)

    def _foot(self, hits: dict[int, tuple[Spot, ...]], row: int) -> list[Line]:
        """Always ``_BOTTOM`` - 2 lines."""
        if self._busy:
            return [Line(self._busy, Style.WARN), Line(""), Line(""), Line("[Esc] zurück")]
        if self._asked is not None:
            return self._question(self._asked, hits, row)
        how = "Gegner anklicken, oder Nummer" if self._clicks else "Nummer"
        turn = "Mausrad, Pfeile oder [+] [-]" if self._clicks else "[+] [-]"
        first, second = self._news()
        keys = f"[R] neu lesen  [Esc] zurück  {turn}: blättern"
        if self.can_go_on:
            keys = "[W] Bot weiterlaufen lassen  [R] neu lesen  [Esc] zurück  [+] [-] blättern"
            if self._size is None or len(keys) >= self._size[0]:
                keys = "[W] Bot weiter  [R] neu  [Esc] zurück"
        return [
            Line(first, Style.WARN),
            Line(second, Style.WARN),
            Line(f"{how} tippen + Enter: {self._typed}_"),
            Line(keys, Style.DIM),
        ]

    def _news(self) -> tuple[str, str]:
        if self._message:
            return self._message, ""
        result = None if self.war_list is None else self.war_list.result
        if result is None:
            return "", ""
        return result_text(result)

    def _question(self, number: int, hits: dict[int, tuple[Spot, ...]], row: int) -> list[Line]:
        assert self.war_list is not None
        base = self.war_list.base(number)
        assert base is not None
        name = f' "{clip(base.name, 16)}"' if base.name else ""
        yes, no = "[J] ja, prüfen", "[N] nein, andere"
        if self._clicks:
            start = len(yes) + 4
            hits[row + 3] = (
                Spot(0, len(yes), Answer.YES),
                Spot(start, start + len(no), Answer.NO),
            )
        return [
            Line(f"Nr. {number}{name} ({_stars(base)}) prüfen?", Style.WARN),
            Line("Er öffnet nur diese Basis und stoppt."),
            Line("Es wird nicht angegriffen.", Style.WARN),
            Line(f"{yes}    {no}", Style.TITLE),
        ]


def result_text(result: TargetResult) -> tuple[str, str]:
    """The end of the last target job, on two lines."""
    what, then = _RESULTS[result.code]
    if result.number is None:  # a pick that was refused before it was read
        return what[0].upper() + what[1:], then
    return f"Nr. {result.number} {what}", then
