"""Template matching and the data-driven screen classifier."""

import math
import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot.config import VisionConfig
from cocbot.errors import VisionError
from cocbot.geometry import Frame, Point, Region, Size
from cocbot.state import Screen

TEMPLATES_DIR = Path(__file__).parent / "assets" / "templates"
# A flat template has no structure to correlate with (the normalised score is undefined).
MIN_TEMPLATE_STDDEV = 2.0


@dataclass(frozen=True)
class Template:
    name: str
    image: Frame


@dataclass(frozen=True)
class MatchResult:
    score: float
    location: Point  # top-left corner of the best match, in frame coordinates


@dataclass(frozen=True)
class Anchor:
    name: str
    template: Template
    region: Region
    threshold: float


@dataclass(frozen=True)
class ScreenDefinition:
    screen: Screen
    anchors: tuple[Anchor, ...]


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
    crop = region.crop(frame)
    if int(crop.max()) == int(crop.min()):
        return MatchResult(0.0, Point(region.x, region.y))
    result = cv2.matchTemplate(crop, template.image, cv2.TM_CCOEFF_NORMED)
    result = np.nan_to_num(result, nan=0.0, posinf=0.0, neginf=0.0)
    _, best, _, best_location = cv2.minMaxLoc(result)
    score = float(best)
    if not math.isfinite(score):
        score = 0.0
    score = max(-1.0, min(1.0, score))
    return MatchResult(
        score, Point(region.x + int(best_location[0]), region.y + int(best_location[1]))
    )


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
            seen.add(definition.screen)
        self._definitions = tuple(definitions)
        self.min_score = min_score
        self.ambiguity_margin = ambiguity_margin

    @property
    def has_definitions(self) -> bool:
        """False when no screen is defined, i.e. every frame is classified as unknown."""
        return bool(self._definitions)

    def _score(self, frame: Frame, definition: ScreenDefinition) -> ScreenScore:
        anchor_scores: list[tuple[str, float]] = []
        matched = True
        for anchor in definition.anchors:
            score = match_in_region(frame, anchor.template, anchor.region).score
            threshold = anchor.threshold if anchor.threshold > 0 else self.min_score
            matched = matched and score >= threshold
            anchor_scores.append((anchor.name, score))
        lowest = min(score for _, score in anchor_scores)
        return ScreenScore(definition.screen, lowest, matched, tuple(anchor_scores))

    def classify(self, frame: Frame) -> Classification:
        _require_image(frame, "frame")
        details = tuple(self._score(frame, definition) for definition in self._definitions)
        if not details:
            return Classification(Screen.UNKNOWN, 0.0, details)
        best_seen = max(detail.score for detail in details)
        matched = sorted((d for d in details if d.matched), key=lambda d: d.score, reverse=True)
        if not matched:
            return Classification(Screen.UNKNOWN, best_seen, details)
        best = matched[0]
        if len(matched) > 1 and best.score - matched[1].score <= self.ambiguity_margin:
            return Classification(Screen.UNKNOWN, best.score, details)
        return Classification(best.screen, best.score, details)


def _require_keys(table: Mapping[str, object], allowed: set[str], where: str) -> None:
    unknown = sorted(set(table) - allowed)
    if unknown:
        raise VisionError(f"{where}: unknown key {unknown[0]!r}")


def _parse_region(value: object, size: Size, where: str) -> Region:
    if type(value) is not list or len(value) != 4 or any(type(v) is not int for v in value):
        raise VisionError(f"{where}: region must be four integers [x, y, w, h]")
    region = Region(*value)
    try:
        region.require_inside(size)
    except ValueError as exc:
        raise VisionError(f"{where}: {exc}") from exc
    return region


def _parse_anchor(
    table: object, templates_dir: Path, vision: VisionConfig, size: Size, where: str
) -> Anchor:
    if not isinstance(table, Mapping):
        raise VisionError(f"{where}: anchor must be a table")
    _require_keys(table, {"name", "template", "region", "threshold"}, where)
    name = table.get("name")
    if type(name) is not str or not name:
        raise VisionError(f"{where}: anchor needs a non-empty 'name'")
    where = f"{where} anchor {name!r}"
    relative = table.get("template")
    if type(relative) is not str or not relative:
        raise VisionError(f"{where}: needs a 'template' path")
    base = templates_dir.resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise VisionError(f"{where}: template path {relative!r} leaves the templates directory")
    region = _parse_region(table.get("region"), size, where)
    threshold = table.get("threshold", vision.min_score)
    if type(threshold) not in (int, float) or not 0 < threshold <= 1:
        raise VisionError(f"{where}: threshold must be a number in (0, 1]")
    template = load_template(path)
    height, width = template.image.shape[:2]
    if width > region.w or height > region.h:
        raise VisionError(
            f"{where}: template ({width}x{height}) is larger than its region "
            f"({region.w}x{region.h})"
        )
    return Anchor(name=name, template=template, region=region, threshold=float(threshold))


def load_screens(
    path: Path, templates_dir: Path, vision: VisionConfig, size: Size
) -> list[ScreenDefinition]:
    """Read and fully validate the screen definitions file."""
    try:
        with path.open("rb") as handle:
            data = tomllib.load(handle)
    except OSError as exc:
        raise VisionError(f"cannot read screens file {path}: {exc}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise VisionError(f"invalid TOML in screens file {path}: {exc}") from exc
    _require_keys(data, {"screen"}, str(path))
    tables = data.get("screen", [])
    if type(tables) is not list:
        raise VisionError(f"{path}: 'screen' must be an array of tables ([[screen]])")
    valid_ids = [screen.value for screen in Screen if screen is not Screen.UNKNOWN]
    definitions: list[ScreenDefinition] = []
    seen: set[str] = set()
    for table in tables:
        if not isinstance(table, Mapping):
            raise VisionError(f"{path}: every screen must be a table")
        screen_id = table.get("id")
        where = f"{path}: screen {screen_id!r}"
        _require_keys(table, {"id", "anchor"}, where)
        if type(screen_id) is not str or screen_id not in valid_ids:
            raise VisionError(f"{where}: id must be one of {', '.join(valid_ids)}")
        if screen_id in seen:
            raise VisionError(f"{where}: duplicate screen id")
        seen.add(screen_id)
        anchor_tables = table.get("anchor", [])
        if type(anchor_tables) is not list or not anchor_tables:
            raise VisionError(f"{where}: needs at least one [[screen.anchor]]")
        anchors: list[Anchor] = []
        for anchor_table in anchor_tables:
            anchor = _parse_anchor(anchor_table, templates_dir, vision, size, where)
            if any(existing.name == anchor.name for existing in anchors):
                raise VisionError(f"{where}: duplicate anchor name {anchor.name!r}")
            anchors.append(anchor)
        definitions.append(ScreenDefinition(Screen(screen_id), tuple(anchors)))
    return definitions
