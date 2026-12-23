"""The ``Finder`` of ``attack_aim`` for real villages: the air defenses that
``enemy_buildings`` recognises on the map that ``enemy_map`` measures. Sends nothing."""

from pathlib import Path

from cocbot.attack_aim import Finder, Seen, make_aim
from cocbot.attack_battle import Aim
from cocbot.enemy_buildings import find_enemy_buildings, load_enemy_templates
from cocbot.enemy_map import TILES, EnemyMap, load_scenery, measure_enemy_map
from cocbot.geometry import Frame, Point
from cocbot.zap_config import ZapConfig
from cocbot.zoom_dump import enemy_dump_for


def _pixel(enemy_map: EnemyMap, tx: float, ty: float) -> Point:
    x, y = enemy_map.to_pixel(tx, ty)
    return Point(round(x), round(y))


def air_defense_finder() -> Finder:
    """Loads its pictures at once: a broken file ends the start, not a battle."""
    sceneries, templates = [load_scenery()], load_enemy_templates()

    def find(frame: Frame) -> Seen | None:
        enemy_map = measure_enemy_map(frame, sceneries)
        if enemy_map is None:
            return None
        found = find_enemy_buildings(frame, enemy_map, templates)
        spots = [_pixel(enemy_map, b.tx, b.ty) for b in found if b.kind == "air_defense"]
        return Seen(spots, _pixel(enemy_map, TILES / 2, TILES / 2))

    return find


def aim_for(cfg: ZapConfig, captures_dir: Path) -> Aim | None:
    """The aim of an attack by ``[zap]``; every village is saved, whatever the mode."""
    dump = enemy_dump_for(captures_dir)
    return dump if cfg.mode == "off" else make_aim(cfg, air_defense_finder(), dump)
