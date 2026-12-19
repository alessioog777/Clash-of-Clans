from pathlib import Path

import numpy as np
import pytest
from fakes import make_frame, paste, png_bytes, solid_frame, textured_patch

from cocbot.errors import VisionError
from cocbot.geometry import Point, Region, Size
from cocbot.state import Screen
from cocbot.vision import (
    Anchor,
    ScreenClassifier,
    ScreenDefinition,
    load_screens,
    load_template,
    match_in_region,
    template_from_array,
)

SIZE = Size(1280, 720)
REGION_A = Region(20, 590, 150, 120)
REGION_B = Region(1000, 20, 200, 100)
AT_A = Point(40, 600)
AT_B = Point(1050, 40)


@pytest.fixture(scope="module")
def background():
    return make_frame(SIZE, seed=11)


@pytest.fixture(scope="module")
def patch_a():
    return textured_patch(60, 40, seed=1)


@pytest.fixture(scope="module")
def patch_b():
    return textured_patch(50, 30, seed=2)


@pytest.fixture(scope="module")
def definitions(patch_a, patch_b):
    return [
        ScreenDefinition(
            Screen.VILLAGE,
            (Anchor("attack_button", template_from_array("a", patch_a), REGION_A, 0.9),),
        ),
        ScreenDefinition(
            Screen.BATTLE,
            (Anchor("end_button", template_from_array("b", patch_b), REGION_B, 0.9),),
        ),
    ]


def test_pasted_patch_is_found_at_the_right_location(background, patch_a):
    frame = paste(background, patch_a, AT_A)
    result = match_in_region(frame, template_from_array("a", patch_a), REGION_A)
    assert result.score > 0.99
    assert result.location == AT_A


def test_absent_patch_scores_low(background, patch_a):
    result = match_in_region(background, template_from_array("a", patch_a), REGION_A)
    assert result.score < 0.5


def test_patch_outside_the_region_is_not_found(background, patch_a):
    frame = paste(background, patch_a, Point(600, 300))
    assert match_in_region(frame, template_from_array("a", patch_a), REGION_A).score < 0.5


def test_flat_region_scores_zero_not_nan(patch_a):
    template = template_from_array("a", patch_a)
    for colour in ((0, 0, 0), (255, 255, 255), (17, 99, 200)):
        result = match_in_region(solid_frame(SIZE, colour), template, REGION_A)
        assert result.score == 0.0
        assert not np.isnan(result.score)


def test_partly_flat_region_gives_a_finite_score(background, patch_a):
    frame = background.copy()
    frame[590:650, 20:170] = 128  # flat upper half of the region
    score = match_in_region(frame, template_from_array("a", patch_a), REGION_A).score
    assert np.isfinite(score)
    assert -1.0 <= score < 0.5


def test_flat_template_is_rejected():
    with pytest.raises(VisionError, match="flat"):
        template_from_array("flat", np.full((20, 20, 3), 80, dtype=np.uint8))


@pytest.mark.parametrize(
    "image",
    [
        np.zeros((20, 20), dtype=np.uint8),
        np.zeros((20, 20, 4), dtype=np.uint8),
        np.zeros((20, 20, 3), dtype=np.float32),
        [[1, 2, 3]],
    ],
)
def test_template_must_be_a_uint8_bgr_image(image):
    with pytest.raises(VisionError):
        template_from_array("bad", image)


def test_template_larger_than_its_region_is_rejected(background, patch_a):
    with pytest.raises(VisionError, match="larger"):
        match_in_region(background, template_from_array("a", patch_a), Region(0, 0, 59, 40))


def test_region_outside_the_frame_is_rejected(background, patch_a):
    with pytest.raises(VisionError):
        match_in_region(background, template_from_array("a", patch_a), Region(1200, 600, 150, 150))


def test_each_synthetic_screen_is_classified(background, patch_a, patch_b, definitions):
    classifier = ScreenClassifier(definitions)
    village = classifier.classify(paste(background, patch_a, AT_A))
    assert village.screen is Screen.VILLAGE
    assert village.score > 0.99
    battle = classifier.classify(paste(background, patch_b, AT_B))
    assert battle.screen is Screen.BATTLE
    assert battle.score > 0.99


