import numpy as np
import pytest
from frames import put, village_frame
from war_game import details_frame, dimmed, map_frame, results_frame, war
from war_team_frames import NAMES, end_top, number_crop, panel_frame, team_frame

from cocbot import war_team as team
from cocbot.geometry import Point, Region
from cocbot.war_layout import DETAILS_FORBIDDEN, PANEL_FORBIDDEN
from cocbot.war_names import same_list_name, same_title
from cocbot.war_team import AttackButton, TeamTab, merge_pages, same_page, team_page, war_panel

# The list below the clan info, and at its end.
MIDDLE, END = 229, end_top()


def pages(*tops, **more):
    return [team_page(team_frame(top, **more)) for top in tops]


def inside(point: Point, area: Region) -> bool:
    return area.x <= point.x < area.x + area.w and area.y <= point.y < area.y + area.h


# --- which tab -------------------------------------------------------------------------------
def test_the_two_sub_tabs_are_told_apart():
    attacks, defenses = team_frame(tab="attacks"), team_frame()
    assert team.team_tab(attacks) is TeamTab.ATTACKS
    assert team.team_tab(defenses) is TeamTab.DEFENSES
    # "Attacks" shows other columns: it is never read as the list.
    assert team_page(attacks) is None and team_page(defenses) is not None


def test_the_way_to_the_list():
    stats, attacks = details_frame(), team_frame(tab="attacks")
    assert team.enemy_team_button(stats) == Point(828, 88)
    assert team.defenses_button(stats) is None
    assert team.defenses_button(attacks) == Point(838, 154)
    # Nothing is left to press once the list is there.
    assert team.enemy_team_button(attacks) is None
    assert team.defenses_button(team_frame()) is None


@pytest.mark.parametrize(
    "frame",
    [village_frame(), results_frame(), map_frame(True), details_frame(), dimmed(team_frame())],
    ids=["village", "results", "map", "war stats", "dimmed"],
)
def test_no_list_elsewhere(frame):
    assert team.team_tab(frame) is None and team_page(frame) is None
    assert team.defenses_button(frame) is None


def test_both_sub_tabs_lit_is_no_tab():
    frame = team_frame()
    frame[128:186, 168:600] = team_frame(tab="attacks")[128:186, 168:600]
    assert team.team_tab(frame) is None


# --- the rows ----------------------------------------------------------------------------------
def test_a_number_whose_dot_is_hardly_there_is_read():
    # Enemy 6 on the Battle Day of 29.12.2026: at this height of the list only three pixels of
    # the dot are left.
    crop = war("row_number_6")
    assert team._ordinal(team.white_ink(crop), team.LIST_SCALE, alone=True) == 6


def test_the_rows_in_full_view():
    page = team_page(team_frame(MIDDLE, stars={2: 0, 3: 2, 4: 1}))
    # The sixth row is cut by the window: it is neither read nor counted as unread.
    assert [(r.number, r.stars) for r in page.rows] == [(1, 3), (2, 0), (3, 2), (4, 1), (5, 3)]
    assert [r.top for r in page.rows] == [229, 312, 396, 479, 562]
    assert page.unread == 0 and not page.at_end


def test_the_clan_info_is_no_row():
    frame = team_frame()
    frame[195:461, 126:1080] = (60, 85, 90)
    frame[227:290, 188] = 20
    page = team_page(frame)
    assert [row.number for row in page.rows] == [1] and page.unread == 0


def test_a_row_cut_at_the_top_is_no_row():
    page = team_page(team_frame(174))
    assert [row.number for row in page.rows] == [2, 3, 4, 5, 6] and page.unread == 0


def test_the_last_row_is_read_at_the_end():
    page = team_page(team_frame(END))
    assert [row.number for row in page.rows] == [5, 6, 7, 8, 9, 10]
    assert page.at_end


def test_the_end_after_the_list_came_to_rest_higher():
    # Seen live: a further swipe at the end leaves the last row at 602 instead of 616.
    page = team_page(team_frame(END - 14))
    assert page.rows[-1].number == 10 and page.at_end


@pytest.mark.parametrize("number", range(11, 51))
def test_numbers_of_two_digits(number):
    frame = team_frame(MIDDLE, names=NAMES[:1])
    frame[MIDDLE + 20 : MIDDLE + 48, 138:180] = number_crop(number)
    assert [row.number for row in team_page(frame).rows] == [number]


