"""What the attack tapper can and cannot send: its guards, its areas, its budgets."""

from dataclasses import replace

import attack_rig
import battle_frames
import frames
import pytest
from attack_rig import army, shipped_attack_layout
from attack_tap_rig import (
    SCENES,
    SIZE,
    Fooled,
    Recorder,
    bar_of,
    enemy,
    real_bar_frame,
    real_tapper,
    tapper_for,
    with_state,
)
from fakes import FakeClock

from cocbot.attack_tap import BUDGETS, FREE_END_WAIT_S
from cocbot.battle_layout import BUTTON_SCREENS as RULE_SCREENS
from cocbot.battle_layout import RULES, DeployEdge, Diamond, contains
from cocbot.dimming import is_dimmed
from cocbot.errors import AttackError
from cocbot.geometry import Point
from cocbot.scout_layout import ENEMY_BUTTON_AREAS
from cocbot.state import Screen
from cocbot.troop_bar import CardState, SlotKind
from cocbot.vision import Classification

RULE = RULES[SIZE]


BATTLE_INPUTS = {
    "card": lambda t: t.card("pekka"),
    "ability": lambda t: t.ability("barbarian_king"),
    "deploy": lambda t: t.deploy("pekka", "sw", 1),
    "spell": lambda t: t.spell("rage_spell", 2),
    "zoom": lambda t: t.zoom(-6),
    "end_battle": lambda t: t.end_battle(),
}


def test_the_real_reader_names_every_card_and_each_is_tapped_in_its_upper_middle():
    device = Recorder(real_bar_frame())
    tapper = real_tapper(device)
    assert [slot.unit for slot in tapper.reference.slots] == [unit for unit, _ in frames.ARMY]
    for unit, x in frames.ARMY:
        assert tapper.card(unit).sent
        assert device.sent[-1] == ("tap", Point(x + 38, 668))
    # The green swap and release buttons start at about y 700.
    assert all(point.y < 690 for _, point in device.sent)


def test_a_troop_is_put_down_only_while_its_card_is_the_selected_one():
    device = Recorder(real_bar_frame())
    outcome = real_tapper(device).deploy("pekka", "sw", 1)
    assert not outcome.sent and outcome.why == "the card is not the one selected card"
    assert device.sent == []
    device = Recorder(real_bar_frame("pekka"))
    tapper = real_tapper(device)
    assert not tapper.deploy("archer", "sw", 1).sent
    assert not tapper.spell("pekka", 1).sent  # a troop is no spell
    assert tapper.deploy("pekka", "sw", 1).sent
    assert device.sent == [("tap", Point(271, 464))]
    assert tapper.committed


@pytest.mark.parametrize("share", [0.5, 0.6, 0.8])
@pytest.mark.parametrize("name", list(BATTLE_INPUTS))
def test_a_dimmed_frame_blocks_every_battle_input(name, share):
    # A classifier that still sees the screen in the dark (a template match that ignores
    # brightness did, in the battle played by hand): only the brightness tells.
    lit = enemy()
    frame = battle_frames.dimmed(lit, share)
    assert is_dimmed(lit) is False and is_dimmed(frame) is not False
    states = {"ability": ("barbarian_king", CardState.DEPLOYED), "spell": ("rage_spell",)}
    unit, *state = states.get(name, ("pekka",))
    bar = bar_of() if name in ("card", "zoom", "end_battle") else with_state(unit, *state)
    device = Recorder(frame)
    tapper = tapper_for(device, bar, classifier=Fooled(lit))
    assert not BATTLE_INPUTS[name](tapper).sent
    assert device.sent == [] and tapper.taps == []
    # The lit frame, to show that nothing else held the input back.
    device = Recorder(lit)
    assert BATTLE_INPUTS[name](tapper_for(device, bar, classifier=Fooled(lit))).sent


@pytest.mark.parametrize("name", list(BATTLE_INPUTS))
def test_a_frame_that_dims_between_the_two_looks_blocks_the_input(name):
    states = {"ability": ("barbarian_king", CardState.DEPLOYED), "end_battle": None}
    wanted = states.get(name, ("rage_spell" if name == "spell" else "pekka", CardState.SELECTED))
    bar = bar_of() if wanted is None or name in ("card", "zoom") else with_state(*wanted)
    lit = enemy()
    device = Recorder(lit, battle_frames.dimmed(lit))
    assert not BATTLE_INPUTS[name](tapper_for(device, bar)).sent
    assert device.sent == []
    # The same input on two lit frames is sent.
    device = Recorder(lit)
    assert BATTLE_INPUTS[name](tapper_for(device, bar)).sent
    assert len(device.sent) == 1


