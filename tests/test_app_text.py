"""The window speaks English, all of it: the page, the messages and the launcher."""

import ast
import re
from datetime import datetime
from pathlib import Path

import pytest

import cocbot
from cocbot.app_english import MODE_NAMES, english, mode_title
from cocbot.app_events import activity, farm_wait, news
from cocbot.app_text import clock, day, duration, weekday
from cocbot.panel_log import parse_line
from cocbot.panel_run import Mode

SOURCES = Path(cocbot.__file__).parent
ASSETS = SOURCES / "assets" / "app"
LAUNCHER = SOURCES.parents[1] / "launcher"

# Words that no English sentence of the window needs ("war", "die" and "was" are English too).
_GERMAN = re.compile(
    r"[äöüßÄÖÜ]|\b(?:der|das|dem|den|des|und|oder|nicht|kein\w*|ein|eine[rsnm]?|ist|sind|wird"
    r"|werden|wurde|kann|bitte|noch|mit|von|vom|zum|zur|für|auf|aus|bei|nach|gerade|gleich|jetzt"
    r"|heute|gestern|weiter|dann|schon|läuft|laeuft|beenden|beendet|fertig|abbrechen|ja|nein"
    r"|fenster|spiel|dorf|angriffe?|gegner|farmen|betreuen|clankrieg|nachtwelt|bauarbeiter"
    r"|lager|elixier|dunkles|seite|fehler|geladen|zeigen|versuchen|sekunden"
    r"|minuten|stunden?|tage|uhr|mauern?|stufe)\b",
    re.IGNORECASE,
)


def german(text: str) -> list[str]:
    return _GERMAN.findall(text)


def strings(path: Path) -> list[str]:
    """The texts in a Python file without the docstrings, the holes of f-strings as ``{}``."""
    tree = ast.parse(path.read_text(encoding="utf-8"))
    skip: set[int] = set()
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Expr) and isinstance(node.value, ast.Constant):
            skip.add(id(node.value))
        if isinstance(node, ast.JoinedStr):
            skip |= {id(part) for part in node.values}
            found.append(
                "".join(
                    str(part.value) if isinstance(part, ast.Constant) else "{}"
                    for part in node.values
                )
            )
    found += [
        node.value
        for node in ast.walk(tree)
        if isinstance(node, ast.Constant) and isinstance(node.value, str) and id(node) not in skip
    ]
    return found


def test_the_check_finds_german():
    assert german("Der Bot läuft") and german("Bitte warten") and german("Schließen")
    assert not german("The clan war was read. Please pick an enemy.")


@pytest.mark.parametrize("path", sorted(ASSETS.iterdir()), ids=lambda path: path.name)
def test_no_german_on_the_page(path):
    assert german(path.read_text(encoding="utf-8")) == []


@pytest.mark.parametrize("path", sorted(SOURCES.glob("app_*.py")), ids=lambda path: path.name)
def test_no_german_in_what_the_window_says(path):
    texts = strings(path)
    if path.name == "app_english.py":
        # It has to name the German sentences: what comes out of it is checked below.
        texts = []
    if path.name == "app_text.py":
        # The beginnings of ``RunView.ended``, which are looked up and never shown.
        known = ("unerwartet beendet", "aufgegeben", "beendet, weil", "Clankrieg: kein",
                 "mit einem Fehler", "Start fehlgeschlagen")  # fmt: skip
        texts = [text for text in texts if not text.startswith(known)]
    if path.name in ("app_state.py", "app_history.py"):
        texts = [
            text for text in texts if text not in (" von ", "{} von {}")
        ]  # how ``Status.builders`` is written
    assert [text for text in texts if german(text)] == []


def test_no_german_in_the_launcher():
    sources = sorted(LAUNCHER.glob("*.cs"))
    assert len(sources) >= 6
    for path in sources:
        for line in path.read_text(encoding="utf-8").splitlines():
            code = line.split(" // ")[0]
            for text in re.findall(r'"((?:[^"\\]|\\.)*)"', code):
                # Names of files are no texts, and an old Cocbot.exe knows them.
                if re.fullmatch(r"[\w.-]*", text) and " " not in text and "." in text:
                    continue
                assert not german(text), f"{path.name}: {text}"


# -- the messages of the panel ---------------------------------------------------------------

