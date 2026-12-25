import cv2
import numpy as np
import pytest
from frames import data, put, template, village_frame
from war_game import (
    ENDED,
    details_frame,
    dimmed,
    draw_stars,
    map_frame,
    results_frame,
    village,
    war,
)

from cocbot import war_look as reader
from cocbot.errors import VisionError
from cocbot.geometry import Point, Region
from cocbot.war_layout import BASES, PREPARATION, STARS, WAR_ENDED
from cocbot.war_look import EnemyBase, WarLook, WarPhase, WarScreen, war_look


def test_the_result_window():
    frame = results_frame()
    assert war_look(frame) == WarLook(WarScreen.RESULTS)
    assert reader.view_map(frame) == Point(600, 664)
    assert reader.to_enemy(frame) is None and reader.details_x(frame) is None


def test_a_view_map_that_is_not_lit_is_no_result_window():
    frame = results_frame()
    frame[628:698, 525:680] //= 2
    assert war_look(frame) is None and reader.view_map(frame) is None


def test_a_green_view_map_without_the_words_of_the_window_is_not_enough():
    frame = results_frame()
    frame[242:272, 535:671] = (40, 45, 50)
    assert war_look(frame) is None and reader.view_map(frame) is None


def test_a_map_needs_the_button_war_details():
    frame = map_frame(True)
    frame[620:744, 1066:1190] = (95, 125, 145)
    assert war_look(frame) is None and reader.to_own(frame) is None


def test_the_own_map_after_the_war():
    frame = map_frame(False)
    # "War Results" covers the place of "War Spectator": it cannot be told.
    assert war_look(frame) == WarLook(WarScreen.MAP_OWN, WarPhase.ENDED, None)
    assert reader.to_enemy(frame) is not None and reader.to_own(frame) is None


def test_the_enemy_map_after_the_war():
    look = war_look(map_frame(True))
    assert (look.screen, look.phase) == (WarScreen.MAP_ENEMY, WarPhase.ENDED)
    assert look.bases == tuple(EnemyBase(n, stars) for n, stars in ENDED.items())


def test_the_preparation_day_of_a_war_we_only_watch():
    look = war_look(map_frame(True, "preparation"))
    assert (look.phase, look.spectator) == (WarPhase.PREPARATION, True)
    assert war_look(map_frame(False, "preparation")).spectator is True
    # No stars are drawn on this day: that is not the same as none earned.
    assert look.bases == tuple(EnemyBase(n, None) for n in range(1, 6))


@pytest.mark.parametrize("enemy", [False, True])
def test_the_battle_day_of_a_war_we_only_watch(enemy):
    look = war_look(map_frame(enemy, "battle"))
    assert (look.phase, look.spectator) == (WarPhase.BATTLE, True)
    assert look.left_s == 60 * (23 * 60 + (56 if enemy else 48))
    # Our clan has no star yet: so no base has lost one, though none is drawn.
    assert look.bases == (tuple(EnemyBase(n, 0) for n in range(1, 6)) if enemy else ())


def test_without_the_words_nobody_is_said_to_be_in_the_war():
    look = war_look(map_frame(True, "battle_no_spectator"))
    assert (look.phase, look.spectator) == (WarPhase.BATTLE, None)


def test_bases_without_stars_say_nothing_once_our_clan_has_some():
    frame = map_frame(True, "battle", {2: 2})
    put(frame, war("stars_total_29"), Point(480, 70))
    assert [base.stars for base in war_look(frame).bases] == [None, 2, None, None, None]
    # "10" ends with the same 0 as "0" does.
    frame = map_frame(True, "battle")
    frame[76:92, 505:509] = 255
    assert [base.stars for base in war_look(frame).bases] == [None] * 5


@pytest.mark.parametrize("header", ["battle", "battle_no_spectator"])
def test_a_battle_day_that_is_not_lit_is_unknown(header):
    frame = map_frame(True, header)
    frame[90:136, 500:704] //= 3
    assert war_look(frame).phase is WarPhase.UNKNOWN


def test_words_that_are_not_read_never_say_that_we_take_part():
    assert war_look(map_frame(False, "no_spectator")).spectator is None
    covered, faded = map_frame(True, "preparation"), map_frame(True, "preparation")
    covered[141:175, 540:600] = (95, 125, 145)
    words = faded[141:175, 522:680]
    words[:] = (words * 0.3 + np.array([95, 125, 145]) * 0.7).astype(np.uint8)
    for frame in (covered, faded):
        look = war_look(frame)
        assert (look.phase, look.spectator) == (WarPhase.PREPARATION, None)


def test_a_header_nobody_has_seen_is_unknown():
    for enemy in (False, True):
        look = war_look(map_frame(enemy, "strange"))
        assert (look.phase, look.spectator) == (WarPhase.UNKNOWN, None)


def red_words(text):
    frame = map_frame(True, "strange")
    for color, thick in (((0, 0, 0), 6), ((80, 100, 235), 2)):
        cv2.putText(frame, text, (520, 124), cv2.FONT_HERSHEY_DUPLEX, 0.8, color, thick)
    return frame


@pytest.mark.parametrize("text", ["Battle Day", "Preparation?", "War starts"])
def test_other_red_words_in_the_header_are_unknown(text):
    assert war_look(red_words(text)).phase is WarPhase.UNKNOWN


