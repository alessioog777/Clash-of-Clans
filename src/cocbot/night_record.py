"""What one night battle was like: the wait of the hero's ability, and the line for
``logs/night_battles.jsonl``. Pure: no input, no look of its own.

The ability grows while it is not used: 13 s for each of its three charges. The game fires
it by itself when the hero is about to fall, and the bot is not told. So the wait counts
from the load seen on his card, never from the bot's own tap. All times are those of the
clock of the caller; the line gives seconds after the first troop went down.
"""

import logging
from dataclasses import dataclass, field

from cocbot.geometry import Point
from cocbot.night_cards import HERO, SLOTS, Cards, CardState
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.night")

# What the speed button does ("4x").
FAST = 4
ALIVE = frozenset({CardState.READY, CardState.PLACED, CardState.USED})
HERO_SEEN = frozenset({CardState.PLACED, CardState.USED, CardState.DEAD})
# His card is white for some 0.6 s when he goes down, as if the ability was loading.
FLASH_S = 2.0
# That he fell with a ready ability is sure only if he was seen ready for at least so long
# (his card looks ready some 1 s too early) and the two looks lie at most so far apart: he
# may fall 1 to 4 s after the game fired the ability. Both in seconds of the game.
SURE_READY_S = 3.0
SURE_GAP_S = 1.5


def _short(life: float | None) -> float | None:
    return None if life is None else round(life, 2)


def _named(lives: dict[int, float]) -> dict[str, float]:
    return {"hero" if s == HERO else str(s): round(lives[s], 2) for s in sorted(lives)}


