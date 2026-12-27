"""Tests for cocplan.bot_chooser (duck-typed bot snapshot contract and owner safety rules)."""

import json
from collections.abc import Mapping
from dataclasses import dataclass, replace
from pathlib import Path

from cocplan.bot_chooser import BotChooserConfig, ChooserDecision, CocplanChooser

DATA_PATH = Path(__file__).resolve().parent / "data" / "menu_th12_en.json"


@dataclass(frozen=True)
class MenuRow:
    """Local test dataclass matching the bot's MenuRow fields (no cocbot import)."""

    name: str
    kind: str
    count: int | None
    target_level: int | None
    price: int | None
    resource: str
    busy: bool | None
    locked: bool | None


@dataclass(frozen=True)
class MenuSnapshot:
    """Local test dataclass matching the bot's MenuSnapshot fields (no cocbot import)."""

    rows: tuple[MenuRow, ...]
    complete: bool
    resources: Mapping[str, int | None]
    storage_caps: Mapping[str, int | None]
    free_builders: int | None
    total_builders: int | None
    town_hall_level: int
    event_discount: float | None


def _row_from_fixture(raw: dict) -> MenuRow:
    name = raw["name"]
    if raw.get("in_progress"):
        kind = "hero" if name == "Archer Queen" else "building"
        return MenuRow(
            name=name,
            kind=kind,
            count=raw["count"],
            target_level=raw["target_level"],
            price=None,
            resource="unknown",
            busy=True,
            locked=False,
        )
    target = raw["target_level"]
    if target == "new":
        price_val = 0 if raw["price"] == "FREE" else raw["price"]
        res_val = "free" if raw["price"] == "FREE" else raw["resource"]
        return MenuRow(
            name=name,
            kind="new",
            count=raw["count"],
            target_level=1,
            price=price_val,
            resource=res_val,
            busy=False,
            locked=False,
        )
    if name == "Town Hall":
        kind = "town_hall"
        locked = True
    elif name == "Wall":
        kind = "wall"
        locked = False
    elif name in ("Barbarian King", "Archer Queen", "Grand Warden", "Minion Prince"):
        kind = "hero"
        locked = False
    else:
        kind = "building"
        locked = False
    return MenuRow(
        name=name,
        kind=kind,
        count=raw["count"],
        target_level=target,
        price=raw["price"],
        resource=raw["resource"],
        busy=False,
        locked=locked,
    )


def _real_th12_snapshot(
    *,
    free_builders: int | None = 4,
    total_builders: int | None = 5,
    resources: dict[str, int | None] | None = None,
    complete: bool = True,
    event_discount: float | None = 0.5,
) -> MenuSnapshot:
    fixture = json.loads(DATA_PATH.read_text(encoding="utf-8"))
    rows = tuple(_row_from_fixture(r) for r in fixture["rows"])
    default_res = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 240_000}
    caps = {"gold": 14_000_000, "elixir": 14_000_000, "dark_elixir": 240_000}
    return MenuSnapshot(
        rows=rows,
        complete=complete,
        resources=default_res if resources is None else resources,
        storage_caps=caps,
        free_builders=free_builders,
        total_builders=total_builders,
        town_hall_level=12,
        event_discount=event_discount,
    )


def test_real_th12_snapshot_4_of_5_builders_queen_busy_picks_archer_tower():
    snap = _real_th12_snapshot()
    chooser = CocplanChooser(BotChooserConfig(menu_walls=True))

    dec = chooser.choose(snap)

    assert isinstance(dec, ChooserDecision)
    assert dec.disable is False
    assert dec.index == 6
    assert dec.item == "Archer Tower"
    assert dec.pay is None
    assert "Archer Tower" in dec.reason

    # Every other row (19 of 20) must have an explicit rejection reason
    rej = dict(dec.rejected)
    assert len(rej) == len(snap.rows) - 1
    assert 6 not in rej
    assert rej[0] == "busy"  # Archer Queen
    assert rej[1] == "hero already upgrading"  # Barbarian King
    assert rej[2] == "new building not supported (price reserved)"  # Squad Barracks
    assert rej[3] == "new building not supported"  # Crafting Station
    assert rej[4] == "hero already upgrading"  # Minion Prince
    assert rej[5] == "hero already upgrading"  # Grand Warden
    assert rej[7] == "lower priority"  # Cannon L15
    assert rej[8] == "lower priority"  # Cannon L14
    assert rej[15] == "wall sink (regular upgrade available)"  # Wall L13
    assert rej[18] == "wall sink (regular upgrade available)"  # Wall L10
    assert rej[19] == "town hall disabled"  # Town Hall L13

    # Completely deterministic
    assert chooser.choose(snap) == dec


