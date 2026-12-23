"""``python -m cocbot.enemy_cli IMAGE...``: the buildings of an enemy village on saved PNGs.

Reads picture files only: it knows no device, opens no game and sends nothing. The
pictures must be whole frames, zoomed out, before the first troop.
"""

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from cocbot.enemy_buildings import FoundBuilding, find_enemy_buildings, load_enemy_templates
from cocbot.enemy_map import FRAME_SIZE, TILES, EnemyMap, load_sceneries, measure_enemy_map
from cocbot.errors import BotError, InputError
from cocbot.geometry import Frame
from cocbot.screencap import decode_frame


def read_picture(path: Path) -> Frame:
    try:
        data = path.read_bytes()
    except OSError as exc:
        raise InputError(f"cannot read image {path}: {exc}") from exc
    return decode_frame(data, FRAME_SIZE)


def format_enemy(enemy_map: EnemyMap | None, found: Sequence[FoundBuilding]) -> list[str]:
    if enemy_map is None:
        return ["map: unknown (another scenery, not zoomed out or covered)"]
    x, y = enemy_map.to_pixel(TILES / 2, TILES / 2)
    return [
        f"map: scenery={enemy_map.scenery} scale={enemy_map.scale:.3f} middle={x:.0f},{y:.0f} "
        f"inliers={enemy_map.inliers} visible={enemy_map.visible_share():.0%}",
        *(
            f"{b.kind} at tile {b.tx:g},{b.ty:g} confidence={b.confidence:.2f}"
            for b in sorted(found, key=lambda b: (b.kind, -b.confidence))
        ),
        f"{len(found)} building(s)",
    ]


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m cocbot.enemy_cli",
        description="List the recognised buildings of an enemy village on saved frames.",
    )
    parser.add_argument("images", type=Path, nargs="+", metavar="IMAGE")
    args = parser.parse_args(argv)
    try:
        sceneries, templates = load_sceneries(), load_enemy_templates()
        for path in args.images:
            frame = read_picture(path)
            enemy_map = measure_enemy_map(frame, sceneries)
            found = () if enemy_map is None else find_enemy_buildings(frame, enemy_map, templates)
            if len(args.images) > 1:
                print(path)
            print("\n".join(format_enemy(enemy_map, found)))
    except BotError as exc:
        print(f"error: {' '.join(str(exc).split())}", file=sys.stderr)
        return exc.exit_code
    return 0


if __name__ == "__main__":
    sys.exit(main())
