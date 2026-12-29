"""The confirm dialog after "Use", on the crops of the live frames of 21.12.: the Builder
Potion's "Speed Up Builders?" (13:13) and the Power Potion's "Boost Troops and Spells?"
(16:12), each twice, and each potion's slot after its confirm."""

import cv2
import numpy as np
import pytest
from items_game import FakeItemsGame, crop, frame_of, is_village

from cocbot.geometry import Point
from cocbot.items_confirm import (
    confirm_button,
    confirm_shown,
    confirm_titles,
    gem_on_button,
    use_seen,
)
from cocbot.items_flow import ItemsFlow, ItemsStatus
from cocbot.items_layout import CONFIRM_POINT, CONFIRM_X_POINT, USE_POINT
from cocbot.items_tap import ItemsError, check_point
from cocbot.vision import TEMPLATES_DIR

SLOT = Point(455, 290)
POWER_SLOT = Point(155, 290)
# The confirm crop's top-left in the frame; the button and its icon inside the crop.
AT = Point(330, 212)
ICON = (420 - AT.y, 642 - AT.x)
BODY = (409 - AT.y, 507 - AT.y, 492 - AT.x, 703 - AT.x)


def speedup(name="confirm_builder_potion"):
    return frame_of("speedup", speedup=crop(name))


def with_gem(name: str, x: int) -> np.ndarray:
    """The live confirm crop with a real gem template pasted on its button."""
    image = crop("confirm_builder_potion").copy()
    gem = cv2.imread(str(TEMPLATES_DIR / name))
    h, w = gem.shape[:2]
    image[ICON[0] + 20 : ICON[0] + 20 + h, x - AT.x : x - AT.x + w] = gem
    return image


def green_button() -> np.ndarray:
    """The live confirm crop with its button turned from blue to green."""
    image = crop("confirm_builder_potion").copy()
    y0, y1, x0, x1 = BODY
    hsv = cv2.cvtColor(np.ascontiguousarray(image[y0:y1, x0:x1]), cv2.COLOR_BGR2HSV)
    hsv[..., 0] = (hsv[..., 0].astype(int) - 50) % 180
    image[y0:y1, x0:x1] = cv2.cvtColor(hsv, cv2.COLOR_HSV2BGR)
    return image


# --- vision ------------------------------------------------------------------------------
@pytest.mark.parametrize("name", ["confirm_builder_potion", "confirm_builder_potion_2"])
def test_the_live_confirm_dialog_and_its_button_are_recognised(name):
    frame = speedup(name)
    assert confirm_shown(frame)
    assert confirm_button(frame, "builder_potion") == CONFIRM_POINT
    assert gem_on_button(frame) < 0.3


def test_no_confirm_on_the_backpack_or_an_item_dialog():
    for state in ("bag", "used", "dialog:builder_potion", "confirm", "village"):
        assert not confirm_shown(frame_of(state)), state


def test_another_items_button_is_not_accepted_without_its_own_icon():
    assert confirm_button(speedup(), "power_potion") is None
    assert confirm_button(speedup(), "research_potion") is None


@pytest.mark.parametrize("name", ["confirm_power_potion", "confirm_power_potion_2"])
def test_the_live_power_potion_confirm_is_recognised(name):
    frame = speedup(name)
    assert confirm_shown(frame)
    assert confirm_titles(frame) == ["power_potion"]
    assert confirm_button(frame, "power_potion") == CONFIRM_POINT
    assert gem_on_button(frame) < 0.3
    # Not the builder's: its title and its icon are the Power Potion's.
    assert confirm_button(frame, "builder_potion") is None
    assert confirm_titles(speedup()) == ["builder_potion"]


def test_the_live_hero_potion_confirm_is_recognised():
    frame = speedup("confirm_hero_potion")
    assert confirm_titles(frame) == ["hero_potion"]
    assert confirm_button(frame, "hero_potion") == CONFIRM_POINT
    assert gem_on_button(frame) < 0.3
    assert confirm_button(frame, "power_potion") is None


def mixed(title_of: str, button_of: str) -> np.ndarray:
    """One live confirm crop with the title band of one and the button of another."""
    image = crop(f"confirm_{title_of}").copy()
    y0, y1, x0, x1 = BODY
    image[y0:y1, x0:x1] = crop(f"confirm_{button_of}")[y0:y1, x0:x1]
    return image


@pytest.mark.parametrize(
    ("title_of", "button_of"),
    [
        ("builder_potion", "power_potion"),
        ("power_potion", "builder_potion"),
        ("hero_potion", "power_potion"),
        ("power_potion", "hero_potion"),
    ],
)
def test_one_items_title_with_another_items_icon_is_refused(title_of, button_of):
    frame = frame_of("speedup", speedup=mixed(title_of, button_of))
    assert confirm_titles(frame) == [title_of]
    # The title fits the item, but the icon on the button is the other one's.
    assert confirm_button(frame, title_of) is None
    # The icon fits the other item, but the title is not its own.
    assert confirm_button(frame, button_of) is None


@pytest.mark.parametrize("gem", ["village/gem.png", "upgrade/gem_button.png"])
@pytest.mark.parametrize("x", [560, 655])
def test_a_gem_on_the_button_is_refused(gem, x):
    frame = frame_of("speedup", speedup=with_gem(gem, x))
    assert confirm_shown(frame)
    assert gem_on_button(frame) >= 0.7
    assert confirm_button(frame, "builder_potion") is None


def test_a_green_button_is_refused():
    frame = frame_of("speedup", speedup=green_button())
    assert confirm_shown(frame)
    assert confirm_button(frame, "builder_potion") is None