# Only the terminal shows these: how it is left, and what it says while nothing is drawn.
_TERMINAL_ONLY = (
    "Terminal verlassen",
    "Der Bot macht noch fertig, dann schließt sich das Terminal.",
    " Der Bot steht danach still.",
    "Einen Moment, das Protokoll wird gelesen ...",
    "Eine neue Version ist da. Einen Moment ...",
    "kein Grund bekannt",  # a part of a sentence that is known
)


def test_every_sentence_of_the_panel_is_known_in_english():
    # ``panel_war`` draws the enemies for the terminal; the window has its own words for them.
    names = ("panel.py", "panel_keys.py", "panel_clan.py", "panel_run.py", "panel_ranked.py",
             "updates.py")  # fmt: skip
    seen, missing = 0, []
    for name in names:
        for text in strings(SOURCES / name):
            if " " not in text or not german(text) or text.startswith(_TERMINAL_ONLY or "\0"):
                continue
            seen += 1
            tries = [text.replace("{}", part) for part in ("4", "Farmen")]
            shown = next((words for each in tries if (words := english(each))), "")
            if not shown:
                missing.append(f"{name}: {text}")
            assert not german(shown), shown
            # The buttons are on the page: a key or a file of the bot would only confuse.
            assert not re.search(r"\[|\]|terminal|logs/|\.py", shown, re.IGNORECASE), shown
    assert missing == [] and seen > 40


def test_what_is_not_known_is_never_shown_as_it_is():
    assert english("Etwas ganz Neues.") == "" and english("") == ""
    shown = english("Kein Ergebnis. Start fehlgeschlagen: no window titled x\ny")
    assert shown.endswith("try again.") and "titled" not in shown
    assert english("Farmen + Nachtwelt läuft schon.") == ("Home + Night Farm is already running.")


def test_every_mode_has_its_name():
    assert set(MODE_NAMES) == set(Mode)
    assert [mode_title(mode.title) for mode in Mode] == [MODE_NAMES[mode] for mode in Mode]
    assert mode_title("Etwas") == "the bot"


# -- the events ------------------------------------------------------------------------------


def event(text: str):
    return parse_line(f"2026-12-24 10:00:00,000 INFO cocbot.x: event={text}")


@pytest.mark.parametrize(
    ("line", "text", "group"),
    [
        ("attack_result stars=2 percent=71 gold=1200000 elixir=900",
         "Attack: 2 stars, 71%, +1.2M Gold, +900 Elixir", "battle"),
        ("attack_result stars=1 percent=50", "Attack: 1 star, 50%", "battle"),
        ("attack_result", "Attack done", "battle"),
        ("night_attack number=1 limit=3 stars=6", "Builder Base: battle 1 of 3, 6 stars",
         "battle"),
        ("menu_confirmed item=archer_tower price=4200000 resource=gold",
         "Upgrade started: Archer Tower for 4.2M Gold", "upgrade"),
        ("menu_row_confirmed walls=1 price=900000 resource=elixir",
         "Upgraded 1 wall for 900,000 Elixir", "upgrade"),
        ('night_upgrade what="star_laboratory 2 for 1000000 gold"',
         "Builder Base: upgrade started: Star Laboratory", "upgrade"),
        ("research_stopped", "Research is off until the bot is started again", "problem"),
        ("session_locked", "Windows is locked: the bot waits", "problem"),
        ("control action=pause status=done", "Paused", "other"),
    ],
)  # fmt: skip
def test_events_become_lines(line, text, group):
    note = news(event(line))
    assert (note.text, note.group) == (text, group)


def test_everyday_events_are_no_news():
    for line in ("tick", "control action=pause status=new", "something_stopped"):
        assert news(event(line)) is None
    assert activity(event("tick")) is None and farm_wait(event("farm_wait why=x")) is None
    assert activity(event("scout_enemy number=1")) == "Searching for an opponent (1 village seen)"


def test_times():
    now = datetime(2026, 12, 24, 14, 5)
    assert [duration(s) for s in (-1, 59, 240, 7500, 90000, 273600)] == [
        "0 s", "59 s", "4 min", "2 h 5 min", "1 day 1 h", "3 days 4 h",
    ]  # fmt: skip
    assert clock(now, now) == "14:05"
    assert clock(datetime(2026, 12, 23, 9, 7), now) == "Dec 23, 09:07"
    assert (weekday(now), day(now)) == ("Thu", "Dec 24")
