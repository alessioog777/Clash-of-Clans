"""Property-style randomized invariant tests for the builder-menu decision engine."""

import random

import pytest

from cocdata import load_game_data
from cocplan import (
    MenuDecisionConfig,
    MenuRow,
    MenuSnapshot,
    NoDecision,
    UpgradeDecision,
    decide_menu_upgrade,
)


@pytest.fixture(scope="module")
def game_data():
    return load_game_data()


def _random_snapshot(rng: random.Random, game_data) -> tuple[MenuSnapshot, MenuDecisionConfig]:
    th = rng.choice([12, 13, 14, 15, 16, 17])
    th_limits = game_data.town_hall_limits[th]
    discount = rng.choice([None, 0.0, 0.2, 0.5])
    mult = 1.0 if discount is None else round(1.0 - discount, 10)

    rows: list[MenuRow] = []
    # Mix valid buildings, heroes, traps, walls, new buildings, and adversarial rows.
    building_ids = [
        bid
        for bid, lim in th_limits.buildings.items()
        if lim.max_count > 0 and bid not in ("town_hall", "wall")
    ]
    hero_ids = [hid for hid, lim in th_limits.heroes.items() if lim.max_count > 0]
    trap_ids = [tid for tid, lim in th_limits.traps.items() if lim.max_count > 0]

    for _ in range(rng.randint(0, 14)):
        choice = rng.choice(
            [
                "building",
                "hero",
                "trap",
                "new_building",
                "wall",
                "gems",
                "unknown_name",
                "unknown_res",
                "bad_price",
            ]
        )
        busy = rng.random() < 0.2
        locked = rng.random() < 0.15

        if choice == "building" and building_ids:
            bid = rng.choice(building_ids)
            bdef = game_data.buildings[bid]
            max_lvl = th_limits.buildings[bid].max_level
            lvl = bdef.get_level(rng.randint(1, max_lvl))
            price = None if lvl.cost == 0 else int(round(lvl.cost * mult))
            res = "free" if lvl.cost == 0 else lvl.resource
            rows.append(
                MenuRow(
                    bdef.name_de, "building", rng.randint(1, 4), lvl.level, price, res, busy, locked
                )
            )
        elif choice == "new_building" and building_ids:
            bid = rng.choice(building_ids)
            bdef = game_data.buildings[bid]
            lvl1 = bdef.get_level(1)
            price = None if lvl1.cost == 0 else int(round(lvl1.cost * mult))
            res = "free" if lvl1.cost == 0 else lvl1.resource
            rows.append(MenuRow(bdef.name_de, "new_building", 1, None, price, res, busy, locked))
        elif choice == "hero" and hero_ids:
            hid = rng.choice(hero_ids)
            hdef = game_data.heroes[hid]
            max_lvl = th_limits.heroes[hid].max_level
            lvl = hdef.get_level(rng.randint(1, max_lvl))
            price = None if lvl.cost == 0 else int(round(lvl.cost * mult))
            res = "free" if lvl.cost == 0 else lvl.resource
            rows.append(MenuRow(hdef.name_de, "hero", 1, lvl.level, price, res, busy, locked))
        elif choice == "trap" and trap_ids:
            tid = rng.choice(trap_ids)
            tdef = game_data.traps[tid]
            max_lvl = th_limits.traps[tid].max_level
            lvl = tdef.get_level(rng.randint(1, max_lvl))
            price = int(round(lvl.cost * mult))
            t_lvl = None if rng.random() < 0.5 else lvl.level
            rows.append(
                MenuRow(
                    tdef.name_de,
                    "trap",
                    rng.randint(1, 6),
                    t_lvl,
                    price,
                    lvl.resource,
                    busy,
                    locked,
                )
            )
        elif choice == "wall":
            wdef = game_data.buildings["wall"]
            max_lvl = th_limits.buildings["wall"].max_level
            lvl = wdef.get_level(rng.randint(1, max_lvl))
            price = 0 if lvl.cost == 0 else int(round(lvl.cost * mult))
            rows.append(MenuRow(wdef.name_de, "wall", rng.randint(1, 50), lvl.level, price, "gold"))
        elif choice == "gems":
            rows.append(MenuRow("Bauhütte", "building", 1, 1, 500, "gems", busy, locked))
        elif choice == "unknown_name":
            rows.append(MenuRow("Unbekannter Turm XYZ", "building", 1, 3, 500_000, "gold"))
        elif choice == "unknown_res":
            rows.append(MenuRow("Kanone", "building", 1, 10, 500_000, "unknown"))
        elif choice == "bad_price" and building_ids:
            bid = rng.choice(building_ids)
            bdef = game_data.buildings[bid]
            max_lvl = th_limits.buildings[bid].max_level
            lvl = bdef.get_level(rng.randint(1, max_lvl))
            bogus_price = max(123_456, lvl.cost * 7 + 777)
            rows.append(MenuRow(bdef.name_de, "building", 1, lvl.level, bogus_price, "gold"))

    # Usually include a Town Hall row at the end.
    th_def = game_data.buildings["town_hall"]
    if th + 1 <= len(th_def.levels) and rng.random() < 0.8:
        th_next = th_def.get_level(th + 1)
        th_price = int(round(th_next.cost * mult))
        rows.append(MenuRow(th_def.name_de, "town_hall", 1, th + 1, th_price, th_next.resource))

    resources = {
        "gold": rng.randint(0, 25_000_000),
        "elixir": rng.randint(0, 25_000_000),
        "dark_elixir": rng.randint(0, 400_000),
    }
    caps = {"gold": 25_000_000, "elixir": 25_000_000, "dark_elixir": 400_000}
    total_builders = rng.randint(1, 6)
    free_builders = rng.randint(0, total_builders)
    snapshot = MenuSnapshot(
        rows=rows,
        complete=rng.choice([True, False]),
        resources=resources,
        storage_caps=caps,
        free_builders=free_builders,
        total_builders=total_builders,
        town_hall_level=th,
        event_discount=discount,
    )
    cfg = MenuDecisionConfig(
        allow_town_hall_upgrade=rng.choice([True, False]),
        town_hall_max_price=rng.choice([None, 5_000_000, 15_000_000, 30_000_000]),
        keep_one_hero_for_attacks=rng.choice([True, False]),
        resource_reserves=(
            ("gold", rng.choice([0, 500_000])),
            ("elixir", rng.choice([0, 500_000])),
            ("dark_elixir", rng.choice([0, 10_000])),
        ),
    )
    return snapshot, cfg


