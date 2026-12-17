"""Validating, decoding and saving screenshots."""

import re
from datetime import UTC, datetime
from pathlib import Path

import cv2
import numpy as np

from cocbot.errors import CorruptImageError, ScreenshotError, WrongResolutionError
from cocbot.geometry import Frame, Size

PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
_PNG_END = b"IEND\xaeB\x60\x82"
_MANGLED_SIGNATURE = b"\x89PNG\r\r\n"
_SEARCH_WINDOW = 512
_LABEL_RE = re.compile(r"[a-z0-9_-]{1,40}")


def extract_png(raw: bytes) -> bytes:
    """Return the complete PNG contained in ``raw``, without any text printed before it."""
    if not raw:
        raise ScreenshotError("empty output")
    start = raw.find(PNG_SIGNATURE, 0, _SEARCH_WINDOW + len(PNG_SIGNATURE))
    if start < 0:
        if _MANGLED_SIGNATURE in raw[: _SEARCH_WINDOW + len(_MANGLED_SIGNATURE)]:
            raise CorruptImageError(
                "PNG line endings were mangled (CRLF translation); the output was read in "
                "text mode, use 'adb exec-out' and binary pipes"
            )
        raise CorruptImageError(f"no PNG signature; output starts with {raw[:16].hex(' ')}")
    data = raw[start:]
    if not data.endswith(_PNG_END):
        raise CorruptImageError("truncated PNG (no IEND chunk at the end)")
    return data


def _cv_reason(exc: cv2.error) -> str:
    return " ".join(str(exc).split())[:200]


def decode_frame(raw: bytes, expected: Size, *, reject_blank: bool = True) -> Frame:
    """Decode screenshot bytes into a BGR frame of exactly the ``expected`` size."""
    data = extract_png(raw)
    try:
        frame = cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except cv2.error as exc:
        # OpenCV raises instead of returning None, e.g. for absurd sizes in the PNG header.
        raise CorruptImageError(f"PNG data could not be decoded: {_cv_reason(exc)}") from exc
    if frame is None:
        raise CorruptImageError("PNG data could not be decoded")
    if frame.shape != (expected.height, expected.width, 3):
        actual = Size(int(frame.shape[1]), int(frame.shape[0]))
        rotated = actual == Size(expected.height, expected.width)
        raise WrongResolutionError(
            expected, actual, "frame is rotated (portrait)" if rotated else "frame size"
        )
    if reject_blank and int(frame.max()) == 0:
        raise ScreenshotError("blank frame (all pixels are black)")
    return frame


def encode_png(frame: Frame) -> bytes:
    ok, buffer = cv2.imencode(".png", frame)
    if not ok:
        raise ScreenshotError("frame could not be encoded as PNG")
    return buffer.tobytes()


def require_label(label: str) -> str:
    """Return ``label`` if it is a safe file name part, else raise ``ValueError``."""
    if not isinstance(label, str) or not _LABEL_RE.fullmatch(label):
        raise ValueError(f"label must match [a-z0-9_-]{{1,40}}, got {label!r}")
    return label


def png_stem(label: str, now: datetime, sequence: int | None = None) -> str:
    """``<UTC timestamp with milliseconds>_<label>[_<sequence>]``, e.g. ``20260102-030405-678_x``.

    The sequence number (five digits) keeps the frames of one ``capture`` run apart and in
    order even when two of them fall into the same millisecond.
    """
    require_label(label)
    if sequence is not None and not 0 <= sequence <= 99999:
        raise ValueError(f"sequence must be between 0 and 99999, got {sequence}")
    if now.tzinfo is None:
        now = now.replace(tzinfo=UTC)
    utc = now.astimezone(UTC)
    stem = f"{utc:%Y%m%d-%H%M%S}-{utc.microsecond // 1000:03d}_{label}"
    return stem if sequence is None else f"{stem}_{sequence:05d}"


def save_png(
    frame: Frame, directory: Path, label: str, now: datetime, *, sequence: int | None = None
) -> Path:
    """Write ``frame`` to ``<directory>/<png_stem>.png``; an existing file is never overwritten.

    When the name is taken already, ``_2``, ``_3``, ... is appended.
    """
    stem = png_stem(label, now, sequence)
    data = encode_png(frame)
    directory.mkdir(parents=True, exist_ok=True)
    suffix = 1
    while True:
        name = f"{stem}.png" if suffix == 1 else f"{stem}_{suffix}.png"
        path = directory / name
        try:
            with path.open("xb") as handle:
                handle.write(data)
        except FileExistsError:
            suffix += 1
            continue
        return path
