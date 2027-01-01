"""Everything the attack routine may touch, and the areas no configuration can move.

``AttackLayout`` bundles the files of an attack: the battle geometry
(``config/battle.toml``), the "end battle" button of the scout layout, the troop bar
geometry and the plan. On top of the rules of ``battle_layout`` this module fixes, per
frame size and in code:

* the part of a card that is tapped: the upper middle, never the lower third with the
  green swap and release buttons (``CARD_ZONE``);
* the one point over which the mouse wheel is turned and the two turns that exist;
* the area in which the close button of a news popup may be tapped.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from cocbot.attack_plan import Action, AttackPlan, load_attack_plan
from cocbot.battle_layout import (
    MAX_SPEED_TAPS,
    BattleLayout,
    card_tap_point,
    check_deploy_point,
    check_map_point,
    contains,
    load_battle_layout,
)
from cocbot.battle_result import ResultTemplates, load_result_templates
from cocbot.battle_speed import SpeedLooks, load_speed_looks
from cocbot.config import Config
from cocbot.errors import AttackError, InputError, VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.plan_trial import load_trial
from cocbot.reward_cards import RewardRules, load_reward_rules
from cocbot.scout_layout import Button as ScoutButton
from cocbot.scout_layout import ScoutLayout, check_button, load_scout_layout
from cocbot.siege_look import SiegeLooks, load_siege_looks
from cocbot.troop_bar import SlotKind, TroopBarLayout, clan_name, load_troop_bar_layout


@dataclass(frozen=True)
class CardZone:
    """Where a card is tapped: columns relative to its left edge, rows of the frame."""

    left: int
    right: int
    top: int
    bottom: int


# The art of a card, above the level badge and the green buttons (which start at about
# y 700 in a 1200x750 frame) and below the count in its header.
CARD_ZONES: Mapping[Size, CardZone] = {Size(1200, 750): CardZone(20, 57, 655, 688)}
CARD_WIDTH = 77
# The green button that changes the siege card, relative to the card like ``CARD_ZONES``,
# and where the cards of the window it opens are tapped (``siege_look``).
SIEGE_SWAP_ZONES: Mapping[Size, CardZone] = {Size(1200, 750): CardZone(36, 74, 712, 736)}
SIEGE_PICK_AREAS: Mapping[Size, Region] = {Size(1200, 750): Region(100, 495, 1000, 110)}
# Where the open window is closed without a change: on the own gold counter, far from the
# window. If the window closed just before the tap, nothing is there that takes one: no button,
# no map (also at 16:9, where the middle of the picture is shown and this is the counter too).
SIEGE_OUTSIDE: Mapping[Size, Point] = {Size(1200, 750): Point(1080, 35)}
# How often the change is tried in one battle, at most.
SIEGE_TRIES = 2
# How many taps may close the window, at most: a tap can get lost or do nothing.
SIEGE_CLOSES = 4
# The wheel is turned over the middle of the map. One notch towards the map first: the
# view has to move, which shows that the game takes the wheel at all (a village can
# arrive zoomed out already, and then nothing else would move). Six notches zoom an
# enemy village out as far as it goes, two more are the test that nothing moves any
# further.
ZOOM_POINTS: Mapping[Size, Point] = {Size(1200, 750): Point(600, 330)}
ZOOM_IN_NOTCHES = 1
ZOOM_OUT_NOTCHES = -6
ZOOM_TEST_NOTCHES = -2
ZOOM_NOTCHES = (ZOOM_IN_NOTCHES, ZOOM_OUT_NOTCHES, ZOOM_TEST_NOTCHES)
# Test turns after the turn out, at most. A village can arrive zoomed in further than the
# six notches out take back (the home village was seen ten notches deep): the test turns
# go on zooming out until one of them does not move the view.
MAX_ZOOM_TESTS = 5
# The part of the map that tells whether the view moved (no HUD, no troop bar) and the
# factor it is shrunk by. The view moved when the median difference of the two pictures
# (0..255) is above ``ZOOM_MOVED`` or more than ``ZOOM_MOVED_SHARE`` of their blocks
# differ by more than ``ZOOM_BLOCK_CHANGED``. Measured on a recorded battle
# (captures/en/zoomatk): a resting view 0.0 and 3 %, one notch 27 and 73 %; a zoom of
# 0.5 % (a notch is 10 %) still 4.5. The median ignores animated parts of the map (an
# event decoration, fireworks, a troop in a corner): a third of the map that changes
# keeps both below the limits, where the mean used before rose to 21.
ZOOM_PROBES: Mapping[Size, Region] = {Size(1200, 750): Region(280, 60, 720, 500)}
ZOOM_SHRINK = 4
ZOOM_MOVED = 3.0
ZOOM_BLOCK_CHANGED = 12.0
ZOOM_MOVED_SHARE = 0.5
# The red X of a news or offer window over the village.
POPUP_CLOSE_AREAS: Mapping[Size, Region] = {Size(1200, 750): Region(640, 40, 500, 320)}
# "NEVER" of the wish for a rating; "REVIEW" beside it starts at x 809.
RATE_NEVER_AREAS: Mapping[Size, Region] = {Size(1200, 750): Region(725, 410, 75, 36)}
# "TRY AGAIN" of "Connection lost", its only button.
TRY_AGAIN_AREAS: Mapping[Size, Region] = {Size(1200, 750): Region(330, 410, 95, 36)}

# How many inputs of each kind one run may send. Code, not configuration.
BUDGETS: Mapping[str, int] = {
    # The notch in, the turn out and the test turns.
    "zoom": 2 + MAX_ZOOM_TESTS,
    "card": 40,
    "deploy": 70,
    # An army holds 11 at most, its clan castle 3; the rest is for taps without effect.
    "spell": 19,
    "ability": 8,
    "end_battle": 3,
    "go_home": 3,
    "notification_close": 2,
    "star_bonus_claim": 3,
    "popup_close": 3,
    "rate_never": 3,
    "try_again": 5,
    "chest": 12,
    # The chest and after it the card of the event.
    "chest_continue": 5,
    "card_pack": 9,
    "speed": MAX_SPEED_TAPS,
    # A card of the reward popup: the one during a battle and the one after it.
    "reward": 2,
    # Per try the green button and the machine once, then the taps that close the window.
    "siege_swap": SIEGE_TRIES,
    "siege_pick": SIEGE_TRIES + SIEGE_CLOSES,
}


@dataclass(frozen=True)
class AttackLayout:
    battle: BattleLayout
    end_battle: ScoutButton
    scout_forbidden: tuple[Region, ...]
    bar: TroopBarLayout
    plan: AttackPlan
    result: ResultTemplates
    size: Size
    # The pictures of the speed button; None: it is never tapped.
    speed: SpeedLooks | None = None
    # The cards of the reward popup and which one to choose; None: none is tapped.
    reward: RewardRules | None = None
    # The pictures around the siege card; None: it is never changed.
    siege: SiegeLooks | None = None


def check_card_tap(point: Point, card: Region, size: Size) -> None:
    """Raise ``AttackError`` unless ``point`` lies in the upper middle of ``card``."""
    zone = CARD_ZONES.get(size)
    if zone is None:
        raise AttackError(f"no card zone is known for {size} frames: no card is tapped")
    if not (
        card.x + zone.left <= point.x <= card.x + zone.right and zone.top <= point.y <= zone.bottom
    ):
        raise AttackError(
            f"card tap ({point.x}, {point.y}) is outside the upper middle of the card at {card.x}"
        )


def card_point(layout: AttackLayout, card: Region) -> Point:
    """The tap point of the card with the rect ``card``, checked against every rule."""
    try:
        point = card_tap_point(layout.battle, card)
    except InputError as exc:
        raise AttackError(str(exc)) from exc
    check_card_tap(point, card, layout.size)
    return point


def zoom_point(layout: AttackLayout) -> Point:
    """The point of the wheel turn: map, and nothing else."""
    point = ZOOM_POINTS.get(layout.size)
    if point is None:
        raise AttackError(f"no zoom point is known for {layout.size} frames")
    try:
        check_map_point(point, layout.size, layout.battle.map, layout.battle.hud)
    except InputError as exc:
        raise AttackError(str(exc)) from exc
    return point


def check_popup_close(point: Point, size: Size) -> None:
    area = POPUP_CLOSE_AREAS.get(size)
    if area is None or not contains(area, point):
        raise AttackError(
            f"popup close ({point.x}, {point.y}) is outside the area of a close button"
        )


def check_rate_never(point: Point, size: Size) -> None:
    area = RATE_NEVER_AREAS.get(size)
    if area is None or not contains(area, point):
        raise AttackError(f'rate dialog tap ({point.x}, {point.y}) is not on "NEVER"')


def check_try_again(point: Point, size: Size) -> None:
    area = TRY_AGAIN_AREAS.get(size)
    if area is None or not contains(area, point):
        raise AttackError(f'dialog tap ({point.x}, {point.y}) is not on "TRY AGAIN"')


def check_siege_swap(point: Point, card: Region, size: Size) -> None:
    zone = SIEGE_SWAP_ZONES.get(size)
    if zone is None or not (
        card.x + zone.left <= point.x <= card.x + zone.right and zone.top <= point.y <= zone.bottom
    ):
        raise AttackError(
            f"siege tap ({point.x}, {point.y}) is not on the green button of the card at {card.x}"
        )


def check_siege_pick(point: Point, size: Size) -> None:
    if point == SIEGE_OUTSIDE.get(size):
        return
    area = SIEGE_PICK_AREAS.get(size)
    if area is None or not contains(area, point):
        raise AttackError(f"siege tap ({point.x}, {point.y}) is not on a card of its window")


def view_signature(frame: Frame, size: Size) -> np.ndarray | None:
    """A small grey picture of the map area of ``frame``; None for an unknown frame size."""
    probe = ZOOM_PROBES.get(size)
    if probe is None or frame.shape[:2] != (size.height, size.width):
        return None
    grey = probe.crop(frame).astype(np.float32).mean(axis=2)
    rows, cols = grey.shape[0] // ZOOM_SHRINK, grey.shape[1] // ZOOM_SHRINK
    blocks = grey[: rows * ZOOM_SHRINK, : cols * ZOOM_SHRINK]
    return blocks.reshape(rows, ZOOM_SHRINK, cols, ZOOM_SHRINK).mean(axis=(1, 3))


def view_change(before: np.ndarray | None, after: np.ndarray | None) -> tuple[float, float] | None:
    """(median difference, share of changed blocks) of two signatures; None when unknown."""
    if before is None or after is None or before.shape != after.shape:
        return None
    diff = np.abs(before - after)
    return float(np.median(diff)), float((diff > ZOOM_BLOCK_CHANGED).mean())


def view_moved(before: np.ndarray | None, after: np.ndarray | None) -> bool | None:
    """Whether the view of the map changed between two signatures; None when unknown."""
    change = view_change(before, after)
    if change is None:
        return None
    median, share = change
    return median > ZOOM_MOVED or share > ZOOM_MOVED_SHARE


def _check_plan(plan: AttackPlan, battle: BattleLayout, bar: TroopBarLayout, where: Path) -> None:
    units = {icon.unit for icon in bar.icons}
    # A spell of the clan castle beside one of the army (``troop_bar.name_doubles``).
    clan = {clan_name(icon.unit) for icon in bar.icons if icon.kind is SlotKind.SPELL}
    edge_points = min(len(edge.points) for edge in battle.deploy.values())
    for one in (plan, *plan.others, *plan.trials):
        prefix = f"{where}: " if one is plan else f"{where}: plan {one.name!r}: "
        for key, named in (("when", one.when), ("unless", one.unless)):
            for unit in named:
                if unit not in units:
                    raise VisionError(f"{prefix}{key}: unknown unit {unit!r}")
        for (edge, _), point in one.deploy.items():
            try:
                check_deploy_point(point, edge, battle.size, battle.map, battle.hud)
            except InputError as exc:
                raise VisionError(f"{prefix}deploy: {exc}") from exc
        for number, step in enumerate(one.steps, start=1):
            known = units | clan if step.action is Action.SPELL else units
            if step.unit not in known and step.action is not Action.SPELLS_LEFT:
                raise VisionError(f"{prefix}step {number}: unknown unit {step.unit!r}")
            for unit, _ in step.early_below:
                if unit not in units:
                    raise VisionError(f"{prefix}step {number}: unknown unit {unit!r}")
            spell = step.action in (Action.SPELL, Action.SPELLS_LEFT)
            limit = len(battle.spells) if spell else edge_points
            if any(point > limit for point in step.points):
                raise VisionError(
                    f"{prefix}step {number} {step.unit!r}: the battle layout has only "
                    f"{limit} such point(s)"
                )


def build_attack_layout(
    battle: BattleLayout,
    scout: ScoutLayout,
    bar: TroopBarLayout,
    plan: AttackPlan,
    result: ResultTemplates,
    where: Path = Path("attack plan"),
    speed: SpeedLooks | None = None,
    reward: RewardRules | None = None,
    siege: SiegeLooks | None = None,
) -> AttackLayout:
    """Bundle the already loaded parts; raises ``VisionError`` when they do not fit."""
    if not battle.size == scout.size == bar.size:
        raise VisionError("the layouts of an attack are for different frame sizes")
    size = battle.size
    if size not in CARD_ZONES or size not in ZOOM_POINTS or size not in ZOOM_PROBES:
        raise VisionError(f"no attack geometry is known for {size} frames")
    end_battle = scout.buttons["end_battle"]
    try:
        check_button(end_battle, scout.forbidden, size)
    except Exception as exc:
        raise VisionError(str(exc)) from exc
    _check_plan(plan, battle, bar, where)
    layout = AttackLayout(
        battle, end_battle, scout.forbidden, bar, plan, result, size, speed, reward, siege
    )
    try:
        zoom_point(layout)
        # The card tap of the file, on a card at the left end of the bar: a file the
        # tapper would refuse in the battle is refused before the search is paid for.
        card_point(layout, Region(bar.band.x, bar.band.y, CARD_WIDTH, bar.band.h))
    except AttackError as exc:
        raise VisionError(f"battle layout: {exc}") from exc
    return layout


def load_attack_layout(config: Config, templates_dir: Path) -> AttackLayout:
    """Load every file of an attack for the frame size of ``config``."""
    size = config.size
    battle = load_battle_layout(config.attack.battle_file, size)
    scout = load_scout_layout(config.scout.layout_file, templates_dir, size)
    bar = load_troop_bar_layout(config.attack.layout_file, templates_dir, size)
    if battle is None or scout is None or bar is None:
        raise VisionError(f"the layout files of an attack do not fit {size} frames")
    plan = load_attack_plan(config.attack.plan_file)
    if config.attack.trial_file is not None:
        plan = load_trial(config.attack.trial_file, plan)
    result = load_result_templates(templates_dir)
    speed = load_speed_looks(templates_dir)
    reward = load_reward_rules(config.attack.reward_file, templates_dir)
    siege = load_siege_looks(templates_dir)
    return build_attack_layout(
        battle, scout, bar, plan, result, config.attack.plan_file, speed, reward, siege
    )
