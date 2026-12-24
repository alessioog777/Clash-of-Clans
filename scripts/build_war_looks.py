"""Build and measure the scenery and the looks that ``cocbot.war_base`` compares with.

Run by hand:  python scripts/build_war_looks.py --captures captures/war [--write]

Reads the hand-made labels (``tests/data/enemy/war_labels.json``) and the zoomed out scout
pictures they belong to (gitignored: they show player and clan names). The town halls in the
labels are read by eye. ``again`` names further pictures of the same base: they give no look,
but their wrong cells raise the thresholds too, as one picture does not show how much the same
object scores on the next. A kind of ``home_looks`` is labelled, but gives no look: its buildings
have the level of a farm village, whose looks (``buildings.npz``) are taken over as well, with
thresholds raised above every wrong cell of the war bases.

It prints how every base is read with the looks and thresholds of the *other* bases, and with
all bases of the same town hall left out: that is how a level without a look is read.
``--write`` writes ``scenery_war.npz`` and ``war_buildings.npz``: points and patches of single
buildings, no frame. ``buildings.npz`` is only read. Nothing here opens the game.
"""

import argparse
import json
import sys
from collections.abc import Collection, Mapping
from dataclasses import dataclass, replace
from pathlib import Path

import cv2
import numpy as np
from build_enemy_templates import (
    FLOOR,
    MARGIN,
    MAX_THRESHOLD,
    SAME_LOOK,
    Village,
    load_villages,
    write_sceneries,
)
from build_enemy_templates import LABELS as HOME_LABELS

from cocbot.enemy_buildings import TEMPLATES_FILE, cells, compare_picture, normalised
from cocbot.enemy_map import (
    ENEMY_DIR,
    WAR_SCENERY,
    Scenery,
    load_scenery,
    measure_enemy_map,
)
from cocbot.enemy_strength import load_strength_looks
from cocbot.war_base import (
    CLAN_CASTLE,
    REPORTED,
    TOWN_HALL,
    WAR_KINDS,
    WAR_LOOKS_FILE,
    WarBaseReader,
    WarLooks,
    reported,
    war_patches,
)

LABELS = HOME_LABELS.with_name("war_labels.json")
# With badge and name left out little of a clan castle is compared: the roof of a town hall 17
# on open grass reached 0.68.
CASTLE_FLOOR = 0.75


@dataclass(frozen=True)
class Look:
    village: str
    level: int
    patch: np.ndarray
    floor: float  # its threshold is never below this
    wrong: Mapping[str, float]  # its best score on the wrong cells of every war base


def further_pictures(
    bases: list[Village], entries: list[dict], captures: Path, scenery: Scenery
) -> list[Village]:
    """The other pictures of the bases, with the map the reader measures on them."""
    further = []
    for base, entry in zip(bases, entries, strict=True):
        for name in entry.get("again", ()):
            frame = cv2.imread(str(captures / name))
            enemy_map = None if frame is None else measure_enemy_map(frame, [scenery])
            if enemy_map is None:
                raise SystemExit(f"cannot read a base from {captures / name}")
            further.append(replace(base, frame=frame, map=enemy_map))
    return further


def collect(
    bases: list[Village], further: list[Village], halls: Mapping[str, int], entries: list[dict]
) -> dict:
    """The looks of the war bases, distinct ones only, and those of the farm villages."""
    pictures = {b.name: compare_picture(b.frame, b.map) for b in bases}
    shown = [(b, pictures[b.name]) for b in bases]
    shown += [(b, compare_picture(b.frame, b.map)) for b in further]
    home = {e["village"]: e.get("town_hall", 0) for e in json.loads(HOME_LABELS.read_text("utf-8"))}
    not_from = {(e["village"], kind) for e in entries for kind in e.get("home_looks", ())}
    looks: dict[str, list[Look]] = {}
    with np.load(TEMPLATES_FILE, allow_pickle=False) as shipped:
        for kind, rule in WAR_KINDS.items():
            floor = CASTLE_FLOOR if kind == CLAN_CASTLE else FLOOR
            kept: list[tuple[str, int, np.ndarray, np.ndarray, float]] = []
            for base in bases:
                if kind not in base.buildings or (base.name, kind) in not_from:
                    continue
                patches = war_patches(pictures[base.name], kind, base.buildings[kind])
                for patch, pattern in zip(patches, normalised(patches, rule), strict=True):
                    alike = {name for name, _, _, other, _ in kept if other @ pattern > SAME_LOOK}
                    if base.name not in alike and len(alike) < 2:
                        kept.append((base.name, halls[base.name], patch, pattern, floor))
            if f"{kind}.patches" in shipped:
                patches, floors, names = (
                    shipped[f"{kind}.{part}"] for part in ("patches", "thresholds", "villages")
                )
                for patch, pattern, own_floor, name in zip(
                    patches, normalised(patches, rule), floors, names, strict=True
                ):
                    level = home[str(name)] if kind == TOWN_HALL else 0
                    kept.append((str(name), level, patch, pattern, float(own_floor)))
            patterns = np.array([pattern for _, _, _, pattern, _ in kept])
            at = cells(rule)
            wrong: list[dict[str, float]] = [{} for _ in kept]
            for base, picture in shown:
                own = base.buildings[reported(kind)]
                free = np.abs(at[:, None] - own[None]).max(axis=2).min(axis=1) > 1.6
                patches = war_patches(picture, kind, at[free])
                best = (normalised(patches, rule) @ patterns.T).max(axis=0)
                for scores, score in zip(wrong, best, strict=True):
                    scores[base.name] = max(float(score), scores.get(base.name, -1.0))
            looks[kind] = [
                Look(name, level, patch, floor, scores)
                for (name, level, patch, _, floor), scores in zip(kept, wrong, strict=True)
            ]
    return looks


