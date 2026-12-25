"""Which army a player should take into a clan war attack, with what is in his profile.

The armies, spaces and requests are ``config/war_plan.toml`` (sources there). An army is only
offered when every unit, spell and needed hero of it is unlocked and its level was read. Of those
the one with the best levels wins, measured against what the attacker's town hall can have.

``chance`` is a rough word from the two town halls and the levels. It is judgement and was never
compared with a war attack; the words never promise stars. Pure: reads a file, sends nothing.
"""

import tomllib
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from enum import StrEnum
from functools import cache
from pathlib import Path

from cocbot.errors import ConfigError
from cocbot.profile_layout import HEROES
from cocbot.profile_units import Profile
from cocbot.war_steps import Step, check_steps, parse_steps, tell, unit_name

CONFIG_FILE = Path(__file__).resolve().parents[2] / "config" / "war_plan.toml"
Counts = Mapping[str, int]
ARMY_KEYS = {
    "name", "halls", "prefer", "main", "share", "max_main", "fixed", "filler", "reserve",
    "spells", "needs", "heroes", "siege", "request", "bot", "bot_most", "steps",
}  # fmt: skip
# Levels this good (of what the hall can have) are "well levelled" / "too low to rely on".
WELL, LOW = 0.95, 0.80


class Chance(StrEnum):
    GOOD = "good"
    MIDDLE = "middle"
    POOR = "poor"
    UNKNOWN = "unknown"


@dataclass(frozen=True)
class Army:
    name: str
    halls: tuple[int, int]
    main: str
    share: float
    fixed: Counts
    filler: Counts
    spells: Counts
    needs: tuple[str, ...]
    heroes: tuple[str, ...]
    siege: tuple[str, ...]
    request: str
    steps: tuple[Step, ...]
    prefer: float = 0.0
    max_main: int | None = None
    reserve: int = 0  # space kept for the filler
    bot: str = ""
    bot_most: Counts = field(default_factory=dict)


@dataclass(frozen=True)
class Rules:
    camp: Mapping[int, int]
    castle_troops: Mapping[int, int]
    castle_spells: Mapping[int, int]
    hero_places: Mapping[int, int]
    spell_space: int
    newest: int
    level_step: float
    space: Counts
    newest_level: Counts
    armies: tuple[Army, ...]
    requests: Mapping[str, Mapping[int, Counts]]


@dataclass(frozen=True)
class Offer:
    """One army, filled up for one player."""

    army: Army
    units: Counts
    space: int  # of the camps it was filled for
    heroes: tuple[str, ...]
    siege: str | None
    quality: float  # its levels against what this town hall can have; 1: as high as expected
    weak: tuple[str, ...]  # main units and spells with a low level
    # The bot has a plan that puts all of it down. It says nothing about war attacks.
    bot: bool

    @property
    def steps(self) -> tuple[str, ...]:
        """The order of the attack with what this player has; ``{side}`` is still open."""
        return tell(self.army.steps, self.units, self.heroes, self.siege is not None)


def amount(name: str, count: int) -> str:
    word = unit_name(name)
    if count != 1 and not word.endswith("y"):
        word = f"{word}es" if word.endswith("ch") else f"{word}s"
    return f"{count} {word}"


def listed(counts: Counts) -> str:
    return ", ".join(amount(name, count) for name, count in counts.items() if count)


def housing(counts: Counts, rules: Rules) -> int:
    return sum(rules.space[name] * count for name, count in counts.items())


# --- the file -----------------------------------------------------------------------------------
def _by_number(table: Mapping[str, object]) -> dict[int, object]:
    return {int(key): value for key, value in table.items()}


def load_rules(path: Path = CONFIG_FILE) -> Rules:
    try:
        with path.open("rb") as file:
            data = tomllib.load(file)
        rules = _rules(data)
        _check(rules)
    except (OSError, tomllib.TOMLDecodeError, KeyError, TypeError, ValueError) as exc:
        raise ConfigError(f"{path}: {type(exc).__name__}: {exc}") from exc
    return rules


def _army(table: Mapping) -> Army:
    unknown = set(table) - ARMY_KEYS
    if unknown:
        raise ValueError(f"army {table.get('name')}: unknown keys {sorted(unknown)}")
    lists = ("needs", "heroes", "siege", "halls")
    values = {key: tuple(v) if key in lists else v for key, v in table.items()}
    return Army(**values | {"steps": parse_steps(table["steps"])})


