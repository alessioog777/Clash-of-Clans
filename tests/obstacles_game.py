"""An offline village with obstacles for the tests of ``cocbot obstacles``.

The frames are ``upgrade_rig.home`` (scale 1.0) with a lawn and crops of real obstacles and
of the three real bars (``tests/data/obstacles``, no names). ``ObstacleGame`` is the device:
it answers taps as the game does and keeps the storages, the gems and the builder.
"""

import hashlib
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

import cv2
import numpy as np
import upgrade_rig
from fakes import FakeClock
from frames import SIZE, data, put, rig_classifier, shipped_layout

from cocbot.geometry import Frame, Point, Region
from cocbot.obstacles_config import ObstaclesConfig
from cocbot.obstacles_flow import ObstacleFlow
from cocbot.obstacles_look import Village
from cocbot.obstacles_state import ObstacleLog
from cocbot.upgrade_tap import UpgradeTapper
from cocbot.upgrade_view import view_fit

BAR_AT = Point(440, 512)
PRICES = {
    "bar_bush": 250,
    "bar_mushroom": 100,
    "bar_trunk": 1000,
    "bar_fir": 2000,
    "bar_tree": 7500,
    "bar_big_tree": 10_000,
    "bar_gem_box": 1000,
    "bar_clashmas_tree": 25_000,
}
REMOVE = Region(500, 555, 97, 95)
MOVE = Region(606, 555, 97, 95)
LAWN = Region(300, 120, 500, 380)
# The scale of the obstacle crops: the village of 22.12. 10:23 and of 19.12. 08:13.
CROP_SCALE = 1.055
A, B, C, D = Point(360, 180), Point(460, 260), Point(360, 340), Point(560, 180)

# Real obstacles in the rig's scenery crops, covered with grass.
SCENERY = (Point(292, 449), Point(864, 449), Point(895, 423), Point(260, 410))


def lawn(frame: Frame, region: Region = LAWN) -> None:
    rng = np.random.default_rng(5)
    noise = rng.integers(-6, 7, (region.h, region.w, 1))
    grass = np.clip(np.array([50, 160, 125]) + noise, 0, 255).astype(np.uint8)
    put(frame, grass, Point(region.x, region.y))


def obstacle_patch(name: str, scale: float) -> Frame:
    factor = scale / CROP_SCALE
    image = data(f"obstacles/{name}_1055.png")
    return cv2.resize(image, None, fx=factor, fy=factor, interpolation=cv2.INTER_AREA)


