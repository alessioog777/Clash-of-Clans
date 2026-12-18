"""Tests for English game names (cocdata.names) and English UI text constants."""

import pytest

from cocdata import (
    display_name,
    id_for_name,
    load_builder_base_data,
    load_game_data,
    load_names_en,
    name_entry,
    normalize_english_name,
    ui_texts_en,
)


def _all_catalog_ids() -> set[str]:
    gd = load_game_data()
    bb = load_builder_base_data()
    ids: set[str] = set()
    for catalog in (
        gd.buildings,
        gd.traps,
        gd.heroes,
        gd.troops,
        gd.spells,
        gd.siege_machines,
        gd.pets,
        gd.hero_equipment,
        bb.buildings,
        bb.traps,
        bb.heroes,
        bb.troops,
    ):
        ids.update(catalog.keys())
    return ids


def test_every_cocdata_id_has_exactly_one_display_name_and_unique_reverse_lookup():
    entries = load_names_en()
    all_ids = _all_catalog_ids()

    assert set(entries.keys()) == all_ids

    seen_normalized: dict[str, str] = {}
    for entity_id, entry in entries.items():
        dname = display_name(entity_id)
        assert dname == entry.display_name
        assert id_for_name(dname) == entity_id
        assert entry.uppercase == dname.upper()
        assert entry.char_count == len(dname)
        assert entry.letter_count == sum(1 for c in dname if c.isalpha())
        assert entry.uppercase_width_units > 0.0
        assert entry.sources, f"{entity_id} missing source URL"

        for variant in (dname, *entry.aliases):
            norm = normalize_english_name(variant)
            assert norm not in seen_normalized or seen_normalized[norm] == entity_id
            seen_normalized[norm] = entity_id
            assert id_for_name(variant) == entity_id


@pytest.mark.parametrize(
    ("query", "expected_id"),
    [
        ("Archer Queen", "archer_queen"),
        ("Barbarian King", "barbarian_king"),
        ("Grand Warden", "grand_warden"),
        ("Minion Prince", "minion_prince"),
        ("Archer Tower", "archer_tower"),
        ("Cannon", "cannon"),
        ("Wall", "wall"),
        ("Giant Bomb", "giant_bomb"),
        ("Air Bomb", "air_bomb"),
        ("Air Bombs", "air_bombs"),
        ("Bomb", "bomb"),
        ("Skeleton Trap", "skeleton_trap"),
        ("Spring Trap", "spring_trap"),
        ("Crafting Station", "crafting_station"),
        ("Squad Barracks", "squad_barracks"),
        ("Barracks", "barracks"),
        ("Dark Barracks", "dark_barracks"),
        ("Builder Barracks", "builder_barracks"),
        ("Siege Barracks", "siege_barracks"),
        ("Builder's Hut", "builder_hut"),
        ("Builder Hut", "builder_hut"),
        ("B.O.B's Hut", "bobs_hut"),
        ("BOB's Hut", "bobs_hut"),
        ("B.O.B Control", "bob_control"),
        ("O.T.T.O's Outpost", "ottos_outpost"),
        ("Workshop", "workshop"),
        ("Siege Workshop", "workshop"),
        ("X-Bow", "x_bow"),
        ("x bow", "x_bow"),
        ("XBow", "x_bow"),
        ("P.E.K.K.A", "pekka"),
        ("PEKKA", "pekka"),
        ("Power P.E.K.K.A", "power_pekka"),
        ("L.A.S.S.I", "lassi"),
        ("Multi-Archer Tower", "multi_archer_tower"),
        ("multi archer tower", "multi_archer_tower"),
        ("Battle Machine", "battle_machine"),
        ("Battle Copter", "battle_copter"),
        ("Builder Hall", "builder_hall"),
    ],
)
def test_prompt_examples_and_aliases_resolve_exactly(query: str, expected_id: str):
    assert id_for_name(query) == expected_id


def test_case_whitespace_and_hyphen_tolerance_never_ambiguous():
    assert id_for_name("  ARCHER   QUEEN  ") == "archer_queen"
    assert id_for_name("archer-tower") == "archer_tower"
    assert id_for_name("multi–archer—tower") == "multi_archer_tower"
    assert id_for_name("Builder’s Hut") == "builder_hut"

    # Non-ambiguous separation: short names must never match longer compounds.
    assert id_for_name("Bomb") == "bomb"
    assert id_for_name("Bomb") != "giant_bomb"
    assert id_for_name("Bomb") != "air_bomb"
    assert id_for_name("Barracks") == "barracks"
    assert id_for_name("Barracks") != "squad_barracks"
    assert id_for_name("Barracks") != "dark_barracks"

    # Unknown / partial strings return None (no fuzzy guessing).
    assert id_for_name("") is None
    assert id_for_name("   ") is None
    assert id_for_name("Archer") == "archer"
    assert id_for_name("Giant") == "giant"
    assert id_for_name("Nonexistent Building") is None
    assert id_for_name("Queen") is None


def test_boundary_validation():
    with pytest.raises(ValueError, match="entity_id"):
        display_name("")
    with pytest.raises(ValueError, match="entity_id"):
        display_name("unknown_building_xyz")
    with pytest.raises(ValueError, match="entity_id"):
        name_entry("unknown_building_xyz")
    with pytest.raises(ValueError, match="name"):
        id_for_name(123)  # type: ignore[arg-type]


def test_uppercase_width_metrics_are_sensible():
    wall = name_entry("wall")
    archer_queen = name_entry("archer_queen")
    assert wall.char_count == 4
    assert wall.letter_count == 4
    assert archer_queen.char_count == 12
    assert archer_queen.letter_count == 11
    assert archer_queen.uppercase_width_units > wall.uppercase_width_units


def test_ui_texts_en_constants_and_metadata():
    assert ui_texts_en.BTN_UPGRADE == "Upgrade"
    assert ui_texts_en.BTN_CONFIRM == "Confirm"
    assert ui_texts_en.DIALOG_IDLE_TITLE == "Anyone there?"
    assert ui_texts_en.BTN_RELOAD_GAME == "Reload Game"
    assert ui_texts_en.TAB_BUILDERS == "Builders"
    assert ui_texts_en.TAB_BUILDINGS_AND_HEROES == "Buildings and Heroes"
    assert ui_texts_en.WALL_LEVEL_TITLE_TEMPLATE.format(level=10) == "Wall (Level 10)"
    assert ui_texts_en.BTN_SELECT_ROW == "Select Row"
    assert ui_texts_en.BTN_UPGRADE_MORE == "Upgrade more"
    assert "Town Hall" in ui_texts_en.MSG_TOWN_HALL_BLOCKED_UPGRADE_TEMPLATE.format(level=13)

    required_keys = {
        "btn_upgrade",
        "btn_confirm",
        "dialog_idle_title",
        "btn_reload_game",
        "tab_buildings_and_heroes",
        "wall_level_title",
        "btn_select_row",
        "btn_upgrade_more",
        "msg_town_hall_blocked",
    }
    assert required_keys <= set(ui_texts_en.UI_TEXT_BY_KEY.keys())
    for spec in ui_texts_en.UI_TEXT_SPECS:
        assert spec.source.startswith("https://")
        assert spec.verified_in_game is False
        assert "nicht im Spiel geprüft" in spec.note
