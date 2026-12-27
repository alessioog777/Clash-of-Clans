"""Compare the plans of a trial by the ``battle_report`` lines of the log.

Run by hand:  python scripts/compare_plans.py logs/cocbot.log* [--level 19] [--distress]

Only battles that take part in the trial count (``trial_eligible=true``, logged for both plans),
and only against town halls of one level: a different mix of opponents alone can fake a gain.
The other levels are counted below. The rows of the sides are not a fair comparison: the plan
itself also attacks from the lower left, so the bases left for its upper sides are others.

``--distress`` leaves out every battle without a hero in distress before the time of the Warden's
ability (``warden_early``, ``warden_would_fire``): there both plans of that trial do the same.

Reads the files and nothing else.
"""

import argparse
import re
import sys
from collections import Counter, defaultdict
from collections.abc import Iterable, Sequence
from glob import glob
from math import sqrt
from pathlib import Path
from statistics import mean, stdev

Battle = dict[str, str]
FIELD = re.compile(r"(\w+)=(\S+)")
NEEDED = {"plan", "trial_eligible", "side", "hall_level", "left", "stars", "percent"}


def battles(lines: Iterable[str]) -> list[Battle]:
    """The battles of the log. A last line the bot is still writing is left out."""
    whole = (line for line in lines if " event=battle_report " in line and line.endswith("\n"))
    return [one for one in (dict(FIELD.findall(line)) for line in whole) if one.keys() >= NEEDED]


def in_distress(battle: Battle) -> bool:
    """Whether the ability was used early, or would have been. Older lines do not say."""
    return any(battle.get(key, "-") != "-" for key in ("warden_early", "warden_would_fire"))


def percents(group: Sequence[Battle]) -> list[int]:
    return [int(battle["percent"]) for battle in group if battle["percent"].isdigit()]


def row(name: str, group: Sequence[Battle]) -> str:
    """One line; a value the bot did not read is left out of its own column only."""
    stars = [int(battle["stars"]) for battle in group if battle["stars"].isdigit()]
    percent = percents(group)
    text = f"  {name:<22} n={len(group):<4}"
    if percent:
        spread = f" sd={stdev(percent):4.1f}" if len(percent) > 1 else ""
        text += f" percent={mean(percent):5.1f}{spread} (n={len(percent)})"
    if stars:
        text += (
            f"  stars={mean(stars):.2f} 3-star={sum(s == 3 for s in stars) / len(stars):4.0%}"
            f" 0-1-star={sum(s < 2 for s in stars) / len(stars):4.0%} (n={len(stars)})"
        )
    left = sum(battle["left"] != "-" for battle in group)
    return f"{text}  cards_left={left}"


def difference(first: Sequence[Battle], second: Sequence[Battle]) -> str:
    """How much more percent ``second`` has, with the range it lies in 19 times out of 20."""
    a, b = percents(first), percents(second)
    if len(a) < 2 or len(b) < 2:
        return "too few battles for a difference"
    gain = mean(b) - mean(a)
    error = 1.96 * sqrt(stdev(a) ** 2 / len(a) + stdev(b) ** 2 / len(b))
    return f"{gain:+.1f} points of percent ({gain - error:+.1f} to {gain + error:+.1f})"


def report(found: Sequence[Battle], level: str) -> list[str]:
    part = [battle for battle in found if battle["trial_eligible"] == "true"]
    here = [battle for battle in part if battle["hall_level"] == level]
    out = [
        f"{len(found)} battles, {len(part)} of them in the trial, "
        f"{len(here)} of these against town hall {level}"
    ]
    plans: dict[str, list[Battle]] = defaultdict(list)
    for battle in here:
        plans[battle["plan"]].append(battle)
    # "electro" goes before "electro_warden", the change of it.
    for plan, group in sorted(plans.items()):
        out.append(row(plan, group))
        for side in sorted({battle["side"] for battle in group}):
            out.append(row(f"  from {side}", [b for b in group if b["side"] == side]))
    if len(plans) == 2:
        first, second = sorted(plans)
        out.append(f"{second} against {first}: {difference(plans[first], plans[second])}")
    others = Counter((b["hall_level"], b["plan"]) for b in part if b["hall_level"] != level)
    if others:
        out.append("other town halls (- = level not known), not in the numbers above:")
        for (other, plan), _ in sorted(others.items()):
            group = [b for b in part if (b["hall_level"], b["plan"]) == (other, plan)]
            out.append(row(f"{other} {plan}", group))
    return out


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Compare the plans of a trial by the log.")
    parser.add_argument("logs", nargs="+", help="log files; a pattern such as cocbot.log* works")
    parser.add_argument("--level", type=int, default=19, help="town hall level (default 19)")
    parser.add_argument(
        "--distress",
        action="store_true",
        help="only battles in which the Warden's ability was, or would have been, used early",
    )
    args = parser.parse_args(argv)
    # The Windows shells hand a pattern on as it is.
    paths = sorted({Path(name) for text in args.logs for name in glob(text) or [text]})
    found: list[Battle] = []
    for path in paths:
        try:
            with path.open(encoding="utf-8", errors="replace") as lines:
                found += battles(lines)
        except OSError as exc:
            print(f"cannot read {path}: {exc.strerror}", file=sys.stderr)
            return 1
    if args.distress:
        print(f"{len(found)} battles, only those with a hero in distress count:")
        found = [battle for battle in found if in_distress(battle)]
    print("\n".join(report(found, str(args.level))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
