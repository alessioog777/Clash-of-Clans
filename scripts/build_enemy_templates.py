"""Build and measure the pictures that ``cocbot.enemy_buildings`` compares with.

Run by hand:  python scripts/build_enemy_templates.py --captures captures [--write]

Reads the hand-made labels (``tests/data/enemy/labels.json``: map and buildings of every
labelled village) and the full frames they belong to (gitignored: they show player names).
A village with ``only`` has labels of those kinds alone and is left out of all others; a
building of ``hidden`` stands behind a hero: it is no wrong cell, but no look either.
It prints how well every village is read with the looks and thresholds of the *other*
villages only, once with the labelled map and once with the map ``enemy_map`` measures.
With ``--write`` it writes the two files under ``src/cocbot/assets/enemy``: patches of
single buildings and points of the scenery, no frame. Nothing here opens the game.
"""

import argparse
import json
import sys
import time
from collections import Counter
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot.enemy_buildings import (
    KINDS,
    TEMPLATES_FILE,
    EnemyTemplates,
    Looks,
    cells,
    compare_picture,
    cut_patches,
    find_enemy_buildings,
    normalised,
    reported,
)
from cocbot.enemy_map import SCENERY_FILE, EnemyMap, load_scenery, measure_enemy_map, scenery_points

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "tests" / "data" / "enemy" / "labels.json"
# The village whose frame gives the scenery: its map was read off the game's red outline.
SCENERY_VILLAGE = "v10"
# A look counts from this score on, and only this far above its best wrong score.
FLOOR = 0.65
MARGIN = 0.08
# A look that needs more than this looks like the ground: dropped.
MAX_THRESHOLD = 0.90
# Looks this alike are one look; it is kept from at most two villages.
SAME_LOOK = 0.93


@dataclass(frozen=True)
class Village:
    name: str
    frame: np.ndarray
    map: EnemyMap
    buildings: dict[str, np.ndarray]
    only: tuple[str, ...]  # the kinds that are labelled
    hidden: tuple[tuple[float, float], ...]


@dataclass(frozen=True)
class Look:
    village: str
    patch: np.ndarray
    # Its best score on the wrong cells of every village.
    wrong: dict[str, float]


def load_villages(labels: Path, captures: Path) -> list[Village]:
    villages = []
    for entry in json.loads(labels.read_text(encoding="utf-8")):
        frame = cv2.imread(str(captures / entry["file"]))
        if frame is None:
            raise SystemExit(f"cannot read {captures / entry['file']}")
        buildings = {kind: np.array(at, float) for kind, at in entry["buildings"].items()}
        enemy_map = EnemyMap(*entry["map"])
        only = tuple(entry.get("only", KINDS))
        hidden = tuple((tx, ty) for tx, ty in entry.get("hidden", ()))
        villages.append(Village(entry["village"], frame, enemy_map, buildings, only, hidden))
    return villages


def collect_looks(villages: list[Village]) -> dict[str, list[Look]]:
    """The distinct looks of every kind with their best wrong score in every village."""
    pictures = {v.name: compare_picture(v.frame, v.map) for v in villages}
    looks: dict[str, list[Look]] = {}
    for kind in KINDS:
        kept: list[tuple[str, np.ndarray, np.ndarray]] = []
        for village in villages:
            if kind not in village.buildings:
                continue
            seen = [at for at in village.buildings[kind] if tuple(at) not in village.hidden]
            patches = cut_patches(pictures[village.name], kind, np.array(seen))
            for patch, pattern in zip(patches, normalised(patches, kind), strict=True):
                alike = {name for name, _, other in kept if other @ pattern > SAME_LOOK}
                if village.name not in alike and len(alike) < 2:
                    kept.append((village.name, patch, pattern))
        patterns = np.array([pattern for _, _, pattern in kept])
        at = cells(kind)
        wrong: list[dict[str, float]] = [{} for _ in kept]
        for village in villages:
            if reported(kind) not in village.only:
                continue
            free = np.ones(len(at), bool)
            for other, spots in village.buildings.items():
                if reported(other) == reported(kind):
                    for own in spots:
                        free &= np.abs(at - own).max(axis=1) > 1.6
            patches = cut_patches(pictures[village.name], kind, at[free])
            best = (normalised(patches, kind) @ patterns.T).max(axis=0)
            for scores, score in zip(wrong, best, strict=True):
                scores[village.name] = float(score)
        looks[kind] = [
            Look(name, patch, scores) for (name, patch, _), scores in zip(kept, wrong, strict=True)
        ]
    return looks


