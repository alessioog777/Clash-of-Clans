"""The second live battle with the dragon army (2026-12-21, captures/en/dragon2).

Every spell was cast, but the Balloon step put one Balloon on the map and ended:
"attack_no_effect tap=deploy_balloon_sw3", then "attack_step_ended unit=balloon
why=not_readable", and seven Balloons stayed in the bar. The Balloon card stays selected
after a deploy, and the count "x7" of the selected card was not read (see
``troop_cards._read_selected``). The siege card of that battle was a Stone Slammer: the clan
castle was empty, so there was no Wall Wrecker.

tests/data/troop_bar/live: the whole bar at the start of that battle (dragons_slammer_bar.png)
and with the Balloons selected at "x7" (balloon_selected_x7_bar.png), both the frame from
x 100, y 630; the Stone Slammer card alone (stone_slammer.png, from x 391, y 641).
"""

import logging
from dataclasses import replace

import frames
import pytest
from attack_rig import KINDS, AttackSim, Card, quick_classifier, shipped_attack_layout

from cocbot.attack import Attack, AttackStatus
from cocbot.geometry import Point, Region
from cocbot.troop_bar import CardState, SlotKind, read_troop_bar
from cocbot.troop_cards import unit_of
from cocbot.vision import match_in_region

T, P, S, H = SlotKind.TROOP, SlotKind.SPELL, SlotKind.SIEGE, SlotKind.HERO
READY, SELECTED, EMPTY = CardState.READY, CardState.SELECTED, CardState.EMPTY
DEPLOYED = CardState.DEPLOYED
BAR_AT = Point(100, 630)
SLAMMER = "troop_bar/live/stone_slammer.png"
# The dragon army of that battle: the Stone Slammer in the place of the Wall Wrecker.
SLAMMER_ARMY = tuple(
    ("stone_slammer" if unit == "wall_wrecker" else unit, x) for unit, x in frames.DRAGON_ARMY
)
KINDS_WITH_SLAMMER = {**KINDS, "stone_slammer": (S, None)}


@pytest.fixture(scope="module")
def layout():
    return frames.shipped_troop_bar_layout()


def live_bar(name: str):
    frame = frames.enemy_frame(2, battle=True)
    frames.put(frame, frames.data(f"troop_bar/live/{name}.png"), BAR_AT)
    return frame


def facts(bar) -> list[tuple]:
    assert bar is not None and bar.clean
    return [(s.kind, s.unit, s.count, s.state, s.rect.x) for s in bar.slots]


# --- the reader on the real bars ---------------------------------------------------------


def test_the_bar_of_the_battle_is_read_with_the_stone_slammer(layout):
    bar = read_troop_bar(live_bar("dragons_slammer_bar"), layout)
    assert facts(bar) == [
        (T, "balloon", 8, READY, 123),
        (T, "dragon", 11, READY, 207),
        (T, "baby_dragon", 2, READY, 291),
        (S, "stone_slammer", None, READY, 391),
        (H, "barbarian_king", None, READY, 479),
        (H, "minion_prince", None, READY, 562),
        (H, "grand_warden", None, READY, 647),
        (P, "lightning_spell", 6, READY, 741),
        (P, "rage_spell", 1, READY, 824),
        (P, "earthquake_spell", 3, READY, 908),
    ]
    assert bar.complete


def test_the_selected_balloons_at_x7_are_read_as_seven(layout):
    bar = read_troop_bar(live_bar("balloon_selected_x7_bar"), layout)
    assert facts(bar)[:4] == [
        (T, "balloon", 7, SELECTED, 124),
        (T, "dragon", 0, EMPTY, 207),
        (T, "baby_dragon", 0, EMPTY, 291),
        (S, "stone_slammer", None, READY, 391),
    ]
    assert bar.slot("balloon").selected
    assert bar.complete


@pytest.mark.parametrize("x", [123, 391, 650])
def test_the_stone_slammer_card_is_named_anywhere_in_the_bar(layout, x):
    frame = frames.bar_frame(4, [(frames.data(SLAMMER), x)])
    bar = read_troop_bar(frame, layout)
    assert facts(bar) == [(S, "stone_slammer", None, READY, x)]