@pytest.mark.parametrize("name", list(BATTLE_INPUTS))
@pytest.mark.parametrize(
    "frame",
    [
        attack_rig._popup("e1", "surrender", 3, False),
        attack_rig._popup("e1", "battle", 3, True),
        battle_frames.result_frame(),
        battle_frames.chest_frame(),
        frames.village_frame(),
        frames.clouds_frame(),
        frames.texture(3),
    ],
)
def test_no_battle_input_on_another_screen(name, frame):
    device = Recorder(frame)
    assert not BATTLE_INPUTS[name](tapper_for(device, with_state("pekka", CardState.SELECTED))).sent
    assert device.sent == []


def test_a_card_the_two_reads_disagree_on_is_not_tapped():
    bars = [bar_of(), with_state("pekka", CardState.READY, 10)]
    device = Recorder(enemy())
    tapper = tapper_for(device, None)
    tapper._read_bar = lambda frame: bars.pop(0)
    assert not tapper.card("pekka").sent
    assert device.sent == []


def test_only_a_deployed_hero_has_an_ability_and_a_siege_card_is_never_tapped_again():
    for unit, state, sent in [
        ("barbarian_king", CardState.DEPLOYED, True),
        ("barbarian_king", CardState.READY, False),
        ("barbarian_king", CardState.SPENT, False),
        ("wall_wrecker", CardState.DEPLOYED, False),
        ("pekka", CardState.SELECTED, False),
    ]:
        device = Recorder(enemy("surrender"))
        tapper = tapper_for(device, with_state(unit, state))
        assert tapper.ability(unit).sent is sent
        assert len(device.sent) == int(sent)
        # Selecting is for untouched cards only: a deployed card is never "selected".
        device = Recorder(enemy("surrender"))
        assert not tapper_for(device, with_state(unit, state)).card(unit).sent or (
            state is CardState.READY
        )
        assert len(device.sent) == int(state is CardState.READY)


def test_an_empty_or_unknown_card_is_not_selected():
    device = Recorder(enemy())
    assert not tapper_for(device, with_state("pekka", CardState.EMPTY, 0)).card("pekka").sent
    assert not tapper_for(device, with_state("pekka", CardState.READY, 0)).card("pekka").sent
    assert not tapper_for(device, bar_of()).card("dragon").sent
    assert not tapper_for(device, None).card("pekka").sent
    assert device.sent == []


def test_unknown_targets_are_refused_before_anything_is_looked_at():
    device = Recorder(enemy())
    tapper = tapper_for(device, with_state("pekka", CardState.SELECTED))
    for call in (
        lambda: tapper.button("next"),
        lambda: tapper.button("end_battle"),
        lambda: tapper.deploy("pekka", "xx", 1),
        lambda: tapper.deploy("pekka", "sw", 0),
        lambda: tapper.deploy("pekka", "sw", 8),
        lambda: tapper.deploy("pekka", "sw", True),
        lambda: tapper.spell("rage_spell", 0),
        lambda: tapper.spell("rage_spell", 3),
        lambda: tapper.zoom(6),
        lambda: tapper.zoom(-3),
    ):
        with pytest.raises(AttackError):
            call()
    assert device.sent == []


@pytest.mark.parametrize("name", list(SCENES))
@pytest.mark.parametrize("scene", [*SCENES, "village", "enemy"])
def test_a_button_is_tapped_only_on_its_own_screen(name, scene):
    frame = SCENES.get(scene)
    if frame is None:
        frame = frames.village_frame() if scene == "village" else enemy()
    device = Recorder(frame)
    outcome = tapper_for(device, bar_of()).button(name)
    assert outcome.sent is (name == scene)
    if outcome.sent:
        button = shipped_attack_layout().battle.buttons[name]
        assert device.sent == [("tap", button.tap)]
        assert contains(RULE.buttons[name], button.tap)
    else:
        assert device.sent == []


