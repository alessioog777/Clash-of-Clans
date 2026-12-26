"""The war plan: who attacks which base with what, from which side, and what to request.

``plan_for_own`` and ``plan_for_friend`` take the pictures of one profile (``profile_units``)
and the scout picture of one enemy base (``war_judge``), or what was read from them already. Who
attacks whom is always the user's choice; nothing here picks a member or an enemy. The own plan
prefers an army the bot has a plan for, a friend gets the best one. The texts are English like
the panel. They say what was not read and never promise stars. Sends nothing.
"""

from collections.abc import Sequence
from dataclasses import dataclass
from functools import cache

from cocbot import war_judge
from cocbot.geometry import Frame
from cocbot.profile_units import Profile, read_profile
from cocbot.war_advice import (
    LOW,
    Chance,
    Offer,
    Request,
    chance,
    listed,
    offers,
    request_for,
    shipped_rules,
    unit_name,
)
from cocbot.war_base import TOWN_HALL
from cocbot.war_judge import SIDE_WORDS, EnemyBase, SideChoice, choose_side, depth, flank_word

NO_SIDE = "the edge nearest to the Town Hall"
NOT_READ = (
    "Not read from the picture: traps, castle troops, where the Air Sweepers point, Monolith, "
    "Scattershots, and defenses that are being upgraded. Look at the base yourself first."
)
# An own army the bot has a plan for goes first unless another one is this much better.
BOT_LEAD = 0.15
SHOWN_UNKNOWN = 8


@dataclass(frozen=True)
class Attacker:
    """How big the village is. ``hall`` is only a lower limit unless ``exact``."""

    hall: int | None = None
    exact: bool = False
    camp: int | None = None  # None: not stated, the full camps of that hall are taken
    notes: tuple[str, ...] = ()

    @property
    def words(self) -> str:
        if self.hall is None:
            return "Town Hall unknown"
        return f"{'' if self.exact else 'at least '}Town Hall {self.hall}"


def measure_attacker(
    profile: Profile | None, hall: int | None = None, camp: int | None = None
) -> Attacker:
    """The town hall and the camps as far as known. What the user states (``hall``, ``camp``)
    goes first unless it is impossible; the notes say what was not used."""
    if profile is None:
        return Attacker()
    rules, notes = shipped_rules(), []
    least = profile.at_least
    if hall is not None and least is not None and hall < least:
        notes.append(f"Town Hall {hall} was stated, but the units need at least {least}.")
        hall = None
    if hall is not None and profile.hall not in (None, hall):
        notes.append(f"Town Hall {hall} was stated; the picture looked like {profile.hall}.")
    known = hall or profile.hall
    if known is None and least == rules.newest:
        known = least  # there is no higher one
    size = known or least
    if camp is not None and size is not None:
        # Camps of this size need their town hall too.
        need = min((h for h, most in rules.camp.items() if most >= camp), default=rules.newest)
        if known is None:
            size = max(size, need)
        elif need > size:
            notes.append(f"{camp} troop places were stated, Town Hall {size} cannot have them.")
            camp = None
    return Attacker(size, known is not None, camp, tuple(notes))


