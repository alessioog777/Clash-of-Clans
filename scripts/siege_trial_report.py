"""Compare the Battle Blimp with the Stone Slammer by the lines of ``siege_trial``.

Run by hand:  python scripts/siege_trial_report.py [logs/siege_trial.jsonl ...] [--level 19]

Two tables. The first one counts: every battle stands with the machine whose turn it was, also
when the change failed, so nothing but chance made the two groups. The second one goes by the
machine that was seen to go out, over the same battles; it only shows how much a failed change
blurs the first. Battles without a turn are counted by their reason and are in neither.

Only town halls of one level are compared; the others are listed below. Main number: how often
the enemy's town hall fell. Fix the number of battles before the start (74 against 88 percent
needs about 122 on each side) and do not stop early because one side is ahead.

Reads the files and nothing else.
"""

import argparse
import json
import sys
from collections import Counter
from collections.abc import Iterable, Sequence
from glob import glob
from math import sqrt
from pathlib import Path
from statistics import mean

Battle = dict[str, object]
SLAMMER, BLIMP = "stone_slammer", "battle_blimp"
NEEDED = {"assigned", "deployed", "why", "hall_level", "hall_down", "stars", "percent"}


def battles(lines: Iterable[str]) -> list[Battle]:
    """The battles of a file; a line that is broken or still being written is left out."""
    found = []
    for line in lines:
        try:
            battle = json.loads(line)
        except ValueError:
            continue
        if isinstance(battle, dict) and battle.keys() >= NEEDED:
            found.append(battle)
    return found


def known(group: Sequence[Battle], key: str) -> list[float]:
    return [float(b[key]) for b in group if isinstance(b[key], int | float)]


def row(name: str, group: Sequence[Battle]) -> str:
    """One line; a value the bot did not read is left out of its own column only."""
    text = f"  {name:<16} n={len(group):<4}"
    if halls := known(group, "hall_down"):
        text += f" hall fell={mean(halls):4.0%} ({sum(halls):.0f}/{len(halls)})"
    if stars := known(group, "stars"):
        three = sum(s == 3 for s in stars) / len(stars)
        text += f"  stars={mean(stars):.2f} 3-star={three:4.0%} (n={len(stars)})"
    if percent := known(group, "percent"):
        text += f"  percent={mean(percent):5.1f} (n={len(percent)})"
    return text


def difference(first: Sequence[Battle], second: Sequence[Battle]) -> str:
    """How much more often the hall fell for ``second``, with the range it lies in 19 times out
    of 20 (Agresti and Caffo: also right for few battles and for 0 or 100 percent)."""
    a, b = known(first, "hall_down"), known(second, "hall_down")
    if len(a) < 2 or len(b) < 2:
        return "too few battles for a difference"
    p, q = (sum(a) + 1) / (len(a) + 2), (sum(b) + 1) / (len(b) + 2)
    error = 1.96 * sqrt(p * (1 - p) / (len(a) + 2) + q * (1 - q) / (len(b) + 2))
    gain, middle = mean(b) - mean(a), q - p
    low, high = 100 * (middle - error), 100 * (middle + error)
    return f"hall fell {100 * gain:+.0f} points more often ({low:+.0f} to {high:+.0f})"


def table(title: str, key: str, group: Sequence[Battle]) -> list[str]:
    out = [title]
    sides = {unit: [b for b in group if b[key] == unit] for unit in (SLAMMER, BLIMP)}
    out += [row(unit, side) for unit, side in sides.items()]
    if rest := [b for b in group if b[key] not in sides]:
        out.append(row("something else", rest))
    out.append(f"  {BLIMP} against {SLAMMER}: {difference(sides[SLAMMER], sides[BLIMP])}")
    return out


def report(found: Sequence[Battle], level: int) -> list[str]:
    part = [battle for battle in found if battle["assigned"] is not None]
    here = [battle for battle in part if battle["hall_level"] == level]
    out = [
        f"{len(found)} battles, {len(part)} of them with a turn, "
        f"{len(here)} of these against town hall {level}"
    ]
    if reasons := Counter(str(b["why"]) for b in found if b["assigned"] is None):
        out.append("no turn: " + ", ".join(f"{why} {n}" for why, n in reasons.most_common()))
    out += table("by the machine whose turn it was:", "assigned", here)
    out += table("by the machine that went out:", "deployed", here)
    others = sorted({str(b["hall_level"]) for b in part if b["hall_level"] != level})
    if others:
        out.append("other town halls (None = level not known), by turn, not in the numbers above:")
        for other in others:
            for unit in (SLAMMER, BLIMP):
                group = [b for b in part if (str(b["hall_level"]), b["assigned"]) == (other, unit)]
                if group:
                    out.append(row(f"{other} {unit}", group))
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the siege machines of the trial.")
    parser.add_argument("files", nargs="*", default=["logs/siege_trial.jsonl"])
    parser.add_argument("--level", type=int, default=19, help="town hall level (default 19)")
    args = parser.parse_args(argv)
    # The Windows shells hand a pattern on as it is.
    paths = sorted({Path(name) for text in args.files for name in glob(text) or [text]})
    found: list[Battle] = []
    for path in paths:
        try:
            with path.open(encoding="utf-8", errors="replace") as lines:
                found += battles(lines)
        except OSError as exc:
            print(f"cannot read {path}: {exc.strerror}", file=sys.stderr)
            return 1
    print("\n".join(report(found, args.level)))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
