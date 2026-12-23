"""When a magic item or an event treat is used. Pure: facts in, decisions out.

The rules try not to waste an item: a builder potion with a free builder, a power potion
for the last attacks of a run, when fewer attacks than ``power_min_attacks_left`` can
start within its hour, or while one is still running, a second loot treat while one of
its kind is active (unless the unused one expires soon anyway) are all refused. A fact
the bot cannot read (the builders' and the lab's times) refuses the item.

Whether an attack will really happen is not known before it (the army is not read in
the village): attack potions and loot treats are only used when the last attack of the
run was ``done``, so never for the first attack of a run nor after a skipped, aborted or
targetless one. "Still running" comes from ``used_at``, which ``items_state.PotionLog``
keeps across runs; it knows only the potions the bot used itself.
"""

from collections.abc import Sequence
from dataclasses import dataclass

from cocbot.items_config import ItemsConfig
from cocbot.items_vision import TreatCard

HOUR_S = 3600.0
# How long a used potion runs (the dialogs: power, hero, builder, research 1 h;
# resource 1 d).
RUNS_S = {
    "power_potion": HOUR_S,
    "hero_potion": HOUR_S,
    "builder_potion": HOUR_S,
    "research_potion": HOUR_S,
    "resource_potion": 24 * HOUR_S,
}
# Potions that help an attack: decided right before one.
ATTACK_POTIONS = ("power_potion", "hero_potion")
# Potions decided at a village tick.
VILLAGE_POTIONS = ("builder_potion", "research_potion", "resource_potion")


@dataclass(frozen=True)
class Facts:
    now: float
    # (free, total) from the village counter; None when not read.
    builders: tuple[int, int] | None = None
    # Hours left of each busy builder / of the lab's research; None: not readable.
    builder_hours_left: tuple[float, ...] | None = None
    lab_hours_left: float | None = None
    # Right before an attack, and how many the run may still make (None: no limit known).
    about_to_attack: bool = False
    attacks_left: int | None = None
    # How many of them can start within the next hour at most (None: not known).
    within_hour: int | None = None
    # The last attack of the run was done: the next one will most likely happen too.
    last_attack_done: bool = False
    # Every storage is full: what the next attack brings is lost.
    storages_full: bool = False


@dataclass(frozen=True)
class Decision:
    use: bool
    why: str


def _running(item: str, used_at: dict[str, float], now: float) -> bool:
    at = used_at.get(item)
    return at is not None and now - at < RUNS_S.get(item, HOUR_S)


def potion_decision(
    cfg: ItemsConfig, item: str, facts: Facts, used_at: dict[str, float]
) -> Decision:
    """Whether ``item`` is used now. ``used_at``: when the bot used each potion last."""
    enabled = {
        "power_potion": cfg.power_potion,
        "hero_potion": cfg.hero_potion,
        "builder_potion": cfg.builder_potion,
        "research_potion": cfg.research_potion,
        "resource_potion": cfg.resource_potion,
    }
    if item not in enabled:
        return Decision(False, "no rule for this item")
    if not enabled[item]:
        return Decision(False, "off in [items]")
    if _running(item, used_at, facts.now):
        return Decision(False, "the last one is still running")
    if item in ATTACK_POTIONS:
        return _attack_potion(cfg, facts)
    if item == "builder_potion":
        return _builder_potion(cfg, facts)
    if item == "research_potion":
        if facts.lab_hours_left is None:
            return Decision(False, "the lab's research time is not readable")
        if facts.lab_hours_left <= cfg.research_min_hours_left:
            return Decision(False, f"the research ends within {cfg.research_min_hours_left:g} h")
        return Decision(True, "the lab is busy with a long research")
    return Decision(True, "collectors boost not running")


def _attack_potion(cfg: ItemsConfig, facts: Facts) -> Decision:
    if not facts.about_to_attack:
        return Decision(False, "only right before an attack")
    if not facts.last_attack_done:
        return Decision(False, "the last attack of this run was not done")
    least = cfg.power_min_attacks_left
    if facts.attacks_left is not None and facts.attacks_left < least:
        return Decision(False, f"only {facts.attacks_left} attack(s) left (< {least})")
    if facts.within_hour is not None and facts.within_hour < least:
        return Decision(
            False, f"only {facts.within_hour} attack(s) can start within the hour (< {least})"
        )
    return Decision(True, "an attack session goes on")


def _builder_potion(cfg: ItemsConfig, facts: Facts) -> Decision:
    if facts.builders is None:
        return Decision(False, "the builder counter was not read")
    free, total = facts.builders
    if free > 0:
        return Decision(False, f"{free} builder(s) free: part of the potion would be wasted")
    if total < cfg.builder_min_long:
        return Decision(False, f"only {total} builder(s)")
    if facts.builder_hours_left is None:
        if cfg.builder_use_without_times:
            return Decision(True, f"all {total} builders busy (times not readable)")
        return Decision(False, "the builders' times are not readable")
    long = sum(1 for hours in facts.builder_hours_left if hours > cfg.builder_min_hours_left)
    if long < cfg.builder_min_long:
        return Decision(
            False, f"{long} builder(s) with more than {cfg.builder_min_hours_left:g} h left"
        )
    return Decision(True, f"{long} builders with more than {cfg.builder_min_hours_left:g} h left")


def treat_decision(
    cfg: ItemsConfig, card: TreatCard, cards: Sequence[TreatCard], facts: Facts
) -> Decision:
    """Whether the usable treat ``card`` (one of the bar's ``cards``) is used now."""
    if not cfg.treats:
        return Decision(False, "treats are off in [items]")
    if not card.usable or card.use_point is None:
        return Decision(False, "not a usable card")
    if card.kind is None:
        return Decision(False, "unknown treat")
    if card.kind not in cfg.loot_treats:
        return Decision(False, f"{card.kind} is not a loot treat")
    limit = cfg.treat_expire_hours * 60
    if card.expires_min is not None and card.expires_min < limit:
        return Decision(True, f"expires in {card.expires_min} min")
    if not facts.about_to_attack:
        return Decision(False, "only right before an attack (or when it expires soon)")
    if facts.storages_full:
        return Decision(False, "every storage is full: the loot would be lost")
    if not facts.last_attack_done:
        return Decision(False, "the last attack of this run was not done")
    if any(not other.usable and other.kind == card.kind for other in cards):
        return Decision(False, f"a {card.kind} is still active")
    return Decision(True, "an attack starts")


def choose_treat(
    cfg: ItemsConfig, cards: Sequence[TreatCard], facts: Facts
) -> tuple[TreatCard | None, list[str]]:
    """The first card to use (soonest expiry first) and one log line per usable card."""
    usable = [card for card in cards if card.usable]
    ordered = sorted(usable, key=lambda c: (c.expires_min is None, c.expires_min or 0, c.left))
    lines, chosen = [], None
    for card in ordered:
        decision = treat_decision(cfg, card, cards, facts)
        lines.append(
            f"{card.kind or 'unknown'} at x={card.left} expires="
            f"{'-' if card.expires_min is None else card.expires_min}: "
            f"{'use' if decision.use else 'keep'} ({decision.why})"
        )
        if decision.use and chosen is None:
            chosen = card
    return chosen, lines
