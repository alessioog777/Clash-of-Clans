"""Template matching and the data-driven screen classifier."""

import logging
from collections.abc import Collection, Mapping, Sequence
from dataclasses import dataclass, field, replace
from pathlib import Path

import cv2
import numpy as np

from cocbot import scaled
from cocbot.config import VisionConfig
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.layout_file import parse_color as parse_color
from cocbot.layout_file import parse_point, parse_region
from cocbot.layout_file import read_frame_size as read_frame_size
from cocbot.layout_file import read_layout_toml as read_layout_toml
from cocbot.layout_file import resolve_template_path as resolve_template_path
from cocbot.state import Screen

log = logging.getLogger(__name__)

TEMPLATES_DIR = Path(__file__).parent / "assets" / "templates"
DEFAULT_COLOR_TOLERANCE = 6
MAX_COLOR_TOLERANCE = 64
MAX_PRIORITY = 100
# A flat template has no structure to correlate with (the normalised score is undefined).
MIN_TEMPLATE_STDDEV = 2.0
# A frame flatter than this in every channel is blank (a window that is not drawn yet), not
# a screen: the clouds, the flattest real screen, have 6 and more.
MIN_FRAME_STDDEV = 2.0


@dataclass(frozen=True)
class Template:
    name: str
    image: Frame


@dataclass(frozen=True)
class MatchResult:
    score: float
    location: Point  # top-left corner of the best match, in frame coordinates
    # In a scaled picture: what matched, when that is the template in another size. The
    # ``location`` is then the one a template of the usual size has around the same middle.
    image: Frame | None = field(default=None, compare=False)


@dataclass(frozen=True)
class Anchor:
    """One piece of evidence for a screen: a template or a colour inside ``region``.

    A template anchor scores the best normalised correlation of ``template`` and of every
    entry of ``alternatives`` (the same element in another size or look). With ``max_diff`` a
    template whose mean absolute difference to the frame at the best location is larger
    scores 0.0: correlation alone also accepts a dimmed copy. A colour anchor
    (``color`` set, ``template`` None) scores the share of region pixels whose every
    channel lies within ``tolerance`` of ``color`` (BGR).
    """

    name: str
    template: Template | None
    region: Region
    threshold: float
    alternatives: tuple[Template, ...] = ()
    max_diff: float | None = None
    color: tuple[int, int, int] | None = None
    tolerance: int = DEFAULT_COLOR_TOLERANCE


@dataclass(frozen=True)
class ScreenDefinition:
    screen: Screen
    anchors: tuple[Anchor, ...]
    # Among the matched screens only those with the highest priority compete.
    priority: int = 0
    # Where to tap to leave this screen, if that is a single safe button.
    tap: Point | None = None
    # Instead of ``tap``: the name of a template anchor whose match is that button.
    tap_anchor: str | None = None


@dataclass(frozen=True)
class ScreenScore:
    screen: Screen
    score: float
    matched: bool
    anchor_scores: tuple[tuple[str, float], ...]


@dataclass(frozen=True)
class Classification:
    screen: Screen
    score: float
    details: tuple[ScreenScore, ...]
    # Tap point of the winning screen's definition, if it has one.
    tap: Point | None = None


def _require_image(image: object, what: str) -> None:
    if (
        not isinstance(image, np.ndarray)
        or image.dtype != np.uint8
        or image.ndim != 3
        or image.shape[2] != 3
        or image.shape[0] < 1
        or image.shape[1] < 1
    ):
        raise VisionError(f"{what} must be a uint8 BGR image of shape (height, width, 3)")


def template_from_array(name: str, image: Frame) -> Template:
    _require_image(image, f"template {name!r}")
    if float(image.std()) < MIN_TEMPLATE_STDDEV:
        raise VisionError(f"template {name!r} is flat (almost one colour) and cannot be matched")
    return Template(name=name, image=image)


def load_template(path: Path) -> Template:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise VisionError(f"cannot read template {path}: {exc}") from exc
    try:
        image = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR) if data else None
    except cv2.error:
        image = None
    if image is None:
        raise VisionError(f"template {path} is not a readable image")
    return template_from_array(path.name, image)


