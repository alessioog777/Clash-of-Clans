"""The panel's screen as lines of text (German), and how they get onto a console."""

import textwrap
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import Enum
from typing import TextIO

from cocbot.control_files import ControlAction
from cocbot.panel_keys import Ask
from cocbot.panel_ranked import CUT_OFF_OVER, OLD_S, counted, is_past, last_at
from cocbot.panel_run import Mode, RunStatus, RunView
from cocbot.panel_status import Status, Totals
from cocbot.panel_text import number
from cocbot.ranked_status import RankedStatus

WIDTH = 78
MIN_WIDTH = 40
# A console without ANSI codes prints the screen again at most this often on its own.
PLAIN_INTERVAL_S = 15.0
# Values older than this are shown with their time.
_FRESH = timedelta(minutes=5)
_SHORT = (("gold", "Gold"), ("elixir", "Elixier"), ("dark_elixir", "Dunkles"), ("gems", "Juwelen"))


class Style(Enum):
    """ANSI colours; the value is the SGR code."""

    PLAIN = ""
    TITLE = "1;36"
    GOOD = "32"
    WARN = "33"
    BAD = "31"
    DIM = "90"


@dataclass(frozen=True)
class Line:
    text: str
    style: Style = Style.PLAIN


def duration(seconds: float) -> str:
    """12 s, 4 Min, 2 Std 5 Min, 3 Tage 4 Std."""
    whole = max(0, int(seconds))
    if whole < 60:
        return f"{whole} s"
    minutes = whole // 60
    if minutes < 60:
        return f"{minutes} Min"
    hours, minutes = divmod(minutes, 60)
    if hours < 24:
        return f"{hours} Std {minutes} Min"
    days, hours = divmod(hours, 24)
    return f"{days} {'Tag' if days == 1 else 'Tage'} {hours} Std"


def _clock(at: datetime, now: datetime) -> str:
    return at.strftime("%H:%M" if at.date() == now.date() else "%d.%m. %H:%M")


def _state(view: RunView, now: datetime) -> Line:
    since = "" if view.since is None else f" seit {duration(now.timestamp() - view.since)}"
    if view.status is RunStatus.STOPPED:
        past = is_past(view.ended, view.ranked, now.timestamp())
        words = CUT_OFF_OVER if past else view.ended
        ended = f" ({words})" if words else ""
        return Line(f"gestoppt{ended}", Style.WARN)
    if view.status is RunStatus.FOREIGN:
        return Line("läuft, aber ohne Steuerung (anderer Befehl oder älterer Bot)", Style.WARN)
    if view.status is RunStatus.STARTING:
        return Line("startet ..." if view.mode is not None else "einen Moment ...", Style.WARN)
    if view.status is RunStatus.PAUSED:
        return Line(f"Pause (gestartet vor {duration(now.timestamp() - (view.since or 0))})",
                    Style.WARN)  # fmt: skip
    return Line(f"läuft{since}", Style.GOOD)


def _request(view: RunView) -> Line | None:
    if view.waiting is None:
        return None
    what = {
        ControlAction.PAUSE: "Pause",
        ControlAction.RESUME: "Weiter",
        ControlAction.STOP: "Stopp",
    }[view.waiting]
    how = "der Bot macht noch fertig" if view.heard else "wartet, bis der Bot es liest"
    text = f"{what} bestellt vor {duration(view.waiting_s)}: {how}"
    if view.overdue:
        return Line(f"{text}. Er reagiert schon lange nicht: [H] hart beenden", Style.BAD)
    return Line(text, Style.WARN)


def _storages(status: Status, capacity: Mapping[str, int], now: datetime) -> str:
    parts = []
    for key, name in _SHORT:
        value = status.resources.get(key)
        if value is None:
            continue
        most = capacity.get(key, 0)
        share = "" if most <= 0 else f" ({min(100, value * 100 // most)} %)"
        parts.append(f"{name} {number(value)}{share}")
    if not parts or status.resources_at is None:
        return "noch nicht gelesen"
    old = now - status.resources_at > _FRESH
    return " | ".join(parts) + (f"  (um {_clock(status.resources_at, now)})" if old else "")