def test_a_button_whose_screen_is_gone_at_the_second_look_is_not_tapped():
    device = Recorder(battle_frames.result_frame(), frames.clouds_frame())
    assert not tapper_for(device, None).button("go_home").sent
    assert device.sent == []


def test_the_close_button_of_a_news_popup_is_tapped_where_it_was_found():
    device = Recorder(frames.popup_frame())
    assert tapper_for(device, None).popup_close().sent
    assert device.sent == [("tap", frames.popup_tap_point())]
    device = Recorder(frames.village_frame())
    assert not tapper_for(device, None).popup_close().sent


def test_end_battle_is_free_only_while_nothing_is_out():
    clock = FakeClock()
    device = Recorder(enemy())
    tapper = tapper_for(device, with_state("pekka", CardState.SELECTED), clock)
    assert tapper.deploy("pekka", "sw", 1).sent
    # Right after a tap on the map the bar may not show the change yet.
    assert not tapper.end_battle().sent
    clock.advance(FREE_END_WAIT_S + 0.1)
    assert tapper.end_battle().sent  # the bar still reads untouched: the tap took nothing
    assert [kind for kind, _ in device.sent] == ["tap", "tap"]
    assert contains(ENEMY_BUTTON_AREAS[SIZE]["end_battle"], device.sent[-1][1])


@pytest.mark.parametrize(
    "bar",
    [
        with_state("pekka", CardState.SELECTED, 10),
        with_state("pekka", CardState.EMPTY, 0),
        with_state("barbarian_king", CardState.DEPLOYED),
        with_state("rage_spell", CardState.READY, 0),
        bar_of(army()[:-1]),
        None,
    ],
)
def test_end_battle_is_locked_once_the_bar_shows_a_change(bar):
    clock = FakeClock()
    device = Recorder(enemy("battle"))
    tapper = tapper_for(device, with_state("pekka", CardState.SELECTED), clock)
    assert tapper.deploy("pekka", "sw", 1).sent
    clock.advance(60)
    tapper._read_bar = lambda frame: bar
    outcome = tapper.end_battle()
    assert not outcome.sent and outcome.why == "a troop may be deployed: ending is not free"
    assert len(device.sent) == 1


def test_end_battle_is_never_tapped_on_the_surrender_button():
    device = Recorder(enemy("surrender"))
    assert not tapper_for(device, bar_of()).end_battle().sent
    assert device.sent == []


def test_the_budgets_of_a_run():
    clock = FakeClock()
    device = Recorder(enemy())
    tapper = tapper_for(device, bar_of(), clock)
    for _ in range(BUDGETS["zoom"]):
        clock.advance(1)
        assert tapper.zoom(-2).sent
    clock.advance(1)
    with pytest.raises(AttackError, match="budget"):
        tapper.zoom(-2)
    assert len(device.sent) == BUDGETS["zoom"] == 7
    for _ in range(BUDGETS["card"]):
        clock.advance(1)
        assert tapper.card("pekka").sent
    clock.advance(1)
    with pytest.raises(AttackError, match="budget"):
        tapper.card("pekka")
    assert len(device.sent) == BUDGETS["zoom"] + BUDGETS["card"]


def test_the_same_target_is_not_tapped_twice_at_once():
    clock = FakeClock()
    device = Recorder(enemy())
    tapper = tapper_for(device, bar_of(), clock)
    assert tapper.card("pekka").sent
    assert tapper.card("pekka").why == "too soon after the last tap on it"
    assert tapper.card("archer").sent
    clock.advance(0.3)
    assert tapper.card("pekka").sent
    assert len(device.sent) == 3


def test_kinds_and_states_the_model_uses_are_those_of_the_reader():
    assert {card.kind for card in army()} == set(SlotKind)


# --- the looks right before a tap --------------------------------------------------------