def test_zero_free_builders_falls_back_to_lowest_wall_or_nothing():
    snap = _real_th12_snapshot(free_builders=0, total_builders=5)

    # With menu_walls=True -> lowest target_level Wall (L10 at index 18), paid via fuller storage
    dec_walls = CocplanChooser(BotChooserConfig(menu_walls=True)).choose(snap)
    assert dec_walls.disable is False
    assert dec_walls.index == 18
    assert dec_walls.item == "Wall"
    assert (
        dec_walls.pay == "gold"
    )  # Gold has 14M free vs Elixir 13.15M after Squad Barracks reserve
    rej = dict(dec_walls.rejected)
    assert rej[6] == "no free builder"
    assert rej[15] == "lower priority"

    # When Elixir storage is fuller than Gold, wall chooses elixir as pay
    snap_elixir_fuller = _real_th12_snapshot(
        free_builders=0,
        total_builders=5,
        resources={"gold": 5_000_000, "elixir": 14_000_000, "dark_elixir": 240_000},
    )
    dec_elixir = CocplanChooser(BotChooserConfig(menu_walls=True)).choose(snap_elixir_fuller)
    assert dec_elixir.index == 18
    assert dec_elixir.pay == "elixir"

    # With menu_walls=False -> nothing chosen
    dec_no_walls = CocplanChooser(BotChooserConfig(menu_walls=False)).choose(snap)
    assert dec_no_walls.index is None
    assert dec_no_walls.item is None
    assert dec_no_walls.pay is None
    assert dec_no_walls.disable is False
    assert dict(dec_no_walls.rejected)[18] == "walls disabled"


def test_wrong_price_rejected_with_zero_tolerance():
    base = _real_th12_snapshot()
    # Corrupt Archer Tower price by just 1 gold (650,001 instead of exact 650,000)
    rows = list(base.rows)
    rows[6] = replace(rows[6], price=650_001)
    snap = replace(base, rows=tuple(rows))

    dec = CocplanChooser(BotChooserConfig(menu_walls=False)).choose(snap)
    assert dict(dec.rejected)[6] == "price mismatch"
    # Falls through to next highest-priority valid building: Cannon L15 (index 7, saves 600k)
    assert dec.index == 7
    assert dec.item == "Cannon"


def test_incomplete_th_mismatch_gem_unreadable_and_hero_unknown():
    base = _real_th12_snapshot()

    # 1. Incomplete list -> nothing
    dec_inc = CocplanChooser().choose(replace(base, complete=False))
    assert dec_inc.index is None and dec_inc.disable is False

    # 2. Town Hall mismatch (menu says TH14 while configured TH is 12) -> disable=True
    rows_th = list(base.rows)
    rows_th[19] = replace(rows_th[19], target_level=14)
    dec_th = CocplanChooser().choose(replace(base, rows=tuple(rows_th)))
    assert dec_th.index is None and dec_th.disable is True
    assert "mismatch" in dec_th.reason

    # 3. Gem row, unknown resource, unreadable name -> never chosen, all in rejected
    special_rows = (
        MenuRow("", "building", 1, 15, 650_000, "gold", False, False),
        MenuRow("Archer Tower", "building", 1, 15, 500, "gem", False, False),
        MenuRow("Cannon", "building", 1, 15, 600_000, "unknown", False, False),
    )
    snap_bad = replace(base, rows=special_rows)
    dec_bad = CocplanChooser().choose(snap_bad)
    assert dec_bad.index is None
    rej = dict(dec_bad.rejected)
    assert rej[0] == "unreadable name"
    assert rej[1] == "gem forbidden"
    assert rej[2] == "unknown resource"

    # 4. Hero with busy=None blocks ALL other heroes too
    rows_hero_unk = list(base.rows)
    rows_hero_unk[0] = replace(rows_hero_unk[0], busy=None)
    dec_h = CocplanChooser().choose(replace(base, rows=tuple(rows_hero_unk)))
    rej_h = dict(dec_h.rejected)
    assert rej_h[0] == "busy status unknown"
    assert rej_h[1] == "hero busy status unknown"
    assert rej_h[5] == "hero busy status unknown"
    assert dec_h.index == 6  # Archer Tower chosen instead


def test_squad_barracks_new_price_reservation_and_config_reserve():
    base = _real_th12_snapshot()
    # Remove busy Archer Queen so Grand Warden (3,700,000 Elixir) is a hero candidate.
    # With 4,000,000 Elixir and Squad Barracks reserving 850,000 Elixir, only 3,150,000 is
    # spendable -> Grand Warden must be rejected due to new-building reservation!
    rows = list(base.rows[1:])  # drop Archer Queen
    snap = replace(
        base,
        rows=tuple(rows),
        resources={"gold": 1_000_000, "elixir": 4_000_000, "dark_elixir": 10_000},
    )
    dec = CocplanChooser().choose(snap)
    rej = dict(dec.rejected)
    assert rej[4] == "below reserve (new building)"  # Grand Warden shifted to index 4
    assert dec.item == "Archer Tower"

    # Explicit config reserve blocks upgrades that would drop Gold below reserve
    cfg_500k = BotChooserConfig(reserve={"gold": 13_500_000, "elixir": 0, "dark_elixir": 0})
    dec_500k = CocplanChooser(cfg_500k).choose(base)
    assert dict(dec_500k.rejected)[6] == "insufficient resources or below reserve"  # AT 650k
    assert dec_500k.index == 8  # Cannon L14 (500k) fits exact reserve boundary

    cfg_strict = BotChooserConfig(reserve={"gold": 13_900_000, "elixir": 0, "dark_elixir": 0})
    dec_strict = CocplanChooser(cfg_strict).choose(base)
    assert dec_strict.index is None
    assert dict(dec_strict.rejected)[6] == "insufficient resources or below reserve"


def test_cocplan_never_imports_cocbot():
    cocplan_root = Path(__file__).resolve().parents[2] / "src" / "cocplan"
    for py_file in cocplan_root.rglob("*.py"):
        text = py_file.read_text(encoding="utf-8")
        assert "import cocbot" not in text, f"{py_file} imports cocbot"
        assert "from cocbot" not in text, f"{py_file} imports from cocbot"
