"""The list of 27 rows of live 22.12. (run 84), which ended on "list gap" on page 6: the
"8" and the "9" of "Wall x 89" touched at the corner of one pixel and were one glyph, so
the row was unread and the page joined nothing. Nor could the list have been complete: the
town hall is not its last row. The real pages (``menu_long_game``), end to end."""

from dataclasses import dataclass, replace
from functools import cache

import cv2
import frames
import menu_game as mg
import menu_long_game as long
import menu_rig as rig
import numpy as np
import pytest
from test_upgrade_menu_flow import captures, flow, menu_config

from cocbot.geometry import Point
from cocbot.upgrade_menu_flow import GAP_LOOKS, PAGE_BUDGET
from cocbot.upgrade_menu_kinds import MENU_BUDGETS, RETURN_PAGES, RETURN_STILLS
from cocbot.upgrade_menu_layout import Resource, RowKind
from cocbot.upgrade_menu_listing import COMPLETE, GAP, NO_END_PROOF, full_rows, union_pages
from cocbot.upgrade_menu_names import read_count
from cocbot.upgrade_menu_run import make_chooser
from cocbot.upgrade_menu_vision import MenuPage
from cocbot.upgrade_menu_walls_run import wall_block
from cocbot.upgrade_priority import MenuDecision
from cocbot.upgrade_result import UpgradeStatus

ELIXIR, DARK, COIN = Resource.ELIXIR, Resource.DARK, Resource.COIN
STATION = "crafting_station"
# The rows below the five upgrades in progress, checked by eye.
IDLE = [
    ("archer_queen", 1, 50, 42_500, DARK),
    (STATION, 1, 2, 4_000_000, ELIXIR),
    ("archer_tower", 5, 16, 800_000, COIN),
    ("minion_prince", 1, 37, 21_000, DARK),
    (STATION, 1, 2, 40_000, DARK),
    (STATION, 1, 2, 35_000, DARK),
    (STATION, 1, 2, 30_000, DARK),
    (STATION, 1, 2, 3_500_000, ELIXIR),
    (STATION, 1, 2, 3_000_000, ELIXIR),
    ("town_hall", 1, None, 4_500_000, COIN),
    ("seeking_air_mine", 6, 3, 600_000, COIN),
    ("skeleton_trap", 3, 4, 500_000, COIN),
    ("spring_trap", 8, 6, 500_000, COIN),
    ("giant_bomb", 6, 4, 375_000, COIN),
    ("air_bomb", 6, 5, 275_000, COIN),
    ("bomb", 6, 8, 250_000, COIN),
    ("wall", 1, 13, 750_000, COIN),
    ("wall", 168, 12, 500_000, COIN),
    ("wall", 89, 11, 250_000, COIN),
    (STATION, 1, 2, 4_000_000, COIN),
    (STATION, 1, 2, 3_500_000, COIN),
    (STATION, 1, 2, 3_000_000, COIN),
]


@cache
def rows_of(name):
    return long.rows_of(name)


def pages(*numbers):
    return [rows_of(long.LONG[n - 1]) for n in numbers or range(1, 9)]


def is_wall_89(row):
    return row.badge == 11 and row.price == 250_000


def changed(page, pick, **fields):
    return tuple(replace(row, **fields) if pick(row) else row for row in page)


def unread(page, pick=is_wall_89):
    """``page`` with the row ``pick`` finds as the reader of run 84 gave it."""
    return changed(
        page, pick, kind=RowKind.UNKNOWN, name_id=None, count=None, busy=None, locked=None,
        reason="text after wall",
    )  # fmt: skip


# -- the count ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("name", "top"),
    [(long.LONG[4], 570), (long.LONG[5], 393), (long.LONG[7], 393), (long.TOUCH, 445)],
)
def test_wall_x_89_is_read_at_every_place_of_the_scroll(name, top):
    row = next(row for row in rows_of(name) if row.top == top)
    assert (row.kind, row.name_id, row.count, row.badge) == (RowKind.WALL, "wall", 89, 11)
    assert row.price == 250_000 and row.busy is False


COUNT_X = 912  # right of "Wall"
DIGITS_Y = slice(9, 24)
EIGHT, NINE = slice(936, 947), slice(947, 958)


def count_frame():
    return rig.panel(long.LONG[5])


