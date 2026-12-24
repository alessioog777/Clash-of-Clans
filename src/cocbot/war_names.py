"""Names of the clan war as pictures and as text.

A name is compared as a picture, and only with a picture from the same place: the list, the
title of the base panel and the header each draw it in another size and colour. The text comes
from the recogniser built into Windows. It is wrong now and then (accents, "l" for "I"), so it
is only shown to the user and never decides anything.

Names stay on this computer: nothing here logs them.
"""

import json
import tempfile
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot.errors import BotError, VisionError
from cocbot.geometry import Frame
from cocbot.proc import Runner, run_command

# Similarity of two pictures of one name: 0.89 and more in every pair seen; of two different
# names of the same place: 0.74 and less. Names that differ in one small letter may pass, so
# this goes with the number, never instead of it.
MIN_SAME = 0.82
# Two pictures of one list name: a row that stopped half a pixel elsewhere gave 0.816 in the
# game, different names never more than 0.74.
MIN_SAME_LISTED = 0.78
# The list against the panel title, the list scaled to it. Same name, in four titles: 0.77,
# 0.84, 0.85, 0.89; other names 0.70 and less. Too close together to be a proof.
MIN_HINT = 0.74
# Fewer glyph pixels than this are no name.
MIN_INK = 40.0
# How much a pixel beside a white glyph may count, and what counts as glyph.
RIM, SOLID = 0.7, 0.75
_SHIFT = 2
_BLUR = 0.8

OCR_TIMEOUT_S = 60.0
MAX_CROPS = 60
MAX_TEXT = 40
_KERNEL = np.ones((3, 3), np.uint8)


# --- the glyphs of a crop, 0..1 --------------------------------------------------------------
def white_ink(crop: Frame) -> np.ndarray:
    """The white glyphs of the list. A light row is nearly white too (up to 239)."""
    lowest = _require(crop).min(axis=2)
    core = lowest >= 243
    near = cv2.dilate(core.astype(np.uint8), _KERNEL) > 0
    # A pixel beside a glyph is its soft rim or, where the outline is thin, the row itself.
    soft = np.clip((lowest.astype(np.float32) - 100) / 140, 0, RIM)
    return np.where(core, 1, np.where(near, soft, 0)).astype(np.float32)


def red_ink(crop: Frame) -> np.ndarray:
    """The red glyphs of the panel title: how far red leads."""
    blue, green, red = cv2.split(_require(crop).astype(np.float32))
    return np.clip((red - np.maximum(blue, green) - 20) / 130, 0, 1).astype(np.float32)


def cream_ink(crop: Frame) -> np.ndarray:
    """The cream clan names of the header; the labels of the map shine through it dimmed."""
    green = _require(crop)[:, :, 1].astype(np.float32)
    return np.clip((green - 140) / 90, 0, 1).astype(np.float32)


def color_ink(crop: Frame) -> np.ndarray:
    """How a name of the list differs from its row, per channel (-1..1): emoji are drawn in
    their own colours. A row has one colour per line, and its right end is always free."""
    values = _require(crop).astype(np.float32)
    apart = values - values[:, -1:]
    return np.where(np.abs(apart).max(axis=2, keepdims=True) >= 25, apart / 255, 0)


def _require(crop: Frame) -> Frame:
    if (
        not isinstance(crop, np.ndarray)
        or crop.dtype != np.uint8
        or crop.ndim != 3
        or crop.shape[2] != 3
        or min(crop.shape[:2]) < 2 * _SHIFT + 1
    ):
        raise VisionError("a name crop must be a uint8 BGR image")
    return crop


def similarity(first: np.ndarray, second: np.ndarray) -> float:
    """Overlap of two ink maps (0..1), best over shifts of two pixels; 0 without a name."""
    if first.shape != second.shape or min(first.sum(), second.sum()) < MIN_INK:
        return 0.0
    return _overlap(first, second)


def _overlap(first: np.ndarray, second: np.ndarray) -> float:
    room = ((_SHIFT, _SHIFT), (_SHIFT, _SHIFT), *[(0, 0)] * (first.ndim - 2))
    a = cv2.GaussianBlur(np.pad(first, room), (0, 0), _BLUR)
    b = cv2.GaussianBlur(np.pad(second, room), (0, 0), _BLUR)
    best = 0.0
    for dy in range(-_SHIFT, _SHIFT + 1):
        for dx in range(-_SHIFT, _SHIFT + 1):
            moved = np.roll(b, (dy, dx), (0, 1))
            # For maps without a sign this is the sum of the minima by that of the maxima.
            most = np.maximum(np.abs(a), np.abs(moved)).sum()
            best = max(best, 1.0 - float(np.abs(a - moved).sum() / most))
    return best


