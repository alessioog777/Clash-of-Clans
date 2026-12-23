"""The ``Finder`` of ``attack_aim`` for real villages: the air defenses that
``enemy_buildings`` recognises on the map that ``enemy_map`` measures. Sends nothing.

The search takes about a second, on a busy machine up to a minute (measured 23.12.), and the
first troop waits for it: ``limited`` gives it ``FIND_LIMIT_S``, then the attack goes on
without aimed spells. Nor does any error of the search end an attack."""

import logging
import threading
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.attack_aim import Finder, Seen, make_aim
from cocbot.attack_battle import Aim
from cocbot.enemy_buildings import find_enemy_buildings, load_enemy_templates
from cocbot.enemy_map import TILES, EnemyMap, load_scenery, measure_enemy_map
from cocbot.geometry import Frame, Point
from cocbot.supervisor import format_event
from cocbot.zap_config import ZapConfig
from cocbot.zoom_dump import enemy_dump_for

log = logging.getLogger("cocbot.attack")

# An enemy village may be looked at for 30 s before the battle starts by itself.
FIND_LIMIT_S = 6.0
# Where spells go that the air defenses leave over: what hurts Dragons most comes first.
OTHER_DEFENSES = ("inferno_tower", "eagle_artillery", "wizard_tower", "x_bow", "archer_tower")


def limited[T](
    find: Callable[[Frame], T | None], limit_s: float = FIND_LIMIT_S, event: str = "attack_aim_find"
) -> Callable[[Frame], T | None]:
    """``find`` in a thread of its own: None when it fails or takes longer than ``limit_s``.
    A search that is too late runs out in the background; until then no new one starts."""
    late: list[threading.Thread] = []

    def within(frame: Frame) -> T | None:
        if any(thread.is_alive() for thread in late):
            log.info(format_event(event, status="busy"))
            return None
        late.clear()
        answer: list[T | None] = []
        failed: list[Exception] = []

        def work() -> None:
            try:
                answer.append(find(frame))
            except Exception as exc:  # cv2.error and MemoryError too: spells are an extra
                failed.append(exc)

        started = time.monotonic()
        thread = threading.Thread(target=work, name="enemy-aim", daemon=True)
        thread.start()
        thread.join(limit_s)
        took = round(time.monotonic() - started, 1)
        if thread.is_alive():
            late.append(thread)
            log.warning(format_event(event, status="too_late", took_s=took))
            return None
        if failed:
            why = " ".join(str(failed[0]).split())
            log.warning(format_event(event, status="error", error=why))
            return None
        log.info(format_event(event, status="done", took_s=took))
        return answer[0]

    return within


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
        others = sorted(
            (b for b in found if b.kind in OTHER_DEFENSES),
            key=lambda b: (OTHER_DEFENSES.index(b.kind), -b.confidence),
        )
        return Seen(
            spots,
            _pixel(enemy_map, TILES / 2, TILES / 2),
            [_pixel(enemy_map, b.tx, b.ty) for b in others],
        )

    return find


def aim_for(cfg: ZapConfig, captures_dir: Path) -> Aim | None:
    """The aim of an attack by ``[zap]``; every village is saved, whatever the mode."""
    dump = enemy_dump_for(captures_dir)
    return dump if cfg.mode == "off" else make_aim(cfg, limited(air_defense_finder()), dump)