def test_a_number_above_fifty_is_not_read():
    frame = team_frame(MIDDLE, names=NAMES[:1])
    frame[MIDDLE + 20 : MIDDLE + 48, 138:180] = number_crop(53)
    page = team_page(frame)
    assert page.rows == () and page.unread == 1


def test_a_number_without_its_dot_is_not_read():
    """A digit may be hidden behind it: "1" may be "10."."""
    frame = team_frame(MIDDLE, names=NAMES[:1])
    frame[MIDDLE + 20 : MIDDLE + 48, 159:180] = (204, 216, 213)
    page = team_page(frame)
    assert page.rows == () and page.unread == 1


def test_anything_behind_the_dot_makes_the_number_uncertain():
    frame = team_frame(MIDDLE, names=NAMES[:1])
    frame[MIDDLE + 32 : MIDDLE + 44, 172:176] = 255
    page = team_page(frame)
    assert page.rows == () and page.unread == 1


def test_a_number_that_does_not_follow_the_row_above_is_not_taken():
    frame = team_frame(MIDDLE)
    frame[312 + 20 : 312 + 48, 138:180] = number_crop(7)
    page = team_page(frame)
    assert [row.number for row in page.rows] == [1, 3, 4, 5] and page.unread == 1


def test_stars_that_are_not_certain_are_none():
    frame = team_frame(MIDDLE)
    # Hidden, then a missing star left of an earned one.
    frame[MIDDLE + 8 : MIDDLE + 30, 832:853] = (232, 239, 237)
    other = team_frame(MIDDLE, stars={2: 0})
    frame[312 + 8 : 312 + 30, 813:834] = other[312 + 8 : 312 + 30, 813:834]
    assert [row.stars for row in team_page(frame).rows] == [None, None, 3, 3, 3]


def test_the_badge_is_no_part_of_the_name():
    with_badge, without = pages(MIDDLE)[0], pages(MIDDLE, badge=False)[0]
    for one, other in zip(with_badge.rows, without.rows, strict=True):
        assert np.abs(one.name.astype(int) - other.name).max() <= 12
        assert same_list_name(one.name, other.name)


# --- the whole list ------------------------------------------------------------------------------
def test_the_pages_make_the_whole_list():
    whole = merge_pages(pages(592, MIDDLE, END, END, stars={3: 2}))
    assert (whole.complete, whole.missing) == (True, "")
    assert [row.number for row in whole.rows] == list(range(1, 11))
    assert [row.stars for row in whole.rows] == [3, 3, 2, 3, 3, 3, 3, 3, 3, 3]


def test_the_end_must_be_seen_twice():
    assert merge_pages(pages(MIDDLE, END)).missing == "not_at_end"


def test_a_list_that_does_not_move_is_not_the_whole_list():
    """Five of ten after swipes the game did not take: five is a possible war, too."""
    whole = merge_pages(pages(MIDDLE, MIDDLE))
    assert len(whole.rows) == 5
    assert (whole.complete, whole.missing) == (False, "not_at_end")


def test_a_gap_is_noticed():
    whole = merge_pages(pages(592, END, END))
    assert (whole.complete, whole.missing) == (False, "gap")


def test_an_unread_row_is_noticed():
    frame = team_frame(MIDDLE)
    frame[562 + 20 : 562 + 48, 138:180] = (204, 216, 213)
    whole = merge_pages([team_page(frame), *pages(END, END)])
    assert [row.number for row in whole.rows] == list(range(1, 11))
    assert (whole.complete, whole.missing) == (False, "unread")


def test_an_odd_number_of_enemies_is_not_believed():
    end = end_top(9)
    assert merge_pages(pages(MIDDLE, end, end, names=NAMES[:9])).missing == "size"


def test_another_name_under_the_same_number_is_a_conflict():
    changed = (*NAMES[:4], "Quentin", *NAMES[5:])
    whole = merge_pages([*pages(MIDDLE), *pages(END, END, names=changed)])
    assert (whole.complete, whole.missing) == (False, "conflict")


def test_a_name_without_white_letters_is_no_conflict():
    for name, other, missing in (
        ("*Lilie", "*Lilie", ""),
        ("", "", ""),
        ("*Lilie", "*Rose", "conflict"),
    ):
        first, second = ((*NAMES[:4], n, *NAMES[5:]) for n in (name, other))
        whole = merge_pages([*pages(MIDDLE, names=first), *pages(END, END, names=second)])
        assert whole.missing == missing, (name, other)