def compare_list_names(first: Frame, second: Frame) -> bool | None:
    """Whether two names of the list are the same; None: neither picture shows anything."""
    white = white_ink(first), white_ink(second)
    if max(white[0].sum(), white[1].sum()) >= MIN_INK:
        return similarity(*white) >= MIN_SAME_LISTED
    # Only emoji, or a very thin name.
    colored = color_ink(first), color_ink(second)
    drawn = [np.abs(ink).max(axis=2).sum() >= MIN_INK for ink in colored]
    if not any(drawn):
        return None
    same_size = colored[0].shape == colored[1].shape
    return all(drawn) and same_size and _overlap(*colored) >= MIN_SAME


def same_list_name(first: Frame, second: Frame) -> bool:
    return compare_list_names(first, second) is True


def same_title(first: Frame, second: Frame) -> bool:
    """Whether two panel titles (number and name) are the same."""
    return similarity(red_ink(first), red_ink(second)) >= MIN_SAME


def same_clan(first: Frame, second: Frame) -> bool:
    return similarity(cream_ink(first), cream_ink(second)) >= MIN_SAME


def same_war(first: tuple[Frame, Frame], second: tuple[Frame, Frame]) -> bool:
    """Both clans, ours and theirs. Two wars against the same clan look alike."""
    return same_clan(first[0], second[0]) and same_clan(first[1], second[1])


def _tight(ink: np.ndarray) -> np.ndarray | None:
    if ink.sum() < MIN_INK:
        return None
    ys, xs = np.nonzero(ink >= SOLID)
    if not len(ys):
        return None
    return ink[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]


def list_title_likeness(list_name: Frame, title_name: Frame) -> float:
    """How much a name of the list looks like that of a panel title WITHOUT its number.

    Only a hint (``MIN_HINT``): it may warn, never confirm a base.
    """
    first, second = _tight(white_ink(list_name)), _tight(red_ink(title_name))
    if first is None or second is None:
        return 0.0
    shapes = first.shape[1] / first.shape[0], second.shape[1] / second.shape[0]
    if min(shapes) / max(shapes) < 0.85:
        return 0.0
    height, width = second.shape
    scaled = cv2.resize(first, (width, height), interpolation=cv2.INTER_AREA)
    return similarity(scaled, second)


# --- as text -----------------------------------------------------------------------------------
# One JSON line per picture of the folder; "words": left and right edge of each. No language
# installed: exit code 3.
_SCRIPT = r"""
$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
Add-Type -AssemblyName System.Runtime.WindowsRuntime
$null = [Windows.Storage.StorageFile,Windows.Storage,ContentType=WindowsRuntime]
$null = [Windows.Media.Ocr.OcrEngine,Windows.Foundation,ContentType=WindowsRuntime]
$null = [Windows.Graphics.Imaging.BitmapDecoder,Windows.Graphics,ContentType=WindowsRuntime]
$as = ([System.WindowsRuntimeSystemExtensions].GetMethods() | Where-Object {
  $_.Name -eq 'AsTask' -and $_.GetParameters().Count -eq 1 -and
  $_.GetParameters()[0].ParameterType.Name -eq 'IAsyncOperation`1' })[0]
function Wait-For($op, $type) {
  $task = $as.MakeGenericMethod($type).Invoke($null, @($op))
  $null = $task.Wait(-1); $task.Result }
$engine = [Windows.Media.Ocr.OcrEngine]::TryCreateFromUserProfileLanguages()
if ($null -eq $engine) { exit 3 }
foreach ($p in Get-ChildItem -LiteralPath '@FOLDER@' -Filter *.png) {
  $f = Wait-For ([Windows.Storage.StorageFile]::GetFileFromPathAsync($p.FullName)) `
    ([Windows.Storage.StorageFile])
  $s = Wait-For ($f.OpenAsync([Windows.Storage.FileAccessMode]::Read)) `
    ([Windows.Storage.Streams.IRandomAccessStream])
  $d = Wait-For ([Windows.Graphics.Imaging.BitmapDecoder]::CreateAsync($s)) `
    ([Windows.Graphics.Imaging.BitmapDecoder])
  $b = Wait-For ($d.GetSoftwareBitmapAsync()) ([Windows.Graphics.Imaging.SoftwareBitmap])
  $r = Wait-For ($engine.RecognizeAsync($b)) ([Windows.Media.Ocr.OcrResult])
  $s.Dispose()
  $x = @($r.Lines | ForEach-Object { $_.Words } | ForEach-Object { $_.BoundingRect } |
    ForEach-Object { $_.X; $_.X + $_.Width })
  @{ file = $p.BaseName; text = $r.Text; words = $x } | ConvertTo-Json -Compress
}
"""
# The font has one shape for both cases of these letters, so they are read as capitals.
_ONE_CASE = "EHMNR"
# Enlargement and border of the forms (``_views``), to find the words of one in the crop.
_FORMS = ((2, 8), (2, 14), (3, 14), (3, 8))
# So far beside its words a form may show glyphs; the narrowest letter is wider.
_BESIDE = 6


def _larger(image: np.ndarray, scale: int) -> np.ndarray:
    return cv2.resize(image, None, fx=scale, fy=scale, interpolation=cv2.INTER_CUBIC)