@dataclass
class BattleRecord:
    """One instance per battle."""

    hero_hold_s: float = 0.0
    stage: int = 1
    # None: no troop went down yet.
    started_at: float | None = None
    # Per stage: where troops went down, and since when it runs at "4x" (from the tap on,
    # taken back if the button still says "1x" afterwards).
    places: dict[int, set[Point]] = field(default_factory=dict)
    fast: dict[int, float] = field(default_factory=dict)
    # (stage, slot, where, when) of every troop in the order they went down.
    drops: list[tuple[int, int, Point, float]] = field(default_factory=list)
    # Per slot: when it was first seen dead.
    dead: dict[int, float] = field(default_factory=dict)
    # (stage, when, whether the bot had tapped) of every load of the hero's ability.
    loads: list[tuple[int, float, bool]] = field(default_factory=list)
    # He fell with the ability ready: (stage, when, since when it was, the look before).
    ready_to_dead: tuple[int, float, float, float] | None = None
    cleared_at: float | None = None
    # Whether the abilities follow the life of the squads, to compare the two kinds later.
    by_life: bool = False
    # Per slot: the life last read (0 to 1), and all of them when the first base was cleared.
    lives: dict[int, float] = field(default_factory=dict)
    cleared_lives: dict[int, float] | None = None
    # ``dead`` of the first base: a hero who fell there comes back for the second one.
    cleared_dead: dict[int, float] | None = None
    # The second base: the life of a machine that could be changed, and whether he was.
    second_hero: tuple[float | None, bool] | None = None
    # (slot, stage, when, life) of every ability of a squad that the bot used.
    abilities: list[tuple[int, int, float, float | None]] = field(default_factory=list)
    stars: int | None = None
    # The troops of the first stage by slot (None: not read), which army was wanted ("troops",
    # "usual" or ""), and per slot why its troop was not changed.
    army: tuple[str | None, ...] = ()
    army_plan: str = ""
    army_failed: dict[int, str] = field(default_factory=dict)
    # The first stage: the wait wanted before the witches, and the time from the last one of the
    # front to the first witch as it was.
    witches_wait_s: float | None = None
    witches_gap_s: float | None = None
    # The hero: since when he waits, whether the bot tapped since the last look, and that look.
    hero_since: float | None = None
    hero_tapped: bool = False
    _hero: CardState | None = None
    _hero_seen: float = 0.0
    _ready_since: float = 0.0

    # -- what happens ------------------------------------------------------------------
    def placed(self, slot: int, point: Point, now: float) -> None:
        if self.started_at is None:
            self.started_at = now
        self.places.setdefault(self.stage, set()).add(point)
        self.drops.append((self.stage, slot, point, now))
        if slot == HERO:
            self.hero_since, self._hero = now, None

    def next_stage(self, now: float) -> None:
        self.stage, self.cleared_at = 2, now
        self.cleared_lives = {s: life for s, life in self.lives.items() if s not in self.dead}
        self.cleared_dead = dict(self.dead)
        self.hero_since, self.hero_tapped, self._hero = now, False, None

    def look(self, cards: Cards, now: float) -> None:
        """The cards on one frame of the running battle."""
        if all(cards.get(slot, CardState.EMPTY) is CardState.EMPTY for slot in SLOTS):
            return  # the bar fades out before the result, and black looks like a fallen hero
        for slot, state in cards.items():
            if state is CardState.DEAD:
                self.dead.setdefault(slot, now)
            elif state in ALIVE:
                self.dead.pop(slot, None)  # nobody rises again: that look was wrong
        if cards[HERO] in ALIVE:
            self.ready_to_dead = None
        if cards[HERO] in HERO_SEEN:
            self._look_hero(cards[HERO], now)

    def life(self, slot: int, life: float | None) -> None:
        if life is not None:
            self.lives[slot] = life

    def _look_hero(self, state: CardState, now: float) -> None:
        before = self._hero
        if self.hero_since is None:
            self.hero_since = now
        if before is None and state is CardState.USED and now - self.hero_since < FLASH_S:
            return
        if state is CardState.USED and before in (None, CardState.PLACED):
            self._load(now)
        if before is CardState.PLACED and state is CardState.DEAD:
            if self.hero_tapped:
                self._load(now)  # used, and he fell before the next look
            else:
                self.ready_to_dead = self.stage, now, self._ready_since, self._hero_seen
        if state is CardState.PLACED and before is not CardState.PLACED:
            self._ready_since = now
        self._hero, self._hero_seen, self.hero_tapped = state, now, False

    def _load(self, now: float) -> None:
        self.hero_since = now
        self.loads.append((self.stage, now, self.hero_tapped))
        by = "bot" if self.hero_tapped else "game"
        log.info(format_event("night_hero_load", stage=self.stage, at=self._at(now), by=by))

    # -- what follows from it ----------------------------------------------------------
    def hero_may(self, now: float) -> bool:
        """The hero's ability was held back long enough, in seconds of the game: at "4x" a
        wait by the clock would keep it to the end of the stage."""
        if self.hero_hold_s <= 0:
            return True
        if self.hero_since is None:
            return False
        return self._game_s(self.stage, self.hero_since, now) >= self.hero_hold_s

    def _game_s(self, stage: int, since: float, now: float) -> float:
        fast_at = self.fast.get(stage, now)
        return now - since + (FAST - 1) * max(0.0, now - max(since, fast_at))

    def _at(self, when: float | None) -> float | None:
        if when is None or self.started_at is None:
            return None
        return round(when - self.started_at, 1)

    def _fell_ready(self) -> dict[str, object] | None:
        if self.ready_to_dead is None:
            return None
        stage, when, since, seen = self.ready_to_dead
        ready, gap = self._game_s(stage, since, seen), self._game_s(stage, seen, when)
        return {
            "s": self._at(when),
            "ready_s": round(ready, 1),
            "gap_s": round(gap, 1),
            "sure": ready >= SURE_READY_S and gap <= SURE_GAP_S,
        }

    def _deaths(self, dead: dict[int, float]) -> dict[str, float | None]:
        return {
            "hero" if slot == HERO else str(slot): self._at(when)
            for slot, when in sorted(dead.items())
        }

    def line(self) -> dict[str, object]:
        return {
            "hero_hold_s": self.hero_hold_s,
            "drop_places": {str(stage): len(points) for stage, points in self.places.items()},
            "drops": [
                {"stage": stage, "slot": slot, "x": int(at.x), "y": int(at.y), "s": self._at(when)}
                for stage, slot, at, when in self.drops
            ],
            "dead_s": self._deaths(self.dead),
            "stage1_dead_s": self._deaths(
                self.dead if self.cleared_dead is None else self.cleared_dead
            ),
            "second_hero": None
            if self.second_hero is None
            else {"life": _short(self.second_hero[0]), "swapped": self.second_hero[1]},
            "hero_loads": [
                {"stage": stage, "s": self._at(when), "tapped": tapped}
                for stage, when, tapped in self.loads
            ],
            "hero_ready_to_dead": self._fell_ready(),
            "speed_s": {str(stage): self._at(when) for stage, when in self.fast.items()},
            "stage1_clear_s": self._at(self.cleared_at),
            "stage1_lives": None if self.cleared_lives is None else _named(self.cleared_lives),
            "ability_by_life": self.by_life,
            "abilities": [
                {"slot": slot, "stage": stage, "s": self._at(when), "life": _short(life)}
                for slot, stage, when, life in self.abilities
            ],
            "army": list(self.army),
            "army_plan": self.army_plan,
            "army_failed": {str(slot): why for slot, why in self.army_failed.items()},
            "witches_wait_s": self.witches_wait_s,
            "witches_gap_s": _short(self.witches_gap_s),
            "stars": self.stars,
        }