def test_random_snapshots_never_violate_safety_invariants(game_data):
    rng = random.Random(20261218)

    for _ in range(300):
        snapshot, cfg = _random_snapshot(rng, game_data)
        result = decide_menu_upgrade(snapshot, game_data=game_data, config=cfg)

        # Every input row is accounted for in either ranked or skipped.
        assert len(result.ranked) + len(result.skipped) == len(snapshot.rows)

        if snapshot.free_builders == 0:
            assert isinstance(result.decision, NoDecision)
            assert result.ranked == ()
            continue

        if isinstance(result.decision, UpgradeDecision):
            d = result.decision
            assert d == result.ranked[0]
            assert not d.row.busy
            assert not d.row.locked
            assert d.row.resource not in ("gems", "unknown")
            assert d.cocdata_id != "wall"
            assert d.row.kind != "wall"

            # Never violates available resources or reserve.
            if d.price > 0 and d.resource != "free":
                avail = snapshot.resources.get(d.resource, 0)
                assert avail >= d.price
                assert avail - d.price >= cfg.reserve_for(d.resource)

            # Town Hall safety invariants.
            if d.cocdata_id == "town_hall":
                assert cfg.allow_town_hall_upgrade is True
                assert snapshot.complete is True
                assert cfg.town_hall_max_price is not None
                assert d.price <= cfg.town_hall_max_price
                assert d.to_level == snapshot.town_hall_level + 1
                # No higher-priority row could have been eligible.
                assert all(item.cocdata_id == "town_hall" for item in result.ranked)
                # No non-wall/non-TH/non-deco/non-gems/non-locked row present.
                for r in snapshot.rows:
                    if r.kind in ("wall", "town_hall") or r.resource == "gems" or r.locked:
                        continue
                    # Only deco-only buildings may remain.
                    assert r.name_de in {
                        game_data.buildings[bid].name_de
                        for bid in cfg.deco_only_ids
                        if bid in game_data.buildings
                    }

        # Wall budget is always non-negative.
        assert result.wall_budget["gold"] >= 0
        assert result.wall_budget["elixir"] >= 0
