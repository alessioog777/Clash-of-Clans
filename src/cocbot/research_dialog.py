"""The research dialog a lab row opens, and what it turns into once paid. Pure, no input.

Captured in English on 21.12. (``captures/en/more``): r02, after the tap on the
Lightning Spell's row (badge 9, 3 150 000 elixir): "Upgrade Lightning Spell to Level 9?",
the unit's stats, the yellow gold-pass banner, the grey "Confirm Hammer of Spells" (a
magic item, never a target), the green "Confirm" with 3 150 000 over the struck-through
6 300 000 and the elixir drop, "Upgrade time 5d". It is the building dialog's layout
(``upgrade_layout``): the title band, the confirm area, the price strip, the coin's spot
and the time box lie where they lie there, and ``check_dialog`` checks it with
``RESEARCH_SPEC``. The badge of a lab row is the level the research reaches (the Lightning
Spell at level 8 shows 9; the title says "Level 9"): the title's level must be the badge.

r03, right after the green confirm: the same dialog titled "Upgrading Lightning Spell to
Level 9" (no question mark), the grey "Finish Now Book of Spells" and, where the confirm
was, the green "Finish Now 753" with a GEM. That button is never tapped: the confirm is
latched once per call (``MenuTapper.confirm``), its check needs the "Confirm" label, a
resource icon, no gem and the "?" title, and the classifier does not even call r03 an
upgrade dialog.

``dialog_state`` tells the two titles apart: ``UPGRADE`` ("Upgrade <unit> to Level
<n>?", the unit's title mask ``menu/title_<id>.png``), ``UPGRADING`` ("Upgrading <unit>
to Level <n>": the word ``research/title_upgrading_en.png`` where the title starts, the
unit's mask without its first word "Upgrade" where the name ends, the level read without a
question mark). ``x_shown`` says whether the red X of such a dialog is where it is tapped.
"""

import os
from functools import cache

import cv2
import numpy as np

from cocbot.geometry import Frame, Region
from cocbot.images import read_image
from cocbot.research_names import RESEARCH_NAMES
from cocbot.upgrade_dialog import BLUE_SLOT, TIME_SOME, DialogSpec, check_dialog
from cocbot.upgrade_dialog_title import (
    BAND_ABOVE,
    BAND_BELOW,
    DIGIT_MARGIN,
    INK,
    LEFT_SLACK,
    LEVEL_W,
    MIN_SHAPE_SCORE,
    NAME_GAP_REF,
    REF_LEVEL_W,
    SHIFT,
    _question,
    _read_level,
    best_fit,
    mask,
    name_score,
    normalize,
    read_title,
    soft_white,
    words,
    yellow,
)
from cocbot.upgrade_layout import TITLE_BAND
from cocbot.upgrade_menu_vision import MenuRow
from cocbot.upgrade_vision import TEXT_MAX_DIFF, TEXT_MIN_SCORE, DialogVerdict, template
from cocbot.vision import TEMPLATES_DIR, match_in_region

# A research costs elixir or dark elixir, has a research time, may show the blue magic
# item (a hammer or book) in its slot only, names the row's unit at the row's badge and
# shows exactly the row's (sale) price.
RESEARCH_SPEC = DialogSpec(
    "research",
    frozenset({"elixir", "dark_elixir"}),
    TIME_SOME,
    BLUE_SLOT,
    True,
    "research",
    True,
    True,
)
UPGRADE, UPGRADING = "upgrade", "upgrading"
# The title's first word after the confirm ("Upgrading"), cut from r03 at the reference
# scale; the columns between it and the unit's name (12 after "Upgrade", 13 after it).
UPGRADING_MASK = "research/title_upgrading_en.png"
SPACE_REF = (9, 17)
MIN_UPGRADING_SCORE = 0.8
# The red X of the dialog (``upgrade/dialog_close_x.png`` at 1083, 30 in r02 and r03).
X_TEMPLATE = "upgrade/dialog_close_x.png"
X_AREA = Region(1073, 20, 74, 72)


def check_research_dialog(
    frame: Frame, row: MenuRow, resource: str, storage: int | None
) -> DialogVerdict:
    """Every check of ``RESEARCH_SPEC`` for ``row`` (a unit of the lab's whitelist), paid
    with ``resource`` from ``storage`` (what it holds above the reserve)."""
    if row.name_id not in RESEARCH_NAMES:
        return DialogVerdict(False, "title")
    return check_dialog(
        frame,
        RESEARCH_SPEC,
        resource=resource,
        storage=storage,
        name_id=row.name_id,
        level=row.badge,
        list_price=row.price,
        sale=row.sale,
    )


