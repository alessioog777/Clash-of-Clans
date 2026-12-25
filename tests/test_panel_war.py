"""The enemy page of the panel. All names are made up."""

import io
import unicodedata
from datetime import datetime

import pytest

from cocbot.control_files import new_id
from cocbot.panel_input import CTRL_C, ESC, Click, Nav, Wheel
from cocbot.panel_view import AnsiPainter
from cocbot.panel_war import (
    CLICK_GUARD_S,
    MIN_HEIGHT,
    MIN_WIDTH,
    MOVED_GUARD_S,
    OLD_S,
    QUESTION_S,
    Act,
    Answer,
    PageOrder,
    WarPage,
)
from cocbot.panel_war_text import NOT_BUILT, PREVIEW
from cocbot.war_files import (
    ListPhase,
    TargetCode,
    TargetResult,
    WarBase,
    WarList,
    war_identity,
)

NOW = datetime(2026, 1, 2, 20, 14, 5)
SIZE = (100, 30)
NOTHING = PageOrder()


def columns_of(char: str) -> int:
    if unicodedata.combining(char):
        return 0
    return 2 if unicodedata.east_asian_width(char) in "WF" else 1


def enemies(count=10, **changes) -> WarList:
    values = {
        "list_id": new_id(), "war_id": war_identity(b"a", b"b"), "at": NOW.timestamp() - 60,
        "phase": ListPhase.UNKNOWN, "spectator": None, "armed": False, "complete": True,
        "bases": tuple(WarBase(n, 0, f"Beispiel {n}") for n in range(1, count + 1)),
    }  # fmt: skip
    return WarList(**{**values, **changes})


class Screen:
    """The page as the panel uses it: painted again after every event."""

    def __init__(self, war_list=None, size=SIZE, clicks=True):
        self.page = WarPage(clicks=clicks)
        self.size, self.at = size, 100.0
        if war_list is not None:
            self.page.show(war_list)
        self.paint()

    def paint(self):
        self.painted = self.page.render(self.at, NOW, self.size)
        return self.painted

    def send(self, *events):
        order = NOTHING
        for event in events:
            order = self.page.handle(event, self.at, self.size)
            self.paint()
        return order

    @property
    def texts(self):
        return [line.text for line in self.painted.lines]

    @property
    def text(self):
        return "\n".join(self.texts)

    def row(self, needle):
        (row,) = [i for i, text in enumerate(self.texts) if needle in text]
        return row

    def click(self, needle):
        """A click on the first letter of ``needle``."""
        row = self.row(needle)
        return self.send(Click(self.texts[row].index(needle), row))


def test_every_enemy_is_listed_and_nothing_is_marked():
    bases = (WarBase(1, 2, "Eins"), WarBase(2, None, None), WarBase(3, 3, "Drei"))
    screen = Screen(enemies(bases=bases))
    rows = screen.texts[8:11]
    assert "1." in rows[0] and "2/3" in rows[0] and "Eins" in rows[0]
    assert "2." in rows[1] and "?/3" in rows[1] and "not readable" in rows[1]
    assert "3/3" in rows[2] and "3 stars already" in rows[2]
    assert ">" not in screen.text
    assert screen.page.asking is None
    assert screen.send("\r", "j") == NOTHING  # no default target


@pytest.mark.parametrize("number", [1, 3, 10])
def test_a_click_and_j_choose_exactly_that_base(number):
    screen = Screen(enemies())
    assert screen.click(f"Beispiel {number}" if number > 1 else " 1. ") == NOTHING
    assert screen.page.asking == number
    assert f"no. {number} " in screen.text
    assert screen.send("J") == PageOrder(Act.PICK, number)
    assert screen.send("j") == NOTHING  # once


def test_a_click_on_yes_chooses_and_on_no_does_not():
    screen = Screen(enemies())
    screen.click("Beispiel 4")
    screen.at += CLICK_GUARD_S
    assert screen.click("[Y]") == PageOrder(Act.PICK, 4)
    screen.click("Beispiel 5")
    screen.at += CLICK_GUARD_S
    assert screen.click("[N]") == NOTHING
    assert screen.page.asking is None
    assert screen.send("j") == NOTHING


def test_an_early_click_does_not_answer():
    screen = Screen(enemies())
    screen.click("Beispiel 4")
    screen.at += CLICK_GUARD_S - 0.01
    assert screen.click("[Y]") == NOTHING
    assert screen.page.asking == 4


def test_the_question_never_lies_where_a_base_was():
    for count in (1, 3, 10, 50):
        screen = Screen(enemies(count))
        rows = set(screen.painted.hits)
        assert rows
        screen.send("1", "\r")
        assert set(screen.painted.hits).isdisjoint(rows)
        assert len(screen.painted.hits) == 1


def test_an_unpainted_question_cannot_be_answered():
    screen = Screen(enemies())
    row = screen.row("Beispiel 4")
    screen.page.handle(Click(5, row), screen.at, SIZE)
    assert screen.page.handle("j", screen.at, SIZE) == NOTHING


