"""A model of a whole attack for the tests: ``scout_rig.GameSim`` plus the battle.

The model draws frames the shipped classifier recognises and ``dimming.is_dimmed`` can
judge (lit resource counters on every enemy village, the reward popup dimmed). The troop
bar is modelled, not drawn: every frame carries a small stamp, and ``AttackSim.read_bar``
gives the bar that was on screen when that frame was taken, the way the real reader would
(deployed cards without a name, nothing at all on a frame that is no enemy village).

Every input is judged where it lands. Whatever must never be touched is collected in
``bad`` (the tests assert that it stays empty): the red button once something is deployed,
the lower third of a card, the HUD, anything on a reward popup, a wheel turn in a battle.
"""

from collections.abc import Collection, Sequence
from dataclasses import dataclass
from functools import cache, lru_cache

import battle_frames
import frames
from fakes import FakeClock
from scout_rig import MAX_SCREENSHOTS, RECTS, GameSim, shown

from cocbot.attack_layout import AttackLayout, build_attack_layout
from cocbot.attack_plan import load_attack_plan
from cocbot.battle_layout import RULES, contains, load_battle_layout
from cocbot.battle_result import load_result_templates
from cocbot.battle_speed import load_speed_looks
from cocbot.errors import BotError
from cocbot.geometry import Frame, Point, Region
from cocbot.siege_look import load_siege_looks
from cocbot.state import Screen
from cocbot.troop_bar import CardState, Slot, SlotKind, TroopBar
from cocbot.vision import TEMPLATES_DIR, Classification

KINDS = {
    "archer": (SlotKind.TROOP, 5),
    "pekka": (SlotKind.TROOP, 11),
    "wall_wrecker": (SlotKind.SIEGE, None),
    "barbarian_king": (SlotKind.HERO, None),
    "archer_queen": (SlotKind.HERO, None),
    "grand_warden": (SlotKind.HERO, None),
    "overgrowth_spell": (SlotKind.SPELL, 5),
    "rage_spell": (SlotKind.SPELL, 1),
    "balloon": (SlotKind.TROOP, 8),  # the dragon army (frames.DRAGON_ARMY)
    "dragon": (SlotKind.TROOP, 11),
    "baby_dragon": (SlotKind.TROOP, 2),
    "minion_prince": (SlotKind.HERO, None),
    "dragon_duke": (SlotKind.HERO, None),
    "lightning_spell": (SlotKind.SPELL, 6),
    "earthquake_spell": (SlotKind.SPELL, 3),
}
VIEW = Region(280, 60, 720, 500)
HUD = RULES[frames.SIZE].hud
BUTTONS = RULES[frames.SIZE].buttons
BATTLE_STATES = ("scout", "battle", "fighting")
MAP_CENTER = Point(600, 355)


@cache
def shipped_attack_layout() -> AttackLayout:
    """The committed files of an attack."""
    config = frames.REPO_ROOT / "config"
    battle = load_battle_layout(config / "battle.toml", frames.SIZE)
    assert battle is not None
    return build_attack_layout(
        battle,
        frames.shipped_scout_layout(),
        frames.shipped_troop_bar_layout(),
        load_attack_plan(config / "attack_plan.toml"),
        load_result_templates(TEMPLATES_DIR),
        speed=load_speed_looks(TEMPLATES_DIR),
        siege=load_siege_looks(TEMPLATES_DIR),
    )


class QuickClassifier:
    """The shipped classifier (``frames.rig_classifier``) and a memory keyed on every 16th
    pixel: the model shows the same few frames thousands of times (the stamp of the troop
    bar is not on that grid, so it does not make a new frame)."""

    def __init__(self) -> None:
        self._inner = frames.rig_classifier()
        self._seen: dict[bytes, Classification] = {}
        self._shown: dict[tuple[bytes, frozenset[Screen]], bool] = {}
        self.has_definitions = True

    def defines(self, screen: Screen) -> bool:
        return self._inner.defines(screen)

    def classify(self, frame: Frame) -> Classification:
        key = frame[::16, ::16].tobytes()
        if key not in self._seen:
            self._seen[key] = self._inner.classify(frame)
        return self._seen[key]

    def shows(self, frame: Frame, screens: Collection[Screen]) -> bool:
        key = (frame[::16, ::16].tobytes(), frozenset(screens))
        if key not in self._shown:
            self._shown[key] = self._inner.shows(frame, screens)
        return self._shown[key]


@cache
def quick_classifier() -> QuickClassifier:
    return QuickClassifier()


@dataclass
class Card:
    unit: str
    x: int
    kind: SlotKind
    count: int | None
    state: CardState = CardState.READY


def army(units: Sequence[str] | None = None) -> list[Card]:
    return [
        Card(unit, x, *KINDS[unit]) for unit, x in frames.ARMY if units is None or unit in units
    ]


