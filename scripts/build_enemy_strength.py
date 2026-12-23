"""Build and measure the looks that ``cocbot.enemy_strength`` compares with.

Run by hand:  python scripts/build_enemy_strength.py --captures captures/enemy [--write]

Reads the hand-made labels (``tests/data/enemy/strength_labels.json``: per saved picture the
state of the eagle artillery, the look of the air defenses as a town hall level, the share
of level 13 walls and the stars of the attack) and the pictures (gitignored: they show
player names). It prints how every village is judged with the looks of the *other* villages
only. With ``--write`` it writes ``src/cocbot/assets/enemy/strength.npz``: patches of single
buildings, no frame. Nothing here opens the game.
"""

import argparse
import json
from collections import Counter
from pathlib import Path

import cv2
import numpy as np

from cocbot.enemy_buildings import (
    cells,
    compare_picture,
    cut_patches,
    find_enemy_buildings,
    load_enemy_templates,
    normalised,
)
from cocbot.enemy_map import load_scenery, measure_enemy_map
from cocbot.enemy_strength import (
    AIR_DEFENSE,
    EAGLE,
    STRENGTH_FILE,
    WEAK_LEVEL,
    StrengthLooks,
    judge,
    raw,
)

ROOT = Path(__file__).resolve().parents[1]
LABELS = ROOT / "tests" / "data" / "enemy" / "strength_labels.json"


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--captures", type=Path, required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args()
    labels = json.loads(LABELS.read_text(encoding="utf-8"))
    sceneries, templates = [load_scenery()], load_enemy_templates()
    at, villages, eagles, defenses = cells(EAGLE), {}, [], []
    for name, label in labels.items():
        frame = cv2.imread(str(args.captures / f"{name}_village.png"))
        if frame is None:
            raise SystemExit(f"picture not found: {name}")
        enemy_map = measure_enemy_map(frame, sceneries)
        villages[name] = (frame, enemy_map)
        if enemy_map is None:
            continue
        picture = compare_picture(frame, enemy_map)
        found = find_enemy_buildings(frame, enemy_map, templates)
        if "eagle_at" in label:
            x, y = label["eagle_at"]
            tile = np.array(enemy_map.to_tile(x, y + 10 * enemy_map.scale))
            near = at[[int(((at - tile) ** 2).sum(axis=1).argmin())]]
            eagles.append((name, True, cut_patches(picture, EAGLE, near)))
        elif label["eagle"] == "loaded":
            spot = np.array([(b.tx, b.ty) for b in found if b.kind == EAGLE])
            if len(spot):
                eagles.append((name, False, cut_patches(picture, EAGLE, spot)))
        spots = np.array([(b.tx, b.ty) for b in found if b.kind == AIR_DEFENSE and not b.low])
        if len(spots):
            defenses.append((name, label, cut_patches(picture, AIR_DEFENSE, spots)))
    arrays = {
        "eagle.patches": np.vstack([patches for _, _, patches in eagles]),
        "eagle.unloaded": np.array([unloaded for _, unloaded, _ in eagles]),
        "eagle.villages": np.array([name for name, _, _ in eagles]),
        "defense.patches": np.vstack([patches for _, _, patches in defenses]),
        "defense.levels": np.array(
            [label["defense_level"] for _, label, p in defenses for _ in p], np.float32
        ),
        "defense.villages": np.array([name for name, _, p in defenses for _ in p]),
    }
    looks = StrengthLooks(
        normalised(arrays["eagle.patches"], EAGLE),
        arrays["eagle.unloaded"],
        arrays["eagle.villages"],
        raw(arrays["defense.patches"]),
        arrays["defense.levels"],
        arrays["defense.villages"],
    )
    three, seen, wrong = Counter(), Counter(), Counter()
    for name, (frame, enemy_map) in villages.items():
        label = labels[name]
        found = judge(frame, enemy_map, templates, looks.without(name))
        seen[found.strength] += 1
        three[found.strength] += label["stars"] == 3
        weak = label["defense_level"] <= WEAK_LEVEL
        eagle_right = label["eagle"] == "?" or found.eagle_unloaded in (
            None,
            label["eagle"] == "unloaded",
        )
        wrong["eagle"] += not eagle_right
        wrong["defenses"] += found.weak_defenses not in (None, weak)
        print(
            name,
            label["stars"],
            found.strength,
            found.eagle_unloaded,
            found.weak_defenses,
            found.blue,
        )
    for strength, count in seen.items():
        print(f"{strength}: three stars {three[strength]} of {count}")
    print("read wrongly:", dict(wrong))
    if args.write:
        np.savez_compressed(STRENGTH_FILE, **arrays)
        print(f"written: {STRENGTH_FILE}")


if __name__ == "__main__":
    main()