def put_obstacle(frame: Frame, name: str, centre: Point, scale: float = 1.0) -> None:
    """The crop ``name`` ("snow_bush") with the obstacle's middle at ``centre``."""
    patch = obstacle_patch(name, scale)
    put(frame, patch, Point(centre.x - patch.shape[1] // 2, centre.y - patch.shape[0] // 2))


def with_bar(frame: Frame, bar: str) -> Frame:
    put(frame, data(f"obstacles/{bar}.png"), BAR_AT)
    return frame


class Memo:
    """``fn(frame, ...)`` computed once per picture: a call looks at the same one often."""

    def __init__(self, fn: Callable) -> None:
        self._fn = fn
        self._known: dict[tuple, object] = {}

    def __call__(self, frame: Frame, *args: object) -> object:
        key = (hashlib.sha1(frame.tobytes()).digest(), repr(args))
        if key not in self._known:
            self._known[key] = self._fn(frame, *args)
        return self._known[key]


class FastClassifier:
    def __init__(self) -> None:
        self.classify = Memo(rig_classifier().classify)

    def __getattr__(self, name: str) -> object:
        return getattr(rig_classifier(), name)


CLASSIFIER = FastClassifier()
_view_fit = Memo(lambda frame: view_fit(frame, upgrade_rig.shipped_upgrade_layout().view_probes))


def speed_up(monkeypatch) -> None:
    """The readers of the routine, each computed once per picture."""
    from cocbot import obstacles_flow, obstacles_look, obstacles_pay, upgrade_tap

    shown = Memo(obstacles_look.bar_shown)
    for module in (obstacles_look, obstacles_pay):
        monkeypatch.setattr(module, "bar_shown", shown)
    monkeypatch.setattr(obstacles_flow, "read_bar", Memo(obstacles_flow.read_bar))
    monkeypatch.setattr(obstacles_flow, "find_obstacles", Memo(obstacles_flow.find_obstacles))
    monkeypatch.setattr(upgrade_tap, "view_fit", lambda frame, _probes: _view_fit(frame))
    monkeypatch.setattr(upgrade_tap, "selection", Memo(upgrade_tap.selection))


def config(**changes: object) -> ObstaclesConfig:
    values: dict = {
        "enabled": True,
        "dry_run": False,
        "max_per_call": 3,
        "max_per_day": 30,
        "max_price": 10_000,
        "interval_s": 1800,
        "backoff_s": 3600,
        "min_free_builders": 1,
        "reserve_gold": 0,
        "reserve_elixir": 0,
        "verify_s": 90,
    }
    return ObstaclesConfig(**{**values, **changes})


@dataclass
class ObstacleGame:
    """``obstacles``: where each stands, with its crop and the bar a tap on it shows
    ("": a tap there selects nothing)."""

    obstacles: dict[Point, tuple[str, str]]
    prices: dict[str, int] = field(default_factory=lambda: dict(PRICES))
    elixir: int = 6_500_000
    gold: int = 5_000_000
    gems: int = 2554
    free: int | None = 1
    # How long the builder needs, in seconds.
    work_s: float = 5.0
    clock: FakeClock = field(default_factory=FakeClock)
    selected: Point | None = None
    busy_until: float | None = None
    cancel_at: Point | None = None
    # What "Remove" does: "pay", "nothing", "gems", "half" (another price), "slow" (paid;
    # it stays selected, with "Cancel" in its bar, until the builder is done).
    on_remove: str = "pay"
    deselect_ignored: bool = False
    zoom: int = 0
    # Called with the game before each screenshot (to change it under the routine).
    before_shot: Callable[["ObstacleGame"], None] | None = None
    # Shown instead of the village while set.
    screen: Callable[[], Frame] | None = None
    on_tap: Callable[["ObstacleGame", Point], None] | None = None
    actions: list[tuple] = field(default_factory=list)
    shots: int = 0
    size = SIZE

    def builders(self) -> tuple[int, int] | None:
        if self.free is None:
            return None
        busy = self.busy_until is not None and self.clock() < self.busy_until
        return self.free - busy, 5

    def screenshot(self) -> Frame:
        self.shots += 1
        if self.before_shot is not None:
            self.before_shot(self)
        if self.cancel_at is not None and self.clock() >= self.busy_until:
            del self.obstacles[self.cancel_at]
            self.selected = self.cancel_at = None
        if self.screen is not None:
            return self.screen()
        if self.zoom:
            return upgrade_rig.zoomed(self.zoom, 0, self.gold, self.elixir)
        frame = upgrade_rig.home(0, self.gold, elixir=self.elixir)
        lawn(frame)
        for spot in SCENERY:
            lawn(frame, Region(spot.x - 26, spot.y - 26, 52, 52))
        for point, (name, _) in self.obstacles.items():
            put_obstacle(frame, name, point)
        if self.selected is not None:
            with_bar(frame, self.obstacles[self.selected][1])
        return frame

    def wheel(self, point: Point, notches: int) -> None:
        self.actions.append(("wheel", notches))
        self.zoom = min(max(self.zoom + notches, 0), 10)

    def swipe(self, *_: object) -> None:
        raise AssertionError("the obstacle routine never swipes")

    def tap(self, point: Point) -> None:
        self.actions.append(("tap", point))
        assert self.cancel_at is None, "a tap while the builder is at work"
        if self.on_tap is not None:
            self.on_tap(self, point)
        if self.selected is not None:
            bar = self.obstacles[self.selected][1]
            if inside(point, REMOVE) and bar in self.prices:
                self._remove(self.prices[bar])
                return
            assert not inside(point, MOVE), "Move was tapped"
        near = [p for p in self.obstacles if abs(p.x - point.x) < 12 and abs(p.y - point.y) < 12]
        if near:
            self.selected = near[0] if self.obstacles[near[0]][1] else None
        elif not self.deselect_ignored:
            self.selected = None

    def _remove(self, price: int) -> None:
        assert self.selected is not None
        if self.on_remove == "nothing":
            return
        if self.on_remove == "gems":
            self.gems -= 5
        elif self.obstacles[self.selected][1] == "bar_clashmas_tree":
            self.gold -= price
        else:
            self.elixir -= price // 2 if self.on_remove == "half" else price
        if self.on_remove == "slow":
            self.cancel_at, self.busy_until = self.selected, self.clock() + self.work_s
            return
        del self.obstacles[self.selected]
        self.selected = None
        self.busy_until = self.clock() + self.work_s

    @property
    def taps(self) -> list[Point]:
        return [action[1] for action in self.actions if action[0] == "tap"]

    @property
    def removes(self) -> int:
        return sum(1 for point in self.taps if inside(point, REMOVE))

    def flow(
        self,
        cfg: ObstaclesConfig | None = None,
        memory: ObstacleLog | None = None,
        device: object = None,
        saved: list | None = None,
    ) -> ObstacleFlow:
        used = self if device is None else device
        cfg = cfg if cfg is not None else config()
        collect = shipped_layout().collect
        tapper = UpgradeTapper(
            used, CLASSIFIER, upgrade_rig.shipped_upgrade_layout(), collect, self.clock,
            cost_cap=0,
        )  # fmt: skip
        village = Village(tapper, self.hud, min_free=cfg.min_free_builders, read_builders=self.read)
        return ObstacleFlow(
            used,
            village,
            collect,
            cfg,
            memory if memory is not None else ObstacleLog(None),
            save=lambda frame, label: saved.append((label, frame)) if saved is not None else None,
            sleep=self.clock.sleep,
            clock=self.clock,
            after_tap_s=0.8,
        )

    def hud(self, frame: Frame) -> dict[str, int | None]:
        read = upgrade_rig.read_storage
        return {"gold": read(frame, "gold"), "elixir": read(frame, "elixir"), "gems": self.gems}

    def read(self, _frame: Frame) -> tuple[int, int] | None:
        return self.builders()


def inside(point: Point, region: Region) -> bool:
    return region.x <= point.x < region.x + region.w and region.y <= point.y < region.y + region.h


def log_at(path: Path, wall: Callable[[], float]) -> ObstacleLog:
    return ObstacleLog(path / "obstacles.json", wall=wall)