def test_two_equal_digits_that_touch_are_never_a_shorter_number():
    # The "9" replaced by the "8" and the other way round, and either one taken away.
    source = count_frame()
    band = source[393:451][DIGITS_Y]
    eight, nine = band[:, EIGHT].copy(), band[:, NINE].copy()
    empty = band[:, 964:975].copy()
    for left, right, wanted in (
        (eight, eight, {88, None}),
        (nine, nine, {99, None}),
        (nine, eight, {98, None}),
        (eight, empty, {8, None}),
        (nine, empty, {9, None}),
    ):
        frame = source.copy()
        line = frame[393:451][DIGITS_Y]
        line[:, EIGHT], line[:, NINE] = left, right
        assert read_count(frame, 393, COUNT_X)[1] in wanted


def test_a_blot_joined_to_the_digits_is_no_number():
    # White across both digits: parted at corners it stays one shape, wider than a digit.
    frame = count_frame()
    frame[410:412, 938:956] = 255
    assert read_count(frame, 393, COUNT_X) == (False, None)
    # Another text behind a name (the letters of "Bomb" for the count) is refused too.
    frame = count_frame()
    word = frame[196:254][DIGITS_Y][:, 875:916].copy()
    frame[393:451][DIGITS_Y][:, 918:959] = word
    assert read_count(frame, 393, COUNT_X) == (False, None)


@pytest.mark.parametrize(("page", "top", "count"), [(4, 505, 168), (4, 570, 89), (5, 393, 89)])
def test_between_two_pixels_the_count_is_right_or_unread(page, top, count):
    frame = rig.panel(long.LONG[page])
    for step in range(10):
        move = np.float32([[1, 0, 0], [0, 1, step / 10]])
        moved = cv2.warpAffine(frame, move, (1200, 750), flags=cv2.INTER_LINEAR)
        assert read_count(moved, top, COUNT_X)[1] in (count, None)


# -- the whole list ----------------------------------------------------------------------


def test_the_eight_pages_are_the_whole_list():
    listing = union_pages(pages())
    assert (listing.complete, listing.reason) == (True, COMPLETE)
    busy, idle = listing.rows[:5], listing.rows[5:]
    assert all(row.in_progress for row in busy)
    assert [(r.name_id, r.count, r.badge, r.price, r.resource) for r in idle] == IDLE


def test_one_still_page_does_not_prove_an_end_below_the_town_hall():
    assert union_pages(pages(1, 2, 3, 4, 5, 6)).reason == NO_END_PROOF
    assert union_pages(pages(1, 2, 3, 4, 5, 6, 7)).reason == NO_END_PROOF


def test_a_row_cut_at_the_bottom_is_never_the_end():
    # Page 5 seen three times (two swipes swallowed): a cut row lies below its last one.
    listing = union_pages(pages(1, 2, 3, 4, 5, 5, 5))
    assert (listing.complete, listing.reason) == (False, NO_END_PROOF)


def test_a_page_that_moved_a_little_is_no_still_page():
    end = pages(6)[0]
    moved = tuple(replace(row, top=row.top - 5, bottom=row.bottom - 5) for row in end)
    assert union_pages([*pages(1, 2, 3, 4, 5, 6), moved, end]).reason == NO_END_PROOF


# -- a town hall that is only the last full row on the screen ------------------------------------


def between(shift):
    """The list between pages 2 and 3, ``shift`` px less far down than page 3: the town hall
    is the last full row, the Seeking Air Mine below it is cut or hidden
    (from 93 on; from 99 on the town hall itself is cut)."""
    two, three = rig.panel(long.LONG[1]), rig.panel(long.LONG[2])
    frame = three.copy()
    frame[62 + shift : 652] = three[62 : 652 - shift]
    frame[62 : 64 + shift] = two[322 - shift : 324]
    return frame


@pytest.mark.parametrize("shift", [36, 60, 76, 88, *range(90, 100), 107])
def test_one_swallowed_swipe_at_the_town_hall_is_never_the_end(shift):
    page = long.read_page(between(shift)).rows
    assert full_rows(page)[-1].kind is RowKind.TOWN_HALL
    assert union_pages([*pages(1, 2), page, page]).reason == NO_END_PROOF
    # The next swipe moves the list again: it is read to its true end.
    listing = union_pages([*pages(1, 2), page, page, *pages(3, 4, 5, 6, 7, 8)])
    assert listing.complete and len(listing.rows) == len(IDLE) + 5


@pytest.mark.parametrize("shift", [40, 60, 80])
def test_a_cut_row_below_the_town_hall_is_no_end_however_still(shift):
    page = long.read_page(between(shift)).rows
    assert [row.partial for row in page if row.top > full_rows(page)[-1].bottom] == [True]
    assert union_pages([*pages(1, 2), page, page, page, page]).reason == NO_END_PROOF