def test_details_carry_every_anchor_score(background, patch_a, definitions):
    result = ScreenClassifier(definitions).classify(paste(background, patch_a, AT_A))
    assert [detail.screen for detail in result.details] == [Screen.VILLAGE, Screen.BATTLE]
    village, battle = result.details
    assert village.matched is True
    assert battle.matched is False
    assert village.anchor_scores[0][0] == "attack_button"
    assert village.anchor_scores[0][1] > 0.99
    assert battle.anchor_scores[0][0] == "end_button"
    assert battle.anchor_scores[0][1] < 0.5


def test_neither_screen_is_unknown_with_the_best_score_seen(background, definitions):
    result = ScreenClassifier(definitions).classify(background)
    assert result.screen is Screen.UNKNOWN
    assert result.score == max(detail.score for detail in result.details)
    assert result.score < 0.5
    assert len(result.details) == 2


def test_two_matches_within_the_margin_are_unknown(background, patch_a, patch_b, definitions):
    frame = paste(paste(background, patch_a, AT_A), patch_b, AT_B)
    result = ScreenClassifier(definitions, ambiguity_margin=0.05).classify(frame)
    assert result.screen is Screen.UNKNOWN
    assert all(detail.matched for detail in result.details)


def test_clear_winner_outside_the_margin_is_reported(background, patch_a, patch_b, definitions):
    rng = np.random.default_rng(5)
    noisy_b = np.clip(patch_b.astype(np.int16) + rng.integers(-90, 91, patch_b.shape), 0, 255)
    frame = paste(paste(background, patch_a, AT_A), noisy_b.astype(np.uint8), AT_B)
    lenient = [
        definitions[0],
        ScreenDefinition(
            Screen.BATTLE,
            (Anchor("end_button", definitions[1].anchors[0].template, REGION_B, 0.5),),
        ),
    ]
    result = ScreenClassifier(lenient, ambiguity_margin=0.05).classify(frame)
    village, battle = result.details
    assert battle.matched and village.score - battle.score > 0.05
    assert result.screen is Screen.VILLAGE


def test_screen_score_is_the_minimum_anchor_score(background, patch_a, patch_b):
    definition = ScreenDefinition(
        Screen.VILLAGE,
        (
            Anchor("present", template_from_array("a", patch_a), REGION_A, 0.9),
            Anchor("absent", template_from_array("b", patch_b), REGION_B, 0.9),
        ),
    )
    result = ScreenClassifier([definition]).classify(paste(background, patch_a, AT_A))
    (detail,) = result.details
    scores = dict(detail.anchor_scores)
    assert scores["present"] > 0.99
    assert detail.score == scores["absent"]
    assert detail.matched is False
    assert result.screen is Screen.UNKNOWN


def test_anchor_without_threshold_uses_min_score(background, patch_a):
    definition = ScreenDefinition(
        Screen.VILLAGE, (Anchor("a", template_from_array("a", patch_a), REGION_A, 0.0),)
    )
    frame = paste(background, patch_a, AT_A)
    assert ScreenClassifier([definition], min_score=0.85).classify(frame).screen is Screen.VILLAGE


def test_has_definitions(definitions):
    assert ScreenClassifier(definitions).has_definitions is True
    assert ScreenClassifier([]).has_definitions is False


def test_defines_names_only_screens_with_a_definition(definitions):
    classifier = ScreenClassifier(definitions)
    for screen in Screen:
        assert classifier.defines(screen) is any(d.screen is screen for d in definitions)
    assert ScreenClassifier([]).defines(Screen.VILLAGE) is False


def test_empty_definitions_are_unknown_with_score_zero(background):
    result = ScreenClassifier([]).classify(background)
    assert result.screen is Screen.UNKNOWN
    assert result.score == 0.0
    assert result.details == ()


@pytest.mark.parametrize(
    "frame",
    [
        np.zeros((720, 1280, 3), dtype=np.float32),
        np.zeros((720, 1280), dtype=np.uint8),
        np.zeros((720, 1280, 4), dtype=np.uint8),
        None,
    ],
)
def test_bad_frame_is_rejected(frame, definitions):
    with pytest.raises(VisionError):
        ScreenClassifier(definitions).classify(frame)
    with pytest.raises(VisionError):
        ScreenClassifier([]).classify(frame)


