"""Loading and validating config/village.toml."""

import shutil

import cv2
import frames
import numpy as np
import pytest
from conftest import VILLAGE_TOML

from cocbot.errors import VisionError
from cocbot.geometry import Region, Size
from cocbot.village import COUNTER_NAMES, load_village_layout
from cocbot.vision import TEMPLATES_DIR

TEXT = VILLAGE_TOML.read_text(encoding="utf-8")
GEMS_ENTRY = TEXT[TEXT.index("  # The region starts right of the green plus button") :]


def load(tmp_path, text: str, templates_dir=TEMPLATES_DIR, size: Size = frames.SIZE):
    path = tmp_path / "village.toml"
    path.write_text(text, encoding="utf-8")
    return load_village_layout(path, templates_dir, size)


def test_the_shipped_layout_loads():
    layout = load_village_layout(VILLAGE_TOML, TEMPLATES_DIR, frames.SIZE)
    collect = layout.collect
    assert [kind.name for kind in collect.kinds] == ["gold", "elixir", "dark_elixir"]
    assert collect.safe_region == Region(120, 115, 960, 540)
    assert len(collect.exclusions) == 3
    assert (collect.margin, collect.min_score) == (4, 0.78)
    assert collect.icon_probe == Region(13, 11, 12, 12)
    assert collect.overlay_color == frames.DIALOG_FILL
    assert (collect.overlay_tolerance, collect.overlay_max_area) == (6, 1500)
    for kind in collect.kinds:
        assert kind.image.shape == (36, 38, 3)
        assert kind.mask.shape == (36, 38, 3)
        assert set(np.unique(kind.mask)) == {0, 255}
    counters = layout.counters
    assert tuple(spec.name for spec in counters.specs) == COUNTER_NAMES
    assert {spec.name: spec.region for spec in counters.specs} == frames.COUNTER_REGIONS
    assert (counters.min_score, counters.min_margin, counters.icon_tolerance) == (0.8, 0.05, 30)
    assert sorted(counters.digits) == list("0123456789")


def test_the_safe_region_keeps_clear_of_the_hud():
    safe = load_village_layout(VILLAGE_TOML, TEMPLATES_DIR, frames.SIZE).collect.safe_region
    hud = [
        Region(frames.SWORD_AT.x, frames.SWORD_AT.y, 80, 70),
        Region(frames.HAMMER_AT.x, frames.HAMMER_AT.y, 82, 72),
        Region(frames.GEM_AT.x, frames.GEM_AT.y, 26, 28),
    ]
    for icon in hud:
        outside_x = icon.x + icon.w <= safe.x or icon.x >= safe.x + safe.w
        outside_y = icon.y + icon.h <= safe.y or icon.y >= safe.y + safe.h
        assert outside_x or outside_y


def test_another_frame_size_gives_no_layout_and_one_warning(tmp_path, caplog):
    with caplog.at_level("WARNING", logger="cocbot.supervisor"):
        assert load_village_layout(VILLAGE_TOML, TEMPLATES_DIR, Size(1280, 720)) is None
    assert sum("is not used" in record.getMessage() for record in caplog.records) == 1
    # The rest of such a file is not even looked at.
    assert load(tmp_path, "frame_size = [800, 500]\n[collect]\n[counters]\n") is None


def test_missing_and_invalid_file(tmp_path):
    with pytest.raises(VisionError, match="cannot read"):
        load_village_layout(tmp_path / "missing.toml", TEMPLATES_DIR, frames.SIZE)
    with pytest.raises(VisionError, match="invalid TOML"):
        load(tmp_path, "[collect\n")