@pytest.mark.parametrize("header", ["ended", "preparation"])
def test_words_that_are_not_lit_are_unknown(header):
    frame = map_frame(True, header)
    frame[90:136, 500:704] //= 3
    look = war_look(frame)
    assert look.screen is WarScreen.MAP_ENEMY and look.phase is WarPhase.UNKNOWN


@pytest.mark.parametrize("header", ["ended", "preparation"])
def test_words_that_only_begin_alike_are_unknown(header):
    frame = map_frame(True, header)
    frame[90:136, 620:704] = (95, 125, 145)
    assert war_look(frame).phase is WarPhase.UNKNOWN


def test_two_headers_at_once_are_unknown():
    frame = map_frame(True, "strange")
    put(frame, template("war/war_ended.png"), Point(545, 96))
    put(frame, template("war/preparation.png"), Point(518, 110))
    for name, region in (("war_ended", WAR_ENDED), ("preparation", PREPARATION)):
        found = reader._found(frame, name, region, reader.WORDS_SCORE, reader.WORDS_DIFF)
        assert found is not None
    assert war_look(frame).phase is WarPhase.UNKNOWN


def test_what_is_no_certain_star_gives_no_count():
    blob = map_frame(True, stars={2: 2})
    middle = (BASES[2].x + STARS[2].x, BASES[2].y + STARS[2].y)
    blob[middle[1] - 17 : middle[1] + 17, middle[0] - 17 : middle[0] + 17] = (95, 125, 145)
    cv2.circle(blob, middle, 9, (0, 0, 0), -1)
    cv2.circle(blob, middle, 6, (60, 60, 60), -1)
    assert war_look(blob).bases[1] == EnemyBase(2, None)
    dim = map_frame(True)
    dim[190:255, 690:800] //= 3
    assert war_look(dim).bases[1] == EnemyBase(2, None)


def test_a_number_with_a_line_through_it_is_not_read():
    frame = map_frame(True)
    frame[267:271, 690:716] = (95, 125, 145)
    assert [base.number for base in war_look(frame).bases] == [1, 3, 4, 5]


@pytest.mark.parametrize("stars", [0, 1, 2, 3])
def test_every_count_of_stars(stars):
    look = war_look(map_frame(True, stars={2: stars}))
    assert look.bases[1] == EnemyBase(2, stars)


def test_stars_that_do_not_fill_from_the_left_are_not_counted():
    frame = map_frame(True, stars={2: 3})
    draw_stars(frame, 2, 0)
    third = war("stars_3")[:, 55:]
    frame[219:255, 704 + 55 : 704 + 86] = third
    assert war_look(frame).bases[1] == EnemyBase(2, None)


def test_a_covered_or_foreign_number_is_left_out():
    frame = map_frame(True)
    frame[565:592, 600:720] = (95, 125, 145)
    assert [base.number for base in war_look(frame).bases] == [1, 2, 3, 5]
    # Another map: base 1 where 2 is expected says nothing about 2.
    frame = map_frame(True)
    frame[255:275, 694:712] = (95, 125, 145)
    frame[255:275, 694:706] = war("number_1")
    assert [base.number for base in war_look(frame).bases] == [1, 3, 4, 5]


def test_a_dim_number_or_two_numbers_in_one_label_are_not_read():
    frame = map_frame(True)
    frame[250:280, 648:744] //= 2  # as under a window
    assert [base.number for base in war_look(frame).bases] == [1, 3, 4, 5]
    frame = map_frame(True)
    frame[255:275, 660:678] = war("number_3")
    assert [base.number for base in war_look(frame).bases] == [1, 3, 4, 5]


def test_the_end_of_a_longer_number_is_not_read():
    """Base 12 is not base 2: the reader sees a digit left of the one it knows."""
    frame = map_frame(True)
    one = template("war/number_1.png")[:, :6]
    for number, label in BASES.items():
        name = f"number_{number}"
        area = Region(label.x - 100, label.y - 13, 96, 26)
        middle = reader._match(frame, name, area)[2]
        height, width = template(f"war/{name}.png").shape[:2]
        left, top = middle.x - width // 2, middle.y - height // 2
        frame[top : top + height, left - 6 : left] = one
    assert war_look(frame).bases == ()


def test_the_details():
    frame = details_frame()
    assert war_look(frame) == WarLook(WarScreen.DETAILS)
    assert reader.details_x(frame) == Point(1059, 85)
    assert reader.return_home(frame) is None
    frame[56:122, 301:901] = (80, 85, 90)  # a red X alone is some other window
    assert war_look(frame) is None and reader.details_x(frame) is None


def test_other_screens_are_no_war():
    for frame in (village(), village_frame(3), dimmed(map_frame(True)), dimmed(results_frame())):
        assert war_look(frame) is None
        assert reader.return_home(frame) is None


def test_the_war_button():
    assert reader.war_button(village()) == Point(58, 461)
    assert reader.war_button(village(button=False)) is None
    assert reader.war_button(dimmed(village())) is None


def test_another_frame_size_is_refused():
    with pytest.raises(VisionError, match="1200x750"):
        war_look(np.zeros((720, 1280, 3), np.uint8))


def test_the_war_button_over_the_sea():
    frame = village_frame()
    assert reader.war_button(frame) is None
    put(frame, data("war/button_sea.png"), Point(31, 439))
    assert reader.war_button(frame) == Point(58, 461)
