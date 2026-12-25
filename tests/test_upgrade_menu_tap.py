"""``MenuTapper``: the kind table, the forbidden points, the rows a tap or swipe may touch,
the two looks before each input and the budgets. Each guard is shown to be the one that
refuses: with it loosened the same input goes through."""

from dataclasses import replace

import frames
import menu_frames as mf
import menu_rig as rig
import pytest
import upgrade_rig
from fakes import FakeClock, FakeDevice

from cocbot import upgrade_menu_swipe as swipe
from cocbot import upgrade_menu_tap as tap
from cocbot.errors import UpgradeError
from cocbot.geometry import Point, Region
from cocbot.state import Screen
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_FORBIDDEN, DIALOG_X_POINT, FORBIDDEN
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_points import (
    APPRENTICE,
    MENU_HUD_FORBIDDEN,
    NOTICE_FORBIDDEN,
    OPEN_POINT,
    PANEL_FORBIDDEN,
    RING_CONFIRM_POINT,
    RING_USE_FORBIDDEN,
    RING_USE_POINT,
    SWIPE_BACK,
    SWIPE_BACK_HIGH,
    SWIPE_FORWARD,
    SWIPE_FORWARD_HIGH,
    TH_BLOCKED_FORBIDDEN,
)
from cocbot.upgrade_menu_tap import (
    KINDS,
    MENU_BUDGETS,
    MENU_MAX_INPUTS,
    KindRule,
    MenuTapper,
    check_menu_point,
    entry_problem,
    point_on_rows,
    swipe_problem,
    untouchable,
)
from cocbot.upgrade_menu_vision import read_page

ALLOWED = {
    "menu_open": OPEN_POINT,
    "menu_page": SWIPE_FORWARD[0],
    "menu_entry": Point(940, 107),
    "menu_x": mf.MENU_X,
    "confirm": CONFIRM_POINT,
    "dialog_x": DIALOG_X_POINT,
    "refused_x": DIALOG_X_POINT,
    "th_x": mf.TH_X,
    "notice_no": Point(476, 504),
    "place_confirm": mf.PLACE_CONFIRM,
    "place_cancel": mf.PLACE_CANCEL,
    "wall_bar": Point(292, 657),
    "wall_ring": Point(507, 657),
    "ring_confirm": RING_CONFIRM_POINT,
    "ring_use": RING_USE_POINT,
    "wall_select_row": Point(402, 561),
    "wall_row_buy": Point(509, 624),
    "wall_row_okay": Point(720, 465),
    "wall_row_cancel": Point(478, 465),
    "wall_reselect": Point(940, 107),
}
# Points no input of any kind may reach (named after what lies there).
DANGER = {
    "apprentice": Point(1160, 585),
    "bauen": Point(1130, 690),
    "gratis": Point(1140, 370),
    "gem_plus_village": Point(1030, 162),
    "kampf": Point(70, 680),
}
# Points of the open menu and the windows opened from it: no kind sent there reaches them.
MENU_DANGER = {
    "gem_plus_menu": Point(628, 162),
    "shield_plus_menu": Point(628, 207),
    "apprentice_bubble": Point(730, 262),
    "edit_layout": Point(750, 620),
    "shop_bag": Point(750, 707),
    "filter": Point(848, 27),
    "tab_apprentice": Point(950, 705),
    "tab_anvil": Point(1050, 705),
    "tab_lock": Point(1150, 705),
    "price_column": Point(1120, 130),
    "badge": Point(828, 135),
    "neu_i": Point(882, 190),
    "dialog_hammer": Point(650, 650),
    "goldpass": Point(850, 550),
    "okay": mf.TH_OKAY,
    "wall_ring": Point(505, 657),
    "wall_bar_info": Point(292, 575),
    "wall_bar_row": Point(400, 575),
    "wall_bar_more": Point(505, 575),
}
MENU_KINDS = sorted(k for k, rule in KINDS.items() if rule.screen in tap.MENU_SCREENS)


def corners(region: Region) -> list[Point]:
    right, bottom = region.x + region.w - 1, region.y + region.h - 1
    return [Point(region.x, region.y), Point(right, bottom), region.center()]


def tapper(frames_, clock=None):
    device = FakeDevice(frames_, frames.SIZE)
    return MenuTapper(device, frames.shipped_classifier(), clock or FakeClock()), device


def sent(device):
    return [a for a in device.actions if a[0] in ("tap", "swipe", "wheel")]


# -- the static table --------------------------------------------------------------------