def test_number_and_enter_ask_the_same_question():
    screen = Screen(enemies(12))
    screen.send("1", "\r")
    assert screen.page.asking == 1
    screen.send(ESC, "1", "2", "\r")
    assert screen.page.asking == 12
    screen.send("n", "1", "2", "\x08", "\r")
    assert screen.page.asking == 1
    assert screen.send("j") == PageOrder(Act.PICK, 1)


def test_a_number_that_is_not_there_asks_nothing():
    screen = Screen(enemies(10))
    screen.send("1", "1", "\r")
    assert screen.page.asking is None
    assert "No. 11 is not in the list" in screen.text
    screen.send("0", "\r")
    assert screen.page.asking is None


@pytest.mark.parametrize("key", [ESC, CTRL_C, "n"])
def test_the_question_can_be_taken_back(key):
    screen = Screen(enemies())
    screen.send("4", "\r")
    assert screen.send(key) == NOTHING
    assert screen.page.asking is None and screen.send("j") == NOTHING


def test_esc_clears_the_number_first_and_then_leaves():
    screen = Screen(enemies())
    assert screen.send("4", ESC) == NOTHING
    assert screen.send("\r") == NOTHING and screen.page.asking is None
    assert screen.send(ESC) == PageOrder(Act.BACK)
    assert screen.send(CTRL_C) == PageOrder(Act.BACK)
    assert screen.send("r") == PageOrder(Act.RELOAD)


def test_an_old_question_is_taken_back():
    screen = Screen(enemies())
    screen.send("4", "\r")
    screen.at += QUESTION_S
    assert screen.send("j") == NOTHING
    assert screen.page.asking is None


def test_other_keys_do_not_answer():
    screen = Screen(enemies())
    screen.send("4", "\r")
    assert screen.send("\r", " ", "5", "r", Nav.DOWN) == NOTHING
    assert screen.page.asking == 4


def test_clicks_hit_the_right_base_after_scrolling():
    screen = Screen(enemies(50))
    assert "Beispiel 50" not in screen.text
    screen.send(Wheel(2))
    assert "Beispiel 6" not in screen.texts[8] and "Beispiel 7" in screen.texts[8]
    screen.at += MOVED_GUARD_S
    screen.click("Beispiel 9")
    assert screen.page.asking == 9
    screen.send("n", Nav.END)
    screen.at += MOVED_GUARD_S
    screen.click("Beispiel 50")
    assert screen.page.asking == 50
    screen.send("n", "-", "-", "-", "-", Wheel(-9))
    assert "Beispiel 1" in screen.texts[8]
    screen.send("+")
    assert "Beispiel 1" not in screen.texts[8:9]


def test_a_click_on_rows_that_are_no_longer_true_does_nothing():
    screen = Screen(enemies(50))
    row = screen.row("Beispiel 4")
    screen.page.handle(Wheel(1), screen.at, SIZE)  # scrolled, not painted yet
    screen.page.handle(Click(5, row), screen.at, SIZE)
    assert screen.page.asking is None
    screen.paint()
    screen.page.show(enemies(20))  # another list, not painted yet
    screen.page.handle(Click(5, row), screen.at, SIZE)
    assert screen.page.asking is None
    screen.paint()
    screen.page.handle(Click(5, row), screen.at, (90, 30))  # the window has a new size
    assert screen.page.asking is None


def test_a_click_right_after_the_rows_moved_was_meant_for_the_old_ones():
    screen = Screen(enemies(50))
    row = screen.row("Beispiel 4")
    screen.send(Wheel(1))
    screen.at += MOVED_GUARD_S - 0.01
    screen.send(Click(5, row))
    assert screen.page.asking is None
    # Painting the same rows once more does not shut the page again.
    screen.at += 0.01
    screen.paint()
    screen.send(Click(5, row))
    assert screen.page.asking == 7


def test_a_typed_number_is_brought_into_view():
    screen = Screen(enemies(50))
    screen.send("4", "2", "\r")
    assert any(text.startswith(" > 42.") for text in screen.texts)


def test_a_resize_and_a_new_list_take_the_question_back():
    screen = Screen(enemies())
    screen.send("4", "\r")
    screen.size = (90, 28)
    screen.paint()
    assert screen.page.asking is None
    screen.send("4", "\r")
    screen.page.show(enemies())
    screen.paint()
    assert screen.send("j") == NOTHING


def test_only_bases_can_be_clicked():
    screen = Screen(enemies())
    for y in range(SIZE[1] + 2):
        if y not in screen.painted.hits:
            screen.send(Click(3, y))
            assert screen.page.asking is None
    assert len(screen.painted.hits) == 10


def test_without_a_mouse_there_is_only_the_number():
    screen = Screen(enemies(), clicks=False)
    screen.click("Beispiel 4")
    assert screen.page.asking is None
    assert "Click" not in screen.text and "Type a number + Enter" in screen.text
    screen.send("4", "\r")
    screen.at += 1
    assert screen.click("[Y]") == NOTHING
    assert screen.send("j") == PageOrder(Act.PICK, 4)


