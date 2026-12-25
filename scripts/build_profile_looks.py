"""Build and measure the pictures that ``cocbot.profile_units`` compares with.

Run by hand:  python scripts/build_profile_looks.py --captures captures/profiles [--write]

Reads the hand-made labels (``tests/data/profile/labels.json``: the levels of three members, read
by eye) and the frames they belong to, ``<member>_b.png`` (scrolled once) and ``<member>_c.png``
(twice). The frames show names and stay out of the repository; what is written are icons in grey,
digits, the three headers and the pictures of the town halls.

It prints how each member is read with the digits and the icons of the *others*. ``--write``
writes the pictures of all. Nothing here opens the game.
"""

import argparse
import json
import sys
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

from cocbot import profile_layout as at
from cocbot import profile_units as pu
from cocbot.images import read_image

LABELS = Path(__file__).resolve().parents[1] / "tests" / "data" / "profile" / "labels.json"
HEADERS = {"header_troops": ("a", 564, 24, 76), "header_spells": ("b", 522, 24, 64),
           "header_sieges": ("c", 324, 24, 155)}  # fmt: skip
SHIFT = {"b": 0, "c": -405}
# So alike two pictures of a digit are kept once.
SAME = 0.985
COLUMNS = 14


def load(captures: Path, member: str, view: str) -> np.ndarray:
    frame = read_image(captures / f"{member}_{view}.png")
    if frame is None:
        raise SystemExit(f"cannot read {captures / member}_{view}.png")
    return frame


def truth(entry: dict) -> dict[str, int | None]:
    return {
        name: level
        for key, section in at.SECTIONS.items()
        for name, level in zip(section.names, entry[key], strict=True)
    }


def samples(captures: Path, entries: list[dict]):
    """The digits with their pictures, and the icons by name; coloured ones first."""
    digits: list[tuple[int, np.ndarray]] = []
    faces: dict[str, np.ndarray] = {}
    grey: dict[str, np.ndarray] = {}
    for entry in entries:
        levels = truth(entry)
        for view, shift in SHIFT.items():
            for name, icon in pu.icons(load(captures, entry["member"], view), shift):
                level = levels[name]
                if level is None:
                    grey.setdefault(name, pu.face(icon))
                    continue
                faces.setdefault(name, pu.face(icon))
                for ink in pu.INKS:
                    patches = pu.digit_patches(icon, ink)
                    if len(patches) == len(str(level)):
                        digits += [(int(c), p) for c, p in zip(str(level), patches, strict=True)]
                        break
                else:
                    print(f"  {entry['member']} {name} {level}: its digits are not cut out")
    return digits, {**grey, **faces}


def digit_sheet(digits: list[tuple[int, np.ndarray]]) -> np.ndarray:
    kept: list[list[np.ndarray]] = [[] for _ in range(10)]
    for n, patch_ in digits:
        vector = pu.unit_vector(patch_)
        if all(vector @ pu.unit_vector(other) < SAME for other in kept[n]):
            kept[n].append(patch_)
    most = max(map(len, kept))
    empty = np.zeros(pu.DIGIT_SIZE[::-1], np.uint8)
    return np.vstack([np.hstack(row + [empty] * (most - len(row))) for row in kept])


def face_sheet(faces: dict[str, np.ndarray]) -> np.ndarray:
    empty = np.zeros(pu.FACE_SIZE[::-1], np.uint8)
    cells = [faces.get(name, empty) for name in at.SECTION_OF]
    cells += [empty] * (-len(cells) % COLUMNS)
    return np.vstack([np.hstack(cells[i : i + COLUMNS]) for i in range(0, len(cells), COLUMNS)])


def vectors(digits, faces):
    of = [(n, pu.unit_vector(p)) for n, p in digits]
    empty = np.zeros(pu.FACE_SIZE[::-1], np.uint8)
    return (
        (np.array([n for n, _ in of]), np.array([v for _, v in of])),
        (
            tuple(at.SECTION_OF),
            np.array([pu.unit_vector(faces.get(name, empty)) for name in at.SECTION_OF]),
        ),
    )


def measure(captures: Path, entries: list[dict]) -> None:
    for entry in entries:
        others = [e for e in entries if e is not entry]
        digits, faces = vectors(*samples(captures, others))
        with (
            patch.object(pu, "_digits", lambda d=digits: d),
            patch.object(pu, "_faces", lambda f=faces: f),
        ):
            read = {}
            scores = []
            for view, shift in SHIFT.items():
                for name, icon in pu.icons(load(captures, entry["member"], view), shift):
                    read[name] = pu._merged(read.get(name), pu.read_unit(name, icon))
                    row = faces[1] @ pu.unit_vector(pu.face(icon))
                    own = faces[0].index(name)
                    scores.append((row[own], np.delete(row, own).max(), name))
        right = wrong = unknown = 0
        for name, level in truth(entry).items():
            unit = read[name]
            if unit.unlocked is None or (unit.unlocked and unit.level is None):
                unknown += 1
                print(f"  {entry['member']} {name}: unknown, is {level}")
            elif (unit.level if unit.unlocked else None) == level:
                right += 1
            else:
                wrong += 1
                print(f"  {entry['member']} {name}: read {unit}, is {level}")
        lead = min(own - other for own, other, _ in scores)
        print(f"{entry['member']}: {right} right, {wrong} wrong, {unknown} unknown; icons "
              f"{min(s[0] for s in scores):.2f}, lead {lead:.2f}")  # fmt: skip


def write(captures: Path, entries: list[dict]) -> None:
    pu.FOLDER.mkdir(parents=True, exist_ok=True)
    digits, faces = samples(captures, entries)
    pictures = {"digits": digit_sheet(digits), "faces": face_sheet(faces)}
    member = entries[-1]["member"]
    for name, (view, top, height, width) in HEADERS.items():
        left = at.HEADERS[name].x
        pictures[name] = load(captures, member, view)[top : top + height, left : left + width]
    for entry in entries:
        frame = load(captures, entry["member"], "b")
        pictures[f"hall_{entry['town_hall']}"] = pu.hall_picture(frame, 0)
    for name, picture in pictures.items():
        cv2.imwrite(str(pu.FOLDER / f"{name}.png"), picture)
        print(f"written: {name} {picture.shape}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--captures", type=Path, required=True, metavar="DIR")
    parser.add_argument("--write", action="store_true", help="write the pictures")
    args = parser.parse_args(argv)
    entries = json.loads(LABELS.read_text(encoding="utf-8"))
    measure(args.captures, entries)
    if args.write:
        write(args.captures, entries)
    return 0


if __name__ == "__main__":
    sys.exit(main())