def test_every_kind_has_a_rule_and_a_budget():
    assert set(KINDS) == set(MENU_BUDGETS) == set(ALLOWED)
    assert MENU_MAX_INPUTS == 35


@pytest.mark.parametrize("kind", sorted(ALLOWED))
def test_the_documented_point_of_each_kind_is_allowed(kind):
    assert check_menu_point(kind, ALLOWED[kind]) == ALLOWED[kind]


@pytest.mark.parametrize("kind", sorted(KINDS))
@pytest.mark.parametrize("name", sorted(DANGER))
def test_no_kind_reaches_a_dangerous_point(kind, name):
    with pytest.raises(UpgradeError):
        check_menu_point(kind, DANGER[name])


@pytest.mark.parametrize("kind", MENU_KINDS)
@pytest.mark.parametrize("name", sorted(MENU_DANGER))
def test_no_menu_kind_reaches_a_dangerous_point_of_the_menu(kind, name):
    if (kind, name) == ("wall_ring", "wall_ring"):
        assert check_menu_point(kind, MENU_DANGER[name]) == MENU_DANGER[name]
        return
    with pytest.raises(UpgradeError):
        check_menu_point(kind, MENU_DANGER[name])


# The forbidden rectangles of each screen an input is sent on.
SCREEN_FORBIDDEN = {
    Screen.VILLAGE: [*FORBIDDEN.values(), APPRENTICE],
    Screen.PLACEMENT: [*FORBIDDEN.values(), APPRENTICE],
    Screen.BUILDER_MENU: [*PANEL_FORBIDDEN.values(), *MENU_HUD_FORBIDDEN.values()],
    Screen.UPGRADE_DIALOG: list(DIALOG_FORBIDDEN.values()),
    Screen.TH_BLOCKED: list(TH_BLOCKED_FORBIDDEN.values()),
    Screen.NOTIFICATION_POPUP: list(NOTICE_FORBIDDEN.values()),
    Screen.UNKNOWN: list(RING_USE_FORBIDDEN.values()),
}


@pytest.mark.parametrize("kind", sorted(KINDS))
def test_every_forbidden_rectangle_of_its_screen_is_refused(kind):
    for region in SCREEN_FORBIDDEN[KINDS[kind].screen]:
        for point in corners(region):
            if region is FORBIDDEN["builder_counters"] and kind == "menu_open":
                continue  # the carve-out, tested below
            if region is MENU_HUD_FORBIDDEN["wall_ring"] and kind == "wall_ring":
                continue  # the ring button's own carve-out
            if region is MENU_HUD_FORBIDDEN["bar_upper_row"] and kind == "wall_select_row":
                continue  # "Select Row"'s own carve-out (its band: 10 px around the point)
            with pytest.raises(UpgradeError):
                check_menu_point(kind, point)


@pytest.mark.parametrize(
    "kind", ["menu_page", "menu_entry", "menu_x", "confirm", "dialog_x", "refused_x", "th_x"]
)
def test_nothing_left_of_the_panel_while_the_menu_is_open(kind):
    for x in range(0, 808, 37):
        for y in range(0, 750, 41):
            with pytest.raises(UpgradeError):
                check_menu_point(kind, Point(x, y))


def test_the_left_of_panel_ban_is_its_own_guard(monkeypatch):
    # (780, 653) lies in the confirm area but left of the panel.
    with pytest.raises(UpgradeError, match="left of the panel"):
        check_menu_point("confirm", Point(780, 653))
    monkeypatch.setattr(tap, "MENU_SCREENS", frozenset())
    assert check_menu_point("confirm", Point(780, 653)) == Point(780, 653)


def test_the_apprentice_clearance_is_its_own_guard(monkeypatch):
    with pytest.raises(UpgradeError, match="apprentice"):
        check_menu_point("menu_open", Point(1107, 584))
    monkeypatch.setattr(tap, "APPRENTICE_CLEARANCE", 0)
    assert check_menu_point("menu_open", Point(1107, 584)) == Point(1107, 584)


def test_the_builder_counters_stay_forbidden_for_every_other_kind():
    for kind in sorted(set(KINDS) - {"menu_open"}):
        with pytest.raises(UpgradeError):
            check_menu_point(kind, OPEN_POINT)