def match_in_region(frame: Frame, template: Template, region: Region) -> MatchResult:
    """Search ``template`` inside ``region`` of ``frame`` (normalised cross-correlation)."""
    _require_image(frame, "frame")
    try:
        region.require_inside(Size(frame.shape[1], frame.shape[0]))
    except ValueError as exc:
        raise VisionError(str(exc)) from exc
    height, width = template.image.shape[:2]
    if width > region.w or height > region.h:
        raise VisionError(
            f"template {template.name!r} ({width}x{height}) is larger than its region "
            f"({region.w}x{region.h})"
        )
    region = scaled.room(region, template.image, Size(frame.shape[1], frame.shape[0]))
    crop = region.crop(frame)
    if int(crop.max()) == int(crop.min()):
        return MatchResult(0.0, Point(region.x, region.y))
    score, x, y, image = scaled.match(crop, template.image)
    return MatchResult(max(-1.0, min(1.0, score)), Point(region.x + x, region.y + y), image)


def difference(frame: Frame, template: Template, match: MatchResult, lit: bool = False) -> float:
    """The mean absolute difference of ``template`` and the frame at ``match``."""
    image = template.image if match.image is None else match.image
    dx, dy = scaled.offset(image, template.image)
    x, y = match.location.x - dx, match.location.y - dy
    return scaled.difference(frame[y : y + image.shape[0], x : x + image.shape[1]], image, lit)


def color_fraction(
    frame: Frame, region: Region, color: tuple[int, int, int], tolerance: int
) -> float:
    """Share of the pixels of ``region`` whose every channel is within ``tolerance``."""
    _require_image(frame, "frame")
    try:
        region.require_inside(Size(frame.shape[1], frame.shape[0]))
    except ValueError as exc:
        raise VisionError(str(exc)) from exc
    low = tuple(max(0, channel - tolerance) for channel in color)
    high = tuple(min(255, channel + tolerance) for channel in color)
    near = cv2.inRange(np.ascontiguousarray(region.crop(frame)), low, high)
    return float(np.count_nonzero(near)) / near.size


def anchor_score(frame: Frame, anchor: Anchor) -> float:
    """Score of one anchor on ``frame``, in [-1, 1] (colour anchors: [0, 1])."""
    if anchor.color is not None:
        return color_fraction(frame, anchor.region, anchor.color, anchor.tolerance)
    if anchor.template is None:
        raise VisionError(f"anchor {anchor.name!r} has neither a template nor a colour")
    best = -1.0
    for template in (anchor.template, *anchor.alternatives):
        result = match_in_region(frame, template, anchor.region)
        score = result.score
        limit = anchor.max_diff
        if limit is not None and difference(frame, template, result, lit=True) > limit:
            score = 0.0
        best = max(best, score)
    return best


def _most(frame: Frame, anchor: Anchor, looks: dict[Region, scaled.Look]) -> float:
    """In a scaled picture: no less than ``anchor_score``, told in a fraction of its time;
    infinite when only ``anchor_score`` can tell. ``looks``: those at this frame so far."""
    area, size = anchor.region, Size(frame.shape[1], frame.shape[0])
    if anchor.template is None or area.crop(frame).shape[:2] != (area.h, area.w):
        return float("inf")
    most = 0.0
    for template in (anchor.template, *anchor.alternatives):
        region = scaled.room(area, template.image, size)
        if region not in looks:
            looks[region] = scaled.Look(region.crop(frame))
        most = max(most, looks[region].most(template.image))
    return most


