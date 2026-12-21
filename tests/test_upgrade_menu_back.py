"""The chosen row found again on the way back (``same_row``), live 20.12. run 42.

The union of the pages keeps the read of a row that says more (``union_pages``), so the
chosen row may carry a badge or price that the page read on the way back lacks: the
spring trap of ``menu_twice_p5_1`` shows no badge at y=314 while e01 p3 reads level 6.
Signature equality then never found the row, swiped to the top and aborted ("the list
did not move back"), twice in a row. The row is now found by the loose join's rule; a
neighbour of another badge or price is not, and the dialog still checks the chosen row's
name, level and price.
"""

from dataclasses import replace

import menu_game as mg
import menu_rig as rig
from test_upgrade_menu_flow import flow, menu_config, swipes, tower_chooser

from cocbot import upgrade_menu_flow, upgrade_menu_tap
from cocbot.upgrade_layout import CONFIRM_POINT
from cocbot.upgrade_menu_layout import Resource, RowKind
from cocbot.upgrade_menu_listing import same_row, union_pages
from cocbot.upgrade_menu_points import SWIPE_BACK, SWIPE_BACK_HIGH
from cocbot.upgrade_menu_tap import SWIPES
from cocbot.upgrade_menu_vision import MenuRow, read_page
from cocbot.upgrade_result import UpgradeStatus

E01 = ("menu_e01_p1", "menu_e01_p2", "menu_e01_p3", "menu_e01_p4", "menu_e01_p5", "menu_e01_p6")
TOWER_PRICE = 650_000


def rows_of(name: str) -> tuple[MenuRow, ...]:
    page = read_page(rig.panel(name))
    assert page is not None
    return page.rows


def full(rows, name_id):
    return [row for row in rows if not row.partial and row.name_id == name_id]


def cannon(badge, price, count=5, top=300):
    return MenuRow(
        top=top, bottom=top + 60, kind=RowKind.BUILDING, name_id="cannon", count=count,
        badge=badge, price=price, resource=Resource.COIN,
    )  # fmt: skip


# -- the rule on real crops ----------------------------------------------------------------


def test_a_badge_unread_on_the_way_back_still_finds_the_union_row():
    chosen = next(
        r for r in union_pages([rows_of(n) for n in E01]).rows if r.name_id == "spring_trap"
    )
    assert (chosen.count, chosen.badge, chosen.price) == (8, 6, 500_000)
    [back] = full(rows_of("menu_twice_p5_1"), "spring_trap")
    assert (back.count, back.badge, back.price) == (8, None, 500_000)
    # The old lookup: no row of the page has the chosen row's signature.
    assert all(r.signature() != chosen.signature() for r in rows_of("menu_twice_p5_1"))
    assert [r for r in rows_of("menu_twice_p5_1") if same_row(r, chosen)] == [back]


def test_only_the_cannon_of_the_same_badge_and_price_is_found():
    six = next(r for r in full(rows_of("menu_e01_p2"), "cannon") if r.count == 6)
    page = rows_of("menu_e01_p2")
    for chosen in (six, replace(six, badge=None), replace(six, price=None)):
        assert [r for r in page if same_row(r, chosen)] == [six]


def test_a_neighbouring_cannon_of_another_badge_or_price_is_not_the_row():
    chosen = cannon(16, 650_000)
    assert same_row(cannon(None, 650_000, top=120), chosen)
    assert same_row(cannon(16, None, top=120), chosen)
    assert not same_row(cannon(15, 650_000), chosen)  # another badge
    assert not same_row(cannon(15, None), chosen)
    assert not same_row(cannon(None, 600_000), chosen)  # another price
    assert not same_row(cannon(None, None), chosen)  # nothing read on both
    assert not same_row(cannon(16, 650_000, count=4), chosen)
    assert not same_row(replace(cannon(16, 650_000), in_progress=True), chosen)
    assert not same_row(replace(cannon(16, 650_000), resource=Resource.ELIXIR), chosen)


# -- the flow ------------------------------------------------------------------------------


def unread_on_the_way_back(monkeypatch, game, **fields):
    """The archer tower read without ``fields`` on p2, and on every page once the first
    swipe back was sent: p1 alone gives the union its badge."""

    def read(frame):
        page = read_page(frame)
        back = any(a[0] == "swipe" and (a[1], a[2]) in SWIPES[False] for a in game.actions)
        if page is None or not (back or game.page == 1):
            return page
        rows = tuple(replace(r, **fields) if r.name_id == "archer_tower" else r for r in page.rows)
        return replace(page, rows=rows)

    monkeypatch.setattr(upgrade_menu_flow, "read_page", read)
    monkeypatch.setattr(upgrade_menu_tap, "read_page", read)


