"""Build and measure the second war scenery and the further looks of ``cocbot.war_judge``.

Run by hand:  python scripts/build_war_plan_looks.py --captures captures/war25 [--write]

Reads the hand-made labels (``tests/data/war_plan/looks.json``: town halls by eye, places in
pixels) and the zoomed out scout pictures ``eNN.png`` (they show names and stay out of the
repository). ``--write`` writes ``scenery_war_arena.npz`` and ``war_plan_looks.npz``: points and
patches of single buildings, no frame. Then it prints what the reader says of every picture. The
looks of e09 to e12 and e15 are cut from those very bases: that they are read says little about
another base. Nothing here opens the game.

Measured on 25.12.2026 with every look, the 15 enemy bases, halls by eye: 15 of 15 halls, 63 of 67
air defences (e02 has unread ones: 1 of 5), 41 of 45 infernos, 25 of 30 sweepers, 10 of 15 clan
castles; never more of a kind than the hall can have. The four other bases with the black and
gold hall showed five air defences each, which only town hall 19 has. Without the looks of the
base itself e09 and e10 keep their hall 17; e11, e12 and e15 have the only look of their level.
Of three own bases, whose pictures gave no look, the halls 18 and 13 were read; the 19 stands
behind heroes and was not. The eagle artillery was not told on any of the five bases that have
one. On e03, e06, e10 and e14 every place was checked by eye and right; elsewhere only the counts.
"""

import argparse
import json
import sys
from pathlib import Path

import numpy as np
from build_enemy_templates import FLOOR, MARGIN

from cocbot.enemy_buildings import cells, compare_picture, normalised
from cocbot.enemy_map import ENEMY_DIR, WAR_SCENERY, EnemyMap, load_scenery, scenery_points
from cocbot.images import read_image
from cocbot.war_base import WAR_KINDS, war_patches
from cocbot.war_judge import (
    ARENA_SCENERY,
    PLAN_LOOKS_FILE,
    choose_side,
    load_enemy_reader,
    measure_war_map,
)

LABELS = Path(__file__).resolve().parents[1] / "tests" / "data" / "war_plan" / "looks.json"
ARENA_FILE = ENEMY_DIR / f"scenery_{ARENA_SCENERY}.npz"


def cell(enemy_map: EnemyMap, kind: str, pixel: list[int]) -> tuple[float, float]:
    """The place on whole tiles whose picture has its middle nearest to ``pixel``."""
    rule = WAR_KINDS[kind]
    tx, ty = enemy_map.to_tile(pixel[0], pixel[1] + rule.height * enemy_map.scale)
    at = cells(rule)
    return tuple(at[((at - (tx, ty)) ** 2).sum(axis=1).argmin()])


def build(captures: Path, labels: dict) -> dict[str, np.ndarray]:
    sceneries = [load_scenery(ENEMY_DIR / f"scenery_{n}.npz") for n in (WAR_SCENERY, ARENA_SCENERY)]
    pictures, maps = {}, {}
    for name in labels["halls"]:
        frame = read_image(captures / f"{name}.png")
        maps[name] = None if frame is None else measure_war_map(frame, sceneries)
        if maps[name] is None:
            raise SystemExit(f"cannot read a base from {captures / name}.png")
        pictures[name] = compare_picture(frame, maps[name])
    arrays: dict[str, np.ndarray] = {}
    for kind in WAR_KINDS:
        rule = WAR_KINDS[kind]
        looks = []
        own: dict[str, list[tuple[float, float]]] = {}
        for name, of_base in labels["looks"].items():
            own[name] = [cell(maps[name], kind, at) for at in of_base.get(kind, ())]
            looks += [(name, at) for at in own[name]]
        if not looks:
            continue
        patches = np.concatenate(
            [war_patches(pictures[name], kind, np.array([at])) for name, at in looks]
        )
        patterns = normalised(patches, rule)
        wrong = np.zeros(len(looks), np.float32)
        everywhere = cells(rule)
        for name, picture in pictures.items():
            if labels["halls"][name] is None:
                continue
            scores = normalised(war_patches(picture, kind, everywhere), rule) @ patterns.T
            # A base whose buildings of this kind have no label tells nothing: its best cells may
            # be right ones.
            if name not in own or not own[name]:
                continue
            free = np.ones(len(everywhere), bool)
            for at in own[name]:
                free &= np.abs(everywhere - at).max(axis=1) > 1.6
            wrong = np.maximum(wrong, scores[free].max(axis=0))
        print(
            kind,
            [(name, at, round(float(w), 2)) for (name, at), w in zip(looks, wrong, strict=True)],
        )
        arrays |= {
            f"{kind}.patches": patches,
            f"{kind}.thresholds": np.maximum(FLOOR, wrong + MARGIN).astype(np.float32),
            f"{kind}.villages": np.array([name for name, _ in looks], "<U8"),
            f"{kind}.levels": np.array([labels["halls"][name] for name, _ in looks], np.int64),
        }
    return arrays


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--captures", type=Path, required=True, metavar="DIR")
    parser.add_argument("--write", action="store_true", help="write the asset files")
    args = parser.parse_args(argv)
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    if args.write:
        name, *of_map = labels["arena"]
        arena = EnemyMap(*of_map)
        frame = read_image(args.captures / f"{name}.png")
        points, descriptors = scenery_points(frame, arena)
        np.savez_compressed(ARENA_FILE, points=points, descriptors=descriptors, map=of_map)
        np.savez_compressed(PLAN_LOOKS_FILE, **build(args.captures, labels))
    reader = load_enemy_reader()
    for name, hall in labels["halls"].items():
        base = reader.read(read_image(args.captures / f"{name}.png"))
        if base is None:
            print(f"{name} hall {hall}: not recognised")
            continue
        counts = " ".join(
            f"{kind} {len(base.found(kind))}/{base.expected(kind) or '?'}"
            for kind in ("air_defense", "inferno_tower", "air_sweeper", "clan_castle")
        )
        side = choose_side(base)
        said = "-" if side is None else f"{side.side}{'' if side.clear else '?'}"
        print(f"{name} hall {hall}: read {base.hall} {counts} eagle_unloaded="
              f"{base.eagle_unloaded} side {said}")  # fmt: skip
    return 0


if __name__ == "__main__":
    sys.exit(main())
