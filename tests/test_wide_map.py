"""An enemy village on a 16:9 screen: its map, its town hall and a loot that was not read."""

from types import SimpleNamespace

import cv2
import enemy_frames as ef
import numpy as np
import pytest
from frames import enemy_frame, shipped_scout_layout
from test_enemy_hall import HALL_DIR
from test_enemy_strength import LOOKS, UNLOADED, judged, strong, village, walls
from wide_game import SMALL, TAKEN, WideGame, wide_picture

from cocbot import enemy_map, enemy_strength, scaled
from cocbot.enemy_map import EnemyMap, load_sceneries, measure_enemy_map
from cocbot.enemy_strength import Strength
from cocbot.errors import InputError, SessionLocked
from cocbot.geometry import Region, Size
from cocbot.loot import Loot, read_loot
from cocbot.opponent import Choice, choice_for, loot_again
from cocbot.opponent_config import OpponentConfig
from cocbot.state import Screen
from cocbot.wide_layouts import BATTLE
from cocbot.wide_view import seams

# Agreed on by 16 pictures of that village, within a pixel.
MAP = EnemyMap(1.0356, 599.0, 28.3)
LAYOUT = shipped_scout_layout().loot


@pytest.fixture(scope="module")
def sceneries():
    return load_sceneries()


def shown(window_config, name: str, size: Size = TAKEN) -> np.ndarray:
    return WideGame(window_config, wide_picture(name, size)).device.screenshot()


# -- the map --------------------------------------------------------------------------------------


@pytest.mark.parametrize("size", [TAKEN, SMALL], ids=str)
def test_a_real_village_gives_its_map(window_config, sceneries, size):
    frame = shown(window_config, "scout_map", size)
    with scaled.reading_wide():
        found = measure_enemy_map(frame, sceneries)
        assert measure_enemy_map(frame, sceneries[1:]) is None
    assert found.scenery == "default"
    # More than the 100 points a 16:10 picture needs, so there is room above the limit.
    assert found.inliers >= 110
    for corner in ((0, 0), (44, 0), (0, 44), (44, 44)):
        assert found.to_pixel(*corner) == pytest.approx(MAP.to_pixel(*corner), abs=1.5)


def test_what_the_bot_has_drawn_itself_is_no_scenery():
    plain, wide = enemy_map._mask(False), enemy_map._mask(True)
    assert not np.any(wide[plain == 0])
    for region in seams(BATTLE):
        assert not region.crop(wide).any()
    # The pasted clock at the top and the black place below it: neither they nor their rims.
    assert not Region(510, 0, 180, 110).crop(wide).any()
    # The sides of the picture still show scenery.
    assert wide[250:480, :50].all() and wide[250:360, 1150:].all()


@pytest.mark.parametrize("name", ["scout1", "scout2", "run_05"])
def test_a_village_without_known_scenery_has_no_map(window_config, sceneries, name):
    with scaled.reading_wide():
        assert measure_enemy_map(shown(window_config, name), sceneries) is None


@pytest.mark.parametrize("name", ["other", "v12", "v11", "v78", "v81", "v82", "w04"])
def test_no_scenery_is_taken_for_another_with_the_lower_limit(sceneries, name):
    own = {"v12": "default", "v11": "pixel", "v78": "haunted", "v81": "workshop"}
    own |= {"v82": "winter_night", "w04": "war"}
    others = [s for s in sceneries if s.name != own.get(name)]
    with scaled.reading_wide():
        assert measure_enemy_map(ef.scenery_frame(name), others) is None


# -- a town hall that was not found ---------------------------------------------------------------


def with_hall(frame: np.ndarray, name: str) -> np.ndarray:
    picture = cv2.imread(str(HALL_DIR / name))
    frame[320 : 320 + picture.shape[0], 565 : 565 + picture.shape[1]] = picture
    return frame


def test_a_town_hall_nobody_sees_is_no_reason_to_skip_a_village_at_16_9():
    frame = village(town_hall=False, eagle=UNLOADED[0], defenses=strong())
    assert judged(frame).strength is Strength.BAD
    with scaled.reading_wide():
        found = judged(frame)
        # Not GOOD either: what town hall it is stays unknown.
        assert found.strength is Strength.MIDDLE and found.known_town_hall is False
        walls(frame)
        assert judged(frame).strength is Strength.BAD