def test_classifier_rejects_invalid_definitions(definitions):
    with pytest.raises(VisionError, match="duplicate"):
        ScreenClassifier([definitions[0], definitions[0]])
    with pytest.raises(VisionError, match="unknown"):
        ScreenClassifier([ScreenDefinition(Screen.UNKNOWN, definitions[0].anchors)])
    with pytest.raises(VisionError, match="no anchors"):
        ScreenClassifier([ScreenDefinition(Screen.LOADING, ())])
    with pytest.raises(VisionError):
        ScreenClassifier(definitions, min_score=0)
    with pytest.raises(VisionError):
        ScreenClassifier(definitions, ambiguity_margin=0.6)


# --- load_screens -------------------------------------------------------------------------

VALID = """
[[screen]]
id = "village"
  [[screen.anchor]]
  name = "attack_button"
  template = "village/attack_button.png"
  region = [20, 590, 150, 120]
  threshold = 0.9
  [[screen.anchor]]
  name = "shop_button"
  template = "village/shop_button.png"
  region = [1000, 20, 200, 100]

[[screen]]
id = "battle"
  [[screen.anchor]]
  name = "end_button"
  template = "battle/end_button.png"
  region = [0, 0, 1280, 720]
"""


@pytest.fixture
def templates(tmp_path, patch_a, patch_b) -> Path:
    base = tmp_path / "templates"
    (base / "village").mkdir(parents=True)
    (base / "battle").mkdir()
    (base / "village" / "attack_button.png").write_bytes(png_bytes(patch_a))
    (base / "village" / "shop_button.png").write_bytes(png_bytes(patch_b))
    (base / "battle" / "end_button.png").write_bytes(png_bytes(patch_b))
    (base / "flat.png").write_bytes(png_bytes(np.full((20, 20, 3), 99, dtype=np.uint8)))
    (base / "garbage.png").write_bytes(b"this is not an image")
    (base / "empty.png").write_bytes(b"")
    (tmp_path / "outside.png").write_bytes(png_bytes(patch_a))
    return base


def load(tmp_path, templates, config, text):
    path = tmp_path / "screens.toml"
    if "frame_size" not in text:
        text = "frame_size = [1280, 720]\n" + text
    path.write_text(text, encoding="utf-8")
    return load_screens(path, templates, config.vision, config.size)


def test_load_screens_happy_path(tmp_path, templates, config, background, patch_a, patch_b):
    village, battle = load(tmp_path, templates, config, VALID)
    assert village.screen is Screen.VILLAGE
    assert [anchor.name for anchor in village.anchors] == ["attack_button", "shop_button"]
    assert village.anchors[0].region == REGION_A
    assert village.anchors[0].threshold == 0.9
    assert village.anchors[1].threshold == config.vision.min_score  # default
    assert village.anchors[0].template.image.shape == (40, 60, 3)
    assert battle.screen is Screen.BATTLE

    frame = paste(paste(background, patch_a, AT_A), patch_b, AT_B)
    classifier = ScreenClassifier([village], config.vision.min_score)
    assert classifier.classify(frame).screen is Screen.VILLAGE


def test_load_template_from_file(templates, patch_a):
    template = load_template(templates / "village" / "attack_button.png")
    assert template.name == "attack_button.png"
    assert np.array_equal(template.image, patch_a)


def test_file_without_definitions_loads_as_empty(tmp_path, templates, config):
    assert load(tmp_path, templates, config, "# nothing defined yet\n") == []


def test_missing_and_invalid_screens_file(tmp_path, templates, config):
    with pytest.raises(VisionError, match="cannot read"):
        load_screens(tmp_path / "missing.toml", templates, config.vision, config.size)
    with pytest.raises(VisionError, match="invalid TOML"):
        load(tmp_path, templates, config, "[[screen\n")


def anchor(**overrides) -> str:
    values = {
        "name": '"attack_button"',
        "template": '"village/attack_button.png"',
        "region": "[20, 590, 150, 120]",
    }
    values.update(overrides)
    lines = [f"  {key} = {value}" for key, value in values.items() if value is not None]
    return "  [[screen.anchor]]\n" + "\n".join(lines) + "\n"