class ScreenClassifier:
    """Decide which known screen a frame shows.

    A screen matches when every anchor reaches its own threshold. ``min_score`` is the
    threshold for anchors that are given without one (threshold <= 0).
    """

    def __init__(
        self,
        definitions: Sequence[ScreenDefinition],
        min_score: float = 0.85,
        ambiguity_margin: float = 0.05,
    ) -> None:
        if not 0 < min_score <= 1:
            raise VisionError(f"min_score must be in (0, 1], got {min_score}")
        if not 0 <= ambiguity_margin <= 0.5:
            raise VisionError(f"ambiguity_margin must be in [0, 0.5], got {ambiguity_margin}")
        seen: set[Screen] = set()
        for definition in definitions:
            if definition.screen is Screen.UNKNOWN:
                raise VisionError("the 'unknown' screen cannot have a definition")
            if definition.screen in seen:
                raise VisionError(f"duplicate definition for screen {definition.screen.value!r}")
            if not definition.anchors:
                raise VisionError(f"screen {definition.screen.value!r} has no anchors")
            if definition.tap_anchor is not None and not any(
                anchor.name == definition.tap_anchor and anchor.template is not None
                for anchor in definition.anchors
            ):
                raise VisionError(
                    f"screen {definition.screen.value!r}: tap_anchor "
                    f"{definition.tap_anchor!r} is not one of its template anchors"
                )
            seen.add(definition.screen)
        self._definitions = tuple(definitions)
        self.min_score = min_score
        self.ambiguity_margin = ambiguity_margin

    @property
    def has_definitions(self) -> bool:
        """False when no screen is defined, i.e. every frame is classified as unknown."""
        return bool(self._definitions)

    def defines(self, screen: Screen) -> bool:
        """Whether ``screen`` has a definition; one without is never recognised."""
        return any(definition.screen is screen for definition in self._definitions)

    def _score(self, frame: Frame, definition: ScreenDefinition) -> ScreenScore:
        scores: dict[int, float] = {}
        matched = True
        for n in _order(definition) if scaled.active() else range(len(definition.anchors)):
            anchor = definition.anchors[n]
            with scaled.reading_scaled(scaled.active() and matched):
                scores[n] = anchor_score(frame, anchor)
            threshold = anchor.threshold if anchor.threshold > 0 else self.min_score
            matched = matched and scores[n] >= threshold
        named = tuple((a.name, scores[n]) for n, a in enumerate(definition.anchors))
        return ScreenScore(definition.screen, min(scores.values()), matched, named)

    def _look(
        self, frame: Frame, definition: ScreenDefinition, looks: dict[Region, scaled.Look]
    ) -> ScreenScore | float:
        """In a scaled picture: the score of a screen that matches, for any other no less than
        its score. Its first anchor that is missing settles it, mostly without a full search."""
        read = {}
        for n in _order(definition):
            anchor = definition.anchors[n]
            threshold = anchor.threshold if anchor.threshold > 0 else self.min_score
            most = _most(frame, anchor, looks)
            if most >= threshold:
                most = read[n] = anchor_score(frame, anchor)
            if most < threshold:
                return most
        named = tuple((a.name, read[n]) for n, a in enumerate(definition.anchors))
        return ScreenScore(definition.screen, min(read.values()), True, named)

    def _seen(self, frame: Frame) -> tuple[ScreenScore, ...]:
        """The scores in a scaled picture: of the screens that match, or else of those that may
        have the best score of all."""
        looks: dict[Region, scaled.Look] = {}
        seen = [self._look(frame, definition, looks) for definition in self._definitions]
        matched = tuple(one for one in seen if isinstance(one, ScreenScore))
        if matched:
            return matched
        found: list[ScreenScore] = []
        limits = sorted(enumerate(seen), key=lambda one: one[1], reverse=True)
        for number, limit in limits:
            if found and limit <= max(score.score for score in found):
                break
            found.append(replace(self._score(frame, self._definitions[number]), matched=False))
        return tuple(found)

    def shows(self, frame: Frame, screens: Collection[Screen]) -> bool:
        """Whether every anchor of one of ``screens`` matches ``frame``.

        Only these definitions are scored, which takes a few milliseconds, and nothing
        else is looked at: a second look right before a tap, after ``classify`` said yes.
        """
        _require_image(frame, "frame")
        wanted = [definition for definition in self._definitions if definition.screen in screens]
        if scaled.active():
            looks: dict[Region, scaled.Look] = {}
            return any(isinstance(self._look(frame, one, looks), ScreenScore) for one in wanted)
        return any(self._score(frame, definition).matched for definition in wanted)

    def classify(self, frame: Frame, *, every: bool = False) -> Classification:
        """Which screen ``frame`` shows. In a scaled picture the details are only those of the
        screens that decide it, unless ``every`` asks for all of them (three times as slow)."""
        _require_image(frame, "frame")
        if float(cv2.meanStdDev(frame)[1].max()) < MIN_FRAME_STDDEV:
            return Classification(Screen.UNKNOWN, 0.0, ())
        if scaled.active() and not every:
            details = self._seen(frame)
        else:
            details = tuple(self._score(frame, definition) for definition in self._definitions)
        if not details:
            return Classification(Screen.UNKNOWN, 0.0, details)
        best_seen = max(detail.score for detail in details)
        matched = sorted((d for d in details if d.matched), key=lambda d: d.score, reverse=True)
        if not matched:
            return Classification(Screen.UNKNOWN, best_seen, details)
        # A modal dialog leaves the screen below it visible: the higher priority wins.
        by_screen = {definition.screen: definition for definition in self._definitions}
        top = max(by_screen[detail.screen].priority for detail in matched)
        matched = [detail for detail in matched if by_screen[detail.screen].priority == top]
        best = matched[0]
        if len(matched) > 1 and best.score - matched[1].score <= self.ambiguity_margin:
            return Classification(Screen.UNKNOWN, best.score, details)
        tap = _tap_point(frame, by_screen[best.screen])
        return Classification(best.screen, best.score, details, tap)