@pytest.mark.parametrize(
    "name, known, strength",
    [
        ("th12.png", True, Strength.GOOD),
        ("th13.png", False, Strength.BAD),
        ("th19.png", False, Strength.BAD),
    ],
)
def test_the_other_finder_is_asked_for_the_town_hall(monkeypatch, name, known, strength):
    frame = with_hall(village(town_hall=False, eagle=UNLOADED[0], defenses=strong()), name)
    find = enemy_strength.find_enemy_buildings
    monkeypatch.setattr(
        enemy_strength,
        "find_enemy_buildings",
        lambda *args: [b for b in find(*args) if b.kind != "town_hall"],
    )
    assert judged(frame).strength is Strength.BAD
    with scaled.reading_wide():
        found = judged(frame)
    assert (found.known_town_hall, found.strength) == (known, strength)


def test_missing_air_defenses_are_no_sign_beside_a_hall_the_building_finder_missed(monkeypatch):
    monkeypatch.setattr(enemy_strength, "find_enemy_buildings", lambda *_: [])
    with scaled.reading_wide():
        found = judged(with_hall(village(town_hall=False), "th12.png"), LOOKS)
    assert found.known_town_hall is True and found.weak_defenses is None
    assert found.strength is Strength.MIDDLE


# -- a loot that was not read ---------------------------------------------------------------------


class Looks:
    """Shows ``frame``; ``screen`` is what the classifier calls it."""

    def __init__(self, frame, screen=Screen.SCOUT):
        self.frame, self.screen = frame, screen

    def screenshot(self):
        if isinstance(self.frame, Exception):
            raise self.frame
        return self.frame

    def classify(self, _frame):
        return SimpleNamespace(screen=self.screen)


def again(first, second=None, screen=Screen.SCOUT):
    looks = Looks(first if second is None else second, screen)
    return loot_again(looks, looks, LAYOUT, lambda: first, lambda _s: None)


def test_a_real_loot_is_read_at_the_second_look(window_config):
    frame = shown(window_config, "scout1")
    with scaled.reading_wide():
        seen, loot = again(frame)(Loot(None, 587797, 2237))
    assert seen is frame and loot == Loot(1041003, 587797, 2237)


def test_the_second_look_reads_only_what_is_certain():
    frame, blank = enemy_frame(), enemy_frame(loot={"gold": None})
    known = read_loot(frame, LAYOUT)
    unread = Loot(None, known.elixir, known.dark_elixir)
    assert again(frame)(unread)[1] == known
    # One look alone is not enough; another village, no village or no picture say nothing.
    assert again(frame, blank)(unread)[1] == unread
    other = Loot(None, known.elixir + 1, known.dark_elixir)
    assert again(frame)(other)[1] == other
    assert again(frame, screen=Screen.BATTLE)(unread) == (None, unread)
    assert again(None)(unread) == (None, unread)
    assert again(frame, InputError("no"))(unread) == (None, unread)
    with pytest.raises(SessionLocked):
        again(frame, SessionLocked("locked"))(unread)


def choice(read: Loot, asked: list[Loot]) -> Choice:
    def look(loot):
        asked.append(loot)
        return ef.grass(), read

    use = OpponentConfig("use", good_first=0, rich_loot=0)
    never = lambda: pytest.fail("the second look has shown the village")  # noqa: E731
    return Choice(use, 1_000_000, never, lambda _frame: None, again=look)


def test_a_village_is_not_skipped_for_a_value_that_was_not_read():
    asked: list[Loot] = []
    unread = Loot(600_000, None, 5)
    decide = choice(Loot(600_000, 500_000, 5), asked)
    assert decide(unread) is True and asked == [unread]
    assert decide.last_resort(unread)
    poor = choice(Loot(600_000, 300_000, 5), asked)
    assert poor(unread) is False and not poor.last_resort(unread)


def test_a_village_whose_loot_is_known_is_not_looked_at_again():
    asked: list[Loot] = []
    assert choice(Loot(), asked)(Loot(600_000, 300_000, None)) is False
    assert asked == []


def test_the_second_look_is_there_without_the_judgement_too(config, monkeypatch):
    assert config.opponent.mode == "off"
    least = config.attack.min_loot
    asked = []

    def fake(*_args):
        return lambda loot: (asked.append(loot), (None, Loot(least, 0, 0)))[1]

    monkeypatch.setattr("cocbot.opponent.loot_again", fake)
    monkeypatch.setattr("cocbot.opponent.zoomed_out_view", lambda *_args: None)
    decide = choice_for(config, None, None, loot_layout=LAYOUT)(None)
    assert decide(Loot(None, 0, 0)) is True and len(asked) == 1
    assert decide(Loot(least, None, 0)) is True and decide(Loot(least - 1, 0, 0)) is False
    assert len(asked) == 1