@dataclass(frozen=True)
class WarPlan:
    friend: bool
    # False: the pictures were no profile.
    profile_read: bool
    attacker: Attacker
    enemy: EnemyBase | None
    offer: Offer | None
    others: tuple[Offer, ...]
    side: SideChoice | None
    request: Request | None
    chance: Chance
    reason: str
    steps: tuple[str, ...]
    notes: tuple[str, ...]

    @property
    def bot_can_play(self) -> bool:
        """The bot has an attack plan for exactly these troops. It has never played a war."""
        return self.offer is not None and self.offer.bot

    def lines(self) -> list[str]:
        """The whole advice in plain words, one entry per line."""
        enemy = self.enemy.hall if self.enemy else None
        who = "Attacker (friend)" if self.friend else "Attacker (you)"
        lines = [
            f"{who}: {self.attacker.words}; enemy: Town Hall {enemy or 'unknown'}",
            f"Chance: {self.chance.value} - {self.reason}.",
        ]
        if self.offer is not None:
            o = self.offer
            lines += [
                f"Army: {o.army.name}",
                f"  Troops ({o.space}): {listed(o.units)}",
                f"  Spells ({shipped_rules().spell_space}): {listed(o.army.spells)}",
                f"  Heroes: {', '.join(map(unit_name, o.heroes)) or 'none read'}",
                f"  Siege machine: {unit_name(o.siege) if o.siege else 'none unlocked'}",
            ]
        if self.request is not None:
            r = self.request
            size = f"{r.troop_space} troop and {r.spell_space} spell places"
            if self.attacker.exact:
                lines += [r.text, f"  (fills a castle with {size})"]
            else:
                lines += [r.text, f"  (fills a castle of Town Hall {self.attacker.hall} with "
                          f"{size}; the real one may be larger)"]  # fmt: skip
        if self.side is not None:
            sure = "" if self.side.clear else " (not a clear choice)"
            lines.append(f"Attack from: {SIDE_WORDS[self.side.side]}{sure} - {self.side.reason}.")
        if self.steps:
            lines.append("How to attack:")
            lines += [f"  {i}. {step}" for i, step in enumerate(self.steps, 1)]
        if self.others:
            also = "; ".join(f"{o.army.name} ({listed(o.units)})" for o in self.others[:2])
            lines.append(f"Other armies that are possible: {also}")
        if self.enemy is not None:
            lines += ["Recognised in the enemy base:"]
            lines += [f"  {line}" for line in war_judge.describe(self.enemy)]
        return lines + [f"Note: {note}" for note in self.notes]

    def as_dict(self) -> dict[str, object]:
        """For a JSON file: the words of ``lines`` and the parts a page may show by itself."""
        o = self.offer
        return {
            "friend": self.friend,
            # None unless certain: everything was then made for ``town_hall_at_least``.
            "town_hall": self.attacker.hall if self.attacker.exact else None,
            "town_hall_exact": self.attacker.exact,
            "town_hall_at_least": self.attacker.hall,
            "troop_space": None if o is None else o.space,
            "enemy_town_hall": self.enemy.hall if self.enemy else None,
            "chance": self.chance.value,
            "reason": self.reason,
            "army": None if o is None else o.army.name,
            "troops": {} if o is None else dict(o.units),
            "spells": {} if o is None else dict(o.army.spells),
            "heroes": [] if o is None else list(o.heroes),
            "siege": None if o is None else o.siege,
            "bot_can_play": self.bot_can_play,
            "request": None if self.request is None else self.request.text,
            "side": None if self.side is None else SIDE_WORDS[self.side.side],
            "side_clear": self.side is not None and self.side.clear,
            "steps": list(self.steps),
            "notes": list(self.notes),
            "lines": self.lines(),
        }


@cache
def _reader() -> war_judge.EnemyReader:
    return war_judge.load_enemy_reader()


def read_enemy(frame: Frame) -> EnemyBase | None:
    return _reader().read(frame)


def plan_for_own(
    profile: Profile | Sequence[Frame] | None,
    base: EnemyBase | Frame | None,
    *,
    hall: int | None = None,
    camp: int | None = None,
) -> WarPlan:
    """The plan for the user's own attack. He may state his town hall and troop places."""
    return _plan(profile, base, hall, camp, friend=False)


def plan_for_friend(
    profile: Profile | Sequence[Frame] | None,
    base: EnemyBase | Frame | None,
    *,
    hall: int | None = None,
    camp: int | None = None,
) -> WarPlan:
    """The advice for the member of the clan the user picked."""
    return _plan(profile, base, hall, camp, friend=True)


def _choose(found: list[Offer], friend: bool) -> Offer | None:
    if not found:
        return None
    best = found[0]
    if friend or best.bot:
        return best
    known = max((o for o in found if o.bot), key=lambda o: o.quality, default=None)
    if known is None or known.quality < LOW or best.quality - known.quality > BOT_LEAD:
        return best
    return known


