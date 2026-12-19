"""An offline rig for ``cocbot upgrade``: the recorded flow, rebuilt from committed crops.

Every frame is a synthetic village (``frames.village_frame``) with crops of the recorded
game (``tests/data/upgrade``, no names) pasted where the game showed them: the scenery
around both view probes (with the grass of the deselect point), the builder counter, the
bar of a selected wall and the wall upgrade dialog. The view crops come from a zoomed-out
frame: "zo2" is the reference view, "zr" the view after a reload (zoomed out as far as
the wheel went there: scale 1.045, 27 pixels lower), "s5x01" the default view after
loading and "zin1" one notch in. The rig's device serves the frame of the state the game
would be in and changes state on the taps and wheel turns the game would react to, so a
whole call of the routine runs without the game. Any zoom above 0 shows a village
without the probes (another texture for each step).

The bars were recorded in the German game; their banner ("Mauer (Level 10)") is covered
with the English one of ``captures/en`` e07 (``banner_e07``: "Wall (Level 10)" over the
map, a gold bubble on its last letters as recorded), at the place of the old banner. The
dialog crops (e08: wall, e03: archer tower) are English.

The gold value is written into the last pixels of a frame (``read_gold`` reads it back):
no two committed counter strips differ by a wall's price.
"""

from collections.abc import Callable
from dataclasses import dataclass, field, replace

import numpy as np
from fakes import FakeClock
from frames import REPO_ROOT, SIZE, data, put, shipped_layout, template, village_frame

from cocbot.config import Config
from cocbot.geometry import Frame, Point
from cocbot.upgrade import Upgrade, WallCursor
from cocbot.upgrade_layout import CONFIRM_POINT, DIALOG_X_POINT, UpgradeLayout, load_layout
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_view import ViewFit, view_fit
from cocbot.vision import TEMPLATES_DIR

PRICE = 250_000
CAPACITY = 14_000_000
# On the reference view (config/upgrade.toml).
WALL_POINT = Point(759, 226)
DESELECT_POINT = Point(941, 419)
GOLD_BUTTON = Point(652, 603)
VIEW_LEFT_AT = Point(135, 378)
VIEW_RIGHT_AT = Point(845, 360)
# The deepest zoom of the rig's game (ten notches in, as measured).
MAX_ZOOM = 10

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


# Bars of a selected wall, and where their banner sits inside the bar crop.
WALL_BARS = ("bar_s5x10", "bar_zr")
BANNER_IN_BAR = Point(190, 3)


def put_bar(frame: Frame, bar: str, at: Point) -> Frame:
    """The bar crop ``bar`` at ``at``; a wall bar gets the English banner."""
    put(frame, data(f"upgrade/{bar}.png"), at)
    if bar in WALL_BARS:
        banner_at = Point(at.x + BANNER_IN_BAR.x, at.y + BANNER_IN_BAR.y)
        put(frame, data("upgrade/banner_e07.png"), banner_at)
    return frame


def put_view(frame: Frame, view: str) -> Frame:
    """The scenery around both view probes, as ``view`` showed it."""
    put(frame, data(f"upgrade/view_left_{view}.png"), VIEW_LEFT_AT)
    put(frame, data(f"upgrade/view_right_{view}.png"), VIEW_RIGHT_AT)
    return frame


def home(
    seed: int = 0,
    gold: int | None = CAPACITY,
    *,
    builders: bool = True,
    counters: dict[str, str | None] | None = None,
    view: str = "zo2",
) -> Frame:
    """The plain village, zoomed out as ``view`` showed it, nothing selected
    (``counters``: strips of the HUD counters, as ``frames.village_frame`` takes them)."""
    frame = put_view(village_frame(seed, counters=counters), view)
    if builders:
        put(frame, data("upgrade/builders_s5x01.png"), Point(1060, 560))
    return with_gold(frame, gold)


