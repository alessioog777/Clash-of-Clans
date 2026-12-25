"""Build and measure the pictures of ``cocbot.war_scout_look``.

Run by hand:  python scripts/build_scout_looks.py --captures captures/war25 [--write]

Reads the scout pictures of one war, ``eNN.png`` and ``map/own_scout_NN.png`` (the number of the
base is in the file name), ``map/own_panel.png`` and ``profiles/m08_a.png``. They show names and
stay out of the repository; what is written are buttons and digits. First it prints how each
number is read with the digits of the *other* pictures. Nothing here opens the game.
"""

import argparse
import re
import sys
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from cocbot import war_scout_look as wl
from cocbot.images import read_image
from cocbot.profile_units import unit_vector

BASES = 15
SAME = 0.97
# name -> (picture, top, bottom, left, right)
BUTTONS = {
    "war_map": ("e08.png", 636, 728, 28, 120),
    "arrow_left": ("e08.png", 662, 694, 422, 448),
    "arrow_right": ("e08.png", 662, 694, 744, 770),
    "scout": ("map/own_panel.png", 690, 712, 570, 630),
    "profile_x": ("profiles/m08_a.png", 66, 104, 1040, 1077),
}


def load(path: Path) -> np.ndarray:
    frame = read_image(path)
    if frame is None:
        raise SystemExit(f"cannot read {path}")
    return frame


def samples(frames: dict[Path, np.ndarray]) -> dict[Path, list[tuple[int, np.ndarray]]]:
    found = {}
    for path, frame in frames.items():
        word = f"{int(re.findall(r'(\d+)', path.stem)[-1])}/{BASES}"
        for ink in wl.INKS:
            patches = wl.glyphs(frame, ink)
            if len(patches) == len(word):
                classes = [wl.SLASH if c == "/" else int(c) for c in word]
                found.setdefault(path, []).extend(zip(classes, patches, strict=True))
        if path not in found:
            print(f"  {path.name}: its number is not cut out")
    return found


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--captures", type=Path, required=True, metavar="DIR")
    parser.add_argument("--write", action="store_true", help="write the pictures")
    args = parser.parse_args(argv)
    paths = sorted(args.captures.glob("e*.png")) + sorted(args.captures.glob("map/own_scout_*.png"))
    frames = {path: load(path) for path in paths}
    found = samples(frames)
    for path, frame in frames.items():
        rows = [row for other, part in found.items() if other != path for row in part]
        known = np.array([n for n, _ in rows]), np.array([unit_vector(p) for _, p in rows])
        with patch.object(wl, "_known", lambda k=known: k):
            print(path.name, wl.read_number(frame))
    if not args.write:
        return 0
    wl.FOLDER.mkdir(parents=True, exist_ok=True)
    kept: list[list[np.ndarray]] = [[] for _ in range(11)]
    for part in found.values():
        for n, cell in part:
            if all(unit_vector(cell) @ unit_vector(other) < SAME for other in kept[n]):
                kept[n].append(cell)
    most = max(map(len, kept))
    empty = np.zeros(wl.DIGIT_SIZE[::-1], np.uint8)
    pictures = {"number": np.vstack([np.hstack(r + [empty] * (most - len(r))) for r in kept])}
    for name, (source, top, bottom, left, right) in BUTTONS.items():
        pictures[name] = load(args.captures / source)[top:bottom, left:right]
    # The icon stands somewhere right of the name: found by its colour.
    head = wl.PROFILE_ICON.crop(load(args.captures / "e08.png"))
    blue = (head[:, :, 0] > 150) & (head[:, :, 2] < 110)
    ys, xs = np.where(cv2.erode(blue.astype(np.uint8), np.ones((3, 3), np.uint8)))
    print("profile icon", xs.min(), xs.max(), ys.min(), ys.max())
    pictures["profile_icon"] = head[ys.min() : ys.max() + 1, xs.min() : xs.max() + 1]
    for name, picture in pictures.items():
        cv2.imwrite(str(wl.FOLDER / f"{name}.png"), picture)
        print(f"written: {name} {picture.shape}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