def test_stars_that_change_between_the_pages_are_not_certain():
    whole = merge_pages([*pages(MIDDLE, stars={5: 1}), *pages(END, END)])
    assert whole.complete and whole.rows[4].stars is None


def test_no_page_is_no_list():
    assert merge_pages([]) == team.TeamList((), False, "empty")


def test_same_page():
    first, again, moved = pages(MIDDLE, MIDDLE, MIDDLE - 9)
    assert same_page(first, again) and not same_page(first, moved)


# --- the panel --------------------------------------------------------------------------------
def test_the_panel_after_the_war():
    panel = war_panel(panel_frame(6))
    assert (panel.number, panel.attack) == (6, AttackButton.INACTIVE)
    assert (panel.left, panel.right) == (Point(328, 622), Point(872, 622))


def test_the_low_panel_of_the_preparation_day():
    panel = war_panel(panel_frame(4, "Dora", button=False))
    assert (panel.number, panel.attack) == (4, AttackButton.UNKNOWN)


def test_the_panel_of_the_battle_day_for_somebody_who_only_watches():
    frame = panel_frame(6, header="battle")
    frame[570:640, 680:820] //= 3  # no "Replay", so the button stands in the middle
    assert war_panel(frame).attack is AttackButton.UNKNOWN
    put(frame, war("panel_buttons_day"), Point(610, 583))
    assert war_panel(frame).attack is AttackButton.INACTIVE
    # A lit one was never seen, so it has no name.
    button = frame[583:633, 610:734]
    button[:] = np.minimum(button * np.array([0.4, 0.7, 1.0]), 255)
    assert war_panel(frame).attack is AttackButton.UNKNOWN


def test_a_name_of_digits_does_not_change_the_number():
    assert war_panel(panel_frame(7, "123")).number == 7


def test_an_attack_button_in_colour_is_unknown():
    frame = panel_frame(6)
    frame[578:622, 690:810] = np.minimum(frame[578:622, 690:810] * np.array([0.4, 1.0, 0.7]), 255)
    assert war_panel(frame).attack is AttackButton.UNKNOWN


def test_no_panel():
    assert war_panel(map_frame(True)) is None
    # On our own map the same panel shows one of our bases.
    assert war_panel(panel_frame(6, enemy=False)) is None
    assert war_panel(panel_frame(6, left=False, right=False)) is None
    frame = panel_frame(6)
    frame[520:700, 830:842] = (95, 125, 145)
    assert war_panel(frame) is None
    assert war_panel(team_frame()) is None


def test_one_arrow_may_be_missing():
    panel = war_panel(panel_frame(6, left=False))
    assert panel.left is None and panel.right is not None


def test_a_number_that_is_hidden_is_none():
    frame = panel_frame(6)
    frame[510:530, 535:556] = (45, 50, 55)
    assert war_panel(frame).number is None


def test_titles_are_compared_with_titles():
    first, again, other = (war_panel(panel_frame(6, n)).title for n in ("Fritz", "Fritz", "Gustav"))
    assert same_title(first, again) and not same_title(first, other)


def test_the_buttons_of_the_panel_are_in_its_forbidden_areas():
    assert inside(Point(750, 598), PANEL_FORBIDDEN["Attack!"])
    assert inside(Point(750, 676), PANEL_FORBIDDEN["Scout"])
    assert inside(Point(449, 676), PANEL_FORBIDDEN["Replay"])
    assert inside(Point(604, 626), PANEL_FORBIDDEN["Scout alone"])
    panel = war_panel(panel_frame(6))
    for arrow in (panel.left, panel.right):
        assert not any(inside(arrow, area) for area in PANEL_FORBIDDEN.values())


def test_the_tabs_are_outside_the_forbidden_areas_of_the_details():
    assert inside(Point(604, 499), DETAILS_FORBIDDEN["War Log"])
    for x in (281, 349, 418):
        assert inside(Point(x, 416), DETAILS_FORBIDDEN["clan badges"])
    for point in (Point(828, 88), Point(838, 154)):
        assert not any(inside(point, area) for area in DETAILS_FORBIDDEN.values())


# --- the clans -----------------------------------------------------------------------------------
def test_the_clan_names_are_cut_from_a_map_only():
    ours, theirs = team.clan_names(map_frame(True))
    assert ours.shape == theirs.shape == (29, 203, 3)
    assert team.clan_names(map_frame(False)) is not None
    assert team.clan_names(team_frame()) is None and team.clan_names(village_frame()) is None
