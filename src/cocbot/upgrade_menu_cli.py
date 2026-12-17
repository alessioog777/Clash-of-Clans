"""``cocbot upgrade --read-menu IMAGE [IMAGE ...]``: what the builder-menu reader sees on
saved frames. Reads files only: no device, no input, no lock."""

from collections.abc import Sequence
from pathlib import Path

from cocbot.errors import InputError
from cocbot.geometry import Frame, Size
from cocbot.screencap import decode_frame
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import union_pages
from cocbot.upgrade_menu_vision import MenuRow, read_page
from cocbot.vision import ScreenClassifier


def _value(value: object) -> str:
    return "-" if value is None else str(value)


def format_row(row: MenuRow) -> str:
    """One row as a line: where, what, and every flag (``-`` = not read / not proven)."""
    where = f"{row.top:3d}-{row.bottom:3d}"
    if row.kind is RowKind.HEADER:
        return f"{where} header"
    if row.partial:
        return f"{where} cut"
    flags = [
        f"sale={'yes' if row.sale else 'no'}",
        f"busy={_value(row.busy)}",
        f"locked={_value(row.locked)}",
        f"gem={'yes' if row.has_gem else 'no'}",
    ]
    if row.selected:
        flags.append("selected")
    if row.kind is RowKind.TOWN_HALL:
        flags.append(f"th_level={_value(row.th_level)}")
    text = (
        f"{where} {row.kind.value} {row.name_id or '?'} count={_value(row.count)} "
        f"badge={_value(row.badge)} price={_value(row.price)} {row.resource.value} "
        + " ".join(flags)
    )
    return f"{text} ({row.reason})" if row.reason else text


def describe_menu(frames: Sequence[tuple[str, Frame]], classifier: ScreenClassifier) -> list[str]:
    """The screen and the rows of every frame, then (for several) their union in order."""
    lines: list[str] = []
    pages = []
    for name, frame in frames:
        lines.append(f"== {name}")
        lines.append(f"screen: {classifier.classify(frame).screen.value}")
        page = read_page(frame)
        if page is None:
            lines.append("builder menu: not open (or dimmed or covered)")
            continue
        builders = page.builders
        lines.append(f"builders: {'unknown' if builders is None else '/'.join(map(str, builders))}")
        lines += [format_row(row) for row in page.rows]
        pages.append(page.rows)
    if len(frames) > 1:
        listing = union_pages(pages)
        lines.append(f"== union of {len(pages)} pages: {listing.reason}")
        lines += [format_row(row) for row in listing.rows]
    return lines


def read_menu_files(paths: Sequence[Path], size: Size, classifier: ScreenClassifier) -> list[str]:
    frames = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        frames.append((path.name, decode_frame(raw, size, reject_blank=False)))
    return describe_menu(frames, classifier)