def test_a_town_hall_without_room_seen_below_it_needs_two_still_pages():
    first = pages(1, 2)
    page = long.read_page(between(60)).rows
    hall = full_rows(page)[-1]
    above = tuple(row for row in page if row.top <= hall.top)
    for gap, stills, reason in (
        (None, 1, NO_END_PROOF), (None, 2, COMPLETE), (2, 1, NO_END_PROOF), (2, 2, COMPLETE),
        (9, 2, NO_END_PROOF), (13, 2, NO_END_PROOF), (15, 1, COMPLETE),
    ):  # fmt: skip
        edge = () if gap is None else (replace(page[-1], top=hall.bottom + gap),)
        assert union_pages([*first, *[above + edge] * (1 + stills)]).reason == reason


# -- one unread row in the join ------------------------------------------------------------


@pytest.mark.parametrize("which", [(5,), (4,), (5, 6, 7), (6,)])
def test_one_unread_row_among_rows_that_match_joins_with_its_reading(which):
    read = pages()
    for index in which:
        read[index] = unread(read[index])
    listing = union_pages(read)
    assert (listing.complete, listing.reason) == (True, COMPLETE)
    assert [row.count for row in listing.rows if row.kind is RowKind.WALL] == [1, 168, 89]
    assert len(listing.rows) == len(IDLE) + 5


def test_a_row_unread_on_every_page_stays_unread_in_the_list():
    listing = union_pages([unread(page) for page in pages()])
    row = next(row for row in listing.rows if is_wall_89(row))
    assert (row.kind, row.name_id, row.count, row.busy) == (RowKind.UNKNOWN, None, None, None)
    assert len(listing.rows) == len(IDLE) + 5


@pytest.mark.parametrize(
    "fields", [{"badge": 12}, {"badge": None}, {"price": 500_000}, {"price": None},
               {"resource": ELIXIR}, {"sale": False}],
)  # fmt: skip
def test_an_unread_row_that_differs_in_what_was_read_is_a_gap(fields):
    page = changed(unread(rows_of(long.LONG[5])), is_wall_89, **fields)
    assert union_pages([rows_of(long.LONG[4]), page]).reason == GAP


def test_an_unread_row_joins_only_among_rows_that_all_match():
    five, six = pages(5, 6)
    # Moved by another distance than the rest.
    far = changed(unread(six), is_wall_89, top=400, bottom=457)
    assert union_pages([five, far]).reason == GAP
    # A second unread row, a neighbour with a field unread, or too few rows beside it.
    assert union_pages([five, unread(unread(six), lambda r: r.badge == 13)]).reason == GAP
    assert (
        union_pages([five, changed(unread(six), lambda r: r.badge == 13, price=None)]).reason == GAP
    )
    few = [row for row in six if not (row.badge in (4, 5, 8) and row.name_id != "wall")]
    assert union_pages([five, unread(few)]).reason == GAP


def test_a_skipped_page_is_still_a_gap():
    assert union_pages(pages(1, 2, 3, 5)).reason == GAP
    assert union_pages(pages(1, 2, 3, 6)).reason == GAP
    assert union_pages([*pages(1, 2, 3), unread(rows_of(long.LONG[5]))]).reason == GAP


# -- the walls on the page -------------------------------------------------------------------


def test_an_unread_wall_beside_the_walls_is_a_missing_wall():
    page = rows_of(long.LONG[5])
    assert [row.count for row in wall_block(MenuPage(page, (1, 5)))] == [1, 168, 89]
    assert wall_block(MenuPage(unread(page), (1, 5))) is None


# -- the call ----------------------------------------------------------------------------------


def live_call(window_config, game, *, walls=20, **menu):
    """A call with the switches of the live run (config/local.toml, 22.12.)."""
    settings = {"walls_first_when_full": True, "use_wall_rings": True, "menu_max_total": 2, **menu}
    config = menu_config(window_config, **settings)
    upgrade = flow(
        config, game, chooser=make_chooser(config.upgrade.menu, ("gold", "elixir"), 0.95)
    )
    upgrade._wall_budget = walls
    return upgrade