def _order(definition: ScreenDefinition) -> list[int]:
    """The numbers of the anchors, texts last: those are looked for in many sizes."""
    images = [a.template.image if a.template else None for a in definition.anchors]
    return sorted(
        range(len(images)), key=lambda n: images[n] is not None and scaled.is_text(images[n])
    )


def _tap_point(frame: Frame, definition: ScreenDefinition) -> Point | None:
    """Where to tap to leave the screen: its fixed point or the middle of an anchor's match."""
    if definition.tap_anchor is None:
        return definition.tap
    # The classifier checked that this anchor exists and has a template.
    anchor = next(a for a in definition.anchors if a.name == definition.tap_anchor)
    templates = (anchor.template, *anchor.alternatives)
    matches = [match_in_region(frame, template, anchor.region) for template in templates]
    index = max(range(len(matches)), key=lambda i: matches[i].score)
    height, width = templates[index].image.shape[:2]
    location = matches[index].location
    return Point(location.x + width // 2, location.y + height // 2)


def _require_keys(table: Mapping[str, object], allowed: set[str], where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise VisionError(f"{where}: unknown key {unknown[0]!r}")


def _parse_templates(
    value: object, templates_dir: Path, region: Region, where: str
) -> list[Template]:
    names = [value] if type(value) is str else value
    if type(names) is not list or not names:
        raise VisionError(f"{where}: 'template' must be a path or a non-empty list of paths")
    templates: list[Template] = []
    for relative in names:
        template = load_template(resolve_template_path(templates_dir, relative, where))
        height, width = template.image.shape[:2]
        if width > region.w or height > region.h:
            raise VisionError(
                f"{where}: template {relative!r} ({width}x{height}) is larger than its region "
                f"({region.w}x{region.h})"
            )
        templates.append(template)
    return templates


_ANCHOR_KEYS = {"name", "template", "region", "threshold", "max_diff", "color", "tolerance"}


def _parse_anchor(
    table: object, templates_dir: Path, vision: VisionConfig, size: Size, where: str
) -> Anchor:
    if not isinstance(table, Mapping):
        raise VisionError(f"{where}: anchor must be a table")
    _require_keys(table, _ANCHOR_KEYS, where)
    name = table.get("name")
    if type(name) is not str or not name:
        raise VisionError(f"{where}: anchor needs a non-empty 'name'")
    where = f"{where} anchor {name!r}"
    if ("template" in table) == ("color" in table):
        raise VisionError(f"{where}: needs exactly one of 'template' and 'color'")
    region = parse_region(table.get("region"), size, where)
    threshold = table.get("threshold", vision.min_score)
    if type(threshold) not in (int, float) or not 0 < threshold <= 1:
        raise VisionError(f"{where}: threshold must be a number in (0, 1]")
    if "color" in table:
        if "max_diff" in table:
            raise VisionError(f"{where}: 'max_diff' belongs to a template anchor")
        tolerance = table.get("tolerance", DEFAULT_COLOR_TOLERANCE)
        if type(tolerance) is not int or not 0 <= tolerance <= MAX_COLOR_TOLERANCE:
            raise VisionError(
                f"{where}: tolerance must be an integer between 0 and {MAX_COLOR_TOLERANCE}"
            )
        color = parse_color(table["color"], where)
        return Anchor(name, None, region, float(threshold), color=color, tolerance=tolerance)
    if "tolerance" in table:
        raise VisionError(f"{where}: 'tolerance' belongs to a colour anchor")
    max_diff = table.get("max_diff")
    if max_diff is not None:
        if type(max_diff) not in (int, float) or not 0 < max_diff <= 255:
            raise VisionError(f"{where}: max_diff must be a number in (0, 255]")
        max_diff = float(max_diff)
    templates = _parse_templates(table["template"], templates_dir, region, where)
    return Anchor(
        name,
        templates[0],
        region,
        float(threshold),
        alternatives=tuple(templates[1:]),
        max_diff=max_diff,
    )


def _parse_screen(
    table: object, templates_dir: Path, vision: VisionConfig, size: Size, path: Path
) -> ScreenDefinition:
    if not isinstance(table, Mapping):
        raise VisionError(f"{path}: every screen must be a table")
    valid_ids = [screen.value for screen in Screen if screen is not Screen.UNKNOWN]
    screen_id = table.get("id")
    where = f"{path}: screen {screen_id!r}"
    _require_keys(table, {"id", "anchor", "priority", "tap", "tap_anchor"}, where)
    if type(screen_id) is not str or screen_id not in valid_ids:
        raise VisionError(f"{where}: id must be one of {', '.join(valid_ids)}")
    priority = table.get("priority", 0)
    if type(priority) is not int or not 0 <= priority <= MAX_PRIORITY:
        raise VisionError(f"{where}: priority must be an integer between 0 and {MAX_PRIORITY}")
    tap = parse_point(table["tap"], size, where) if "tap" in table else None
    anchor_tables = table.get("anchor", [])
    if type(anchor_tables) is not list or not anchor_tables:
        raise VisionError(f"{where}: needs at least one [[screen.anchor]]")
    anchors: list[Anchor] = []
    for anchor_table in anchor_tables:
        anchor = _parse_anchor(anchor_table, templates_dir, vision, size, where)
        if any(existing.name == anchor.name for existing in anchors):
            raise VisionError(f"{where}: duplicate anchor name {anchor.name!r}")
        anchors.append(anchor)
    tap_anchor = table.get("tap_anchor")
    if tap_anchor is not None:
        if tap is not None:
            raise VisionError(f"{where}: needs at most one of 'tap' and 'tap_anchor'")
        if not any(a.name == tap_anchor and a.template is not None for a in anchors):
            raise VisionError(f"{where}: tap_anchor must name a template anchor of the screen")
    return ScreenDefinition(Screen(screen_id), tuple(anchors), priority, tap, tap_anchor)


def load_screens(
    path: Path, templates_dir: Path, vision: VisionConfig, size: Size
) -> list[ScreenDefinition]:
    """Read and fully validate the screen definitions file.

    The file is written for one frame size (``frame_size``). For a backend with another
    frame size it yields no definitions (and one warning) instead of wrong ones.
    """
    data = read_layout_toml(path, "screens file")
    _require_keys(data, {"frame_size", "screen"}, str(path))
    tables = data.get("screen", [])
    if type(tables) is not list:
        raise VisionError(f"{path}: 'screen' must be an array of tables ([[screen]])")
    if not tables and "frame_size" not in data:
        return []
    frame_size = read_frame_size(data, path)
    if frame_size != size:
        log.warning(
            "screen definitions in %s are for %s frames, not %s: none is used",
            path,
            frame_size,
            size,
        )
        return []
    definitions: list[ScreenDefinition] = []
    for table in tables:
        definition = _parse_screen(table, templates_dir, vision, size, path)
        if any(existing.screen is definition.screen for existing in definitions):
            raise VisionError(f"{path}: screen {definition.screen.value!r}: duplicate screen id")
        definitions.append(definition)
    return definitions