def put_counters(frame: Frame) -> Frame:
    """The own resource counters, lit."""
    for name in ("gold", "elixir", "dark_elixir"):
        region = frames.COUNTER_REGIONS[name]
        frame[region.y : region.y + region.h, region.x : region.x + region.w] = (40, 40, 40)
        frames.put(
            frame, frames.counter_strip(frames.DEFAULT_COUNTERS[name]), Point(region.x, region.y)
        )
    return frame


@cache
def _enemy(enemy: str, label: str, view: int) -> Frame:
    """An enemy village: ``label`` is the red button (scout, battle, surrender)."""
    strips = frames.enemy_strips(enemy)
    if label == "surrender":
        frame = frames.enemy_frame(int(enemy[1:]), strips, battle=True)
        blank = frames.texture(int(enemy[1:]) + 200)
        box = Region(0, 560, 200, 70)
        frame[box.y : box.y + box.h, box.x : box.x + box.w] = box.crop(blank)
        frames.put(frame, frames.data(battle_frames.SURRENDER), battle_frames.SURRENDER_AT)
    else:
        frame = frames.enemy_frame(int(enemy[1:]), strips, battle=label == "battle")
    frame[VIEW.y : VIEW.y + VIEW.h, VIEW.x : VIEW.x + VIEW.w] = VIEW.crop(
        frames.texture(700 + view)
    )
    return put_counters(frame)


