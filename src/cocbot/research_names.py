"""The names of the lab tab ("Army Upgrades") and their anchored matcher (no OCR).

The rules are those of the builders tab (``upgrade_menu_names``): a row's name is the one
letter mask (``research/name_<id>.png``, white letters of the name line, 1 where the min
channel is 200 or more, from the name's first column to its last) that fits at the anchor
(x 875 +-3, nothing left of it in the band), scores at least MIN_SCORE and MIN_MARGIN
more than every other mask, ends where its mask ends and has nothing after it up to the
end of the band (a research row has no "x N"). Anything else is unknown, never the
closest name: "Minion" is never read on a "Minion Prince" or a "Super Minion" row.

The band is the lab tab's own (``research_layout.NAME_X``): the time of a research
starts further left than any time of the builders tab, and a spell's icon reaches
further right.

``RESEARCH_NAMES`` lists every unit of the home village's laboratory that a priority
may name. Only some have a mask: those the captures show (m02, 21.12.). A unit without
one is never matched: its row is read as unknown and never chosen.
"""

import os
from dataclasses import dataclass

import cv2
import numpy as np

from cocbot.errors import VisionError
from cocbot.geometry import Frame
from cocbot.research_layout import NAME_X
from cocbot.scaled_lines import read_line
from cocbot.upgrade_menu_layout import ANCHOR_TOLERANCE, NAME_ANCHOR, NAME_BAND, NAME_END_GAP
from cocbot.upgrade_menu_names import (
    END_INK,
    END_SLACK,
    MIN_MARGIN,
    MIN_SCORE,
    SHIFT,
    _load_mask,
    _without_specks,
    letter_mask,
)
from cocbot.vision import TEMPLATES_DIR

TROOPS = (
    "barbarian", "archer", "giant", "goblin", "wall_breaker", "balloon", "wizard", "healer",
    "dragon", "pekka", "baby_dragon", "miner", "electro_dragon", "yeti", "dragon_rider",
    "electro_titan", "root_rider", "thrower", "minion", "hog_rider", "valkyrie", "golem",
    "witch", "lava_hound", "bowler", "ice_golem", "headhunter", "apprentice_warden",
    "druid", "furnace",
)  # fmt: skip
SPELLS = (
    "lightning_spell", "healing_spell", "rage_spell", "jump_spell", "freeze_spell",
    "clone_spell", "invisibility_spell", "recall_spell", "revive_spell", "poison_spell",
    "earthquake_spell", "haste_spell", "skeleton_spell", "bat_spell", "overgrowth_spell",
)  # fmt: skip
SIEGES = (
    "wall_wrecker", "battle_blimp", "stone_slammer", "siege_barracks", "log_launcher",
    "flame_flinger", "battle_drill", "troop_launcher",
)  # fmt: skip
RESEARCH_NAMES = frozenset((*TROOPS, *SPELLS, *SIEGES))


@dataclass(frozen=True)
class ResearchName:
    name_id: str | None
    score: float
    reason: str = ""


def research_mask(name_id: str) -> np.ndarray | None:
    """The letter mask of ``name_id``; None when it was never cut (never matched)."""
    # TEMPLATES_DIR is looked up at each call (tests point it at a copy).
    path = TEMPLATES_DIR / "research" / f"name_{name_id}.png"
    return _load_mask(str(path)) if os.path.isfile(path) else None


def readable_names() -> tuple[str, ...]:
    """The units whose name has a mask, in the order of ``RESEARCH_NAMES``."""
    return tuple(n for n in sorted(RESEARCH_NAMES) if research_mask(n) is not None)


def _scores(band: np.ndarray, first: int) -> dict[str, tuple[float, int]]:
    """Every mask's best correlation at column ``first`` (+-SHIFT) and where it was."""
    scores: dict[str, tuple[float, int]] = {}
    for name_id in readable_names():
        mask = research_mask(name_id)
        assert mask is not None
        height, width = mask.shape
        left = max(first - SHIFT, 0)
        right = first + SHIFT + width
        if right > band.shape[1] or height > band.shape[0]:
            continue
        window = band[:, left:right]
        if float(window.std()) == 0.0:
            continue
        result = np.nan_to_num(cv2.matchTemplate(window, mask, cv2.TM_CCOEFF_NORMED))
        _, best, _, location = cv2.minMaxLoc(result)
        scores[name_id] = (float(best), left + int(location[0]))
    return scores


def match_research_name(frame: Frame, top: int) -> ResearchName:
    """The whitelisted unit of the row whose box starts at ``top`` (see the module)."""
    return read_line(
        frame,
        top,
        NAME_ANCHOR,
        NAME_X[1],
        _match_research_name,
        lambda match: (match.score, match.name_id),
        key=("research", TEMPLATES_DIR),
    )


def _match_research_name(frame: Frame, top: int) -> ResearchName:
    y0, y1 = top + NAME_BAND[0] - SHIFT, top + NAME_BAND[1] + SHIFT
    if y0 < 0 or y1 > frame.shape[0]:
        raise VisionError(f"the name line of a row at y {top} is outside the frame")
    band = letter_mask(frame[y0:y1, NAME_X[0] : NAME_X[1]])
    columns = _without_specks(band)[SHIFT : band.shape[0] - SHIFT].any(axis=0)
    if not columns.any():
        return ResearchName(None, 0.0, "no name")
    first = int(np.argmax(columns))
    if abs(NAME_X[0] + first - NAME_ANCHOR) > ANCHOR_TOLERANCE:
        return ResearchName(None, 0.0, f"text starts at x {NAME_X[0] + first}")
    scores = _scores(band, first)
    ranked = sorted(scores, key=lambda name_id: scores[name_id][0], reverse=True)
    if not ranked or scores[ranked[0]][0] < MIN_SCORE:
        best_score = scores[ranked[0]][0] if ranked else 0.0
        return ResearchName(None, best_score, "no name fits")
    best = ranked[0]
    score = scores[best][0]
    if len(ranked) > 1 and score - scores[ranked[1]][0] < MIN_MARGIN:
        return ResearchName(None, score, f"{best} or {ranked[1]}")
    mask = research_mask(best)
    assert mask is not None
    end = scores[best][1] + mask.shape[1]
    ink = np.nonzero(columns[end - END_INK : end + END_SLACK])[0]
    if len(ink) == 0:
        return ResearchName(None, score, f"{best} does not end there")
    end = end - END_INK + int(ink[-1]) + 1
    if columns[end : end + NAME_END_GAP].any():
        return ResearchName(None, score, f"{best} does not end there")
    if columns[end + NAME_END_GAP :].any():
        return ResearchName(None, score, f"text after {best}")
    return ResearchName(best, score)