@cache
def _load(path: str) -> np.ndarray | None:
    if not os.path.isfile(path):
        return None
    image = read_image(path, cv2.IMREAD_GRAYSCALE)
    return None if image is None else image.astype(np.float32) / 255


def upgrading_mask() -> np.ndarray | None:
    return _load(str(TEMPLATES_DIR / UPGRADING_MASK))


def read_upgrading(frame: Frame) -> tuple[int | None, np.ndarray] | None:
    """The level and the normalized white band left of "Level" of a title "<...> Level
    <N>" without a question mark; None for any other title."""
    band = TITLE_BAND.crop(frame)
    gold = yellow(band)
    found = words(gold.any(axis=0))
    if len(found) != 2:
        return None
    (lx0, lx1), (dx0, dx1) = found
    if not LEVEL_W[0] <= lx1 - lx0 <= LEVEL_W[1]:
        return None
    scale = (lx1 - lx0) / REF_LEVEL_W
    rows = np.nonzero(gold[:, lx0:lx1].any(axis=1))[0]
    top = max(int(round(rows[0] - BAND_ABOVE * scale)), 0)
    bottom = min(int(round(rows[-1] + 1 + BAND_BELOW * scale)), band.shape[0])
    level_tpl = mask("title_level_en")
    word = normalize(gold[top:bottom, max(lx0 - 2, 0) : lx1 + 2].astype(np.float32), scale)
    if level_tpl is None or best_fit(word, level_tpl)[0] < MIN_SHAPE_SCORE:
        return None
    if _question(gold[top:bottom], dx0, dx1, scale) is not None:
        return None
    white = soft_white(band[top:bottom])
    if (normalize(white[:, dx1:], scale) >= INK).any():
        return None
    # The digits' outline reaches past their yellow: the strip ends a margin after it.
    level = _read_level(band[top:bottom], dx0, dx1 + DIGIT_MARGIN)
    return level, normalize(white[:, :lx0], scale)


def upgrading_score(name_band: np.ndarray, name_id: str) -> float:
    """How well ``name_band`` reads "Upgrading <name of name_id> to" (0.0: a mask is
    missing or a part lies where it must not)."""
    name = mask(f"title_{name_id}")
    prefix = upgrading_mask()
    if name is None or prefix is None or name.shape[0] > name_band.shape[0]:
        return 0.0
    parts = words((name >= INK).any(axis=0))
    if len(parts) < 3:
        return 0.0
    tail = name[:, parts[1][0] :]
    right = name_band.shape[1] - NAME_GAP_REF
    left = right - tail.shape[1] - SHIFT
    inked = np.nonzero((name_band >= INK).any(axis=0))[0]
    if left < 0 or not len(inked):
        return 0.0
    tail_score, column = best_fit(name_band[:, left : right + SHIFT], tail)
    first = int(inked[0])
    lo = max(first - LEFT_SLACK, 0)
    head = name_band[:, lo : first + prefix.shape[1] + LEFT_SLACK]
    head_score, head_column = best_fit(head, prefix)
    space = left + column - (lo + head_column + prefix.shape[1])
    if not SPACE_REF[0] <= space <= SPACE_REF[1]:
        return 0.0
    return min(tail_score, head_score)


def dialog_state(frame: Frame, name_id: str | None, level: int | None) -> str:
    """``UPGRADE`` for "Upgrade <unit> to Level <n>?", ``UPGRADING`` for "Upgrading
    <unit> to Level <level>", "" for anything else (another unit, another title)."""
    if name_id is None:
        return ""
    title = read_title(frame)
    if title.name_band.shape[1] > 1 and name_score(title, name_id) >= RESEARCH_SPEC.min_title_score:
        return UPGRADE
    read = read_upgrading(frame)
    if read is None or level is None or read[0] != level:
        return ""
    return UPGRADING if upgrading_score(read[1], name_id) >= MIN_UPGRADING_SCORE else ""


def x_shown(frame: Frame) -> bool:
    """The dialog's red X at its place, under a title with the yellow word "Level"."""
    tpl = template(X_TEMPLATE)
    match = match_in_region(frame, tpl, X_AREA)
    if match.score < TEXT_MIN_SCORE:
        return False
    height, width = tpl.image.shape[:2]
    loc = match.location
    patch = frame[loc.y : loc.y + height, loc.x : loc.x + width]
    if float(cv2.absdiff(patch, tpl.image).mean()) > TEXT_MAX_DIFF:
        return False
    return read_title(frame).name_band.shape[1] > 1 or read_upgrading(frame) is not None