def test_full_storages_and_one_builder_go_into_twenty_of_the_cheapest_walls(window_config, caplog):
    caplog.set_level("INFO", logger="cocbot.upgrade")
    game = long.LongGame()
    result = live_call(window_config, game).run()
    assert (result.status, result.reason, result.complete) == (UpgradeStatus.DONE, "", True)
    decision = next(r.getMessage() for r in caplog.records if "menu_decision" in r.getMessage())
    assert "kind=wall count=89 level=11 price=250000 resource=gold complete=True" in decision
    assert (result.walls, result.rings, game.paid) == (20, 0, [long.PRICE] * 20)
    assert (game.gold, game.elixir, game.free) == (9_000_000, 13_693_126, 1)
    # Seven swipes down and none back: the walls lie on the last page.
    assert result.taps.count("menu_page") == 7 and (game.state, game.strays) == ("home", [])


def test_an_owned_ring_goes_to_the_dearest_wall_whose_row_is_then_gone(window_config):
    game = long.LongGame(rings=1)
    result = live_call(window_config, game, walls=1).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert (result.walls, result.rings, game.used) == (1, 1, 1)
    assert game.gold == 14_000_000 and game.strays == []


def test_every_builder_busy_buys_nothing(window_config):
    game = long.LongGame(free=0)
    result = live_call(window_config, game).run()
    assert (result.status, result.reason) == (UpgradeStatus.NOTHING_ELIGIBLE, "no free builder")
    assert result.complete and game.paid == [] and (game.state, game.strays) == ("home", [])


@dataclass
class SwallowedSwipe(long.LongGame):
    """The third page rests ``shift`` px short of page 3, and the swipe on it is lost."""

    pages: tuple[str, ...] = (*long.LONG[:2], *[long.LONG[2]] * 3, *long.LONG[3:7])
    shift: int = 60

    def _panel(self):
        return between(self.shift) if self.page in (2, 3) else rig.panel(self.pages[self.page])


@pytest.mark.parametrize("shift", [40, 60, 80])
def test_a_swallowed_swipe_at_the_town_hall_still_buys_a_wall(window_config, shift):
    game = SwallowedSwipe(shift=shift)
    result = live_call(window_config, game, walls=1).run()
    assert (result.status, result.complete, result.walls) == (UpgradeStatus.DONE, True, 1)
    assert (game.paid, game.strays) == ([long.PRICE], [])


def test_three_swallowed_swipes_on_the_way_down_still_reach_the_end(window_config):
    # Live 22.12., run 93: ten pages were read and the end was not proven yet.
    first, second, third = long.LONG[:3]
    pages = (first, first, second, second, third, third, *long.LONG[3:7])
    game = long.LongGame(pages=pages)
    result = live_call(window_config, game, walls=1).run()
    assert (result.status, result.complete, result.walls) == (UpgradeStatus.DONE, True, 1)
    assert result.taps.count("menu_page") > 9 and game.strays == []


@dataclass
class Disturbed(long.LongGame):
    """The fourth page does not join the third on its first ``bad`` looks (every look when
    it is None): it shows the sixth, two pages further down."""

    bad: int | None = 2
    looked: int = 0

    def _panel(self):
        if self.page != 3:
            return super()._panel()
        self.looked += 1
        far = self.bad is None or self.looked <= self.bad
        return rig.panel(long.LONG[5 if far else 3])


def test_a_page_that_does_not_join_is_read_again(window_config):
    game = Disturbed()
    result = live_call(window_config, game, walls=1).run()
    assert (result.status, result.complete, result.walls) == (UpgradeStatus.DONE, True, 1)
    assert captures(game) == [] and game.strays == []


def test_a_gap_that_stays_ends_the_call_with_both_pages_saved(window_config):
    game = Disturbed(bad=None)
    result = live_call(window_config, game).run()
    assert (result.status, result.reason) == (UpgradeStatus.NOTHING_ELIGIBLE, "list gap")
    # Two looks at each of the first read and the GAP_LOOKS more, then those of the closing.
    assert game.looked >= 2 * (1 + GAP_LOOKS) and game.paid == []
    assert captures(game) == ["menu_gap", "menu_gap"]
    assert (game.state, game.strays) == ("home", [])


class Pick:
    """Chooses the idle row ``item``."""

    def __init__(self, item):
        self.item = item

    def choose(self, snapshot):
        index = next(
            i for i, r in enumerate(snapshot.rows) if r.name == self.item and r.busy is False
        )
        return MenuDecision(index, self.item, "test")


def test_a_row_of_the_first_page_is_reached_again_from_the_end(window_config):
    game = long.LongGame()
    upgrade = live_call(window_config, game)
    upgrade._chooser = Pick("Archer Queen")
    upgrade.run()
    # The game of this test opens no dialog: the tap on her row is what counts.
    assert game.strays[0] == ("entry", "archer_queen")
    assert [a[0] for a in game.inputs].count("swipe") <= MENU_BUDGETS["menu_page"]