def test_the_tower_whose_badge_is_unread_on_the_way_back_is_bought(window_config, monkeypatch):
    config = menu_config(window_config)
    game = mg.MenuGame(after="village")
    unread_on_the_way_back(monkeypatch, game, badge=None)
    upgrade = flow(config, game, chooser=tower_chooser(config))
    dumps = []
    upgrade._dump = dumps.append
    result = upgrade.run()
    assert (result.status, result.item, result.spent) == (
        UpgradeStatus.DONE,
        "archer_tower",
        TOWER_PRICE,
    )
    # The union kept p1's badge: the dialog's level check used it.
    assert upgrade._row is not None and upgrade._row.badge == 15
    assert swipes(game)[-2:] == [SWIPE_BACK_HIGH, SWIPE_BACK]
    assert game.taps.count(CONFIRM_POINT) == 1 and dumps == []
    assert (game.gold, game.state, game.strays) == (mg.GOLD - TOWER_PRICE, "home", [])


def test_a_row_never_found_again_dumps_the_looks_and_buys_nothing(window_config, monkeypatch):
    config = menu_config(window_config)
    game = mg.MenuGame(after="village")
    unread_on_the_way_back(monkeypatch, game, badge=None, price=None)
    upgrade = flow(config, game, chooser=tower_chooser(config))
    dumps = []
    upgrade._dump = dumps.append
    result = upgrade.run()
    assert (result.status, result.reason) == (UpgradeStatus.ABORTED, "the list did not move back")
    assert "menu_entry" not in result.taps and CONFIRM_POINT not in game.taps
    assert len(dumps) == 1 and dumps[0]
    assert all(label.startswith("back") for label, _ in dumps[0])
    assert (game.gold, game.state, game.strays) == (mg.GOLD, "home", [])


# -- a swipe back the list did not take (live 21.12., run 54) -------------------------------


def swallow_back_swipes(monkeypatch, game, which: tuple[int, ...]) -> None:
    """The back swipes numbered in ``which`` (1: the first) leave the list where it is:
    live, the game panned the village behind the panel instead."""
    real = game.swipe
    sent = []

    def swipe(start, end, duration_ms=300):
        if (start, end) in SWIPES[False]:
            sent.append((start, end))
            if len(sent) in which:
                game.actions.append(("swipe", start, end, duration_ms))
                return
        real(start, end, duration_ms)

    monkeypatch.setattr(game, "swipe", swipe)


def test_a_swipe_back_the_list_did_not_take_is_sent_once_more(window_config, monkeypatch, caplog):
    config = menu_config(window_config)
    game = mg.MenuGame(after="village")
    swallow_back_swipes(monkeypatch, game, (2,))
    upgrade = flow(config, game, chooser=tower_chooser(config))
    with caplog.at_level("INFO", logger="cocbot.upgrade"):
        result = upgrade.run()
    assert (result.status, result.item, result.spent) == (
        UpgradeStatus.DONE,
        "archer_tower",
        TOWER_PRICE,
    )
    assert swipes(game)[-3:] == [SWIPE_BACK_HIGH, SWIPE_BACK, SWIPE_BACK]
    assert "event=menu_back_retry wait_s=2.0" in caplog.text
    assert game.taps.count(CONFIRM_POINT) == 1
    assert (game.gold, game.state, game.strays) == (mg.GOLD - TOWER_PRICE, "home", [])


def test_a_list_that_does_not_move_back_twice_aborts_and_buys_nothing(window_config, monkeypatch):
    config = menu_config(window_config)
    game = mg.MenuGame(after="village")
    swallow_back_swipes(monkeypatch, game, (2, 3))
    upgrade = flow(config, game, chooser=tower_chooser(config))
    dumps = []
    upgrade._dump = dumps.append
    result = upgrade.run()
    assert (result.status, result.reason) == (UpgradeStatus.ABORTED, "the list did not move back")
    assert swipes(game)[-3:] == [SWIPE_BACK_HIGH, SWIPE_BACK, SWIPE_BACK]
    assert "menu_entry" not in result.taps and CONFIRM_POINT not in game.taps
    assert len(dumps) == 1
    assert (game.gold, game.state, game.strays) == (mg.GOLD, "home", [])