def _rules(data: Mapping) -> Rules:
    limits = data["limits"]
    castle = data["castle"]
    return Rules(
        camp=_by_number(data["camp_space"]),
        castle_troops=_by_number(data["castle_troops"]),
        castle_spells=_by_number(data["castle_spells"]),
        hero_places=_by_number(data["hero_places"]),
        spell_space=limits["spell_space"],
        newest=limits["newest"],
        level_step=limits["level_step"],
        space=data["space"],
        newest_level=data["newest_level"],
        armies=tuple(_army(table) for table in data["army"]),
        requests={key: _by_number(castle[key]) for key in ("air", "ground", "spells")},
    )


def _check(rules: Rules) -> None:
    """What would give wrong advice: a full army that is not full, a request that does not fit."""
    for table in (rules.hero_places, rules.castle_troops, rules.castle_spells):
        if set(table) != set(rules.camp):
            raise ValueError("the tables by town hall do not list the same ones")
    for army in rules.armies:
        if housing(army.spells, rules) != rules.spell_space:
            raise ValueError(f"army {army.name}: its spells do not fill {rules.spell_space}")
        for name in (army.main, *army.fixed, *army.filler, *army.spells):
            if name not in rules.space:
                raise ValueError(f"army {army.name}: no space for {name}")
        if army.main not in rules.newest_level:
            raise ValueError(f"army {army.name}: no newest level of {army.main}")
        if army.request not in ("air", "ground"):
            raise ValueError(f"army {army.name}: request {army.request!r}")
        needed = {name for name in army.needs if name in HEROES}
        if not needed <= set(army.heroes[: min(rules.hero_places.values())]):
            raise ValueError(f"army {army.name}: a hero it needs may get no place")
        always = {army.main, *army.spells, *needed, *(n for n, c in army.fixed.items() if c)}
        maybe = {*army.heroes, *army.filler} - always
        check_steps(army.steps, always, maybe, {*rules.space, *HEROES})
    for key, needed in (
        ("air", rules.castle_troops),
        ("ground", rules.castle_troops),
        ("spells", rules.castle_spells),
    ):
        lists = rules.requests[key]
        for space in set(needed.values()):
            if housing(lists[space], rules) != space:
                raise ValueError(f"castle.{key}: the list for {space} does not fill it")


@cache
def shipped_rules() -> Rules:
    return load_rules()


# --- one army -----------------------------------------------------------------------------------
def _has(profile: Profile, name: str) -> bool:
    return profile.unit(name).unlocked is True and profile.level(name) is not None