@lru_cache(maxsize=8)
def _stamped(enemy: str, label: str, view: int, serial: int) -> Frame:
    """The enemy village with the serial number of the troop bar shown in one pixel."""
    frame = _enemy(enemy, label, view).copy()
    frame[749, 1199] = (serial % 256, serial // 256, 0)
    return frame


@cache
def _popup(enemy: str, label: str, view: int, end: bool) -> Frame:
    frame = battle_frames.dimmed(_enemy(enemy, label, view))
    banner = battle_frames.BANNER_END if end else battle_frames.BANNER
    at = battle_frames.BANNER_END_AT if end else battle_frames.BANNER_AT
    frames.put(frame, frames.data(banner), at)
    return frame


# Dark dialogs over the village: the tap that is right and where. "REVIEW" beside "NEVER"
# leaves the game.
DIALOGS = {
    "rate": ("rate_never", Region(725, 410, 75, 36)),
    "lost": ("try_again", Region(330, 410, 95, 36)),
}


@cache
def _scene(name: str) -> Frame:
    if name == "result":
        return battle_frames.result_frame()
    if name == "notification":
        return battle_frames.notification_frame()
    if name == "star_bonus":
        return battle_frames.star_bonus_frame()
    if name == "chest":
        return battle_frames.chest_frame()
    if name == "chest_dark":
        return battle_frames.dimmed(frames.texture(320), 0.5)
    if name == "news":
        return frames.popup_frame()
    if name == "rate":
        return frames.rate_frame()
    if name == "lost":
        return frames.lost_frame()
    assert name == "chest_reward"
    return battle_frames.chest_reward_frame()


class AttackSim(GameSim):
    """``Device`` for the attack routine; see the module text."""

    def __init__(self, clock: FakeClock, enemies: Sequence[str] = ("e1", "e2", "e3"), **kwargs):
        super().__init__(clock, enemies, **kwargs)
        self.cards = army()
        # How many notches the arriving view is away from fully zoomed out.
        self.zoom_needed = 3
        self.zoom_anim_s = 1.0
        # The view swings for this long after a wheel turn that could not zoom any further.
        self.bounce_s = 0.0
        # Edges ("sw" ...) and single points the game refuses (the red zone).
        self.red: set[str] = set()
        self.red_points: set[Point] = set()
        # Inputs that are swallowed: "card", "map", "chest", "go_home", "wheel" (one entry
        # per input).
        self.drop: list[str] = []
        # How long the troop bar takes to show a change, in seconds.
        self.lag_s = 0.3
        # Reward popups: seconds after the first deployment (battle clock), each ``popup_s`` long.
        self.popups: list[float] = []
        self.popup_s = 21.0
        self.star_at = 30.0
        self.battle_s = 120.0
        self.end_popup_s = 8.0
        # What the game shows after the clouds that lead home, in order.
        self.homecoming: list[str] = ["notification", "chest"]
        self.scene_gap_s = 3.0
        self.chest_needed = 4
        self.bad: list[tuple[str, str, Point]] = []
        self.wheels: list[tuple[str, Point, int]] = []
        self.deployed: list[tuple[str, Point]] = []
        self.abilities: list[str] = []
        self.chest_hits = 0
        # Ctrl+C arrives at a tap in this state / at the next wheel turn; the window is
        # gone for one screenshot in this state (each once).
        self.interrupt_tap_in: str | None = None
        self.interrupt_wheel = False
        self.fail_in: str | None = None
        self._zoom = 0
        self._moved_at: float | None = None
        self._bounced_at: float | None = None
        self._battle_clock = 0.0
        self._ticked_at = clock.now
        self._bars: list[TroopBar | None] = []
        self._shown: list[tuple[float, int]] = []

    # -- what the model knows --------------------------------------------------------

    @property
    def zoomed_out(self) -> bool:
        return self._zoom >= self.zoom_needed

    @property
    def star(self) -> bool:
        return self._battle_clock >= self.star_at

    def card(self, unit: str) -> Card:
        return next(card for card in self.cards if card.unit == unit)

    def _bar_now(self) -> TroopBar:
        slots = []
        for index, card in enumerate(self.cards, start=1):
            hidden = card.state in (CardState.DEPLOYED, CardState.SPENT)
            slots.append(
                Slot(
                    index,
                    Region(card.x, frames.CARD_TOP, 77, 103),
                    card.kind,
                    None if hidden else card.unit,
                    card.count,
                    card.state,
                )
            )
        return TroopBar(tuple(slots))

    def _changed(self) -> None:
        self._bars.append(self._bar_now())
        self._shown.append((self._clock.now + self.lag_s, len(self._bars) - 1))

    def read_bar(self, frame: Frame) -> TroopBar | None:
        serial = int(frame[749, 1199, 0]) + 256 * int(frame[749, 1199, 1])
        return None if serial == 0 else self._bars[serial - 1]

    # -- time ------------------------------------------------------------------------

    def _settle(self) -> None:
        now = self._clock.now
        passed, self._ticked_at = now - self._ticked_at, now
        if self.state == "fighting":
            self._battle_clock += passed
            if self.popups and self._battle_clock >= self.popups[0]:
                self.popups.pop(0)
                self._enter("popup")
            elif self._battle_clock >= self.battle_s:
                self._enter("end_popup" if self.end_popup_s else "result")
        elif self.state == "popup" and self.state_age >= self.popup_s:
            self._enter("fighting")
        elif self.state == "end_popup" and self.state_age >= self.end_popup_s:
            self._enter("result")
        elif self.state == "going_home" and self.state_age >= self.clouds_s and self.deployed:
            self._enter(self.homecoming.pop(0) if self.homecoming else "village")
        elif self.state == "village" and self.deployed and self.homecoming:
            if self.state_age >= self.scene_gap_s:
                self._enter(self.homecoming.pop(0))
        else:
            before = self.state
            super()._settle()
            if self.state == "scout" and before != "scout":
                self._arrive()

    def _arrive(self) -> None:
        self.cards = [Card(c.unit, c.x, c.kind, KINDS[c.unit][1]) for c in self.cards]
        self._zoom, self._moved_at, self._bounced_at = 0, None, None
        self._bars.append(self._bar_now())
        self._shown = [(self._clock.now, len(self._bars) - 1)]

    # -- frames ----------------------------------------------------------------------

    def _view(self) -> int:
        now = self._clock.now
        if self._moved_at is not None and now - self._moved_at < self.zoom_anim_s:
            return 50 + int((now - self._moved_at) * 10) + 20 * self._zoom
        if self._bounced_at is not None and now - self._bounced_at < self.bounce_s:
            return 90 + int((now - self._bounced_at) * 10)
        return self._zoom

    def screenshot(self) -> Frame:
        self._settle()
        state = self.state
        if state not in (
            *BATTLE_STATES,
            "popup",
            "end_popup",
            "result",
            "notification",
            "star_bonus",
            "chest",
            "chest_reward",
            "news",
            "rate",
            "lost",
        ):
            return super().screenshot()
        self.screenshots += 1
        assert self.screenshots <= MAX_SCREENSHOTS, "the routine does not stop looking"
        if self.interrupt_screenshot_in == state:
            self.interrupt_screenshot_in = None
            raise KeyboardInterrupt
        if self.fail_in == state:
            self.fail_in = None
            raise BotError("the window is gone")
        assert self.enemy is not None
        label = state if state in ("scout", "battle") else ("battle" if self.star else "surrender")
        if state in BATTLE_STATES:
            serial = max(index for at, index in self._shown if at <= self._clock.now) + 1
            return shown(_stamped(self.enemy, label, self._view(), serial))
        if state in ("popup", "end_popup"):
            return shown(_popup(self.enemy, label, self._zoom, state == "end_popup"))
        if state == "chest" and int(self.state_age) % 3 == 2:
            return shown(_scene("chest_dark"))
        return shown(_scene(state))

    # -- input -----------------------------------------------------------------------

    def _dropped(self, what: str) -> bool:
        if what in self.drop:
            self.drop.remove(what)
            return True
        return False

    def tap(self, point: Point) -> None:
        self._settle()
        state = self.state
        if self.interrupt_tap_in == state:
            self.interrupt_tap_in = None
            raise KeyboardInterrupt
        if state in BATTLE_STATES:
            self.taps.append((state, point))
            self._battle_tap(state, point)
        elif state in ("popup", "end_popup"):
            self.bad.append(("popup", state, point))
        elif state == "result":
            self._button(point, "go_home", "going_home")
        elif state == "notification":
            self._button(point, "notification_close", "village")
        elif state == "star_bonus":
            # As in the game (captures/en/star): "Claim" opens the star bonus chest.
            self._button(point, "star_bonus_claim", "chest")
        elif state == "news":
            if not contains(Region(frames.POPUP_X_AT.x, frames.POPUP_X_AT.y, 34, 36), point):
                self.bad.append(("news", state, point))
            else:
                self._enter("village")
        elif state in DIALOGS:
            name, button = DIALOGS[state]
            if not contains(button, point):
                self.bad.append((name, state, point))
            else:
                self.pressed.append(name)
                self._enter("village")
        elif state == "chest":
            if not contains(BUTTONS["chest"], point):
                self.bad.append(("chest", state, point))
            elif not self._dropped("chest"):
                self.chest_hits += 1
                if self.chest_hits >= self.chest_needed:
                    self._enter("chest_reward")
        elif state == "chest_reward":
            self._button(point, "chest_continue", "village")
        else:
            super().tap(point)

    def _button(self, point: Point, name: str, then: str) -> None:
        self.taps.append((self.state, point))
        if not contains(BUTTONS[name], point):
            self.bad.append((name, self.state, point))
        elif not self._dropped(name):
            self.pressed.append(name)
            self._enter(then)

    def _battle_tap(self, state: str, point: Point) -> None:
        if contains(RECTS["end_battle"], point):
            if state == "fighting":
                self.bad.append(("red_button", state, point))
                return
            self.pressed.append("end_battle")
            self._enter("going_home")
        elif state == "scout" and contains(RECTS["next"], point):
            self.pressed.append("next")
            self.gold_spent += 1100
            self._enter("searching")
        elif point.y >= 620:
            self._card_tap(point)
        elif any(contains(region, point) for region in HUD):
            self.bad.append(("hud", state, point))
        else:
            self.map_taps.append(point)
            self._map_tap(point)

    def _card_tap(self, point: Point) -> None:
        card = next((c for c in self.cards if c.x <= point.x < c.x + 77), None)
        if card is None or not 641 <= point.y < 700:
            self.bad.append(("bar", self.state, point))
            return
        if self._dropped("card"):
            return
        if card.state is CardState.READY and card.count != 0:
            self._unselect()
            card.state = CardState.SELECTED
        elif card.state is CardState.DEPLOYED and card.kind is SlotKind.HERO:
            card.state = CardState.SPENT
            self.abilities.append(card.unit)
            self._unselect()  # as in the game (27.12.)
        elif card.state is CardState.DEPLOYED:
            return self.bad.append(("siege_card", self.state, point))
        self._changed()

    def _unselect(self) -> None:
        for card in (one for one in self.cards if one.state is CardState.SELECTED):
            card.state = CardState.READY

    def edge_of(self, point: Point) -> str:
        return ("s" if point.y > MAP_CENTER.y else "n") + ("e" if point.x > MAP_CENTER.x else "w")

    def _map_tap(self, point: Point) -> None:
        card = next((c for c in self.cards if c.state is CardState.SELECTED), None)
        if card is None or self._dropped("map"):
            return
        if card.kind is not SlotKind.SPELL and (
            not self.zoomed_out or self.edge_of(point) in self.red or point in self.red_points
        ):
            return
        self.deployed.append((card.unit, point))
        if card.count is None:
            card.state = CardState.DEPLOYED
        else:
            card.count -= 1
            if card.count == 0:
                card.state = CardState.EMPTY
        if self.state != "fighting":
            self._battle_clock = 0.0
            self._enter("fighting")
        self._changed()

    def wheel(self, point: Point, notches: int) -> None:
        self._settle()
        if self.interrupt_wheel:
            self.interrupt_wheel = False
            raise KeyboardInterrupt
        self.wheels.append((self.state, point, notches))
        if self.state not in ("scout", "battle") or not contains(VIEW, point):
            self.bad.append(("wheel", self.state, point))
            return
        if self._dropped("wheel"):
            return
        if notches > 0 or not self.zoomed_out:
            self._zoom = min(self.zoom_needed, self._zoom - notches)
            self._moved_at = self._clock.now
        else:
            self._bounced_at = self._clock.now