@pytest.mark.parametrize(
    ("kind", "point", "table"),
    [
        ("menu_entry", Point(1120, 300), "PANEL_FORBIDDEN"),
        ("menu_entry", Point(838, 300), "PANEL_FORBIDDEN"),
        ("menu_entry", Point(950, 705), "PANEL_FORBIDDEN"),
        ("wall_bar", Point(750, 620), "MENU_HUD_FORBIDDEN"),
        ("confirm", Point(850, 550), "DIALOG_FORBIDDEN"),
        ("th_x", mf.TH_OKAY, "TH_BLOCKED_FORBIDDEN"),
        ("refused_x", Point(868, 653), "REFUSED_FORBIDDEN"),
        ("refused_x", Point(1057, 655), "REFUSED_FORBIDDEN"),
        ("notice_no", Point(710, 504), "NOTICE_FORBIDDEN"),
        ("place_cancel", Point(1130, 690), "FORBIDDEN"),
    ],
)
def test_each_forbidden_table_is_its_own_guard(monkeypatch, kind, point, table):
    rule = KINDS[kind]
    wide = {**KINDS, kind: KindRule(rule.screen, (Region(0, 0, 1200, 750),))}
    monkeypatch.setattr(tap, "KINDS", wide)
    monkeypatch.setattr(tap, "MENU_SCREENS", frozenset())
    with pytest.raises(UpgradeError, match="forbidden area"):
        check_menu_point(kind, point)
    monkeypatch.setattr(tap, table, {})
    if table == "MENU_HUD_FORBIDDEN":
        monkeypatch.setattr(tap, "PANEL_FORBIDDEN", {})
    assert check_menu_point(kind, point) == point


def test_a_point_outside_its_band_is_refused():
    for kind, point in [
        ("menu_x", Point(1140, 27)),
        ("th_x", Point(930, 99)),
        ("menu_entry", Point(1010, 300)),
    ]:
        with pytest.raises(UpgradeError, match="band"):
            check_menu_point(kind, point)
    with pytest.raises(UpgradeError, match="no input kind"):
        check_menu_point("swipe_anywhere", Point(950, 300))


# -- rows --------------------------------------------------------------------------------


def _row(page="menu_e01_p1", name="cannon"):
    return next(r for r in read_page(rig.panel(page)).rows if r.name_id == name)


FLAGS = {
    "partial": True,
    "selected": True,
    "has_gem": True,
    "busy": None,
    "locked": None,
    "kind": RowKind.UNKNOWN,
}


@pytest.mark.parametrize("field", sorted(FLAGS))
def test_a_swipe_keeps_off_every_row_that_is_not_plain(field):
    page = list(read_page(rig.panel("menu_e01_p1")).rows)
    assert swipe_problem(*SWIPE_FORWARD, page) == ""
    index = next(i for i, r in enumerate(page) if r.name_id == "minion_prince")
    page[index] = replace(page[index], **{field: FLAGS[field]})
    assert untouchable(page[index])
    assert swipe_problem(*SWIPE_FORWARD, page) != ""
    assert swipe_problem(*SWIPE_BACK, page) != ""


def test_new_rows_and_the_selected_row_of_e07_block_a_swipe(monkeypatch):
    rows = read_page(rig.panel("menu_e01_p1")).rows
    near = (Point(950, 250), Point(950, 500))  # over the FREE "New" row
    assert "new" in swipe_problem(*near, rows)
    page = read_page(rig.panel("menu_e07_wall_sel")).rows
    assert "selected" in swipe_problem(*SWIPE_FORWARD, page)
    monkeypatch.setattr(swipe, "untouchable", lambda row: "")
    assert swipe_problem(*SWIPE_FORWARD, page) == ""
    assert swipe_problem(*near, rows) == ""


def test_a_swipe_stays_in_the_name_column_and_off_the_list_edges():
    rows = read_page(rig.panel("menu_e01_p1")).rows
    assert "column" in swipe_problem(Point(1100, 560), Point(1100, 300), rows)
    assert "column" in swipe_problem(Point(950, 560), Point(960, 300), rows)
    assert "edge" in swipe_problem(Point(950, 650), Point(950, 300), rows)
    assert "edge" in swipe_problem(Point(950, 560), Point(950, 58), rows)