def test_the_backpack_after_the_confirm_shows_the_use():
    before, after = frame_of("bag"), frame_of("used")
    assert use_seen(before, after, SLOT)
    assert not use_seen(before, before, SLOT)
    # A timer that was already running before is no sign of this use.
    assert not use_seen(after, after, SLOT)
    # Another slot did not change.
    assert not use_seen(before, after, Point(155, 290))


def test_the_backpack_after_the_power_potion_confirm_shows_the_use():
    # Live: 5/5 without a timer, then 4/5 and a green "59m 53s" under its slot.
    before, after = frame_of("bag"), frame_of("used:power_potion")
    assert use_seen(before, after, POWER_SLOT)
    assert not use_seen(before, before, POWER_SLOT)
    assert not use_seen(after, after, POWER_SLOT)
    assert not use_seen(before, after, SLOT)


def test_the_confirm_taps_lie_in_their_bands_only():
    assert check_point("confirm_use", CONFIRM_POINT) == CONFIRM_POINT
    assert check_point("confirm_x", CONFIRM_X_POINT) == CONFIRM_X_POINT
    with pytest.raises(ItemsError):
        check_point("confirm_use", USE_POINT)
    with pytest.raises(ItemsError):
        check_point("confirm_use", CONFIRM_X_POINT)


# --- the flow ----------------------------------------------------------------------------
class Clock:
    def __init__(self):
        self.now = 0.0

    def sleep(self, seconds):
        self.now += seconds

    def __call__(self):
        return self.now


def run(game, item="builder_potion", dumps=None, dry_run=False):
    clock = Clock()
    flow = ItemsFlow(
        game,
        is_village,
        dry_run=dry_run,
        dump=lambda frame, label: (dumps if dumps is not None else []).append(label),
        sleep=clock.sleep,
        clock=clock,
    )
    return flow.use_item(item)


def test_the_confirm_is_tapped_once_and_the_use_verified():
    game = FakeItemsGame(after_use="speedup")
    result = run(game)
    assert result.status is ItemsStatus.USED
    assert result.reason == "used (confirmed)"
    assert result.taps == ["bag_open", "item_slot", "item_use", "confirm_use", "bag_x"]
    assert game.taps.count(CONFIRM_POINT) == 1
    assert game.state == "village"


def test_dry_run_never_reaches_use_or_the_confirm():
    game = FakeItemsGame(after_use="speedup")
    result = run(game, dry_run=True)
    assert result.status is ItemsStatus.DRY_RUN
    assert "item_use" not in result.taps and "confirm_use" not in result.taps


@pytest.mark.parametrize("image", ["gem", "green"])
def test_an_unclear_confirm_is_closed_by_its_x(image):
    shown = with_gem("upgrade/gem_button.png", 655) if image == "gem" else green_button()
    game = FakeItemsGame(after_use="speedup", speedup=shown)
    dumps = []
    result = run(game, dumps=dumps)
    assert result.status is ItemsStatus.UNKNOWN
    assert "confirm_use" not in result.taps
    assert result.taps == ["bag_open", "item_slot", "item_use", "confirm_x", "bag_x"]
    assert CONFIRM_POINT not in game.taps
    assert dumps == ["items_confirm_unclear"]
    assert game.state == "village"


def test_the_confirm_of_an_item_without_its_button_icon_is_closed():
    # The fake game shows the builder's confirm after the Power Potion's Use: its button
    # icon is not the Power Potion's.
    game = FakeItemsGame(after_use="speedup")
    result = run(game, item="power_potion")
    assert result.status is ItemsStatus.UNKNOWN
    assert "confirm_use" not in result.taps and "confirm_x" in result.taps


def test_the_power_potion_confirm_is_tapped_once_and_the_use_verified():
    game = FakeItemsGame(
        after_use="speedup",
        speedup=crop("confirm_power_potion"),
        after_confirm="used:power_potion",
    )
    result = run(game, item="power_potion")
    assert result.status is ItemsStatus.USED
    assert result.reason == "used (confirmed)"
    assert result.taps == ["bag_open", "item_slot", "item_use", "confirm_use", "bag_x"]
    assert game.taps.count(CONFIRM_POINT) == 1
    assert game.state == "village"


def test_the_power_potion_confirm_after_the_builders_use_is_closed():
    # The Builder Potion's Use followed by the Power Potion's dialog: a wrong title.
    game = FakeItemsGame(after_use="speedup", speedup=crop("confirm_power_potion"))
    dumps = []
    result = run(game, dumps=dumps)
    assert result.status is ItemsStatus.UNKNOWN
    assert "confirm_use" not in result.taps and "confirm_x" in result.taps
    assert CONFIRM_POINT not in game.taps
    assert dumps == ["items_confirm_unclear"]


def test_a_confirm_without_a_sign_of_use_is_unknown():
    game = FakeItemsGame(after_use="speedup", after_confirm="bag")
    dumps = []
    result = run(game, dumps=dumps)
    assert result.status is ItemsStatus.UNKNOWN
    assert "no new timer" in result.reason
    assert result.taps == ["bag_open", "item_slot", "item_use", "confirm_use", "bag_x"]
    assert dumps == ["items_unverified"]


def test_a_confirm_that_does_not_go_away_is_dumped_without_a_second_tap():
    game = FakeItemsGame(after_use="speedup", after_confirm="speedup")
    dumps = []
    result = run(game, dumps=dumps)
    assert result.status is ItemsStatus.UNKNOWN
    assert result.taps == ["bag_open", "item_slot", "item_use", "confirm_use"]
    assert dumps == ["items_unknown"]