def screen(screen_id: str = '"village"', anchors: str | None = None, extra: str = "") -> str:
    return f"[[screen]]\nid = {screen_id}\n{extra}" + (anchor() if anchors is None else anchors)


@pytest.mark.parametrize(
    ("text", "match"),
    [
        ('title = "x"\n' + screen(), "unknown key"),
        (screen(extra='colour = "red"\n'), "unknown key"),
        (screen(anchors=anchor(must_be_absent="true")), "unknown key"),
        (screen(screen_id='"unknown"'), "id must be one of"),
        (screen(screen_id='"castle"'), "id must be one of"),
        (screen(screen_id="7"), "id must be one of"),
        (screen() + screen(), "duplicate screen id"),
        (screen(anchors=anchor() + anchor()), "duplicate anchor name"),
        (screen(anchors=""), "at least one"),
        (screen(anchors=anchor(name=None)), "name"),
        (screen(anchors=anchor(name='""')), "name"),
        (screen(anchors=anchor(region=None)), "region"),
        (screen(anchors=anchor(region="[20, 590, 150]")), "region"),
        (screen(anchors=anchor(region="[20.0, 590, 150, 120]")), "region"),
        (screen(anchors=anchor(region="[true, 590, 150, 120]")), "region"),
        (screen(anchors=anchor(region='"20,590,150,120"')), "region"),
        (screen(anchors=anchor(region="[1200, 590, 150, 120]")), "outside"),
        (screen(anchors=anchor(region="[20, 650, 150, 120]")), "outside"),
        (screen(anchors=anchor(region="[-1, 590, 150, 120]")), "negative"),
        (screen(anchors=anchor(region="[20, 590, 0, 120]")), "positive"),
        (screen(anchors=anchor(threshold="0")), "threshold"),
        (screen(anchors=anchor(threshold="1.5")), "threshold"),
        (screen(anchors=anchor(threshold="-0.2")), "threshold"),
        (screen(anchors=anchor(threshold='"high"')), "threshold"),
        (screen(anchors=anchor(threshold="true")), "threshold"),
        (screen(anchors=anchor(template=None)), "template"),
        (screen(anchors=anchor(template='"../outside.png"')), "leaves the templates directory"),
        (screen(anchors=anchor(template='"village/../../outside.png"')), "leaves the templates"),
        (screen(anchors=anchor(template='"village/missing.png"')), "cannot read template"),
        (screen(anchors=anchor(template='"garbage.png"')), "not a readable image"),
        (screen(anchors=anchor(template='"empty.png"')), "not a readable image"),
        (screen(anchors=anchor(template='"flat.png"')), "flat"),
        (screen(anchors=anchor(region="[20, 590, 59, 120]")), "larger than its region"),
        (screen(anchors=anchor(region="[20, 590, 150, 39]")), "larger than its region"),
    ],
)
def test_load_screens_validation_errors(tmp_path, templates, config, text, match):
    with pytest.raises(VisionError, match=match):
        load(tmp_path, templates, config, text)


def test_absolute_template_path_is_rejected(tmp_path, templates, config):
    outside = (tmp_path / "outside.png").as_posix()
    with pytest.raises(VisionError, match="leaves the templates directory"):
        load(tmp_path, templates, config, screen(anchors=anchor(template=f'"{outside}"')))


def test_load_template_with_an_absurd_header_size_is_a_vision_error(tmp_path):
    import struct
    import zlib

    def chunk(kind: bytes, payload: bytes) -> bytes:
        crc = zlib.crc32(kind + payload)
        return struct.pack(">I", len(payload)) + kind + payload + struct.pack(">I", crc)

    header = struct.pack(">IIBBBBB", 100_000, 100_000, 8, 2, 0, 0, 0)
    data = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", header)
        + chunk(b"IDAT", zlib.compress(b"\x00" * 64))
        + chunk(b"IEND", b"")
    )
    path = tmp_path / "huge.png"
    path.write_bytes(data)
    with pytest.raises(VisionError, match="not a readable image"):
        load_template(path)