def test_nothing_can_be_chosen_while_a_job_goes_on():
    screen = Screen()
    assert "Reading all enemies" in screen.text
    screen.page.show(enemies())
    screen.paint()
    screen.send("4", "\r")
    screen.page.wait("Nr. 4 wird im Spiel gesucht, es wird nicht angegriffen ...")
    screen.paint()
    assert "Looking for no. 4" in screen.text
    assert screen.painted.hits == {}
    assert screen.send("j", "4", "\r", "j", "r") == NOTHING
    assert screen.send(ESC) == PageOrder(Act.BACK)


def test_no_list_says_so():
    screen = Screen()
    screen.page.show(None, "Es wurde keine Liste gelesen.")
    screen.paint()
    assert "No enemies were read." in screen.text and "No enemies were found." in screen.text
    assert screen.send("1", "\r") == NOTHING


# -- what the page says --------------------------------------------------------------------


def test_the_page_is_honest_about_what_it_can_do():
    screen = Screen(enemies())
    assert "PREVIEW" in screen.text and NOT_BUILT in screen.text
    screen.send("4", "\r")
    assert "Nothing is attacked." in screen.text
    ready = enemies(phase=ListPhase.BATTLE, spectator=False, armed=True)
    screen = Screen(ready)
    assert "PREVIEW" not in screen.text and NOT_BUILT in screen.text


@pytest.mark.parametrize("size", [(MIN_WIDTH + 1, MIN_HEIGHT), SIZE])
def test_the_safety_lines_are_never_cut(size):
    screen = Screen(enemies(bases=(WarBase(1, 2, "W" * 60),)), size=size)
    assert PREVIEW in screen.texts
    assert NOT_BUILT in screen.texts
    screen.send("1", "\r")
    assert "Nothing is attacked." in screen.texts
    assert any(text.startswith("Look at no. 1 ") and text.endswith("?") for text in screen.texts)
    screen.at += 1
    assert screen.click("[Y]") == PageOrder(Act.PICK, 1)


@pytest.mark.parametrize("number", [10, None])
@pytest.mark.parametrize("code", TargetCode)
def test_every_result_of_a_job_has_a_text_that_fits(code, number):
    result = TargetResult(new_id(), code, NOW.timestamp(), number)
    screen = Screen(enemies(result=result), size=(MIN_WIDTH + 1, 30))
    first, second = screen.texts[-4:-2]
    assert first.startswith("No. 10 " if number else ("Not", "Cancelled", "Is", "Was", "Has"))
    for text in (first, second):
        assert len(text) < MIN_WIDTH and "..." not in text


def test_a_name_that_is_not_confirmed_is_not_shown_as_found():
    result = TargetResult(new_id(), TargetCode.NAME_UNSURE, NOW.timestamp(), 3)
    text = Screen(enemies(result=result)).text
    assert "name not confirmed" in text and "found" not in text


def test_an_incomplete_and_an_old_list_say_so():
    screen = Screen(enemies(at=NOW.timestamp() - OLD_S, complete=False))
    assert "not complete" in screen.text and "better read again" in screen.text
    assert "not complete" not in Screen(enemies()).text


@pytest.mark.parametrize("letter", ["W", "\u732b", "\U0001f525", "q\u0301"], ids=ascii)
@pytest.mark.parametrize("columns", [41, 60, 78, 79, 120])
@pytest.mark.parametrize("rows", [MIN_HEIGHT, 20, 60])
def test_no_line_can_move_the_rows_below_it(letter, columns, rows):
    name = (letter * 60)[:60]
    bases = tuple(WarBase(n, 3, name) for n in range(1, 51))
    screen = Screen(enemies(bases=bases), size=(columns, rows))
    for _ in range(2):
        assert len(screen.texts) <= rows
        for text in screen.texts:
            assert sum(map(columns_of, text)) < columns
        screen.send("7", "\r")
    assert Answer.YES in {spot.target for spots in screen.painted.hits.values() for spot in spots}


@pytest.mark.parametrize("size", [(MIN_WIDTH, 30), (80, MIN_HEIGHT - 1), (3, 1), (0, 0)])
def test_a_window_that_is_too_small_offers_nothing(size):
    screen = Screen(enemies())
    screen.send("4", "\r")
    screen.size = size
    screen.paint()
    assert len(screen.texts) == 1 and screen.painted.hits == {}
    assert screen.send("4", "\r", "j") == NOTHING


def test_the_painter_puts_row_n_of_the_page_on_row_n_of_the_window():
    """The hit map counts from the top line: the painter starts there, one line a row."""
    screen, out = Screen(enemies()), io.StringIO()
    AnsiPainter(out).paint(list(screen.painted.lines))
    assert out.getvalue().startswith("\x1b[H")
    assert "Beispiel 4" in out.getvalue().split("\r\n")[screen.row("Beispiel 4")]