def _steps(offer: Offer, base: EnemyBase | None, side: SideChoice | None) -> tuple[str, ...]:
    if side is None:
        steps = tuple(step.replace("the {side} edge", NO_SIDE) for step in offer.steps)
        return tuple(step[0].upper() + step[1:] for step in steps)
    steps = tuple(step.replace("{side}", SIDE_WORDS[side.side]) for step in offer.steps)
    if base is None:
        return steps
    where = []
    air = base.air_defenses if offer.army.request == "air" else ()
    halls = base.found(TOWN_HALL)
    for found, name in ((halls, "the Town Hall"), (air, "the nearest Air Defense")):
        places = [(b.tx, b.ty) for b in found]
        if places:
            at = min(places, key=lambda at: depth(side.side, at))
            tiles = round(depth(side.side, at))
            where.append(f"{name} is {tiles} tiles inside, behind {flank_word(side.side, at)}")
    said = "; ".join(where)
    return steps if not said else (f"Seen from the {SIDE_WORDS[side.side]} edge: {said}.", *steps)


def _notes(
    profile: Profile | None, offer: Offer | None, attacker: Attacker, friend: bool
) -> tuple[str, ...]:
    if profile is None:
        return ("The profile was not recognised, so no army is advised.", NOT_READ)
    notes, hall = list(attacker.notes), attacker.hall
    unknown = profile.unknown
    if unknown:
        more = f" and {len(unknown) - SHOWN_UNKNOWN} more" if len(unknown) > SHOWN_UNKNOWN else ""
        names = ", ".join(map(unit_name, unknown[:SHOWN_UNKNOWN]))
        notes.append(f"Not read in the profile, so not used: {names}{more}.")
    if hall is None:
        notes.append("The Town Hall was not read. State it in the window, or with --hall.")
    elif not attacker.exact:
        notes.append(
            f"The Town Hall was not recognised; the units only prove {hall} or higher. All of "
            "this is made for the lowest. State the real one in the window, or with --hall, for "
            "the right army, castle and chance."
        )
    if offer is None:
        notes.append(
            "No army of the list fits this Town Hall, its camps and what is unlocked. The list "
            f"begins at Town Hall {min(shipped_rules().camp)}."
        )
    else:
        if offer.weak:
            notes.append(f"Low levels in this army: {', '.join(map(unit_name, offer.weak))}.")
        if attacker.camp is None:
            notes.append(
                f"The camps were not read: full size for Town Hall {hall} is assumed "
                f"({offer.space}). State smaller ones with --camp."
            )
        notes.append("Heroes in upgrade cannot fight; nothing here shows which those are.")
        if not friend:
            notes.append(
                "The bot has an attack plan for this army, but it has never played a war attack."
                if offer.bot
                else "The bot cannot play this army itself: this is advice for your own hands."
            )
    return (*notes, NOT_READ)


def _plan(
    profile: Profile | Sequence[Frame] | None,
    base: EnemyBase | Frame | None,
    stated_hall: int | None,
    stated_camp: int | None,
    *,
    friend: bool,
) -> WarPlan:
    if profile is not None and not isinstance(profile, Profile):
        profile = read_profile(profile)
    if base is not None and not isinstance(base, EnemyBase):
        base = read_enemy(base)
    attacker = measure_attacker(profile, stated_hall, stated_camp)
    hall = attacker.hall
    found = []
    if profile is not None and hall is not None:
        found = offers(profile, hall, space=attacker.camp)
    chosen = _choose(found, friend)
    enemy_hall = None if base is None else base.hall
    word, reason = chance(chosen, profile or Profile(), hall, enemy_hall, attacker.exact)
    side = None if base is None else choose_side(base)
    notes = _notes(profile, chosen, attacker, friend)
    if base is None:
        notes = ("The enemy base was not recognised: no side and no chance can be told.", *notes)
    return WarPlan(
        friend=friend,
        profile_read=profile is not None,
        attacker=attacker,
        enemy=base,
        offer=chosen,
        others=tuple(o for o in found if o is not chosen),
        side=side,
        request=None if chosen is None or hall is None else request_for(chosen.army, hall),
        chance=word,
        reason=reason,
        steps=() if chosen is None else _steps(chosen, base, side),
        notes=notes,
    )