def arrays_of(looks: Mapping[str, list[Look]], without: Collection[str] = ()) -> dict:
    """The arrays of the file, as if the bases of ``without`` had never been seen."""
    arrays = {}
    for kind, all_of_kind in looks.items():
        kept = []
        for look in all_of_kind:
            wrong = max(score for name, score in look.wrong.items() if name not in without)
            threshold = max(look.floor, wrong + MARGIN)
            if look.village not in without and threshold <= MAX_THRESHOLD:
                kept.append((look, threshold))
        hw, hh = WAR_KINDS[kind].half
        patches = np.array([look.patch for look, _ in kept], np.uint8)
        arrays |= {
            f"{kind}.patches": patches.reshape(-1, 2 * hh, 2 * hw, 3),
            f"{kind}.thresholds": np.array([threshold for _, threshold in kept], np.float32),
            f"{kind}.villages": np.array([look.village for look, _ in kept], "<U8"),
            f"{kind}.levels": np.array([look.level for look, _ in kept], np.int64),
        }
    return arrays


def war_looks(arrays: Mapping[str, np.ndarray]) -> dict[str, WarLooks]:
    return {
        kind: WarLooks(
            normalised(arrays[f"{kind}.patches"], rule),
            *(arrays[f"{kind}.{part}"] for part in ("thresholds", "villages", "levels")),
        )
        for kind, rule in WAR_KINDS.items()
    }


def measure(title: str, bases, halls, looks, scenery, by_level: bool) -> None:
    right = dict.fromkeys(REPORTED, 0)
    there = dict.fromkeys(REPORTED, 0)
    wrong = []
    print(title)
    for base in bases:
        same = [n for n in halls if n == base.name or (by_level and halls[n] == halls[base.name])]
        known = war_looks(arrays_of(looks, same))
        reader = WarBaseReader(scenery, known, load_strength_looks())
        enemy_map = measure_enemy_map(base.frame, [scenery])
        if enemy_map is None:
            print(f"  {base.name}: no map")
            continue
        read = reader.read_at(base.frame, enemy_map)
        for kind in REPORTED:
            left = {tuple(map(float, at)) for at in base.buildings[kind]}
            there[kind] += len(left)
            for b in read.buildings:
                if b.kind != kind:
                    continue
                if (b.tx, b.ty) in left:
                    right[kind] += 1
                else:
                    wrong.append(f"{base.name} {kind} {b.tx:g},{b.ty:g} {b.confidence:.2f}")
        a, b = base.map.to_tile(*enemy_map.to_pixel(22, 22))
        print(
            f"  {base.name}: town hall {read.town_hall} (label {halls[base.name]}), "
            f"air defenses {read.found('air_defense')} like {read.defense_level}, "
            f"map off {max(abs(a - 22), abs(b - 22)):.3f} tiles, inliers {enemy_map.inliers}"
        )
    counts = ", ".join(f"{kind} {right[kind]}/{there[kind]}" for kind in REPORTED)
    print(f"  {counts}; {len(wrong)} wrong {wrong}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--captures", type=Path, required=True, metavar="DIR")
    parser.add_argument("--write", action="store_true", help="write the asset files")
    args = parser.parse_args(argv)
    entries = json.loads(LABELS.read_text(encoding="utf-8"))
    bases = load_villages(LABELS, args.captures)
    halls = {entry["village"]: entry["town_hall"] for entry in entries}
    if args.write:
        write_sceneries(bases, [WAR_SCENERY])
    scenery = load_scenery(ENEMY_DIR / f"scenery_{WAR_SCENERY}.npz")
    further = further_pictures(bases, entries, args.captures, scenery)
    looks = collect(bases, further, halls, entries)
    shown = bases + further
    measure("the base itself left out", shown, halls, looks, scenery, by_level=False)
    measure("all bases of its town hall left out", shown, halls, looks, scenery, by_level=True)
    if args.write:
        arrays = arrays_of(looks)
        np.savez_compressed(WAR_LOOKS_FILE, **arrays)
        kept = {kind: len(arrays[f"{kind}.levels"]) for kind in WAR_KINDS}
        print(f"written: {WAR_LOOKS_FILE}, {kept}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