@pytest.mark.parametrize(("unit", "x"), frames.ARMY)
def test_the_stone_slammer_matches_no_card_of_the_pekka_army(layout, unit, x):
    # The dragon army is checked against every picture in test_troop_bar_dragons.
    frame = frames.bar_frame(1)
    icon = next(icon for icon in layout.icons if icon.unit == "stone_slammer")
    height, width = icon.template.image.shape[:2]
    slack = layout.icon_slack
    region = Region(
        x + icon.offset.x - slack,
        frames.CARD_TOP + icon.offset.y - slack,
        width + 2 * slack,
        height + 2 * slack,
    )
    assert match_in_region(frame, icon.template, region).score < layout.min_icon_score - 0.2
    found = unit_of(frame, Point(x, frames.CARD_TOP), layout)
    assert found is not None and found[0].unit == unit


# --- a whole attack: the Balloon card stays selected ---------------------------------------


def _real_count(name: str) -> int | None:
    layout = frames.shipped_troop_bar_layout()
    frame = frames.put_state_card(frames.enemy_frame(3, battle=True), name, 400)
    (slot,) = read_troop_bar(frame, layout).slots
    assert slot.state is SELECTED and slot.unit == "balloon"
    return slot.count


class SelectedBalloonSim(AttackSim):
    """The dragon army with the Stone Slammer. The Balloon card stays selected after each
    deploy (the model does that for every card); while it is selected at "x8" or "x7" its
    count is what the real reader reads on the real crop of the battle. ``old``: the
    reader before the fix, which read a selected Balloon card at "x7" or less as nothing."""

    def __init__(self, clock, old: bool = False):
        super().__init__(clock)
        self.cards = [Card(unit, x, *KINDS_WITH_SLAMMER[unit]) for unit, x in SLAMMER_ARMY]
        self.real = {8: _real_count("balloon_selected"), 7: _real_count("balloon_selected_x7")}
        self.old = old
        self.selected_reads: list[int | None] = []

    def _arrive(self) -> None:
        self.cards = [Card(c.unit, c.x, c.kind, KINDS_WITH_SLAMMER[c.unit][1]) for c in self.cards]
        self._zoom, self._moved_at, self._bounced_at = 0, None, None
        self._bars.append(self._bar_now())
        self._shown = [(self._clock.now, len(self._bars) - 1)]

    def read_bar(self, frame):
        bar = super().read_bar(frame)
        if bar is None:
            return bar
        slots = []
        for slot in bar.slots:
            if slot.unit == "balloon" and slot.state is SELECTED:
                count = self.real.get(slot.count, slot.count)
                if self.old and slot.count is not None and slot.count <= 7:
                    count = None
                slot = replace(slot, count=count)
                self.selected_reads.append(count)
            slots.append(slot)
        return replace(bar, slots=tuple(slots))


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def attack(config, sim, clock):
    return Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    ).run(0, lambda _loot: True)


def messages(logs, event: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={event}" in r.getMessage()]


def test_all_eight_balloons_go_while_the_card_stays_selected(config, clock, logs):
    sim = SelectedBalloonSim(clock)
    assert sim.real == {8: 8, 7: 7}
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == [] and result.report.wasted == []
    assert result.report.deployed == {
        "dragon": 11,
        "baby_dragon": 2,
        "barbarian_king": 1,
        "grand_warden": 1,
        "minion_prince": 1,
        "stone_slammer": 1,
        "balloon": 8,
        "rage_spell": 1,
        "earthquake_spell": 3,
        "lightning_spell": 6,
    }
    assert sim.card("balloon").state is EMPTY and sim.card("balloon").count == 0
    assert sim.card("stone_slammer").state is DEPLOYED
    # The selected card was read at "x7" from the real crop, and the step went on.
    assert 7 in sim.selected_reads
    assert not any("unit=balloon" in m for m in messages(logs, "attack_no_effect"))
    assert not any("not_readable" in m for m in messages(logs, "attack_step_ended"))
    # The siege step of the absent Wall Wrecker is skipped, the Stone Slammer goes instead.
    assert "event=attack_step_skipped unit=wall_wrecker why=not_in_bar" in messages(
        logs, "attack_step_skipped"
    )


def test_the_old_reader_left_seven_balloons_as_in_the_live_battle(config, clock, logs):
    # The live failure, for comparison: the count of the selected card is not read after
    # the first Balloon, the step ends not_readable and seven Balloons stay in the bar.
    sim = SelectedBalloonSim(clock, old=True)
    result = attack(config, sim, clock)
    assert result.status is AttackStatus.DONE and sim.bad == []
    assert [unit for unit, _ in sim.deployed].count("balloon") == 1
    assert sim.card("balloon").count == 7
    assert "balloon" not in result.report.deployed
    assert "event=attack_no_effect tap=deploy_balloon_sw6" in messages(logs, "attack_no_effect")
    assert "event=attack_step_ended unit=balloon why=not_readable" in messages(
        logs, "attack_step_ended"
    )
