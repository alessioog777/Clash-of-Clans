"""The village routine: read the resource counters and tap the collect bubbles.

The geometry (where the counters are, what a bubble looks like, where a tap is allowed)
comes from ``config/village.toml``; the timing comes from the ``[village]`` section of the
configuration.
"""

import logging
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np

from cocbot.collect import (
    Bubble,
    BubbleKind,
    CollectLayout,
    detect_bubbles,
    is_covered,
    tap_order,
)
from cocbot.config import VillageConfig
from cocbot.counters import CounterSpec, load_digit_templates, read_counters
from cocbot.device import sends_input
from cocbot.errors import VisionError
from cocbot.geometry import Frame, MapPoint, Region, Size
from cocbot.hud_zoom import HudZoom
from cocbot.state import Resources, Screen
from cocbot.storage_fill import look_again
from cocbot.supervisor import TickContext, format_event
from cocbot.vision import (
    ScreenClassifier,
    parse_color,
    read_frame_size,
    read_layout_toml,
    resolve_template_path,
)

log = logging.getLogger("cocbot.supervisor")

COUNTER_NAMES = ("gold", "elixir", "dark_elixir", "gems")
MAX_MARGIN = 50
MAX_OVERLAY_TOLERANCE = 64
# A bubble this close to a tapped one after the tap is the same bubble: nothing happened.
NO_EFFECT_PX = 6


@dataclass(frozen=True)
class CounterLayout:
    specs: tuple[CounterSpec, ...]
    digits: Mapping[str, np.ndarray]
    min_score: float
    min_margin: float
    icon_tolerance: int


@dataclass(frozen=True)
class VillageLayout:
    collect: CollectLayout
    counters: CounterLayout


def read_resources(frame: Frame, layout: CounterLayout) -> dict[str, int | None]:
    """One read of the four counters of ``frame`` (None = not readable)."""
    return read_counters(
        frame,
        layout.specs,
        layout.digits,
        icon_tolerance=layout.icon_tolerance,
        min_score=layout.min_score,
        min_margin=layout.min_margin,
    )


def _table(value: object, where: str) -> Mapping[str, object]:
    if not isinstance(value, Mapping):
        raise VisionError(f"{where}: must be a table")
    return value


def _keys(table: Mapping[str, object], allowed: set[str], where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise VisionError(f"{where}: unknown key {unknown[0]!r}")
    missing = sorted(allowed - set(table))
    if missing:
        raise VisionError(f"{where}: missing key {missing[0]!r}")


def _tables(value: object, where: str) -> list[Mapping[str, object]]:
    if type(value) is not list or not value:
        raise VisionError(f"{where}: needs at least one entry")
    return [_table(item, where) for item in value]


def _region(value: object, size: Size, where: str) -> Region:
    if type(value) is not list or len(value) != 4 or any(type(v) is not int for v in value):
        raise VisionError(f"{where}: must be four integers [x, y, w, h]")
    region = Region(*value)
    try:
        region.require_inside(size)
    except ValueError as exc:
        raise VisionError(f"{where}: {exc}") from exc
    return region


def _fraction(value: object, where: str) -> float:
    if type(value) not in (int, float) or not 0 < value <= 1:
        raise VisionError(f"{where}: must be a number in (0, 1]")
    return float(value)


def _integer(value: object, low: int, high: int, where: str) -> int:
    if type(value) is not int or not low <= value <= high:
        raise VisionError(f"{where}: must be an integer between {low} and {high}")
    return value


def _load_bubble_image(path: Path, where: str) -> tuple[Frame, Frame]:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise VisionError(f"{where}: cannot read template {path}: {exc}") from exc
    try:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_UNCHANGED) if data else None
    except cv2.error:
        image = None
    if image is None:
        raise VisionError(f"{where}: template {path} is not a readable image")
    if image.dtype != np.uint8 or image.ndim != 3 or image.shape[2] != 4:
        raise VisionError(f"{where}: template {path} must be an 8-bit BGRA image (alpha = mask)")
    alpha = np.where(image[:, :, 3] > 0, 255, 0).astype(np.uint8)
    if not alpha.any():
        raise VisionError(f"{where}: template {path} has an empty mask (alpha is zero everywhere)")
    body = np.ascontiguousarray(image[:, :, :3])
    if float(body[alpha > 0].std()) < 2.0:
        raise VisionError(f"{where}: template {path} is flat inside its mask")
    return body, cv2.merge([alpha, alpha, alpha])


