"""Upgrades in progress whose name is not read, and the heroes (live 30.12., town hall 19):
a Scattershot and four Army Camps were busy, no name of them was known, and each counted as
a busy hero. All six heroes stood idle further down the same list, and the bot took a fifth
Army Camp instead of the queen.

``menu_th19_busy_camps`` is the panel strip of that menu's top page. Checked by eye: no
player name in it.
"""

from dataclasses import replace

import menu_rig as rig
import pytest
from test_upgrade_priority import choose, live

from cocbot.upgrade_menu_caps import game_caps
from cocbot.upgrade_menu_snapshot import MenuRow, busy_heroes
from cocbot.upgrade_menu_vision import read_page

HEROES = (
    "Archer Queen",
    "Barbarian King",
    "Minion Prince",
    "Grand Warden",
    "Royal Champion",
    "Dragon Duke",
)


def row(kind: str, name: str = "", busy: bool | None = False) -> MenuRow:
    return replace(live().rows[1], kind=kind, name=name, busy=busy)


UNREAD = row("unknown", busy=True)


def test_the_upgrades_in_progress_of_the_live_list_are_read():
    rows = [r for r in read_page(rig.panel("menu_th19_busy_camps")).rows if r.in_progress]
    camps = ["army_camp"] * 4
    assert [r.name_id for r in rows] == ["squad_barracks", "scattershot", *camps]
    assert all(r.busy for r in rows)


def test_the_monolith_in_progress_is_read():
    names = [r.name_id for r in read_page(rig.panel("menu_walls19_top")).rows if r.in_progress]
    camp = ["scattershot", "army_camp"]
    assert names == ["archer_queen", "barbarian_king", "monolith", *camp]


def test_the_game_has_six_heroes():
    assert game_caps().count("hero") == len(HEROES)


@pytest.mark.parametrize(
    ("idle", "unread", "busy"),
    [
        # Every hero is offered: no unread row can be one.
        (6, 5, 0),
        # One hero has no row: at most one of the unread rows is that hero.
        (5, 5, 1),
        (5, 0, 0),
        (4, 1, 1),
        (0, 5, 5),
    ],
)
def test_unread_rows_are_heroes_only_as_far_as_heroes_are_missing(idle, unread, busy):
    rows = [UNREAD] * unread + [row("hero", name) for name in HEROES[:idle]]
    assert busy_heroes(rows, 6) == busy


def test_a_hero_in_progress_always_counts():
    others = [row("hero", name) for name in HEROES[1:]]
    for state in (True, None):
        assert busy_heroes([UNREAD, row("hero", HEROES[0], state), *others], 6) == 1
    # A hero twice in the list is one hero: another one is still missing.
    assert busy_heroes([UNREAD, *others, others[0]], 6) == 1


def test_other_rows_say_nothing_about_heroes():
    rows = [row("unknown"), row("building", "Cannon", True), row("new", HEROES[0])]
    assert busy_heroes(rows, 6) == 0
    assert busy_heroes([*rows, UNREAD, *(row("hero", n) for n in HEROES[1:])], 6) == 1


def test_a_hero_is_chosen_beside_unread_upgrades_when_all_are_idle():
    snap = live()
    listed = {r.name for r in snap.rows}
    rows = [replace(r, busy=False) if r.kind == "hero" else r for r in snap.rows]
    missing = [row("hero", name) for name in HEROES if name not in listed]
    full = replace(snap, rows=(*rows, UNREAD, UNREAD, *missing))
    assert choose(full).item == "barbarian_king"
    # Without the rows of the missing heroes the unread upgrades may be theirs.
    decision = choose(replace(snap, rows=(*rows, UNREAD, UNREAD)))
    assert decision.item == "cannon"
