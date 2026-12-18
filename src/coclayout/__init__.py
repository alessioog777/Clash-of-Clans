"""Defensive Home Village layout generator, validator, scorer, and renderer."""

from coclayout.coverage import compute_coverage_map
from coclayout.generator import (
    generate_layout,
    generate_random_layout,
    generate_square_layout,
)
from coclayout.loader import DEFAULT_LAYOUTS_DIR, load_all_layouts, load_layout
from coclayout.models import (
    DEFAULT_FARM_WEIGHTS,
    DEFAULT_WAR_WEIGHTS,
    GRID_SIZE,
    CoverageMap,
    Layout,
    LayoutMode,
    Placement,
    ScoreBreakdown,
    ScoreWeights,
)
from coclayout.render import render_ascii, render_png
from coclayout.scoring import score_layout
from coclayout.validation import (
    LayoutValidationError,
    compute_red_line,
    entity_footprint,
    validate_layout,
)

__all__ = [
    "DEFAULT_FARM_WEIGHTS",
    "DEFAULT_LAYOUTS_DIR",
    "DEFAULT_WAR_WEIGHTS",
    "GRID_SIZE",
    "CoverageMap",
    "Layout",
    "LayoutMode",
    "LayoutValidationError",
    "Placement",
    "ScoreBreakdown",
    "ScoreWeights",
    "compute_coverage_map",
    "compute_red_line",
    "entity_footprint",
    "generate_layout",
    "generate_random_layout",
    "generate_square_layout",
    "load_all_layouts",
    "load_layout",
    "render_ascii",
    "render_png",
    "score_layout",
    "validate_layout",
]
