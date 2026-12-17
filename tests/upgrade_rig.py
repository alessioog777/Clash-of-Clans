"""An offline rig for ``cocbot upgrade``: the recorded flow, rebuilt from committed crops.

Every frame is a synthetic village (``frames.village_frame``) with crops of the recorded
exploration (``tests/data/upgrade``, no names) pasted where the game showed them: the
rocks of the view probe, the builder counter, the grass of the deselect point, the bar
of a selected wall and the wall upgrade dialog. The rig's device serves the frame of the
state the game would be in and changes state on the taps the game would react to, so a
whole call of the routine runs without the game.

The gold value is written into the last pixels of a frame (``read_gold`` reads it back):
no two committed counter strips differ by a wall's price.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
from fakes import FakeClock
from frames import SIZE, data, put, template, village_frame

from cocbot.config import Config
from cocbot.geometry import Frame, Point
from cocbot.upgrade import Upgrade, WallCursor
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT
from cocbot.upgrade_run import load_upgrade_files

PRICE = 250_000
CAPACITY = 14_000_000
WALL_POINT = Point(763, 250)
DESELECT_POINT = Point(950, 448)
GOLD_BUTTON = Point(652, 603)

_MARK = (1, 2, 3)


def with_gold(frame: Frame, gold: int | None) -> Frame:
    """``frame`` with ``gold`` written into its last row (None: no value readable)."""
    if gold is None:
        return frame
    frame[749, 0] = _MARK
    frame[749, 1:4] = np.frombuffer(gold.to_bytes(9, "big"), np.uint8).reshape(3, 3)
    return frame


def read_gold(frame: Frame) -> int | None:
    if tuple(int(v) for v in frame[749, 0]) != _MARK:
        return None
    return int.from_bytes(bytes(frame[749, 1:4].reshape(9).tolist()), "big")


def home(
    seed: int = 0,
    gold: int | None = CAPACITY,
    *,
    builders: bool = True,
    counters: dict[str, str | None] | None = None,
) -> Frame:
    """The plain village at the default zoom, nothing selected (``counters``: strips of
    the HUD counters, as ``frames.village_frame`` takes them)."""
    frame = village_frame(seed, counters=counters)
    put(frame, data("upgrade/probe_s5x01.png"), Point(187, 477))
    put(frame, data("upgrade/grass_s5x15.png"), Point(850, 348))
    if builders:
        put(frame, data("upgrade/builders_s5x01.png"), Point(1060, 560))
    return with_gold(frame, gold)


def selected(
    seed: int = 0,
    gold: int | None = CAPACITY,
    *,
    bar: str = "bar_s5x10",
    counters: dict[str, str | None] | None = None,
) -> Frame:
    """A wall selected: its banner and button bar over the village."""
    frame = home(seed, gold, counters=counters)
    put(frame, data(f"upgrade/{bar}.png"), Point(280 if bar == "bar_s5x10" else 120, 515))
    # The bar of s5x_18 reaches into the rocks of the view probe: they stay visible.
    put(frame, data("upgrade/probe_s5x01.png"), Point(187, 477))
    return frame


def dialog(
    seed: int = 0, *, lower: str = "dialog_lower_s5x12", title: str = "title_s5x12"
) -> Frame:
    """The wall upgrade dialog over the village (the HUD counters are hidden by it)."""
    frame = village_frame(seed)
    frame[20:110, 1000:1200] = (60, 60, 60)
    put(frame, data(f"upgrade/{title}.png"), Point(60, 28))
    put(frame, template("upgrade/dialog_close_x.png"), Point(1083, 30))
    put(frame, data(f"upgrade/{lower}.png"), Point(555, 505))
    return frame


def dimmed(frame: Frame, factor: float = 0.45) -> Frame:
    return np.clip(frame.astype(np.float32) * factor, 0, 255).astype(np.uint8)


def unknown(seed: int = 0) -> Frame:
    return np.full((SIZE.height, SIZE.width, 3), 90 + seed, np.uint8)


@dataclass
class Game:
    """What the game shows and how it answers a tap, as recorded.

    ``state`` is one of home, selected, dialog, paid. Overrides replace the frame of a
    state (``frames``), possibly only for the next n screenshots (``once``).
    """

    gold: int = CAPACITY
    price: int = PRICE
    state: str = "home"
    seed: int = 0
    frames: dict[str, Callable[[], Frame]] = field(default_factory=dict)
    once: list[Frame] = field(default_factory=list)
    # The dialog stays after the confirm (no payment).
    confirm_ignored: bool = False
    # The selection stays after the grass tap.
    deselect_ignored: bool = False
    # The wall points the game reacts to, and the one selected last.
    walls: dict[Point, str] = field(default_factory=lambda: {WALL_POINT: "w1"})
    selected_wall: str | None = None
    actions: list[tuple] = field(default_factory=list)
    size = SIZE

    def frame(self) -> Frame:
        if self.once:
            return self.once.pop(0)
        maker = self.frames.get(self.state)
        if maker is not None:
            return maker()
        if self.state == "home":
            return home(self.seed, self.gold)
        if self.state == "selected":
            return selected(self.seed, self.gold)
        return dialog(self.seed)

    def screenshot(self) -> Frame:
        self.actions.append(("screenshot",))
        return self.frame()

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        if self.state == "home" and point in self.walls:
            self.state = "selected"
            self.selected_wall = self.walls[point]
        elif (
            self.state == "selected"
            and abs(point.x - GOLD_BUTTON.x) <= 3
            and abs(point.y - GOLD_BUTTON.y) <= 3
        ):
            self.state = "dialog"
        elif self.state == "selected" and point == DESELECT_POINT and not self.deselect_ignored:
            self.state = "home"
        elif self.state == "dialog" and point == CONFIRM_POINT and not self.confirm_ignored:
            self.gold -= self.price
            self.state = "selected"
        elif self.state == "dialog" and point == DIALOG_X_POINT:
            self.state = "selected"

    @property
    def taps(self) -> list[Point]:
        return [action[1] for action in self.actions if action[0] == "tap"]


def upgrade_config(config: Config, **upgrade: object) -> Config:
    """``config`` for town hall 12 with a full gold storage of ``CAPACITY``."""
    farm = replace(config.farm, gold_capacity=CAPACITY)
    settings = {"town_hall_level": 12, "after_tap_s": 1.0, "verify_s": 6.0, **upgrade}
    return replace(config, farm=farm, upgrade=replace(config.upgrade, **settings))


def make(
    config: Config,
    game,
    clock: FakeClock,
    classifier,
    *,
    cursor: WallCursor | None = None,
    wall: str | None = None,
    cost_cap: int | None = 1_500_000,
    gold_reader=read_gold,
) -> Upgrade:
    files = load_upgrade_files(config)
    return Upgrade(
        config.upgrade,
        config.farm,
        files.layout,
        files.village.collect,
        classifier,
        game,
        read_gold=gold_reader,
        cost_cap=cost_cap,
        sleep=clock.sleep,
        clock=clock,
        cursor=cursor,
        wall=wall,
        capture=lambda frame, label: game.actions.append(("capture", label)),
    )