def test_which_rows_an_entry_may_tap():
    assert entry_problem(_row()) == ""
    assert entry_problem(_row(name="squad_barracks")) == ""
    page = read_page(rig.panel("menu_e07_wall_sel")).rows
    assert entry_problem(page[6]) == "selected"
    assert entry_problem(page[-1]) == "cut"  # the empty end below the town hall
    assert entry_problem(replace(page[-2], bottom=650)) != ""  # too near the list's end
    # The busy queen (her upgrade in progress) and the headers are never tapped.
    top = read_page(rig.panel("menu_e01_p1")).rows
    assert entry_problem(top[1]) == "not proven idle"
    assert entry_problem(top[2]) == "a header"
    for field, value in FLAGS.items():
        assert entry_problem(replace(_row(), **{field: value})) != ""
    assert entry_problem(replace(_row(name="squad_barracks"), has_gem=True)) != ""
    # A "New" row needs busy and locked proven False like any row: the FREE crafting
    # station (no price, no time: built at once) reads as idle and may be tapped.
    assert entry_problem(_row(name="crafting_station")) == ""
    for field in ("busy", "locked"):
        squad = replace(_row(name="squad_barracks"), **{field: None})
        assert (
            entry_problem(squad)
            == f"new row not proven {'idle' if field == 'busy' else 'unlocked'}"
        )
    # The town hall row opens "Upgrade Locked": never tapped, never swiped over.
    hall = read_page(rig.panel("menu_e01_p5")).rows[-2]
    assert hall.kind is RowKind.TOWN_HALL and entry_problem(hall) == "the town hall"


def test_an_entry_point_lies_on_the_name_and_off_the_new_info():
    rows = read_page(rig.panel("menu_e01_p1")).rows
    squad = next(r for r in rows if r.name_id == "squad_barracks")
    assert point_on_rows(Point(940, squad.top + 18), rows, squad) == ""
    assert "i of a new row" in point_on_rows(Point(882, squad.top + 26), rows, squad)
    assert "name line" in point_on_rows(Point(940, squad.top + 40), rows, squad)
    # A row found overlapping the target (a misread border) blocks the tap.
    other = replace(next(r for r in rows if r.name_id == "cannon"), top=squad.top + 10)
    assert "another row" in point_on_rows(Point(940, squad.top + 18), [*rows, other], squad)


# -- the tapper on frames ----------------------------------------------------------------


def test_open_taps_the_builder_face_after_two_looks():
    t, device = tapper([mf.village()])
    assert t.open_menu().sent
    assert sent(device) == [("tap", OPEN_POINT)]
    assert device.actions[-2] == ("screenshot",)
    with pytest.raises(UpgradeError, match="budget"):
        t.open_menu()


@pytest.mark.parametrize(
    "frames_",
    [
        [frames.village_frame()],
        [mf.village(dim=0.5)],
        [mf.menu_frame()],
        [mf.placement_frame()],
        [mf.village(), mf.menu_frame()],
    ],
    ids=["no_face", "dimmed", "menu", "placement", "changed"],
)
def test_open_refuses_anything_but_the_plain_village(frames_):
    t, device = tapper(frames_)
    outcome = t.open_menu()
    assert not outcome.sent and sent(device) == []


def test_open_needs_nothing_selected(monkeypatch):
    monkeypatch.setattr(tap, "selection", lambda frame: "any")
    t, device = tapper([mf.village()])
    assert t.open_menu().why == "a building is selected"
    assert sent(device) == []


def test_a_page_swipe_after_two_looks_and_only_on_plain_rows():
    t, device = tapper([mf.menu_frame()])
    assert t.page(forward=True).sent
    assert t.page(forward=False).sent
    assert sent(device) == [
        ("swipe", *SWIPE_FORWARD, 300),
        ("swipe", *SWIPE_BACK, 300),
    ]
    # e07: every fixed path crosses the selected wall row (427..485) or the town hall;
    # the free span 100..360 above them keeps off both (``upgrade_menu_swipe``).
    t, device = tapper([mf.menu_frame("menu_e07_wall_sel")])
    assert t.page(forward=True).sent
    assert sent(device) == [("swipe", Point(950, 360), Point(950, 100), 300)]
    # Frame B with the selected row on the path chosen on frame A: withheld.
    t, device = tapper([mf.menu_frame(), mf.menu_frame("menu_e07_wall_sel")])
    assert t.page(forward=True).withheld and sent(device) == []


@pytest.mark.parametrize("name", ["menu_e01_p5", "menu_e01_p6", "menu_e06_hero_hall"])
def test_at_the_end_a_page_is_swiped_on_the_high_path_off_the_town_hall(name):
    rows = read_page(rig.panel(name)).rows
    assert "the town hall" in swipe_problem(*SWIPE_FORWARD, rows)
    assert "the town hall" in swipe_problem(*SWIPE_BACK, rows)
    t, device = tapper([mf.menu_frame(name)])
    assert t.page(forward=True).sent and t.page(forward=False).sent
    assert sent(device) == [
        ("swipe", *SWIPE_FORWARD_HIGH, 300),
        ("swipe", *SWIPE_BACK_HIGH, 300),
    ]
    # The high path crosses the "New" rows of the top page: there the main one is taken.
    top = read_page(rig.panel("menu_e01_p1")).rows
    assert "new" in swipe_problem(*SWIPE_FORWARD_HIGH, top)