def _parse_bubble(
    table: Mapping[str, object], templates_dir: Path, probe: Region, where: str
) -> BubbleKind:
    _keys(table, {"kind", "template", "icon_min", "icon_max"}, where)
    kind = table["kind"]
    if type(kind) is not str or not kind:
        raise VisionError(f"{where}: 'kind' must be a non-empty string")
    where = f"{where} {kind!r}"
    image, mask = _load_bubble_image(
        resolve_template_path(templates_dir, table["template"], where), where
    )
    try:
        probe.require_inside(Size(image.shape[1], image.shape[0]))
    except ValueError as exc:
        raise VisionError(f"{where}: icon_probe does not fit the template: {exc}") from exc
    icon_min = parse_color(table["icon_min"], f"{where} icon_min")
    icon_max = parse_color(table["icon_max"], f"{where} icon_max")
    if any(low > high for low, high in zip(icon_min, icon_max, strict=True)):
        raise VisionError(f"{where}: icon_min must not exceed icon_max in any channel")
    return BubbleKind(kind, image, mask, icon_min, icon_max)


def _parse_collect(value: object, templates_dir: Path, size: Size, where: str) -> CollectLayout:
    table = _table(value, where)
    _keys(
        table,
        {
            "safe_region",
            "exclusions",
            "margin",
            "min_score",
            "icon_probe",
            "overlay_color",
            "overlay_tolerance",
            "overlay_max_area",
            "bubble",
        },
        where,
    )
    safe_region = _region(table["safe_region"], size, f"{where} safe_region")
    exclusions = table["exclusions"]
    if type(exclusions) is not list:
        raise VisionError(f"{where} exclusions: must be a list of regions")
    probe = _region(table["icon_probe"], size, f"{where} icon_probe")
    kinds: list[BubbleKind] = []
    for entry in _tables(table["bubble"], f"{where} bubble"):
        kind = _parse_bubble(entry, templates_dir, probe, f"{where} bubble")
        if any(kind.name == other.name for other in kinds):
            raise VisionError(f"{where}: duplicate bubble kind {kind.name!r}")
        if kind.image.shape[1] > safe_region.w or kind.image.shape[0] > safe_region.h:
            raise VisionError(f"{where}: bubble {kind.name!r} is larger than the safe region")
        kinds.append(kind)
    return CollectLayout(
        kinds=tuple(kinds),
        safe_region=safe_region,
        exclusions=tuple(
            _region(item, size, f"{where} exclusions[{index}]")
            for index, item in enumerate(exclusions)
        ),
        margin=_integer(table["margin"], 0, MAX_MARGIN, f"{where} margin"),
        min_score=_fraction(table["min_score"], f"{where} min_score"),
        icon_probe=probe,
        overlay_color=parse_color(table["overlay_color"], f"{where} overlay_color"),
        overlay_tolerance=_integer(
            table["overlay_tolerance"], 0, MAX_OVERLAY_TOLERANCE, f"{where} overlay_tolerance"
        ),
        overlay_max_area=_integer(
            table["overlay_max_area"], 1, safe_region.w * safe_region.h, f"{where} overlay_max_area"
        ),
    )


def _parse_counters(value: object, templates_dir: Path, size: Size, where: str) -> CounterLayout:
    table = _table(value, where)
    _keys(table, {"digits_dir", "min_score", "min_margin", "icon_tolerance", "counter"}, where)
    specs: list[CounterSpec] = []
    for entry in _tables(table["counter"], f"{where} counter"):
        _keys(entry, {"name", "region", "icon_probe", "icon_color"}, f"{where} counter")
        name = entry["name"]
        if type(name) is not str or name not in COUNTER_NAMES:
            raise VisionError(f"{where} counter: name must be one of {', '.join(COUNTER_NAMES)}")
        if any(name == other.name for other in specs):
            raise VisionError(f"{where}: duplicate counter {name!r}")
        prefix = f"{where} counter {name!r}"
        specs.append(
            CounterSpec(
                name,
                _region(entry["region"], size, f"{prefix} region"),
                _region(entry["icon_probe"], size, f"{prefix} icon_probe"),
                parse_color(entry["icon_color"], f"{prefix} icon_color"),
            )
        )
    missing = [name for name in COUNTER_NAMES if all(name != spec.name for spec in specs)]
    if missing:
        raise VisionError(f"{where}: counter {missing[0]!r} is missing")
    digits_dir = resolve_template_path(templates_dir, table["digits_dir"], f"{where} digits_dir")
    return CounterLayout(
        specs=tuple(specs),
        digits=load_digit_templates(digits_dir),
        min_score=_fraction(table["min_score"], f"{where} min_score"),
        min_margin=_fraction(table["min_margin"], f"{where} min_margin"),
        icon_tolerance=_integer(table["icon_tolerance"], 0, 255, f"{where} icon_tolerance"),
    )