def test_the_budgets_allow_a_whole_read_and_the_way_back():
    assert MENU_BUDGETS["menu_page"] == 2 * (PAGE_BUDGET - 1)
    assert len(long.LONG) < PAGE_BUDGET


def test_the_end_page_without_its_first_wall_is_read_whole():
    frame = long.without_the_top_wall(rig.panel(long.LONG[7]))
    rows = full_rows(long.read_page(frame).rows)
    assert [row.badge for row in rows if row.kind is RowKind.WALL] == [12, 11]
    assert rows[0].name_id == "spring_trap" and all(row.name_id for row in rows)
    assert frames.SIZE.width == frame.shape[1] and mg.CAPACITY == 14_000_000


# -- the way back to the walls (live 23.12., run 119) --------------------------------------


def at_the_end(window_config, *shown):
    """A call whose menu stands on the last of the pages ``shown``."""
    game = long.LongGame(pages=tuple(long.LONG[n - 1] for n in shown))
    game.state, game.page = "menu", len(shown) - 1
    return game, flow(menu_config(window_config), game)


def test_walls_above_the_end_of_the_list_are_found_upwards(window_config):
    game, call = at_the_end(window_config, 6, 1)
    page = call._back_to_walls(call._page(), {11: 89})
    assert page is not None and wall_block(page) is not None
    ways = [a[1].y > a[2].y for a in game.actions if a[0] == "swipe"]
    assert ways == [True] * RETURN_STILLS + [False]


def test_the_way_back_to_one_wall_ends_at_the_end_of_the_list(window_config):
    # Walls as the last rows are on the last page, but no block: nothing may move it away.
    game, call = at_the_end(window_config, 6, 1)
    assert call._back_to_walls(call._page(), {11: 89}, up=False) is None
    assert game.page == 1 and all(a[1].y > a[2].y for a in game.actions if a[0] == "swipe")


def test_a_list_without_walls_is_left_after_both_ends(window_config):
    game, call = at_the_end(window_config, 1, 2)
    assert call._back_to_walls(call._page(), {11: 89}) is None
    assert 2 * RETURN_STILLS < sum(a[0] == "swipe" for a in game.actions) <= RETURN_PAGES


# -- "Turn on notifications to know when it's done" (live 23.12., run 119) ------------------


@dataclass
class Asking(long.LongGame):
    """The question lies over the game after the first wall was paid (``when`` "menu"),
    ``late`` looks after it, or once the menu was closed ("home"). It fades (an unknown
    screen) for ``fades`` looks before and after; ``swallowed`` taps do nothing. With the
    payment a busy builder comes back."""

    when: str = "menu"
    late: int = 0
    fades: int = 0
    swallowed: int = 0
    asks: bool = False
    asked: int = 0
    fading: int = 0

    def frame(self):
        frame = super().frame()
        if self.asks and self.late:
            self.late -= 1
        elif self.fading:
            self.fading -= 1
            frame = self.stamp(frames.texture(5))
        elif self.asks:
            frames.put(frame, frames.data("en/notifications.png"), Point(309, 173))
            frame = self.stamp(frame)
        return frame

    def tap(self, point):
        if self.asks and not self.late:
            self.actions.append(("tap", point))
            if self.fading or abs(point.x - 476) >= 60 or abs(point.y - 504) >= 25:
                self.strays.append(("question", point))
            elif self.swallowed:
                self.swallowed -= 1
            else:
                self.asks, self.fading = False, self.fades
            return
        paid, before = len(self.paid), self.state
        super().tap(point)
        if len(self.paid) == 1 and paid == 0:
            self.free += 1
        came = len(self.paid) > paid if self.when == "menu" else before != self.state == "home"
        if came and not self.asked and self.paid:
            self.asks, self.asked, self.fading = True, 1, self.fades


@pytest.mark.parametrize(
    "how",
    [
        {},
        {"when": "home"},
        {"fades": 2},
        {"swallowed": 1},
        {"when": "home", "fades": 1, "swallowed": 1},
        # Just after the payment was proven, while the next round reads the list.
        *({"late": looks, "fades": 1} for looks in (2, 3, 4)),
    ],
    ids=str,
)
def test_the_question_for_notifications_does_not_end_the_walls(window_config, how):
    game = Asking(**how)
    result = live_call(window_config, game, walls=3).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert (result.walls, game.paid, game.asked) == (3, [long.PRICE] * 3, 1)
    assert (game.state, game.asks, game.strays) == ("home", False, [])
