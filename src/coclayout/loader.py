"""Loaders for packaged TH7-TH17 war and farming Home Village layouts."""

import json
from pathlib import Path

from cocdata import GameData
from coclayout.models import VALID_LAYOUT_MODES, Layout, LayoutMode
from coclayout.validation import validate_layout

DEFAULT_LAYOUTS_DIR = Path(__file__).resolve().parent / "data"


def load_layout(
    town_hall_level: int,
    mode: LayoutMode,
    *,
    data_dir: Path | None = None,
    game_data: GameData | None = None,
) -> Layout:
    """Load and validate a packaged layout JSON for ``(town_hall_level, mode)``."""
    if mode not in VALID_LAYOUT_MODES:
        raise ValueError(f"mode must be 'war' or 'farm', got {mode!r}")
    base = DEFAULT_LAYOUTS_DIR if data_dir is None else data_dir
    path = base / f"th{town_hall_level:02d}_{mode}.json"
    if not path.is_file():
        raise FileNotFoundError(f"No layout file found at {path}")
    raw = json.loads(path.read_text(encoding="utf-8"))
    layout = Layout.from_dict(raw)
    validate_layout(layout, game_data)
    return layout


def load_all_layouts(
    *,
    data_dir: Path | None = None,
    game_data: GameData | None = None,
) -> dict[tuple[int, LayoutMode], Layout]:
    """Load and validate all packaged layouts in ``data_dir``."""
    base = DEFAULT_LAYOUTS_DIR if data_dir is None else data_dir
    if not base.is_dir():
        raise FileNotFoundError(f"Layouts directory not found: {base}")
    layouts: dict[tuple[int, LayoutMode], Layout] = {}
    for path in sorted(base.glob("th*_*.json")):
        raw = json.loads(path.read_text(encoding="utf-8"))
        layout = Layout.from_dict(raw)
        validate_layout(layout, game_data)
        layouts[(layout.town_hall_level, layout.mode)] = layout
    return layouts
