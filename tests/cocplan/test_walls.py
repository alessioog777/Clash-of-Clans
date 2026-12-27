"""Tests for cocplan.walls and CLI `python -m cocplan walls`."""

import json
from pathlib import Path

import pytest

from cocplan.cli import main
from cocplan.walls import (
    WALLS_SCHEMA_VERSION,
    format_walls_de,
    parse_walls_spec,
    plan_walls,
    walls_from_menu_rows,
)

MENU_TH12_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"


def test_th12_wall_costs_from_cocdata_and_discount():
    walls = parse_walls_spec("9=2,10=268,11=0,12=0,13=22")
    assert walls == {9: 2, 10: 268, 13: 22}

    # Full cocdata TH12 prices:
    # L9->10: 2 * 200k = 400k; L10->11: 270 * 500k = 135M;
    # L11->12: 270 * 1M = 270M; L12->13: 270 * 1.5M = 405M -> total 810_400_000
    full = plan_walls(walls, town_hall=12)
    assert full.town_hall == 12
    assert full.max_wall_level == 13
    assert full.total_walls == 292
    assert full.gross_cost == 810_400_000
    assert full.net_cost == 810_400_000
    assert full.gold_only_cost == 0
    assert full.gold_or_elixir_cost == 810_400_000
    assert [(s.from_level, s.to_level, s.count, s.unit_cost) for s in full.steps] == [
        (9, 10, 2, 200_000),
        (10, 11, 270, 500_000),
        (11, 12, 270, 1_000_000),
        (12, 13, 270, 1_500_000),
    ]

    # 50% event discount halves every step exactly
    half = plan_walls(walls, town_hall=12, discount_factor=0.5)
    assert half.gross_cost == 405_200_000
    assert half.net_cost == 405_200_000
    assert [s.unit_cost for s in half.steps] == [100_000, 250_000, 500_000, 750_000]
    txt = format_walls_de(half)
    assert "Mauerplan Rathaus 12" in txt
    assert "405 200 000" in txt
    assert "L9->L10" in txt


def test_wall_rings_apply_to_most_expensive_level_first():
    # 10 walls at L11 -> 10x L11->12 (1M each) + 10x L12->13 (1.5M each) = 25M
    # 12 Wall Rings: 10 applied to L12->13 (saves 15M) + 2 applied to L11->12 (saves 2M) = 17M saved
    plan = plan_walls({11: 10}, town_hall=12, rings=12)
    assert plan.gross_cost == 25_000_000
    assert plan.rings_used == 12
    assert plan.ring_savings == 17_000_000
    assert plan.net_cost == 8_000_000
    assert [(s.to_level, s.rings_applied, s.net_cost) for s in plan.steps] == [
        (12, 2, 8_000_000),
        (13, 10, 0),
    ]


def test_wall_farming_time_with_share_and_loot_per_hour():
    # Net cost 405_200_000 with gold=1M/h, elixir=1M/h, share=0.5 -> wall rate 1M/h -> 405.2 h
    plan = plan_walls(
        {9: 2, 10: 268, 13: 22},
        town_hall=12,
        discount_factor=0.5,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
        share=0.5,
    )
    assert plan.wall_loot_per_hour == pytest.approx(1_000_000.0)
    assert plan.farm_hours == pytest.approx(405.2)

    # Higher share (100%) halves the farming hours
    plan_full_share = plan_walls(
        {9: 2, 10: 268, 13: 22},
        town_hall=12,
        discount_factor=0.5,
        loot_per_hour={"gold": 1_000_000, "elixir": 1_000_000, "dark_elixir": 10_000},
        share=1.0,
    )
    assert plan_full_share.farm_hours == pytest.approx(202.6)


def test_walls_from_menu_scan_rows_and_cli_json_schema(capsys):
    fixture = json.loads(MENU_TH12_PATH.read_text(encoding="utf-8"))
    walls = walls_from_menu_rows(fixture["rows"], town_hall=fixture["town_hall"])
    # 2x L9, 273x L10, 1x L11, 6x L12 listed + 18 unlisted at TH12 max L13 = 300
    assert walls == {9: 2, 10: 273, 11: 1, 12: 6, 13: 18}
    assert sum(walls.values()) == 300

    rc = main(
        [
            "walls",
            str(MENU_TH12_PATH),
            "--discount",
            "0.5",
            "--rings",
            "5",
            "--loot-per-hour",
            "gold=1000000,elixir=1000000,dark=10000",
            "--share",
            "0.5",
            "--json",
        ]
    )
    assert rc == 0
    payload = json.loads(capsys.readouterr().out)
    assert payload["schema"] == WALLS_SCHEMA_VERSION == "cocplan.walls/1"
    assert payload["town_hall"] == 12
    assert payload["total_walls"] == 300
    assert payload["rings_used"] == 5
    assert payload["ring_savings"] == 5 * 750_000
    assert payload["farm_hours"] is not None and payload["farm_hours"] > 0

    with pytest.raises(ValueError, match="share"):
        plan_walls({10: 10}, town_hall=12, share=0.0)
    with pytest.raises(ValueError, match="walls"):
        parse_walls_spec("bad_format")
