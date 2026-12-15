"""Regression tests locking curated TH1-12 baseline values in cocdata."""

from cocdata import load_game_data


def test_town_hall_regression_values() -> None:
    gd = load_game_data()
    th = gd.buildings["town_hall"]

    assert th.footprint == (4, 4)
    assert th.get_level(1).hitpoints == 400
    assert th.get_level(1).cost == 0
    assert th.get_level(1).town_hall_required == 0
    assert th.get_level(3).cost == 4_000
    assert th.get_level(3).build_time_seconds == 1_800
    assert th.get_level(3).hitpoints == 1_600
    assert th.get_level(3).town_hall_required == 2
    assert th.get_level(8).cost == 2_000_000
    assert th.get_level(8).build_time_seconds == 86_400
    assert th.get_level(8).hitpoints == 3_900
    assert th.get_level(8).town_hall_required == 7
    assert th.get_level(8).storage_capacity == 750_000
    assert th.get_level(8).dark_elixir_capacity == 5_000


def test_defensive_buildings_regression_values() -> None:
    gd = load_game_data()

    cannon = gd.buildings["cannon"]
    assert cannon.footprint == (3, 3)
    assert cannon.defense is not None
    assert cannon.defense.range_tiles == 9.0
    assert cannon.defense.target_type == "ground"
    assert cannon.defense.splash_damage is False
    assert cannon.get_level(1).dps == 7.0
    assert cannon.get_level(1).hitpoints == 300
    assert cannon.get_level(1).cost == 250
    assert cannon.get_level(10).dps == 64.0
    assert cannon.get_level(10).hitpoints == 960
    assert cannon.get_level(10).cost == 330_000

    archer_tower = gd.buildings["archer_tower"]
    assert archer_tower.defense is not None
    assert archer_tower.defense.range_tiles == 10.0
    assert archer_tower.defense.target_type == "ground_and_air"
    assert archer_tower.get_level(10).dps == 63.0
    assert archer_tower.get_level(10).hitpoints == 810

    mortar = gd.buildings["mortar"]
    assert mortar.defense is not None
    assert mortar.defense.min_range_tiles == 4.0
    assert mortar.defense.range_tiles == 11.0
    assert mortar.defense.splash_damage is True
    assert mortar.defense.splash_radius_tiles == 1.5
    assert mortar.get_level(1).dps == 4.0
    assert mortar.get_level(6).cost == 500_000

    air_defense = gd.buildings["air_defense"]
    assert air_defense.defense is not None
    assert air_defense.defense.target_type == "air"
    assert air_defense.get_level(1).dps == 80.0
    assert air_defense.get_level(6).dps == 230.0
    assert air_defense.get_level(6).cost == 1_000_000

    wizard_tower = gd.buildings["wizard_tower"]
    assert wizard_tower.defense is not None
    assert wizard_tower.defense.range_tiles == 7.0
    assert wizard_tower.defense.target_type == "ground_and_air"
    assert wizard_tower.defense.splash_damage is True
    assert wizard_tower.get_level(6).dps == 32.0
    assert wizard_tower.get_level(6).hitpoints == 960


def test_resource_army_and_wall_regression_values() -> None:
    gd = load_game_data()

    wall = gd.buildings["wall"]
    assert wall.footprint == (1, 1)
    assert wall.get_level(1).cost == 0
    assert wall.get_level(1).hitpoints == 100
    assert wall.get_level(5).alt_resource == "elixir"
    assert wall.get_level(8).cost == 75_000
    assert wall.get_level(8).hitpoints == 3_000

    gold_mine = gd.buildings["gold_mine"]
    assert gold_mine.get_level(1).resource == "elixir"
    assert gold_mine.get_level(12).production_per_hour == 4_200
    assert gold_mine.get_level(12).cost == 170_000

    gold_storage = gd.buildings["gold_storage"]
    assert gold_storage.get_level(11).storage_capacity == 1_750_000
    assert gold_storage.get_level(11).hitpoints == 2_100

    army_camp = gd.buildings["army_camp"]
    assert army_camp.footprint == (4, 4)
    assert army_camp.get_level(6).housing_space == 50
    assert army_camp.get_level(6).cost == 500_000

    laboratory = gd.buildings["laboratory"]
    assert laboratory.get_level(1).town_hall_required == 3
    assert laboratory.get_level(6).cost == 400_000

    clan_castle = gd.buildings["clan_castle"]
    assert clan_castle.get_level(4).housing_space == 25
    assert clan_castle.get_level(4).cost == 1_200_000


def test_town_hall_limits_regression_values() -> None:
    gd = load_game_data()

    th1 = gd.town_hall_limits[1].buildings
    assert th1["cannon"].max_count == 1
    assert th1["cannon"].max_level == 2
    assert th1["wall"].max_count == 0
    assert th1["laboratory"].max_count == 0

    th5 = gd.town_hall_limits[5].buildings
    assert th5["cannon"].max_count == 3
    assert th5["archer_tower"].max_count == 3
    assert th5["wizard_tower"].max_count == 1
    assert th5["wizard_tower"].max_level == 2
    assert th5["wall"].max_count == 100

    th8 = gd.town_hall_limits[8].buildings
    assert th8["cannon"].max_count == 5
    assert th8["cannon"].max_level == 10
    assert th8["archer_tower"].max_count == 5
    assert th8["mortar"].max_count == 4
    assert th8["air_defense"].max_count == 3
    assert th8["wizard_tower"].max_count == 3
    assert th8["wall"].max_count == 225
    assert th8["wall"].max_level == 8
    assert th8["army_camp"].max_count == 4
    assert th8["army_camp"].max_level == 6
    assert th8["gold_storage"].max_count == 3
    assert th8["dark_elixir_storage"].max_level == 4