@pytest.mark.parametrize("lit_looks", [1, 2])
@pytest.mark.parametrize("name", list(BATTLE_INPUTS))
def test_only_the_brightness_stops_an_input_when_the_frame_dims_after_the_first_look(
    name, lit_looks
):
    # The slip of the battle played by hand: the reward popup opens after a look that was
    # fine, and what matches templates does not notice. One lit look: it is there at the
    # second look. Two: it opens while the troop bar of the second frame is being read.
    states = {"ability": ("barbarian_king", CardState.DEPLOYED), "spell": ("rage_spell",)}
    unit, *state = states.get(name, ("pekka",))
    bar = bar_of() if name in ("card", "zoom", "end_battle") else with_state(unit, *state)
    lit = enemy()
    device = Recorder(*[lit] * lit_looks, battle_frames.dimmed(lit))
    tapper = tapper_for(device, bar, classifier=Fooled(lit))
    outcome = BATTLE_INPUTS[name](tapper)
    assert not outcome.sent and outcome.why == "the screen changed before the tap"
    assert device.sent == [] and tapper.taps == []
    assert BATTLE_INPUTS[name](tapper_for(Recorder(lit), bar, classifier=Fooled(lit))).sent


def test_every_battle_input_follows_a_last_look_after_the_troop_bar_was_read():
    order: list[str] = []
    device = Recorder(enemy())
    shot = device.screenshot
    device.screenshot = lambda: order.append("look") or shot()
    bar = with_state("pekka", CardState.SELECTED)
    tapper = tapper_for(device, bar)
    tapper._read_bar = lambda frame: order.append("bar") or bar
    assert tapper.deploy("pekka", "sw", 1).sent
    assert order == ["look", "bar", "look", "bar", "look"]


def dialog_over(frame):
    """The inactivity dialog over ``frame``: the anchors outside it stay visible."""
    frame = frame.copy()
    frames.put(frame, frames.data("dialog_inactivity_de.png"), frames.DIALOG_AT)
    return frame


@pytest.mark.parametrize("name", ["chest", "chest_continue", "go_home"])
def test_a_dialog_that_opens_over_the_screen_of_a_button_stops_its_tap(name):
    scene = SCENES[name]
    covered = dialog_over(scene)
    classifier = attack_rig.quick_classifier()
    # The anchors of the screen are still there; the frame as a whole is the dialog.
    assert classifier.shows(covered, {RULE_SCREENS[name]})
    assert classifier.classify(covered).screen is Screen.DISCONNECTED
    device = Recorder(scene, covered)
    outcome = tapper_for(device, None).button(name)
    assert not outcome.sent and outcome.why == "the screen changed before the tap"
    assert device.sent == []


@pytest.mark.parametrize("lit_looks", [1, 2])
def test_a_dialog_that_opens_over_an_enemy_village_stops_a_battle_input(lit_looks):
    lit = enemy("surrender")
    covered = dialog_over(lit)
    assert attack_rig.quick_classifier().shows(covered, {Screen.BATTLE_ACTIVE})
    assert is_dimmed(covered) is False
    device = Recorder(*[lit] * lit_looks, covered)
    bar = with_state("pekka", CardState.SELECTED)
    assert not tapper_for(device, bar).deploy("pekka", "sw", 1).sent
    assert device.sent == []


# --- rules that had no test --------------------------------------------------------------


def test_end_battle_is_withheld_when_the_second_read_of_the_bar_shows_a_change():
    clock = FakeClock()
    device = Recorder(enemy("battle"))
    tapper = tapper_for(device, with_state("pekka", CardState.SELECTED), clock)
    assert tapper.deploy("pekka", "sw", 1).sent
    clock.advance(60)
    bars = [bar_of(), with_state("pekka", CardState.READY, 10)]
    tapper._read_bar = lambda frame: bars.pop(0)
    outcome = tapper.end_battle()
    assert not outcome.sent and outcome.why == "the screen changed before the tap"
    assert len(device.sent) == 1 and bars == []


def test_the_wheel_is_not_turned_once_a_tap_went_to_the_map():
    clock = FakeClock()
    device = Recorder(enemy())
    tapper = tapper_for(device, with_state("pekka", CardState.SELECTED), clock)
    assert tapper.zoom(-2).sent
    assert tapper.deploy("pekka", "sw", 1).sent
    clock.advance(60)
    tapper._read_bar = lambda frame: bar_of()  # the bar reads untouched: no matter
    outcome = tapper.zoom(-6)
    assert not outcome.sent
    assert outcome.why == "no lit enemy village before the first deployment"
    assert [kind for kind, _ in device.sent] == ["wheel-2", "tap"]


