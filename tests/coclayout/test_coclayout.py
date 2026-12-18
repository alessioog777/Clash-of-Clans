"""Tests for coclayout: validation, scoring monotonicity, generation quality, rendering."""

from dataclasses import replace
from pathlib import Path

import cv2
import pytest

from cocdata import load_game_data
from coclayout import (
    DEFAULT_FARM_WEIGHTS,
    DEFAULT_WAR_WEIGHTS,
    GRID_SIZE,
    LayoutValidationError,
    Placement,
    ScoreWeights,
    compute_coverage_map,
    compute_red_line,
    generate_layout,
    generate_random_layout,
    generate_square_layout,
    load_all_layouts,
    load_layout,
    render_ascii,
    render_png,
    score_layout,
    validate_layout,
)


@pytest.fixture(scope="module")
def game_data():
    return load_game_data()


def test_all_packaged_th7_to_th17_war_and_farm_layouts_load_and_validate(game_data) -> None:
    layouts = load_all_layouts(game_data=game_data)
    for th in range(7, 18):
        for mode in ("war", "farm"):
            assert (th, mode) in layouts, f"Missing packaged layout TH{th} {mode}"
            lay = layouts[(th, mode)]
            assert lay == load_layout(th, mode, game_data=game_data)
            validate_layout(lay, game_data)


def test_validator_rejects_bounds_overlaps_and_wrong_counts(game_data) -> None:
    base = load_layout(12, "war", game_data=game_data)

    # Out of bounds building.
    oob = replace(
        base,
        placements=(replace(base.placements[0], x=GRID_SIZE - 1), *base.placements[1:]),
    )
    with pytest.raises(LayoutValidationError, match="extends outside"):
        validate_layout(oob, game_data)

    # Overlapping placements.
    p0, p1 = base.placements[0], base.placements[1]
    overlap = replace(
        base,
        placements=(p0, replace(p1, x=p0.x, y=p0.y), *base.placements[2:]),
    )
    with pytest.raises(LayoutValidationError, match="Overlap"):
        validate_layout(overlap, game_data)

    # Missing building.
    missing = replace(base, placements=base.placements[1:])
    with pytest.raises(LayoutValidationError, match="requires exact count"):
        validate_layout(missing, game_data)

    # Too many walls.
    max_walls = game_data.town_hall_limits[12].buildings["wall"].max_count
    extra_walls = list(base.walls)
    occupied = set(base.walls)
    for x in range(GRID_SIZE):
        for y in range(GRID_SIZE):
            if len(extra_walls) > max_walls:
                break
            if (x, y) not in occupied:
                extra_walls.append((x, y))
                occupied.add((x, y))
    with pytest.raises(LayoutValidationError, match="allows at most"):
        validate_layout(replace(base, walls=tuple(extra_walls)), game_data)

    # Duplicate wall coordinate.
    dup_wall = replace(base, walls=(base.walls[0], base.walls[0]))
    with pytest.raises(LayoutValidationError, match="Duplicate wall"):
        validate_layout(dup_wall, game_data)

    # Wall placed inside placements.
    bad_wall = replace(base, placements=(*base.placements, Placement("wall", 1, 0, 0)))
    with pytest.raises(LayoutValidationError, match="Layout.walls"):
        validate_layout(bad_wall, game_data)


