"""What the files that describe screens and buttons have in common: reading and checking."""

import tomllib
from collections.abc import Mapping
from pathlib import Path

from cocbot.errors import VisionError
from cocbot.geometry import Point, Region, Size


def parse_region(value: object, size: Size, where: str) -> Region:
    if type(value) is not list or len(value) != 4 or any(type(v) is not int for v in value):
        raise VisionError(f"{where}: region must be four integers [x, y, w, h]")
    region = Region(*value)
    try:
        region.require_inside(size)
    except ValueError as exc:
        raise VisionError(f"{where}: {exc}") from exc
    return region


def parse_point(value: object, size: Size, where: str) -> Point:
    if type(value) is not list or len(value) != 2 or any(type(v) is not int for v in value):
        raise VisionError(f"{where}: tap must be two integers [x, y]")
    point = Point(*value)
    if not (0 <= point.x < size.width and 0 <= point.y < size.height):
        raise VisionError(f"{where}: tap ({point.x}, {point.y}) is outside the {size} frame")
    return point


def parse_color(value: object, where: str) -> tuple[int, int, int]:
    """Validate a ``[b, g, r]`` colour (OpenCV channel order)."""
    if (
        type(value) is not list
        or len(value) != 3
        or any(type(v) is not int or not 0 <= v <= 255 for v in value)
    ):
        raise VisionError(f"{where}: a colour must be three integers 0..255 [b, g, r]")
    return (value[0], value[1], value[2])


def resolve_template_path(templates_dir: Path, relative: object, where: str) -> Path:
    """Return the path of a template file, which must lie inside ``templates_dir``."""
    if type(relative) is not str or not relative:
        raise VisionError(f"{where}: a template must be a non-empty relative path")
    base = templates_dir.resolve()
    path = (base / relative).resolve()
    if not path.is_relative_to(base):
        raise VisionError(f"{where}: template path {relative!r} leaves the templates directory")
    return path


def read_frame_size(data: Mapping[str, object], path: Path) -> Size:
    """The ``frame_size = [w, h]`` key of a layout file: the frame its pixels refer to."""
    value = data.get("frame_size")
    if (
        type(value) is not list
        or len(value) != 2
        or any(type(v) is not int or v < 1 for v in value)
    ):
        raise VisionError(f"{path}: frame_size must be two positive integers [width, height]")
    return Size(*value)


def read_layout_toml(path: Path, what: str) -> dict[str, object]:
    try:
        with path.open("rb") as handle:
            return tomllib.load(handle)
    except OSError as exc:
        raise VisionError(f"cannot read {what} {path}: {exc}") from exc
    except (tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise VisionError(f"invalid TOML in {what} {path}: {exc}") from exc
