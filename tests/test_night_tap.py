import pytest
from frames import SIZE
from night_game import NightGame

from cocbot.geometry import Point, Region
from cocbot.handlers import DryRunDevice
from cocbot.night_tap import (
    BATTLE_FORBIDDEN,
    HUD_FORBIDDEN,
    KINDS,
    SWIPES,
    WHEEL_BUDGET,
    DryStop,
    NightError,
    NightTapper,
    allowed,
    check_point,
)

# Places on the screen that must be out of reach of every kind that could be used while the
# HUD of the night village is shown.
FORBIDDEN_POINTS = {
    "shop": Point(1143, 375),
    "gem plus": Point(1024, 119),
    "gem counter": Point(1100, 119),
    "chat": Point(60, 375),
    "profile": Point(100, 40),
    "trophies": Point(110, 160),
    "event bar": Point(400, 705),
    # Live 24.12.: the button of the season pass, where the boat of the home village lies.
    "pass button": Point(238, 645),
    "box": Point(925, 705),
    "bag": Point(1013, 705),
    "gold counter": Point(1100, 33),
}
ON_HUD = [
    "boat_home",
    "boat_back",
    "bubble",
    "cart",
    "clock",
    "free_boost",
    "build",
    "battle",
]


@pytest.mark.parametrize("kind", ON_HUD)
@pytest.mark.parametrize("place", sorted(FORBIDDEN_POINTS))
def test_no_tap_on_the_hud_reaches_what_is_forbidden(kind, place):
    assert not allowed(kind, FORBIDDEN_POINTS[place])
    assert KINDS[kind].forbidden is HUD_FORBIDDEN


@pytest.mark.parametrize(
    ("kind", "point"),
    [
        ("free_boost", Point(600, 603)),  # the hammer
        ("free_boost", Point(813, 603)),  # the potion
        ("free_boost", Point(493, 603)),  # Upgrade
        ("cart_collect", Point(925, 165)),  # Replay
        ("find_now", Point(229, 581)),  # the other button of the Start Attack window
        ("edit_army", Point(229, 581)),
        ("ground", Point(75, 562)),  # Surrender / End Battle
        ("ground", Point(1130, 520)),
        ("row", Point(1176, 200)),
        ("buy", Point(604, 500)),
        ("bubble", Point(100, 200)),
        ("x_dialog", Point(976, 160)),
        ("buy_troop", Point(949, 180)),  # "Finish Upgrade" for gems
        ("buy_troop", Point(525, 640)),  # another troop of "Upgrade Units"
        ("x_troop", Point(198, 53)),  # the arrow back
        ("shop", Point(600, 300)),
    ],
)
def test_a_point_outside_its_band_is_refused(kind, point):
    with pytest.raises(NightError):
        check_point(kind, point)


def test_only_the_green_buttons_of_the_two_windows_pay():
    assert [kind for kind, rule in KINDS.items() if rule.spends] == ["buy", "buy_troop"]
    assert BATTLE_FORBIDDEN is KINDS["ground"].forbidden


def test_every_band_and_swipe_lies_on_the_screen():
    screen = Region(0, 0, SIZE.width, SIZE.height)
    for rule in KINDS.values():
        rule.band.require_inside(SIZE)
    for start, end, _ in SWIPES.values():
        assert start.x < screen.w and end.y < screen.h
        assert not any(
            r.x <= p.x < r.x + r.w and r.y <= p.y < r.y + r.h
            for p in (start, end)
            for r in HUD_FORBIDDEN.values()
        )


def test_the_budget_ends_a_kind():
    game = NightGame(on_tap=lambda game, point: True)
    tapper = NightTapper(game, game.clock.sleep)
    for _ in range(KINDS["boat_home"].budget):
        tapper.tap("boat_home", Point(283, 591))
    with pytest.raises(NightError, match="budget"):
        tapper.tap("boat_home", Point(283, 591))
    assert len(game.taps) == KINDS["boat_home"].budget
    for _ in range(WHEEL_BUDGET):
        tapper.wheel(-6)
    with pytest.raises(NightError, match="budget"):
        tapper.wheel(-6)
    with pytest.raises(NightError):
        tapper.wheel(0)


def test_both_ways_to_pay_share_one_budget():
    game = NightGame(on_tap=lambda game, point: True)
    tapper = NightTapper(game, game.clock.sleep)
    for _ in range(4):
        tapper.tap("buy", Point(604, 610))
        tapper.tap("buy_troop", Point(932, 652))
    tapper.tap("buy_troop", Point(932, 652))
    assert tapper.left("buy") == tapper.left("buy_troop") == 0
    with pytest.raises(NightError, match="budget"):
        tapper.tap("buy", Point(604, 610))


def test_a_dry_device_ends_with_the_first_input():
    game = NightGame()
    tapper = NightTapper(DryRunDevice(game), game.clock.sleep)
    with pytest.raises(DryStop):
        tapper.tap("boat_home", Point(283, 591))
    assert game.actions == []