def test_scoring_monotonicity_th_edge_and_wall_layer_removal(game_data) -> None:
    war = load_layout(12, "war", game_data=game_data)
    orig = score_layout(war, game_data=game_data)

    # 1. Moving the Town Hall to the outer edge strictly lowers the war score.
    th_idx = next(i for i, p in enumerate(war.placements) if p.entity_id == "town_hall")
    th_p = war.placements[th_idx]
    # Swap Town Hall with the outermost 4x4 building to push it to the map edge.
    edge_4x4 = max(
        (
            (i, p)
            for i, p in enumerate(war.placements)
            if i != th_idx
            and p.entity_id in game_data.buildings
            and game_data.buildings[p.entity_id].footprint == (4, 4)
        ),
        key=lambda pair: abs(pair[1].x - 20) + abs(pair[1].y - 20),
    )
    swapped = list(war.placements)
    swapped[th_idx] = Placement(th_p.entity_id, th_p.instance, edge_4x4[1].x, edge_4x4[1].y)
    swapped[edge_4x4[0]] = Placement(edge_4x4[1].entity_id, edge_4x4[1].instance, th_p.x, th_p.y)
    th_at_edge = replace(war, placements=tuple(swapped))
    validate_layout(th_at_edge, game_data)
    edge_score = score_layout(th_at_edge, game_data=game_data)

    assert edge_score.raw_scores["town_hall_protection"] < orig.raw_scores["town_hall_protection"]
    assert edge_score.total < orig.total

    # 2. Removing the outer wall ring (one wall layer) strictly lowers the score.
    xs = [x for x, _ in war.walls]
    ys = [y for _, y in war.walls]
    min_x, max_x, min_y, max_y = min(xs), max(xs), min(ys), max(ys)
    stripped_walls = tuple(
        (x, y) for x, y in war.walls if x not in (min_x, max_x) and y not in (min_y, max_y)
    )
    fewer_layers = replace(war, walls=stripped_walls)
    validate_layout(fewer_layers, game_data)
    stripped_score = score_layout(fewer_layers, game_data=game_data)

    assert (
        stripped_score.raw_metrics["town_hall_wall_layers"]
        < orig.raw_metrics["town_hall_wall_layers"]
    )
    assert stripped_score.total < orig.total

    # 3. Custom weights are honored and validated.
    th_only = ScoreWeights(0, 1.0, 0, 0, 0, 0, 0, 0)
    custom = score_layout(war, game_data=game_data, weights=th_only)
    assert custom.total == pytest.approx(custom.raw_scores["town_hall_protection"], abs=0.05)
    assert DEFAULT_WAR_WEIGHTS.town_hall_protection > DEFAULT_FARM_WEIGHTS.town_hall_protection
    assert DEFAULT_FARM_WEIGHTS.storage_protection > DEFAULT_WAR_WEIGHTS.storage_protection


@pytest.mark.parametrize("th", [7, 10, 12, 15, 17])
@pytest.mark.parametrize("mode", ["war", "farm"])
def test_generated_layout_beats_random_and_square_baselines(th: int, mode: str, game_data) -> None:
    lay = load_layout(th, mode, game_data=game_data)  # type: ignore[arg-type]
    gen_score = score_layout(lay, game_data=game_data).total
    rand_score = score_layout(
        generate_random_layout(th, mode, seed=th * 10, game_data=game_data),  # type: ignore[arg-type]
        game_data=game_data,
    ).total
    sq_score = score_layout(
        generate_square_layout(th, mode, game_data=game_data),  # type: ignore[arg-type]
        game_data=game_data,
    ).total

    assert gen_score > rand_score + 15.0, f"TH{th} {mode}: {gen_score} vs rand {rand_score}"
    assert gen_score > sq_score + 15.0, f"TH{th} {mode}: {gen_score} vs sq {sq_score}"


def test_generator_is_deterministic_with_same_seed(game_data) -> None:
    a = generate_layout(9, "war", seed=1234, iterations=25, game_data=game_data)
    b = generate_layout(9, "war", seed=1234, iterations=25, game_data=game_data)
    assert a == b
    validate_layout(a, game_data)


def test_coverage_red_line_and_renderers(tmp_path: Path, game_data) -> None:
    lay = load_layout(12, "war", game_data=game_data)
    cov = compute_coverage_map(lay, game_data)
    assert len(cov.ground_dps) == GRID_SIZE and len(cov.ground_dps[0]) == GRID_SIZE
    assert max(max(row) for row in cov.ground_dps) > 0.0
    assert max(max(row) for row in cov.air_dps) > 0.0

    red = compute_red_line(lay, game_data)
    # Every building tile is inside the red line.
    for p in lay.placements:
        if p.entity_id in game_data.buildings:
            assert red[p.y][p.x] is True

    ascii_map = render_ascii(lay, game_data)
    assert "TH12 WAR" in ascii_map
    assert "#" in ascii_map and "T" in ascii_map

    png_out = render_png(lay, tmp_path / "th12_war.png", game_data=game_data, tile_px=12)
    assert png_out.is_file()
    img = cv2.imread(str(png_out))
    assert img is not None
    assert img.shape[0] == GRID_SIZE * 12
    assert img.shape[1] == GRID_SIZE * 12 + 340
