"""Helpers of the tapper tests: a device that shows given frames, bars, forged layouts."""

import random
from dataclasses import replace

import attack_rig
import battle_frames
import frames
import reward_frames
from attack_rig import army, put_counters, quick_classifier, shipped_attack_layout
from fakes import FakeClock

from cocbot.attack_tap import AttackTapper
from cocbot.geometry import Frame, Point, Region
from cocbot.reward_cards import Card, choose, read_cards
from cocbot.troop_bar import CardState, Slot, TroopBar, read_troop_bar

SIZE = frames.SIZE
SIEGES = (
    "clan_banner",
    "stone_slammer",
    "battle_blimp",
    "flame_flinger",
    "siege_barracks",
    "outside",
)
SCENES = {
    "go_home": battle_frames.result_frame(),
    "notification_close": battle_frames.notification_frame(),
    "star_bonus_claim": battle_frames.star_bonus_frame(),
    "chest": battle_frames.chest_frame(),
    "chest_continue": battle_frames.chest_reward_frame(),
    "card_pack": battle_frames.card_pack_frame(),
}


class Recorder:
    """``Device`` that shows ``shots`` in turn (the last one again and again)."""

    def __init__(self, *shots: Frame) -> None:
        self.size = SIZE
        self.shots = list(shots)
        self.sent: list[tuple[str, Point]] = []

    def screenshot(self) -> Frame:
        return (self.shots.pop(0) if len(self.shots) > 1 else self.shots[0]).copy()

    def tap(self, point: Point) -> None:
        self.sent.append(("tap", point))

    def wheel(self, point: Point, notches: int) -> None:
        self.sent.append((f"wheel{notches}", point))

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        raise AssertionError("the attack routine never swipes")


class Fooled:
    """A classifier that does not notice the dark: it answers as for the lit ``frame``."""

    has_definitions = True

    def __init__(self, frame: Frame) -> None:
        self._seen = quick_classifier().classify(frame)

    def classify(self, frame: Frame):
        return self._seen

    def shows(self, frame: Frame, screens) -> bool:
        return self._seen.screen in screens


def every_input(tapper: AttackTapper, unit: str, rng: random.Random | None = None) -> list:
    """Every input the tapper has, for ``unit`` (edge and point at random with ``rng``)."""
    edge = "sw" if rng is None else rng.choice(["sw", "se", "nw", "ne"])
    point = 1 if rng is None else rng.randrange(1, 8)
    spell = 1 if rng is None else rng.randrange(1, 3)
    notches = -6 if rng is None else rng.choice([-6, -2])
    return [
        lambda: tapper.card(unit),
        lambda: tapper.ability(unit),
        lambda: tapper.deploy(unit, edge, point),
        lambda: tapper.spell(unit, spell),
        lambda: tapper.zoom(notches),
        tapper.end_battle,
        tapper.popup_close,
        tapper.rate_never,
        tapper.try_again,
        *(lambda name=name: tapper.button(name) for name in SCENES),
        lambda: tapper.speed(frozenset({"1x", "2x", "unknown"})),
        lambda: tapper.reward(reward_pick(rng)),
        tapper.siege_swap,
        lambda: tapper.siege_pick("clan_banner" if rng is None else rng.choice(SIEGES)),
    ]


def reward_pick(rng: random.Random | None):
    """The choice of the shipped pictures (any card but the event currency); with ``rng``
    half the time a forged card anywhere on the frame."""
    rules = reward_frames.shipped_rules()
    forged = rng is not None and rng.random() < 0.5
    point = Point(rng.randrange(SIZE.width), rng.randrange(SIZE.height)) if forged else None

    def pick(frame: Frame) -> Card | None:
        if point is not None:
            return Card("forged", "resource", False, point, 1.0)
        return choose(read_cards(frame, rules), ("resource", "troop"))

    return pick


def bar_of(cards=None) -> TroopBar:
    slots = [
        Slot(i, Region(c.x, 641, 77, 103), c.kind, c.unit, c.count, c.state)
        for i, c in enumerate(cards or army(), start=1)
    ]
    return TroopBar(tuple(slots))


def with_state(
    unit: str, state: CardState = CardState.SELECTED, count: int | None = None
) -> TroopBar:
    cards = army()
    for card in cards:
        if card.unit == unit:
            card.state = state
            card.count = card.count if count is None else count
    return bar_of(cards)


def enemy(label: str = "scout") -> Frame:
    return attack_rig._enemy("e1", label, 3)


# Where the speed button stands in a real battle (captures/en/atk2), and its centre.
SPEED_AT = Point(1127, 401)
SPEED_CENTER = Point(1155, 431)


def with_speed(frame: Frame) -> Frame:
    """``frame`` with the speed button "1x" where the game draws it."""
    frame = frame.copy()
    frames.put(frame, frames.template("battle/speed_1x.png"), SPEED_AT)
    return frame


def tapper_for(device, bar: TroopBar | None, clock=None, layout=None, classifier=None):
    tapper = AttackTapper(
        device,
        classifier or quick_classifier(),
        layout or shipped_attack_layout(),
        lambda frame: bar,
        clock or FakeClock(),
        0.3,
    )
    tapper.reference = bar_of()
    return tapper


def real_bar_frame(selected: str | None = None) -> Frame:
    frame = put_counters(frames.bar_frame(1))
    if selected is not None:
        x = dict(frames.ARMY)[selected]
        frames.put_state_card(frame, f"{selected}_selected", x)
    return frame


def real_tapper(device) -> AttackTapper:
    layout = shipped_attack_layout()
    tapper = AttackTapper(
        device,
        quick_classifier(),
        layout,
        lambda frame: read_troop_bar(frame, layout.bar),
        FakeClock(),
        0.3,
    )
    tapper.reference = read_troop_bar(real_bar_frame(), layout.bar)
    return tapper


def siege_frame(chooser: bool) -> Frame:
    """The enemy village with the green button on the siege card of ``army`` (made the
    clan castle's banner), or with the window it opens."""
    x = dict(frames.ARMY)["wall_wrecker"]
    if chooser:
        frame = battle_frames.dimmed(enemy())
        frames.put(frame, frames.data("troop_bar/live/change_troops.png"), Point(x - 5, 460))
        return frame
    frame = enemy().copy()
    frames.put(frame, frames.template("siege/swap_arrows.png"), Point(x + 33, 712))
    return frame


def banner_bar() -> TroopBar:
    """The bar of ``army`` with the clan castle's banner as its siege card."""
    slots = bar_of().slots
    return TroopBar(
        tuple(replace(s, unit="clan_banner") if s.unit == "wall_wrecker" else s for s in slots)
    )


FRAMES = [
    siege_frame(True),
    enemy("scout"),
    enemy("battle"),
    enemy("surrender"),
    with_speed(enemy("surrender")),
    attack_rig._popup("e1", "surrender", 3, False),
    *SCENES.values(),
    frames.popup_frame(),
    frames.rate_frame(),
    frames.lost_frame(),
    frames.village_frame(),
    reward_frames.popup("r448"),
]
