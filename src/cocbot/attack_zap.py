"""Which air defenses the lightning and earthquake spells of an army take out; no input.

Lightning does a fixed damage. An earthquake takes a share of the *full* hitpoints of a
building, and every further one on the same building less of it: 1, 1/3, 1/5, 1/7 of the
first (https://www.allclash.com/master-earthquake-spell-guide/). A spell that leaves a
building standing is wasted, so ``plan_zaps`` spends spells only on air defenses that fall,
and as many of them as possible.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from itertools import product
from math import ceil

from cocbot.errors import InputError
from cocbot.geometry import Point

LIGHTNING = "lightning_spell"
EARTHQUAKE = "earthquake_spell"
# A village has at most this many air defenses.
MAX_TARGETS = 5
MAX_SPELLS = 20
# Leftover lightning on one building before the next one gets some.
SPARE_BOLTS = 3
# Rounding of the game and a building that repairs nothing in between: a building counts
# as down only with this much damage to spare (share of its hitpoints).
SPARE = 0.02


@dataclass(frozen=True)
class ZapTarget:
    point: Point
    hitpoints: float


@dataclass(frozen=True)
class Zap:
    """``count`` spells of one kind on one point."""

    unit: str
    point: Point
    count: int


def quake_share(first: float, count: int) -> float:
    """The share of the full hitpoints that ``count`` earthquakes take in all, when the
    first takes ``first``."""
    return min(1.0, sum(first / (2 * number + 1) for number in range(count)))


def bolts_needed(hitpoints: float, damage: float, first: float, quakes: int) -> int:
    """Lightning spells that bring a building down after ``quakes`` earthquakes."""
    left = hitpoints * (1 + SPARE - quake_share(first, quakes))
    return max(0, ceil(left / damage))


def _useful_quakes(hitpoints: float, damage: float, first: float, quakes: int) -> list[int]:
    """The numbers of earthquakes that save lightning compared with every smaller number;
    any other only wastes spells, and trying them all takes many seconds."""
    useful = [0]
    for count in range(1, quakes + 1 if first else 1):
        fewest = bolts_needed(hitpoints, damage, first, useful[-1])
        if bolts_needed(hitpoints, damage, first, count) < fewest:
            useful.append(count)
    return useful


def plan_zaps(
    targets: Sequence[ZapTarget], *, bolts: int, damage: float, quakes: int = 0, first: float = 0.0
) -> list[Zap]:
    """The spells to drop, earthquakes of a target before its lightning. Most targets
    down first, then the fewest spells, then the targets given first. Empty when none can
    be taken out. Every number is checked: a wrong one would waste the whole army."""
    if len(targets) > MAX_TARGETS:
        raise InputError(f"at most {MAX_TARGETS} targets, not {len(targets)}")
    if any(type(n) is not int or not 0 <= n <= MAX_SPELLS for n in (bolts, quakes)):
        raise InputError(f"spell counts must be integers 0..{MAX_SPELLS}")
    if not 0 < damage < 100_000 or not 0 <= first <= 1:
        raise InputError("the damage must be above 0 and the earthquake share within 0..1")
    if any(not 0 < target.hitpoints < 1_000_000 for target in targets):
        raise InputError("the hitpoints of a target must be above 0")
    # Per target: left alone (None) or the number of earthquakes it gets.
    choices = [
        [None, *_useful_quakes(target.hitpoints, damage, first, quakes)] for target in targets
    ]
    best: tuple[int, int, tuple[int, ...]] | None = None
    chosen: list[tuple[int, int, int]] = []
    for option in product(*choices):
        picked = [
            (index, count, bolts_needed(targets[index].hitpoints, damage, first, count))
            for index, count in enumerate(option)
            if count is not None
        ]
        shaken, used = sum(p[1] for p in picked), sum(p[2] for p in picked)
        if not picked or shaken > quakes or used > bolts:
            continue
        rank = (-len(picked), shaken + used, tuple(p[0] for p in picked))
        if best is None or rank < best:
            best, chosen = rank, picked
    zaps = []
    for index, count, bolt in chosen:
        point = targets[index].point
        zaps += [Zap(EARTHQUAKE, point, count)] if count else []
        zaps += [Zap(LIGHTNING, point, bolt)] if bolt else []
    return zaps


def spare_zaps(
    points: Sequence[Point], zaps: Sequence[Zap], *, bolts: int, quakes: int
) -> list[Zap]:
    """The spells ``zaps`` leaves over, on the first of ``points`` it leaves standing: hurt,
    they fall sooner to the troops. One earthquake and ``SPARE_BOLTS`` lightning on each, the
    last point gets the rest: live 23.12. no air defense was recognised, and all nine spells
    fell on one other building. Without this they went to the fixed points of the plan
    (live 23.12.: the third earthquake into walls in the middle of the map, which dragons fly
    over). Empty when no point is left: the plan's points then."""
    taken = {zap.point for zap in zaps}
    left = [point for point in points if point not in taken]
    used = {unit: sum(z.count for z in zaps if z.unit == unit) for unit in (EARTHQUAKE, LIGHTNING)}
    rest = {EARTHQUAKE: quakes - used[EARTHQUAKE], LIGHTNING: bolts - used[LIGHTNING]}
    spare = []
    for number, point in enumerate(left, 1):
        for unit, most in ((EARTHQUAKE, 1), (LIGHTNING, SPARE_BOLTS)):
            count = rest[unit] if number == len(left) else min(most, rest[unit])
            if count > 0:
                spare.append(Zap(unit, point, count))
                rest[unit] -= count
    return spare