def templates_of(
    looks: dict[str, list[Look]], margin: float, floor: float, leave_out: str = ""
) -> tuple[EnemyTemplates, dict[str, np.ndarray]]:
    """The templates of every village but ``leave_out``, and the arrays of the file."""
    result: dict[str, Looks] = {}
    arrays: dict[str, np.ndarray] = {}
    for kind, all_of_kind in looks.items():
        kept = []
        for look in all_of_kind:
            wrong = max(score for name, score in look.wrong.items() if name != leave_out)
            threshold = max(floor, wrong + margin)
            if look.village != leave_out and threshold <= MAX_THRESHOLD:
                kept.append((look, threshold))
        hw, hh = KINDS[kind].half
        patches = np.array([look.patch for look, _ in kept], np.uint8).reshape(
            -1, 2 * hh, 2 * hw, 3
        )
        thresholds = np.array([threshold for _, threshold in kept], np.float32)
        names = np.array([look.village for look, _ in kept], "<U8")
        result[kind] = Looks(normalised(patches, kind), thresholds, names)
        arrays |= {
            f"{kind}.patches": patches,
            f"{kind}.thresholds": thresholds,
            f"{kind}.villages": names,
        }
    return EnemyTemplates(result), arrays


@dataclass
class Tally:
    there: Counter
    right: Counter
    wrong: list[str]


def measure(villages, looks, maps, margin: float, floor: float) -> Tally:
    """Every village of ``maps`` read with the templates of the others."""
    tally = Tally(Counter(), Counter(), [])
    for village in villages:
        if village.name not in maps:
            continue
        templates, _ = templates_of(looks, margin, floor, leave_out=village.name)
        left = {
            (reported(kind), *map(float, tile))
            for kind, at in village.buildings.items()
            for tile in at
        }
        tally.there.update(kind for kind, _, _ in left)
        for hit in find_enemy_buildings(village.frame, maps[village.name], templates):
            if hit.kind not in village.only:
                continue
            key = (hit.kind, hit.tx, hit.ty)
            if key in left:
                left.remove(key)
                tally.right[hit.kind] += 1
            else:
                tally.wrong.append(
                    f"{village.name} {hit.kind} {hit.tx:g},{hit.ty:g} {hit.confidence:.2f}"
                )
    return tally


def show(title: str, tally: Tally) -> None:
    right, there = sum(tally.right.values()), sum(tally.there.values())
    print(
        f"{title}: {right} of {there} found ({right / max(there, 1):.1%}), "
        f"{len(tally.wrong)} wrong {tally.wrong}"
    )
    print(
        "   "
        + ", ".join(
            f"{k} {tally.right[k]}/{tally.there[k]}" for k, rule in KINDS.items() if not rule.of
        )
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--captures", type=Path, required=True, metavar="DIR")
    parser.add_argument("--labels", type=Path, default=LABELS, metavar="PATH")
    parser.add_argument("--write", action="store_true", help="write the asset files")
    args = parser.parse_args(argv)
    villages = load_villages(args.labels, args.captures)
    source = next(v for v in villages if v.name == SCENERY_VILLAGE)
    if args.write:
        points, descriptors = scenery_points(source.frame)
        known = np.array([source.map.scale, source.map.top_x, source.map.top_y])
        SCENERY_FILE.parent.mkdir(parents=True, exist_ok=True)
        np.savez_compressed(SCENERY_FILE, points=points, descriptors=descriptors, map=known)
    scenery = load_scenery()
    measured: dict[str, EnemyMap] = {}
    for village in villages:
        start = time.perf_counter()
        enemy_map = measure_enemy_map(village.frame, [scenery])
        took = time.perf_counter() - start
        if enemy_map is None:
            print(f"{village.name}: scenery unknown ({took:.2f} s)")
            continue
        measured[village.name] = enemy_map
        x, y = enemy_map.to_pixel(22, 22)
        a, b = village.map.to_tile(x, y)
        print(
            f"{village.name}: scale {enemy_map.scale:.4f} middle {x:.0f},{y:.0f} "
            f"inliers {enemy_map.inliers} off the label {max(abs(a - 22), abs(b - 22)):.3f} "
            f"tiles ({took:.2f} s)"
        )
    looks = collect_looks(villages)
    labelled = {v.name: v.map for v in villages}
    for margin in sorted({0.05, MARGIN}):
        show(f"labelled map, margin {margin}", measure(villages, looks, labelled, margin, FLOOR))
        show(f"measured map, margin {margin}", measure(villages, looks, measured, margin, FLOOR))
    templates, arrays = templates_of(looks, MARGIN, FLOOR)
    start = time.perf_counter()
    find_enemy_buildings(source.frame, source.map, templates)
    count = sum(len(v.thresholds) for v in templates.looks.values())
    print(f"{count} looks, {time.perf_counter() - start:.2f} s per frame")
    if args.write:
        np.savez_compressed(TEMPLATES_FILE, **arrays)
        print(f"written: {SCENERY_FILE}, {TEMPLATES_FILE}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