def zoomed(zoom: int, seed: int = 0, gold: int | None = CAPACITY) -> Frame:
    """The plain village ``zoom`` notches in from the zoomed-out view: no view probe."""
    frame = village_frame(seed + 100 + zoom)
    put(frame, data("upgrade/builders_s5x01.png"), Point(1060, 560))
    return with_gold(frame, gold)


def selected(
    seed: int = 0,
    gold: int | None = CAPACITY,
    *,
    bar: str = "bar_s5x10",
    counters: dict[str, str | None] | None = None,
    view: str = "zo2",
) -> Frame:
    """A wall selected: its banner and button bar over the village."""
    frame = home(seed, gold, counters=counters, view=view)
    put_bar(frame, bar, Point(280 if bar == "bar_s5x10" else 120, 515))
    # The crop of the bar holds map above and beside its buttons; the game shows the shore
    # rocks of the left probe there.
    left = data(f"upgrade/view_left_{view}.png")
    put(frame, left[: 555 - VIEW_LEFT_AT.y, : 300 - VIEW_LEFT_AT.x], VIEW_LEFT_AT)
    return frame


_FITS: dict[str, ViewFit] = {}


def shipped_upgrade_layout() -> UpgradeLayout:
    collect = shipped_layout().collect
    path = REPO_ROOT / "config" / "upgrade.toml"
    return load_layout(path, TEMPLATES_DIR, collect.safe_region, collect.exclusions)


def at(view: str, point: Point) -> Point:
    """``point`` of the reference view where the routine finds it on ``view``."""
    if view not in _FITS:
        _FITS[view] = view_fit(home(view=view), shipped_upgrade_layout().view_probes)
    fit = _FITS[view]
    assert fit.ok, view
    return fit.map(point)


def dialog(seed: int = 0, *, lower: str = "dialog_lower_e08", title: str = "title_e08") -> Frame:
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
    # The view the village shows when zoomed out, and how many notches it is zoomed in.
    view: str = "zo2"
    zoom: int = 0
    # The game takes no wheel turn (posted input swallowed).
    wheel_ignored: bool = False
    max_zoom: int = MAX_ZOOM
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
        if self.state == "home" and self.zoom:
            return zoomed(self.zoom, self.seed, self.gold)
        maker = self.frames.get(self.state)
        if maker is not None:
            return maker()
        if self.state == "home":
            return home(self.seed, self.gold, view=self.view)
        if self.state == "selected":
            return selected(self.seed, self.gold, view=self.view)
        return dialog(self.seed)

    def screenshot(self) -> Frame:
        self.actions.append(("screenshot",))
        return self.frame()

    def wheel(self, point: Point, notches: int) -> None:
        self.actions.append(("wheel", point, notches))
        if not self.wheel_ignored:
            self.zoom = min(max(self.zoom + notches, 0), self.max_zoom)

    def _on(self, point: Point, reference: Point) -> bool:
        target = at(self.view, reference)
        return not self.zoom and abs(point.x - target.x) <= 1 and abs(point.y - target.y) <= 1

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        wall = next((n for ref, n in self.walls.items() if self._on(point, ref)), None)
        if self.state == "home" and wall is not None:
            self.state = "selected"
            self.selected_wall = wall
        elif (
            self.state == "selected"
            and abs(point.x - GOLD_BUTTON.x) <= 3
            and abs(point.y - GOLD_BUTTON.y) <= 3
        ):
            self.state = "dialog"
        elif (
            self.state == "selected"
            and self._on(point, DESELECT_POINT)
            and not self.deselect_ignored
        ):
            self.state = "home"
        elif self.state == "dialog" and point == CONFIRM_POINT and not self.confirm_ignored:
            self.gold -= self.price
            self.state = "selected"
        elif self.state == "dialog" and point == DIALOG_X_POINT:
            self.state = "selected"

    @property
    def taps(self) -> list[Point]:
        return [action[1] for action in self.actions if action[0] == "tap"]

    @property
    def wheels(self) -> list[int]:
        return [action[2] for action in self.actions if action[0] == "wheel"]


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