@pytest.mark.parametrize(
    ("old", "new", "match"),
    [
        ("frame_size = [1200, 750]", 'frame_size = "1200x750"', "frame_size"),
        ("frame_size = [1200, 750]", "frame_size = [1200, 750]\nzoom = 1", "unknown key 'zoom'"),
        ("[collect]", "[collect]\npan = true", "unknown key 'pan'"),
        ("margin = 4\n", "", "missing key 'margin'"),
        ("margin = 4", "margin = -1", "margin"),
        ("margin = 4", "margin = 4.5", "margin"),
        ("margin = 4", "margin = 51", "margin"),
        ("min_score = 0.78", "min_score = 0", "min_score"),
        ("min_score = 0.78", "min_score = 1.2", "min_score"),
        ("min_score = 0.78", 'min_score = "high"', "min_score"),
        ("safe_region = [120, 115, 960, 540]", "safe_region = [120, 115, 960]", "safe_region"),
        ("safe_region = [120, 115, 960, 540]", "safe_region = [120, 115, 1200, 540]", "outside"),
        ("safe_region = [120, 115, 960, 540]", "safe_region = [120, 115, 20, 20]", "larger than"),
        ("[1055, 560, 25, 95]]", "[1055, 560, 25, 300]]", "exclusions"),
        ("[1055, 560, 25, 95]]", '"none"]', "exclusions"),
        ("exclusions = [[", "exclusions = 5 #[[", "exclusions"),
        ("icon_probe = [13, 11, 12, 12]", "icon_probe = [30, 11, 12, 12]", "icon_probe"),
        ("icon_probe = [13, 11, 12, 12]", "icon_probe = [13, 11, 0, 12]", "icon_probe"),
        ("overlay_color = [30, 28, 25]", "overlay_color = [30, 28]", "overlay_color"),
        ("overlay_color = [30, 28, 25]\n", "", "missing key 'overlay_color'"),
        ("overlay_tolerance = 6", "overlay_tolerance = 65", "overlay_tolerance"),
        ("overlay_tolerance = 6", "overlay_tolerance = 0.5", "overlay_tolerance"),
        ("overlay_max_area = 1500", "overlay_max_area = 0", "overlay_max_area"),
        ("overlay_max_area = 1500", "overlay_max_area = 600000", "overlay_max_area"),
        ('kind = "elixir"', 'kind = "gold"', "duplicate bubble kind"),
        ('kind = "elixir"', 'kind = ""', "kind"),
        ('kind = "elixir"', 'kind = "elixir"\n  color = "pink"', "unknown key"),
        ('template = "collect/gold.png"', 'template = "../../cli.py"', "leaves the templates"),
        ('template = "collect/gold.png"', 'template = "collect/none.png"', "cannot read"),
        ('template = "collect/gold.png"', 'template = "village/gem.png"', "BGRA"),
        ("icon_min = [0, 170, 200]", "icon_min = [0, 170, 256]", "icon_min"),
        ("icon_min = [0, 170, 200]", "icon_min = [100, 170, 200]", "must not exceed"),
        ("icon_max = [90, 255, 255]", "icon_max = [90, 255]", "icon_max"),
        ('digits_dir = "digits"', 'digits_dir = "village"', "cannot read digit template"),
        ('digits_dir = "digits"', 'digits_dir = "../.."', "leaves the templates"),
        ("min_margin = 0.05", "min_margin = 0", "min_margin"),
        ("icon_tolerance = 30", "icon_tolerance = 300", "icon_tolerance"),
        ("icon_tolerance = 30", "icon_tolerance = 3.5", "icon_tolerance"),
        ('name = "gems"', 'name = "gold"', "duplicate counter"),
        ('name = "gems"', 'name = "trophies"', "name must be one of"),
        ("region = [1030, 63, 120, 24]", "region = [1130, 63, 120, 24]", "outside"),
        ("icon_probe = [1161, 70, 12, 12]", "icon_probe = [1161, 70, 12]", "icon_probe"),
        ("icon_color = [255, 51, 223]", "icon_color = [255, 51, -1]", "icon_color"),
        ("icon_color = [255, 51, 223]\n", "", "missing key 'icon_color'"),
        (GEMS_ENTRY, "", "counter 'gems' is missing"),
    ],
)
def test_validation_errors(tmp_path, old, new, match):
    assert TEXT.count(old) == 1
    with pytest.raises(VisionError, match=match):
        load(tmp_path, TEXT.replace(old, new))


def test_sections_must_be_tables_with_entries(tmp_path):
    with pytest.raises(VisionError, match="must be a table"):
        load(tmp_path, "frame_size = [1200, 750]\ncollect = 1\ncounters = 2\n")
    without_bubbles = TEXT[: TEXT.index("  [[collect.bubble]]")] + TEXT[TEXT.index("[counters]") :]
    with pytest.raises(VisionError, match="missing key 'bubble'"):
        load(tmp_path, without_bubbles)


def bubble_templates(tmp_path, image) -> object:
    base = tmp_path / "templates"
    shutil.copytree(TEMPLATES_DIR, base)
    assert cv2.imwrite(str(base / "collect" / "gold.png"), image)
    return base


def test_a_bubble_template_needs_a_mask_and_structure(tmp_path):
    good = cv2.imread(str(TEMPLATES_DIR / "collect" / "gold.png"), cv2.IMREAD_UNCHANGED)
    no_mask = good.copy()
    no_mask[:, :, 3] = 0
    with pytest.raises(VisionError, match="empty mask"):
        load(tmp_path, TEXT, bubble_templates(tmp_path / "a", no_mask))
    flat = good.copy()
    flat[:, :, :3] = 180
    with pytest.raises(VisionError, match="flat"):
        load(tmp_path, TEXT, bubble_templates(tmp_path / "b", flat))
    tiny = good[:20, :20].copy()
    with pytest.raises(VisionError, match="icon_probe does not fit"):
        load(tmp_path, TEXT, bubble_templates(tmp_path / "c", tiny))
    garbage = bubble_templates(tmp_path / "d", good)
    (garbage / "collect" / "gold.png").write_bytes(b"junk")
    with pytest.raises(VisionError, match="not a readable image"):
        load(tmp_path, TEXT, garbage)