def load_village_layout(path: Path, templates_dir: Path, size: Size) -> VillageLayout | None:
    """Read and fully validate the village layout file.

    The file is written for one frame size. For a backend with another frame size the
    result is None (and one warning): there is no village routine then.
    """
    data = read_layout_toml(path, "village layout")
    _keys(data, {"frame_size", "collect", "counters"}, str(path))
    frame_size = read_frame_size(data, path)
    if frame_size != size:
        log.warning(
            "village layout in %s is for %s frames, not %s: it is not used", path, frame_size, size
        )
        return None
    return VillageLayout(
        collect=_parse_collect(data["collect"], templates_dir, size, f"{path}: [collect]"),
        counters=_parse_counters(data["counters"], templates_dir, size, f"{path}: [counters]"),
    )


# After collecting the counters run up for a moment: so many further looks, so far apart, until
# two of them show the same. The next job may cover the counters for minutes.
RECOUNT_LOOKS = 4
RECOUNT_PAUSE_S = 0.5


class VillageRoutine:
    """Handler of the village screen. One instance lives for the whole run."""

    def __init__(
        self,
        cfg: VillageConfig,
        layout: VillageLayout,
        classifier: ScreenClassifier,
        *,
        sleep: Callable[[float], None] = time.sleep,
        needed: Sequence[str] = (),
    ) -> None:
        self._cfg = cfg
        self._layout = layout
        self._classifier = classifier
        self._sleep = sleep
        # Zooms out when a counter of ``needed`` (what the farm and the upgrade read) is
        # unreadable; without ``needed`` the HUD is only read.
        self._hud = HudZoom(
            needed,
            cfg.hud_zoom_interval_s,
            cfg.settle_s,
            cfg.after_tap_s,
            classifier,
            layout.collect,
            sleep=sleep,
        )
        # The last single read of every counter; a value counts once it was read twice.
        self._last_read: dict[str, int | None] = {}
        self._last_pass: float | None = None
        # Kinds whose tap changed nothing, with the time until which they are left alone.
        self._backoff_until: dict[str, float] = {}

    def run(self, ctx: TickContext) -> None:
        current = self._update_resources(ctx, ctx.frame)
        zoom = self._hud.check(ctx, current)
        if zoom.sent:
            # The frame of the tick is stale: read the fresh one, collect on the next tick.
            if zoom.frame is not None:
                self._update_resources(ctx, zoom.frame)
            return
        if self._collect_due(ctx):
            self._collect(ctx)

    def _update_resources(self, ctx: TickContext, frame: Frame) -> dict[str, int | None]:
        """Read the counters of ``frame``; returns this single read."""
        current = read_resources(frame, self._layout.counters)
        confirmed = {
            name: value
            for name, value in current.items()
            if value is not None and self._last_read.get(name) == value
        }
        self._last_read = current
        if current.get("gold") is not None or current.get("elixir") is not None:
            # A counter was read, so nothing covers the bars behind them.
            ctx.state.bars = look_again(frame, ctx.state.bars)
        resources = replace(ctx.state.resources, **confirmed)
        if resources != ctx.state.resources:
            ctx.state.resources = resources
            ctx.state.resources_at = ctx.now
            log.info(format_event("resources", **_resource_fields(resources)))
        return current

    def _collect_due(self, ctx: TickContext) -> bool:
        if not self._cfg.collect_enabled:
            return False
        if ctx.state.screen_age(ctx.now) < self._cfg.settle_s:
            return False
        return self._last_pass is None or ctx.now - self._last_pass >= self._cfg.collect_interval_s

    def _collect(self, ctx: TickContext) -> None:
        # Recorded before the first tap: an error in the pass must not cause a retry at once.
        self._last_pass = ctx.now
        if not sends_input(ctx.device):
            self._preview(ctx)
            return
        frame = ctx.frame
        tapped: list[str] = []
        try:
            while len(tapped) < self._cfg.max_taps_per_pass:
                if is_covered(frame, self._layout.collect):
                    # The HUD icons of the village also show beside a dialog-like box.
                    log.warning(format_event("collect_blocked", reason="overlay"))
                    break
                skip = [*tapped, *self._backed_off(ctx.now)]
                order = tap_order(detect_bubbles(frame, self._layout.collect), 1, skip)
                if not order:
                    break
                bubble = order[0]
                point = MapPoint.of(bubble.center())
                ctx.device.tap(point)
                tapped.append(bubble.kind)
                ctx.state.total_collect_taps += 1
                ctx.state.last_collect_at = ctx.now
                log.info(
                    format_event(
                        "collect_tap",
                        kind=bubble.kind,
                        x=point.x,
                        y=point.y,
                        score=f"{bubble.score:.3f}",
                    )
                )
                self._sleep(self._cfg.after_tap_s)
                frame = ctx.device.screenshot()
                screen = self._classifier.classify(frame).screen
                if screen is not Screen.VILLAGE:
                    # Whatever opened is the supervisor's business on the next tick.
                    log.warning(format_event("collect_aborted", screen=screen.value))
                    break
                if self._still_there(frame, bubble):
                    self._backoff_until[bubble.kind] = ctx.now + self._cfg.no_effect_backoff_s
                    log.warning(format_event("collect_no_effect", kind=bubble.kind))
            if tapped:
                self._recount(ctx, frame)
        finally:
            if tapped:
                log.info(format_event("collect_pass", taps=len(tapped)))

    def _recount(self, ctx: TickContext, frame: Frame) -> None:
        """Read the stock again after a pass; ``frame`` is the last one of the pass."""
        for look in range(RECOUNT_LOOKS + 1):
            if look:
                self._sleep(RECOUNT_PAUSE_S)
                frame = ctx.device.screenshot()
            if self._classifier.classify(frame).screen is not Screen.VILLAGE:
                return
            before = self._last_read
            if self._update_resources(ctx, frame) == before and look:
                return

    def _backed_off(self, now: float) -> list[str]:
        return [kind for kind, until in self._backoff_until.items() if now < until]

    def _preview(self, ctx: TickContext) -> None:
        """The pass of a dry run: what would be tapped on this frame, without any effect.

        Nothing was tapped, so no bubble can have vanished: the checks after a tap, the
        no-effect backoff and the tap counters of the state do not apply.
        """
        layout = self._layout.collect
        if is_covered(ctx.frame, layout):
            log.warning(format_event("collect_blocked", reason="overlay"))
            return
        order = tap_order(
            detect_bubbles(ctx.frame, layout),
            self._cfg.max_taps_per_pass,
            self._backed_off(ctx.now),
        )
        for bubble in order:
            point = MapPoint.of(bubble.center())
            ctx.device.tap(point)
            log.info(
                format_event(
                    "collect_would_tap",
                    kind=bubble.kind,
                    x=point.x,
                    y=point.y,
                    score=f"{bubble.score:.3f}",
                )
            )

    def _still_there(self, frame: Frame, tapped: Bubble) -> bool:
        return any(
            bubble.kind == tapped.kind
            and abs(bubble.box.x - tapped.box.x) <= NO_EFFECT_PX
            and abs(bubble.box.y - tapped.box.y) <= NO_EFFECT_PX
            for bubble in detect_bubbles(frame, self._layout.collect)
        )


def _resource_fields(resources: Resources) -> dict[str, object]:
    return {
        name: "unknown" if getattr(resources, name) is None else getattr(resources, name)
        for name in COUNTER_NAMES
    }


def format_resources(values: Mapping[str, int | None]) -> list[str]:
    """One ``name: value`` line per counter, in the order of the HUD."""
    return [
        f"{name}: {'unknown' if values.get(name) is None else values[name]}"
        for name in COUNTER_NAMES
    ]