def _columns(name: str, cells: Sequence[str], width: int) -> str:
    """A row of the table, a little closer together in a narrow window."""
    room = max(10, min(12, (width - 14) // len(cells)))
    return f"{name:<14}" + "".join(f"{cell:>{room}}" for cell in cells)


def _table_row(name: str, totals: Totals, width: int) -> str:
    loot = [number(totals.loot.get(key, 0)) for key in ("gold", "elixir", "dark_elixir")]
    cells = [str(totals.attacks), str(totals.stars), *loot]
    return _columns(f"  {name}", cells, width)


def _doing(view: RunView, status: Status, now: datetime) -> str:
    if view.status in (RunStatus.STOPPED, RunStatus.PAUSED):
        return "nichts"
    since = view.since or 0.0
    if status.activity is None or status.activity_since is None:
        return "noch nichts bekannt"
    if status.last_at is not None and status.last_at.timestamp() < since - 1:
        return "wird vorbereitet"  # the log still ends with an earlier run
    ago = duration((now - status.activity_since).total_seconds())
    return f"{status.activity} (seit {ago})"


def _ranked(ranked: RankedStatus, now: datetime) -> str:
    count = len(ranked.attacks)
    text = f"{count} {'Angriff' if count == 1 else 'Angriffe'}"
    text += f", {ranked.stars} {'Stern' if ranked.stars == 1 else 'Sterne'}" if count else ""
    if (used := counted(ranked)) is not None:
        text += f" (im Turnier {used[0]} von {used[1]} gemacht)"
    at = last_at(ranked)
    if now.timestamp() - at >= OLD_S:
        text += f", zuletzt {_clock(datetime.fromtimestamp(at), now)}"
    return text


def _menu(view: RunView, earlier: str) -> list[Line]:
    paused = view.status is RunStatus.PAUSED or view.waiting is ControlAction.PAUSE
    go_on = Line(f"  [W] Bot weiterlaufen lassen ({earlier}), wie vor dem Clankrieg", Style.GOOD)
    return [
        *([go_on] if earlier and view.status is RunStatus.STOPPED else []),
        Line("  [1] Betreuen     sammeln, ausbauen, forschen, aufräumen - ohne Angriffe"),
        Line("  [2] Farmen       betreuen, dazu Angriff um Angriff, bis die Lager voll sind"),
        Line("  [3] Clankrieg    alle Gegner zeigen, du wählst das Ziel (noch kein Angriff)"),
        Line("  [4] Nachtwelt    betreuen, dazu dort Angriffe bis zum Limit des Tages"),
        Line("  [5] Beides       Farmen + Nachtwelt, das Schiff fährt in den Pausen"),
        Line("  [6] / [7]        ein einziger Angriff daheim / in der Nachtwelt, dann Stopp"),
        Line("  [8] Gewertet     echte Liga-Angriffe, alle übrigen oder einer: fragt erst"),
        Line("  [9] Mauern       Angriff um Angriff, volle Lager gehen nur in Mauern"),
        Line(f"  [P] {'Weiter' if paused else 'Pause '}       [S] sauber stoppen"
             "       [Q] Terminal verlassen"),
    ]  # fmt: skip


def _question(ask: Ask, trial: bool) -> str | None:
    if ask is Ask.LEAVE:
        return "Soll der Bot weiterlaufen?  [J] ja  [N] nein, sauber stoppen  [Esc] zurück"
    if ask is Ask.LEAVE_WAR:
        return (
            "Der Clankrieg-Auftrag geht noch ins Dorf zurück, danach steht der Bot still. "
            "Terminal verlassen?  [J] ja  [N] nein"
        )
    if ask is Ask.HARD_STOP:
        return (
            "Der Bot reagiert nicht. Jetzt hart beenden? Ein laufender Kampf oder ein offenes "
            "Fenster im Spiel bleibt dann so stehen.  [J] ja, beenden  [N] nein, weiter warten"
        )
    if ask is Ask.RANKED and trial:
        return (
            "Probelauf: Es wird nichts angetippt, kein gewerteter Angriff beginnt. Was jetzt "
            "läuft, stoppt dafür und startet danach nicht wieder.  "
            "[A] alle übrigen  [E] nur einen  [Esc] zurück"
        )
    if ask is Ask.RANKED:
        return (
            "Echte gewertete Angriffe: Jeder zählt für die Liga und lässt sich nicht zurücknehmen. "
            "Was jetzt läuft, stoppt dafür und startet danach nicht wieder.  "
            "[A] alle übrigen  [E] nur einen  [Esc] zurück"
        )
    return None


def _start(view: RunView, status: Status) -> datetime | None:
    """When the run began, in the local time of the log lines."""
    if view.since is not None:
        return datetime.fromtimestamp(view.since).replace(microsecond=0)
    return status.started_at


def render(
    view: RunView,
    status: Status,
    now: datetime,
    *,
    ask: Ask = Ask.NONE,
    message: str = "",
    earlier: str = "",
    capacity: Mapping[str, int] | None = None,
    width: int = WIDTH,
    height: int = 40,
    trial: bool = False,
) -> list[Line]:
    """The whole screen; no line is longer than ``width`` and there are at most ``height``.
    ``earlier``: the title of the run that was stopped for the clan war.
    ``trial``: a run started now only logs its taps."""
    width = max(MIN_WIDTH, min(width, WIDTH))
    mode = "-" if view.mode is None else view.mode.title
    if view.mode is Mode.CARE:
        mode += " (ohne Angriffe)"
    if view.dry_run:
        mode += " - Probelauf: es wird nichts angetippt"
    state = _state(view, now)
    title = "COCBOT - Steuerung"
    top = [
        Line(f"{title}{now.strftime('%H:%M:%S'):>{width - len(title)}}", Style.TITLE),
        Line("-" * width, Style.DIM),
        Line(f"Modus        {mode}"),
        Line(f"Zustand      {state.text}", state.style),
        Line(f"Gerade       {_doing(view, status, now)}"),
    ]
    request = _request(view)
    if request is not None:
        top.append(Line(f"Auftrag      {request.text}", request.style))
    if view.ranked is not None:
        top.append(Line(f"Gewertet     {_ranked(view.ranked, now)}"))
    top.append(Line(f"Lager        {_storages(status, capacity or {}, now)}"))
    if status.builders is not None and status.builders_at is not None:
        at = _clock(status.builders_at, now)
        top.append(Line(f"Bauarbeiter  {status.builders} frei  (um {at})"))
    midnight = now.replace(hour=0, minute=0, second=0, microsecond=0)
    heads = ("Angriffe", "Sterne", "Gold", "Elixier", "Dunkles")
    top += [Line(""), Line(_columns("", heads, width), Style.DIM)]
    began = _start(view, status)
    if began is not None:
        top.append(Line(_table_row("Seit Start", status.totals(began), width)))
    top += [Line(_table_row("Heute", status.totals(midnight), width)), Line("")]

    bottom = [Line("-" * width, Style.DIM), *_menu(view, earlier)]
    question = _question(ask, trial)
    if question is not None:
        bottom += [Line(""), Line(question, Style.WARN)]
    elif message:
        bottom += [Line(""), Line(message, Style.WARN)]

    fixed = _fit(top, width, 13), _fit(bottom, width)
    room = height - len(fixed[0]) - len(fixed[1]) - 1
    recent = [
        Line(f"  {_clock(item.at, now)}  {item.text}" + (f"  ({item.count}x)" * (item.count > 1)))
        for item in list(status.news)[-max(0, room) :]
    ]
    news = _cut(recent, width) if room > 0 and recent else []
    if news:
        news.insert(0, Line("Zuletzt", Style.DIM))
    # On a very low window the menu and the question matter most.
    lines = [*fixed[0], *news, *fixed[1]]
    return lines if len(lines) <= height else lines[-height:]


def _cut(lines: Sequence[Line], width: int) -> list[Line]:
    return [
        line if len(line.text) <= width else Line(line.text[: width - 3] + "...", line.style)
        for line in lines
    ]


def _fit(lines: Sequence[Line], width: int, indent: int = 0) -> list[Line]:
    """Long lines go on in the next one, ``indent`` characters to the right."""
    fitted: list[Line] = []
    for line in lines:
        if len(line.text) <= width:
            fitted.append(line)
            continue
        parts = textwrap.wrap(line.text, width, subsequent_indent=" " * indent,
                              drop_whitespace=True, replace_whitespace=False)  # fmt: skip
        fitted += [Line(part, line.style) for part in parts]
    return fitted


def farewell(view: RunView, *, stopped: bool) -> str:
    """The last line. ``stopped``: a bot was stopped for the clan war and not started again."""
    if view.mode is Mode.WAR:
        text = "Terminal verlassen, der Clankrieg-Auftrag geht noch ins Dorf zurück."
        return text + (" Der Bot steht danach still." if stopped else "")
    if view.status is RunStatus.STOPPED and stopped:
        return "Terminal verlassen. Der Bot steht still, er wurde für den Clankrieg gestoppt."
    if view.status in (RunStatus.STOPPED, RunStatus.FOREIGN):
        return "Terminal verlassen."
    if view.waiting is ControlAction.STOP:
        return "Terminal verlassen, der Bot macht noch fertig und stoppt dann."
    return "Terminal verlassen, der Bot läuft weiter. Mit 'cocbot panel' geht es zurück."


class AnsiPainter:
    """Draws over the last screen in one write, so nothing flickers."""

    def __init__(self, out: TextIO) -> None:
        self._out = out

    def open(self) -> None:
        self._out.write("\x1b[?1049h\x1b[?25l\x1b[2J")  # a screen of its own, no cursor
        self._out.flush()

    def paint(self, lines: Sequence[Line], *, urgent: bool = False) -> None:
        drawn = []
        for line in lines:
            code = line.style.value
            drawn.append(f"\x1b[{code}m{line.text}\x1b[0m" if code else line.text)
        self._out.write("\x1b[H" + "\x1b[K\r\n".join(drawn) + "\x1b[K\x1b[J")
        self._out.flush()

    def close(self) -> None:
        self._out.write("\x1b[0m\x1b[?25h\x1b[?1049l")
        self._out.flush()


class PlainPainter:
    """For a console without ANSI codes: prints the screen below the last one, after a
    key press or now and then, not every second."""

    def __init__(self, out: TextIO, clock: Callable[[], float] = time.monotonic) -> None:
        self._out = out
        self._clock = clock
        self._painted_at: float | None = None

    def open(self) -> None:
        pass

    def paint(self, lines: Sequence[Line], *, urgent: bool = False) -> None:
        now = self._clock()
        last = self._painted_at
        if last is not None and not urgent and now - last < PLAIN_INTERVAL_S:
            return
        self._painted_at = now
        self._out.write("\n" + "\n".join(line.text for line in lines) + "\n")
        self._out.flush()

    def close(self) -> None:
        pass