def _views(crop: Frame) -> list[np.ndarray]:
    """The crop in four forms. Each misreads other names, so they vote (``_vote``)."""
    color = cv2.copyMakeBorder(crop, 8, 8, 8, 8, cv2.BORDER_REPLICATE)
    ink = white_ink(crop)
    # Black on white. The rim is mostly the row (``white_ink``) and would close thin gaps.
    ink = np.where((ink < 1) & (ink >= RIM), 0.3, ink)
    paper = (255 - 255 * ink).astype(np.uint8)
    paper = cv2.copyMakeBorder(paper, 14, 14, 14, 14, cv2.BORDER_CONSTANT, value=255)
    return [
        _larger(cv2.cvtColor(color, cv2.COLOR_BGR2GRAY), 2),
        _larger(paper, 2),
        cv2.GaussianBlur(_larger(paper, 3), (0, 0), 1.0),
        _larger(color, 3),
    ]


def _whole(crop: Frame, view: int, words: Sequence[float]) -> bool:
    """Whether form ``view`` read everything in the crop. The recogniser may leave out a
    word, and then in every form alike."""
    drawn = np.flatnonzero((np.abs(color_ink(crop)).max(axis=2) > 0.3).any(axis=0))
    scale, border = _FORMS[view]
    edges = [float(x) / scale - border for x in words]
    read = np.zeros(len(drawn), bool)
    for left, right in zip(edges[::2], edges[1::2], strict=True):
        read |= (drawn >= left - _BESIDE) & (drawn < right + _BESIDE)
    return bool(read.all())


def clean_text(text: str) -> str:
    """``text`` as one printable line, with the capitals of the one-case letters undone."""
    line = "".join(c if c.isprintable() else " " for c in text)
    words = []
    for word in line.split():
        rest = word[1:]
        if any(c.isupper() for c in rest) and not any(c.islower() and c != "l" for c in word):
            words.append(word.replace("l", "I"))
        elif any(c.islower() for c in word):
            words.append(word[0] + "".join(c.lower() if c in _ONE_CASE else c for c in rest))
        else:
            words.append(word)
    return " ".join(words)[:MAX_TEXT].strip()


# The recogniser puts dots on a plain "a" of this font: with and without counts as one.
_PLAIN = str.maketrans("äåáàöóòüúùéèl", "aaaaooouuueei")


def _key(text: str) -> str:
    return text.casefold().translate(_PLAIN).strip(" .,'")


@dataclass(frozen=True)
class NameText:
    # None: nothing was read.
    text: str | None = None
    # Two forms at least gave the same text and left nothing out. Else it may be nonsense.
    sure: bool = False


def _vote(texts: Sequence[str], whole: Sequence[bool]) -> NameText:
    """The text most forms agree on, in its plainest spelling; a tie: the earlier form.
    ``whole``: which forms left nothing out."""
    texts = [clean_text(text) for text in texts]
    read = [text for text in texts if _key(text)]
    if not read:
        return NameText()
    votes = Counter(map(_key, read))
    best = max(votes.values())
    key = next(_key(text) for text in read if votes[_key(text)] == best)
    spelled = [text for text in read if _key(text) == key]
    plainest = min(spelled, key=lambda text: sum(ord(c) > 127 for c in text))
    agreed = sum(_key(text) == key and all_ for text, all_ in zip(texts, whole, strict=True))
    return NameText(plainest, agreed >= 2)


def names_as_text(
    crops: Sequence[Frame], *, runner: Runner = run_command, timeout_s: float = OCR_TIMEOUT_S
) -> list[NameText]:
    """The names of ``crops`` (white glyphs, as in the list) as text, in their order.

    One process for all of them. Any failure (no such language, no PowerShell, too slow)
    gives no text for any name and no error: the list works without names.
    """
    nothing = [NameText()] * len(crops)
    if not crops or len(crops) > MAX_CROPS:
        return nothing
    try:
        with tempfile.TemporaryDirectory(prefix="cocbot_names_", ignore_cleanup_errors=True) as at:
            folder = Path(at).resolve()
            for index, crop in enumerate(crops):
                for view, image in enumerate(_views(crop)):
                    data = cv2.imencode(".png", image)[1].tobytes()
                    (folder / f"{index}_{view}.png").write_bytes(data)
            script = _SCRIPT.replace("@FOLDER@", str(folder).replace("'", "''"))
            result = runner(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", script], timeout_s
            )
    except (BotError, OSError):
        return nothing
    if result.returncode != 0:
        return nothing
    read: dict[tuple[int, int], tuple[str, bool]] = {}
    try:
        for line in result.stdout.decode("utf-8", "replace").splitlines():
            if line.strip():
                entry = json.loads(line)
                index, view = map(int, entry["file"].split("_"))
                whole = _whole(crops[index], view, entry["words"] or ())
                read[index, view] = str(entry["text"] or ""), whole
    except (ValueError, KeyError, TypeError, AttributeError, IndexError):
        return nothing
    forms = range(len(_FORMS))
    found = [[read.get((n, view), ("", False)) for view in forms] for n in range(len(crops))]
    return [_vote(*zip(*views, strict=True)) for views in found]
