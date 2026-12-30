"""No layout and no frame moves an input of the attack tapper out of the areas of the code."""

import contextlib
import random
from dataclasses import replace

import pytest
from attack_rig import army, shipped_attack_layout
from attack_tap_rig import (
    FRAMES,
    SIZE,
    SPEED_CENTER,
    Recorder,
    banner_bar,
    every_input,
    siege_frame,
    tapper_for,
    with_state,
)
from fakes import FakeClock

from cocbot.attack_layout import (
    CARD_ZONES,
    POPUP_CLOSE_AREAS,
    RATE_NEVER_AREAS,
    TRY_AGAIN_AREAS,
    ZOOM_POINTS,
)
from cocbot.attack_tap import BUDGETS
from cocbot.battle_layout import RULES, Button, DeployEdge, contains
from cocbot.errors import AttackError
from cocbot.geometry import Point, Region
from cocbot.scout_layout import ENEMY_BUTTON_AREAS
from cocbot.troop_bar import CardState, TroopBar

RULE = RULES[SIZE]


def allowed(kind: str, target: str, point: Point, bar: TroopBar) -> bool:
    """The areas of the code, written down once more, independently of the tapper."""
    in_hud = any(contains(region, point) for region in RULE.hud)
    if kind in ("card", "ability"):
        zone = CARD_ZONES[SIZE]
        return contains(RULE.troop_bar, point) and any(
            slot.rect.x + zone.left <= point.x <= slot.rect.x + zone.right
            and zone.top <= point.y <= zone.bottom
            for slot in bar.slots
        )
    if kind == "zoom":
        return point == ZOOM_POINTS[SIZE]
    if kind in ("deploy", "spell"):
        distance = RULE.map.distance(point)
        if in_hud or distance > 1:
            return False
        if kind == "spell":
            return True
        south, east = point.y > RULE.map.center.y, point.x > RULE.map.center.x
        # 1.5 to 2.5 tiles outside the 44 x 44 tiles buildings stand on (corners 435
        # pixels left and right of the middle, 326 above and below it).
        tiles = (abs(point.x - 600) / 435 + abs(point.y - 355) / 326 - 1) * 22
        return (
            distance >= 0.75
            and 1.5 <= tiles <= 2.5
            and target[:2] == ("s" if south else "n") + ("e" if east else "w")
        )
    if kind == "end_battle":
        return contains(ENEMY_BUTTON_AREAS[SIZE]["end_battle"], point)
    if kind == "popup_close":
        return contains(POPUP_CLOSE_AREAS[SIZE], point)
    if kind == "rate_never":
        return contains(RATE_NEVER_AREAS[SIZE], point)
    if kind == "try_again":
        return contains(TRY_AGAIN_AREAS[SIZE], point)
    if kind == "reward":
        # The cards of the popup during a battle, nothing around them.
        return contains(Region(240, 230, 745, 330), point)
    if kind == "speed":
        # Only the centre of the button where the game draws it.
        return contains(RULE.speed, point) and point == SPEED_CENTER
    if kind == "siege_swap":
        # The green button at the lower right of the siege card.
        return any(
            slot.unit == target and contains(Region(slot.rect.x + 32, 711, 43, 26), point)
            for slot in bar.slots
        )
    if kind == "siege_pick":
        if target == "outside":
            # On the own counters, where no map and no button is.
            return point == Point(1080, 35) and contains(RULE.hud[1], point)
        # The cards of the window "Change Troops", over the siege card.
        return contains(Region(100, 500, 1000, 100), point)
    return contains(RULE.buttons[kind], point)


def forged_layout(rng: random.Random):
    """The shipped layout with every point replaced by a random pixel of the frame."""

    def anywhere() -> Point:
        return Point(rng.randrange(SIZE.width), rng.randrange(SIZE.height))

    layout = shipped_attack_layout()
    battle = layout.battle
    deploy = {
        edge: DeployEdge(edge, tuple(anywhere() for _ in side.points), side.verified)
        for edge, side in battle.deploy.items()
    }
    buttons = {
        name: Button(name, button.screen, anywhere(), Region(0, 0, SIZE.width, SIZE.height))
        for name, button in battle.buttons.items()
    }
    forged = replace(
        battle,
        deploy=deploy,
        spells=tuple(anywhere() for _ in battle.spells),
        hud=(),
        card_inset=rng.randrange(-200, 200),
        card_y=rng.randrange(SIZE.height),
        buttons=buttons,
        speed=replace(
            battle.speed, region=Region(rng.randrange(1100), rng.randrange(650), 100, 100)
        ),
    )
    end_battle = replace(
        layout.end_battle, tap=anywhere(), rect=Region(0, 0, SIZE.width, SIZE.height)
    )
    return replace(layout, battle=forged, end_battle=end_battle, scout_forbidden=())


@pytest.mark.parametrize("seed", range(40))
def test_no_forged_layout_and_no_frame_moves_a_tap_out_of_its_area(seed):
    rng = random.Random(seed)
    layout = forged_layout(rng) if seed % 4 else shipped_attack_layout()
    sent = 0
    for _ in range(12):
        unit = rng.choice([card.unit for card in army()])
        state = rng.choice(list(CardState))
        bar = with_state(unit, state)
        device = Recorder(rng.choice(FRAMES))
        clock = FakeClock()
        tapper = tapper_for(device, bar, clock, layout)
        calls = every_input(tapper, unit, rng)
        rng.shuffle(calls)
        for call in calls:
            clock.advance(5)
            with contextlib.suppress(AttackError):
                call()
        assert len(device.sent) == len(tapper.taps)
        for record in tapper.taps:
            assert allowed(record.kind, record.target, record.point, bar), record
        sent += len(tapper.taps)
    if seed % 4 == 0:
        assert sent > 0


def test_the_shipped_layout_sends_every_kind_of_input_somewhere():
    # The property test above would pass with a tapper that never sends anything.
    kinds = set()
    for frame in FRAMES:
        for unit, state in [
            ("pekka", CardState.SELECTED),
            ("rage_spell", CardState.SELECTED),
            ("barbarian_king", CardState.DEPLOYED),
            ("pekka", CardState.READY),
        ]:
            clock = FakeClock()
            tapper = tapper_for(Recorder(frame), with_state(unit, state), clock)
            for call in every_input(tapper, unit):
                clock.advance(5)
                call()
            kinds |= {record.kind for record in tapper.taps}
    tapper = tapper_for(Recorder(siege_frame(False)), banner_bar())
    tapper.reference = banner_bar()
    assert tapper.siege_swap().sent
    assert allowed("siege_swap", "clan_banner", tapper.taps[-1].point, banner_bar())
    kinds.add("siege_swap")
    assert kinds == set(BUDGETS)