def fill(army: Army, space: int, rules: Rules, has=lambda name: True) -> dict[str, int] | None:
    """Units for exactly ``space``; None when the filler the player has cannot close the gap."""
    units = {name: count for name, count in army.fixed.items() if count}
    left = space - housing(units, rules)
    main = int((left * army.share - army.reserve) // rules.space[army.main])
    if army.reserve:
        # The most of the main unit whose rest the fillers can still make good use of.
        main = round((left - army.reserve) / rules.space[army.main])
    if army.max_main is not None:
        main = min(main, army.max_main)
    if main < 1:
        return None
    units[army.main] = main
    left -= main * rules.space[army.main]
    for name, most in army.filler.items():
        if left <= 0 or not has(name):
            continue
        count = min(most, left // rules.space[name])
        if count:
            units[name] = units.get(name, 0) + count
            left -= count * rules.space[name]
    return units if left == 0 else None


def level_share(profile: Profile, name: str, hall: int, rules: Rules) -> float | None:
    """The level against what a well kept village of this hall has; None: not known."""
    level, newest = profile.level(name), rules.newest_level.get(name)
    if level is None or newest is None:
        return None
    expected = 1 - (rules.newest - hall) * rules.level_step
    return level / newest / expected


def offer(
    army: Army, profile: Profile, hall: int, rules: Rules, space: int | None = None
) -> Offer | None:
    """The army for this player, or None: not for his hall, or something is locked or unread."""
    if not army.halls[0] <= hall <= army.halls[1] or hall not in rules.camp:
        return None
    space = space or rules.camp[hall]
    needed = [army.main, *(n for n, c in army.fixed.items() if c), *army.spells, *army.needs]
    if not all(_has(profile, name) for name in needed):
        return None
    units = fill(army, space, rules, lambda name: _has(profile, name))
    if units is None:
        return None
    weights = {name: housing({name: count}, rules) for name, count in units.items()}
    # Spells decide less than the troops; a level that is not known does not count.
    weights |= {name: 5 * rules.space[name] * count for name, count in army.spells.items()}
    shares = {name: level_share(profile, name, hall, rules) for name in weights}
    known = {name: share for name, share in shares.items() if share is not None}
    total = sum(weights[name] for name in known)
    quality = sum(min(share, 1.2) * weights[name] for name, share in known.items()) / total
    heavy = [name for name in known if weights[name] >= 0.1 * space or name in army.spells]
    heroes = [name for name in army.heroes if _has(profile, name)][: rules.hero_places[hall]]
    siege = next((name for name in army.siege if _has(profile, name)), None)
    fits = bool(army.bot) and all(units[n] <= army.bot_most.get(n, 0) for n in units
                                  if rules.space[n] > 2)  # fmt: skip
    return Offer(
        army,
        units,
        space,
        tuple(heroes),
        siege,
        quality,
        tuple(name for name in heavy if known[name] < LOW),
        fits,
    )


def offers(
    profile: Profile, hall: int, rules: Rules | None = None, space: int | None = None
) -> list[Offer]:
    """Every army this player can take, the best first."""
    rules = rules or shipped_rules()
    found = [offer(army, profile, hall, rules, space) for army in rules.armies]
    return sorted((o for o in found if o), key=lambda o: -(o.quality + o.army.prefer))


@dataclass(frozen=True)
class Request:
    troops: Counts
    spells: Counts
    troop_space: int
    spell_space: int

    @property
    def text(self) -> str:
        return f"Request: {listed(self.troops)}; Spells: {listed(self.spells)}"


def request_for(army: Army, hall: int, rules: Rules | None = None) -> Request | None:
    """What to ask the clan for: it fills the castle of this hall at its highest level."""
    rules = rules or shipped_rules()
    troops, spells = rules.castle_troops.get(hall), rules.castle_spells.get(hall)
    if troops is None or spells is None:
        return None
    return Request(
        rules.requests[army.request][troops], rules.requests["spells"][spells], troops, spells
    )


# --- the chance ---------------------------------------------------------------------------------
def hero_share(profile: Profile, heroes: Sequence[str], hall: int) -> float | None:
    """The levels of ``heroes`` against the highest their town hall allows."""
    from cocdata import load_heroes

    shares = []
    for name in heroes:
        level = profile.level(name)
        most = max((x.level for x in load_heroes()[name].levels if x.town_hall_required <= hall),
                   default=0)  # fmt: skip
        if level is not None and most:
            shares.append(min(1.0, level / most))
    return sum(shares) / len(shares) if shares else None


def chance(
    chosen: Offer | None,
    profile: Profile,
    hall: int | None,
    enemy_hall: int | None,
    exact: bool = True,
) -> tuple[Chance, str]:
    """A rough word and why. Never better than "middle" against an equal town hall unless all
    levels are high. No word for a hall that is only a lower limit (``exact`` False): it decides
    both the comparison and what counts as a high level."""
    if hall is None:
        return Chance.UNKNOWN, "the attacker's Town Hall could not be read"
    if chosen is None:
        return Chance.UNKNOWN, "no army of the list can be built from what was read"
    if not exact:
        return Chance.UNKNOWN, (
            f"the attacker has at least Town Hall {hall}, which one was not recognised"
        )
    if enemy_hall is None:
        return Chance.UNKNOWN, "the enemy's Town Hall was not recognised"
    ahead = hall - enemy_hall
    heroes = hero_share(profile, chosen.heroes, hall)
    levels = min(chosen.quality, 1.0) if heroes is None else (
        0.6 * min(chosen.quality, 1.0) + 0.4 * heroes)  # fmt: skip
    halls = f"Town Hall {hall} against {enemy_hall}" if ahead else f"both have Town Hall {hall}"
    said = "high" if levels >= WELL else "low" if levels < LOW else "medium"
    reason = f"{halls}, the levels for this army are {said} for that Town Hall"
    if ahead <= -2 or (ahead == -1 and levels < WELL) or (ahead == 0 and levels < LOW):
        return Chance.POOR, f"{reason}; expect one or two stars"
    if ahead >= 2 or (ahead == 1 and levels >= LOW) or (ahead == 0 and levels >= WELL):
        return Chance.GOOD, f"{reason}; three stars are possible, not certain"
    return Chance.MIDDLE, f"{reason}; two stars are more likely than three"