def test_a_page_needs_the_lit_builders_tab(monkeypatch):
    monkeypatch.setattr(tap, "is_builder_menu", lambda frame: False)
    t, device = tapper([mf.menu_frame()])
    assert "lit" in t.page(forward=True).why and sent(device) == []


def test_an_entry_is_tapped_on_its_name():
    cannon = _row()
    t, device = tapper([mf.menu_frame()])
    assert t.entry(cannon.signature()).sent
    assert sent(device) == [("tap", Point(940, cannon.top + 18))]
    squad = _row(name="squad_barracks")
    t, device = tapper([mf.menu_frame()])
    assert t.entry(squad.signature()).sent
    assert sent(device) == [("tap", Point(940, squad.top + 18))]


def test_an_entry_is_refused_when_absent_selected_or_moved():
    cannon = _row()
    wall = read_page(rig.panel("menu_e07_wall_sel")).rows[6]
    for frames_, signature in [
        ([mf.menu_frame("menu_e01_p5")], cannon.signature()),
        ([mf.menu_frame("menu_e07_wall_sel")], wall.signature()),
        ([mf.menu_frame(), mf.menu_frame("menu_e01_p2")], cannon.signature()),
        ([mf.menu_frame(), mf.placement_frame()], cannon.signature()),
    ]:
        t, device = tapper(frames_)
        assert not t.entry(signature).sent and sent(device) == []


def test_the_x_of_each_screen():
    cases = [
        (mf.menu_frame(), "close_menu", mf.MENU_X),
        (mf.th_blocked_frame(), "close_th_blocked", mf.TH_X),
        (upgrade_rig.dialog(), "close_dialog", DIALOG_X_POINT),
        (mf.placement_frame(), "cancel_placement", mf.PLACE_CANCEL),
    ]
    for frame, method, point in cases:
        t, device = tapper([frame])
        assert getattr(t, method)().sent
        assert sent(device) == [("tap", point)]
        for other, other_method, _ in cases:
            if other_method != method:
                t, device = tapper([other])
                assert not getattr(t, method)().sent and sent(device) == []


def test_an_x_away_from_its_point_is_refused(monkeypatch):
    monkeypatch.setattr(tap, "menu_x", lambda frame: Point(1150, 27))
    t, device = tapper([mf.menu_frame()])
    assert "button is at" in t.close_menu().why and sent(device) == []


def test_a_placement_x_that_moved_between_the_looks_is_withheld():
    t, device = tapper([mf.placement_frame(), mf.placement_frame(Point(40, 0))])
    assert t.cancel_placement().withheld and sent(device) == []


def test_the_limiter_and_the_budgets(monkeypatch):
    clock = FakeClock()
    t, device = tapper([mf.menu_frame()], clock)
    assert t.page(forward=True).sent
    assert t.page(forward=True).withheld  # same target, no time passed
    monkeypatch.setattr(tap, "MENU_BUDGETS", {**MENU_BUDGETS, "menu_page": 40})
    for _ in range(MENU_MAX_INPUTS - 1):
        clock.advance(5.0)
        assert t.page(forward=True).sent
    clock.advance(5.0)
    with pytest.raises(UpgradeError, match=f"{MENU_MAX_INPUTS} menu inputs"):
        t.page(forward=True)
    assert len(sent(device)) == MENU_MAX_INPUTS


def test_the_confirm_is_sent_once_after_two_looks_that_pass_the_check():
    t, device = tapper([upgrade_rig.dialog()])
    assert t.confirm(lambda frame: "").sent and t.committed
    assert sent(device) == [("tap", CONFIRM_POINT)]
    with pytest.raises(UpgradeError, match="never twice"):
        t.confirm(lambda frame: "")
    looks = iter(["", "the price changed"])
    t, device = tapper([upgrade_rig.dialog()])
    assert t.confirm(lambda frame: next(looks)).withheld and not t.committed
    t, device = tapper([mf.menu_frame()])
    assert not t.confirm(lambda frame: "").sent and sent(device) == []