def test_troops_regression_values() -> None:
    gd = load_game_data()

    barb = gd.troops["barbarian"]
    assert barb.housing_space == 1
    assert barb.movement_speed == 18
    assert barb.favorite_target == "any"
    assert barb.range_tiles == 0.4
    assert barb.get_level(1).hitpoints == 45
    assert barb.get_level(1).dps == 9.0
    assert barb.get_level(5).hitpoints == 105
    assert barb.get_level(5).dps == 23.0

    archer = gd.troops["archer"]
    assert archer.range_tiles == 3.5
    assert archer.target_type == "ground_and_air"
    assert archer.get_level(5).hitpoints == 40
    assert archer.get_level(5).dps == 20.0

    giant = gd.troops["giant"]
    assert giant.housing_space == 5
    assert giant.favorite_target == "defenses"
    assert giant.get_level(5).hitpoints == 900
    assert giant.get_level(5).dps == 31.0

    goblin = gd.troops["goblin"]
    assert goblin.movement_speed == 32
    assert goblin.favorite_target == "resources"
    assert goblin.damage_multiplier_vs_favorite == 2.0

    wb = gd.troops["wall_breaker"]
    assert wb.housing_space == 2
    assert wb.favorite_target == "walls"
    assert wb.damage_multiplier_vs_favorite == 40.0
    assert wb.get_level(5).dps == 43.0

    balloon = gd.troops["balloon"]
    assert balloon.housing_space == 5
    assert balloon.movement_speed == 10
    assert balloon.favorite_target == "defenses"
    assert balloon.get_level(5).hitpoints == 390
    assert balloon.get_level(5).dps == 108.0

    wizard = gd.troops["wizard"]
    assert wizard.housing_space == 4
    assert wizard.range_tiles == 3.0
    assert wizard.splash_damage is True
    assert wizard.get_level(5).hitpoints == 165
    assert wizard.get_level(5).dps == 170.0


def test_th9_to_th12_buildings_regression_values() -> None:
    gd = load_game_data()

    th = gd.buildings["town_hall"]
    assert th.get_level(9).hitpoints == 4_600
    assert th.get_level(9).cost == 2_500_000
    assert th.get_level(12).hitpoints == 7_500
    assert th.get_level(12).cost == 6_000_000
    assert th.get_level(12).storage_capacity == 2_000_000
    assert th.get_level(12).dark_elixir_capacity == 20_000

    x_bow = gd.buildings["x_bow"]
    assert x_bow.footprint == (3, 3)
    assert x_bow.defense is not None
    assert x_bow.defense.attack_speed_seconds == 0.128
    assert x_bow.get_level(1).dps == 60.0
    assert x_bow.get_level(1).town_hall_required == 9
    assert x_bow.get_level(6).dps == 110.0
    assert x_bow.get_level(6).town_hall_required == 12

    inferno = gd.buildings["inferno_tower"]
    assert inferno.footprint == (2, 2)
    assert inferno.get_level(1).town_hall_required == 10
    assert inferno.get_level(6).dps == 55.0
    assert inferno.get_level(6).hitpoints == 3_000

    eagle = gd.buildings["eagle_artillery"]
    assert eagle.footprint == (4, 4)
    assert eagle.defense is not None
    assert eagle.defense.min_range_tiles == 7.0
    assert eagle.defense.range_tiles == 50.0
    assert eagle.get_level(1).dps == 67.5
    assert eagle.get_level(1).town_hall_required == 11
    assert eagle.get_level(3).cost == 9_000_000
    assert eagle.get_level(3).town_hall_required == 12

    cc = gd.buildings["clan_castle"]
    assert cc.get_level(7).cost == 5_000_000
    assert cc.get_level(8).cost == 5_000_000
    assert cc.get_level(8).housing_space == 40

    workshop = gd.buildings["workshop"]
    assert workshop.footprint == (4, 4)
    assert workshop.get_level(3).cost == 3_600_000
    assert workshop.get_level(3).town_hall_required == 12


def test_th9_to_th12_limits_regression_values() -> None:
    gd = load_game_data()

    th9 = gd.town_hall_limits[9].buildings
    assert th9["x_bow"].max_count == 2
    assert th9["x_bow"].max_level == 3
    assert th9["inferno_tower"].max_count == 0
    assert th9["wall"].max_count == 250
    assert th9["wall"].max_level == 10

    th10 = gd.town_hall_limits[10].buildings
    assert th10["inferno_tower"].max_count == 2
    assert th10["inferno_tower"].max_level == 3
    assert th10["x_bow"].max_count == 3
    assert th10["x_bow"].max_level == 4

    th11 = gd.town_hall_limits[11].buildings
    assert th11["eagle_artillery"].max_count == 1
    assert th11["eagle_artillery"].max_level == 2
    assert th11["workshop"].max_count == 0

    th12 = gd.town_hall_limits[12].buildings
    assert th12["town_hall"].max_level == 12
    assert th12["workshop"].max_count == 1
    assert th12["workshop"].max_level == 3
    assert th12["inferno_tower"].max_count == 3
    assert th12["inferno_tower"].max_level == 6
    assert th12["hidden_tesla"].max_count == 5
    assert th12["hidden_tesla"].max_level == 10