def test_a_dropped_spell_locks_the_free_end_like_a_troop():
    clock = FakeClock()
    device = Recorder(enemy())
    tapper = tapper_for(device, with_state("rage_spell", CardState.SELECTED), clock)
    assert not tapper.committed
    assert tapper.spell("rage_spell", 1).sent and tapper.committed
    outcome = tapper.end_battle()
    assert not outcome.sent and outcome.why == "a troop may be deployed: ending is not free"
    clock.advance(60)
    tapper._read_bar = lambda frame: with_state("rage_spell", CardState.EMPTY, 0)
    assert not tapper.end_battle().sent
    assert device.sent == [("tap", Point(600, 335))]


def test_nothing_is_put_down_while_two_cards_read_as_selected():
    cards = army()
    for card in cards:
        if card.unit in ("pekka", "archer"):
            card.state = CardState.SELECTED
    device = Recorder(enemy())
    tapper = tapper_for(device, bar_of(cards))
    for unit in ("pekka", "archer"):
        outcome = tapper.deploy(unit, "sw", 1)
        assert not outcome.sent and outcome.why == "the card is not the one selected card"
    assert device.sent == []


def test_a_close_button_found_outside_its_area_is_not_tapped():
    class Says:
        has_definitions = True

        def __init__(self, tap):
            self._tap = tap

        def classify(self, frame):
            return Classification(Screen.POPUP, 1.0, (), self._tap)

        def shows(self, frame, screens):
            return Screen.POPUP in screens

    for tap in (Point(300, 500), Point(72, 678), Point(1160, 150), Point(640, 360)):
        device = Recorder(frames.popup_frame())
        with pytest.raises(AttackError, match="outside the area of a close button"):
            tapper_for(device, None, classifier=Says(tap)).popup_close()
        assert device.sent == []
    device = Recorder(frames.popup_frame())
    assert tapper_for(device, None, classifier=Says(Point(1009, 126))).popup_close().sent


@pytest.mark.parametrize(("inset", "y"), [(38, 689), (38, 700), (38, 724), (19, 668), (58, 668)])
def test_a_forged_card_tap_below_or_beside_the_upper_middle_sends_nothing(inset, y):
    # The green swap and release buttons of a card start at about y 700; the tap stays
    # in columns 20..57 of the card and rows 655..688 of the frame.
    layout = shipped_attack_layout()
    forged = replace(layout, battle=replace(layout.battle, card_inset=inset, card_y=y))
    device = Recorder(enemy())
    with pytest.raises(AttackError, match="upper middle"):
        tapper_for(device, bar_of(), layout=forged).card("pekka")
    assert device.sent == []
    edge = replace(layout, battle=replace(layout.battle, card_inset=57, card_y=688))
    assert tapper_for(device, bar_of(), layout=edge).card("pekka").sent
    assert device.sent == [("tap", Point(203 + 57, 688))]


@pytest.mark.parametrize(
    "point", [Point(600, 598), Point(540, 600), Point(480, 590), Point(600, 40), Point(580, 60)]
)
def test_a_forged_spell_point_on_the_hud_of_a_battle_sends_nothing(point):
    # The equipment icons above the hero cards (x 392..632, y 578..614), the boost pills
    # left of them and the battle clock at the top, in numbers of the frames.
    layout = shipped_attack_layout()
    forged = replace(layout, battle=replace(layout.battle, spells=(point,), hud=()))
    device = Recorder(enemy("surrender"))
    tapper = tapper_for(device, with_state("rage_spell", CardState.SELECTED), layout=forged)
    with pytest.raises(AttackError, match="HUD area"):
        tapper.spell("rage_spell", 1)
    assert device.sent == [] and not tapper.committed


def test_a_forged_small_map_does_not_bring_a_deploy_point_into_the_base():
    layout = shipped_attack_layout()
    small = Diamond(Point(330, 355), Point(870, 355), Point(600, 170))
    deploy = {**layout.battle.deploy, "sw": DeployEdge("sw", (Point(480, 440),), True)}
    forged = replace(layout, battle=replace(layout.battle, map=small, deploy=deploy))
    device = Recorder(enemy())
    tapper = tapper_for(device, with_state("pekka", CardState.SELECTED), layout=forged)
    with pytest.raises(AttackError, match="too far inside the map"):
        tapper.deploy("pekka", "sw", 1)
    assert device.sent == [] and not tapper.committed
