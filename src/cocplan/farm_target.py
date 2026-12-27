"""Farming target evaluation with verified Clash of Clans Wiki loot penalty and search costs.

Verified game data sources (Clash of Clans Fandom Wiki, fetched 2026-12-18 via MediaWiki API):
- Matchmaking "Next" Gold cost per Town Hall (TH1..TH18):
  https://clashofclans.fandom.com/wiki/Raids (unranked Multiplayer Battles)
- Town Hall Level Difference Loot Multiplier (+4..+1 bonus, 0 same, -1..-4 penalty):
  https://clashofclans.fandom.com/wiki/Template:Loot_Availability
"""

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

from cocplan.account import HV_RESOURCES, StorageState
from cocplan.advisor_models import Advice, NextExpensiveUpgrade
from cocplan.attack_models import LootAvailable
from cocplan.pricing import DE_TO_GOLD_EQUIV

__all__ = [
    "NEXT_SEARCH_COST_GOLD",
    "TH_LOOT_MULTIPLIER_BY_DIFF",
    "VALID_TARGET_MODES",
    "WIKI_FETCHED_AT",
    "WIKI_SOURCE_URL",
    "FarmEvents",
    "TargetMode",
    "Verdict",
    "compute_min_threshold",
    "judge_target",
    "next_search_cost",
    "th_loot_multiplier",
]

WIKI_SOURCE_URL = "https://clashofclans.fandom.com/wiki/Raids"
WIKI_FETCHED_AT = "2026-12-18"

TargetMode = Literal["farm", "war", "stars", "trophies"]
VALID_TARGET_MODES: frozenset[str] = frozenset({"farm", "war", "stars", "trophies"})

# Gold deducted per "Find a Match" / "Next" press in unranked Multiplayer Battles (Wiki, TH1..TH18).
NEXT_SEARCH_COST_GOLD: dict[int, int] = {
    1: 5,
    2: 10,
    3: 50,
    4: 100,
    5: 150,
    6: 250,
    7: 350,
    8: 550,
    9: 750,
    10: 900,
    11: 1_000,
    12: 1_100,
    13: 1_200,
    14: 1_300,
    15: 1_400,
    16: 1_500,
    17: 1_600,
    18: 1_700,
}

# Loot multiplier keyed by (enemy_th - own_th), clamped to [-4, +4] (Wiki).
TH_LOOT_MULTIPLIER_BY_DIFF: dict[int, float] = {
    -4: 0.05,
    -3: 0.25,
    -2: 0.50,
    -1: 0.80,
    0: 1.00,
    1: 1.20,
    2: 1.50,
    3: 1.75,
    4: 2.00,
}


@dataclass(frozen=True, slots=True)
class FarmEvents:
    """Active loot event parameters and optional league/star bonus."""

    loot_multiplier: float = 1.0
    league_bonus: LootAvailable | None = None
    loot_already_adjusted: bool = False
    event_name: str | None = None

    def __post_init__(self) -> None:
        if type(self.loot_multiplier) not in (int, float) or float(self.loot_multiplier) <= 0.0:
            raise ValueError(
                f"FarmEvents.loot_multiplier must be > 0, got {self.loot_multiplier!r}"
            )
        if type(self.loot_already_adjusted) is not bool:
            raise ValueError("FarmEvents.loot_already_adjusted must be a bool")


@dataclass(frozen=True, slots=True)
class Verdict:
    """Decision whether to attack or skip an enemy village, with full breakdown."""

    attack: bool
    score: float
    reason: str
    effective_loot: LootAvailable = LootAvailable()
    th_multiplier: float = 1.0
    event_multiplier: float = 1.0
    threshold: float = 0.0
    search_cost_gold: int | None = None
    ignored_resources: tuple[str, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        return {
            "attack": self.attack,
            "score": round(self.score, 2),
            "reason": self.reason,
            "effective_loot": {
                "gold": self.effective_loot.gold,
                "elixir": self.effective_loot.elixir,
                "dark_elixir": self.effective_loot.dark_elixir,
            },
            "th_multiplier": self.th_multiplier,
            "event_multiplier": self.event_multiplier,
            "threshold": round(self.threshold, 2),
            "search_cost_gold": self.search_cost_gold,
            "ignored_resources": list(self.ignored_resources),
        }


def next_search_cost(own_th: int) -> int | None:
    """Return verified Wiki 'Next' search cost in Gold for ``own_th``, or ``None`` if unknown."""
    if type(own_th) is not int or own_th < 1:
        raise ValueError(f"own_th must be an int >= 1, got {own_th!r}")
    return NEXT_SEARCH_COST_GOLD.get(own_th)


def th_loot_multiplier(own_th: int, enemy_th: int) -> float:
    """Return verified Wiki loot multiplier for attacking ``enemy_th`` from ``own_th``."""
    if type(own_th) is not int or own_th < 1:
        raise ValueError(f"own_th must be an int >= 1, got {own_th!r}")
    if type(enemy_th) is not int or enemy_th < 1:
        raise ValueError(f"enemy_th must be an int >= 1, got {enemy_th!r}")
    diff = max(-4, min(4, enemy_th - own_th))
    return TH_LOOT_MULTIPLIER_BY_DIFF[diff]


def _normalize_loot(raw: object, *, field_name: str) -> LootAvailable:
    if isinstance(raw, LootAvailable):
        return raw
    if isinstance(raw, Mapping):
        gold = raw.get("gold", 0)
        elixir = raw.get("elixir", 0)
        de = raw.get("dark_elixir", 0)
        return LootAvailable(gold=gold, elixir=elixir, dark_elixir=de)
    raise ValueError(
        f"{field_name} must be LootAvailable or a mapping with gold/elixir/dark_elixir"
    )


def _normalize_storages(storages: object) -> dict[str, StorageState]:
    if not isinstance(storages, Mapping):
        raise ValueError("storages must be a mapping of resource -> StorageState or dict")
    out: dict[str, StorageState] = {}
    for res in HV_RESOURCES:
        if res not in storages:
            raise ValueError(f"storages is missing required resource {res!r}")
        val = storages[res]
        if isinstance(val, StorageState):
            out[res] = val
        elif isinstance(val, Mapping):
            out[res] = StorageState.from_dict(val, field_name=f"storages[{res!r}]")
        else:
            raise ValueError(
                f"storages[{res!r}] must be StorageState or mapping, got {type(val).__name__}"
            )
    return out


def _normalize_events(events: object) -> FarmEvents:
    if events is None:
        return FarmEvents()
    if isinstance(events, FarmEvents):
        return events
    if isinstance(events, Mapping):
        bonus_raw = events.get("league_bonus")
        bonus = (
            None
            if bonus_raw is None
            else _normalize_loot(bonus_raw, field_name="events.league_bonus")
        )
        return FarmEvents(
            loot_multiplier=float(events.get("loot_multiplier", 1.0)),
            league_bonus=bonus,
            loot_already_adjusted=bool(events.get("loot_already_adjusted", False)),
            event_name=events.get("event_name"),
        )
    raise ValueError(f"events must be FarmEvents, mapping, or None, got {type(events).__name__}")


def compute_min_threshold(
    own_th: int,
    next_upgrade: NextExpensiveUpgrade | None = None,
    *,
    attacks_per_hour: float = 4.0,
    skips_so_far: int = 0,
) -> float:
    """Derive a minimum Gold-equivalent loot threshold from the advisor's next upgrade ETA."""
    if type(own_th) is not int or own_th < 1:
        raise ValueError(f"own_th must be an int >= 1, got {own_th!r}")
    if type(attacks_per_hour) not in (int, float) or float(attacks_per_hour) <= 0.0:
        raise ValueError(f"attacks_per_hour must be > 0, got {attacks_per_hour!r}")
    if type(skips_so_far) is not int or skips_so_far < 0:
        raise ValueError(f"skips_so_far must be an int >= 0, got {skips_so_far!r}")

    if next_upgrade is None:
        # Default threshold scales with verified Next search cost (TH12: 1100 * 350 = 385k).
        base_cost = next_search_cost(own_th) or 1_100
        raw_threshold = max(25_000.0, float(base_cost * 350))
    else:
        scale = DE_TO_GOLD_EQUIV if next_upgrade.resource == "dark_elixir" else 1
        rate_equiv = float(next_upgrade.farm_rate_per_hour * scale)
        missing_equiv = float(next_upgrade.missing_amount * scale)
        pace_per_attack = rate_equiv / float(attacks_per_hour)
        if missing_equiv <= 0.0:
            raw_threshold = 0.5 * pace_per_attack
        elif next_upgrade.hours_to_afford <= 1.0:
            # Close to affording the upgrade: accept any raid that finishes or nearly finishes it.
            raw_threshold = min(pace_per_attack, max(50_000.0, missing_equiv))
        else:
            # Multi-hour grind: prefer richer targets, capped at 2x pace_per_attack.
            urgency = min(2.0, 1.0 + 0.15 * (next_upgrade.hours_to_afford - 1.0))
            raw_threshold = pace_per_attack * urgency

    skip_decay = max(0.5, 1.0 - 0.02 * skips_so_far)
    return round(raw_threshold * skip_decay, 2)


def judge_target(
    loot: LootAvailable | Mapping[str, int],
    enemy_th: int,
    own_th: int,
    storages: Mapping[str, StorageState | Mapping[str, int]],
    mode: TargetMode = "farm",
    events: FarmEvents | Mapping[str, Any] | None = None,
    *,
    next_upgrade: NextExpensiveUpgrade | None = None,
    advice: Advice | None = None,
    skips_so_far: int = 0,
    full_threshold: float = 1.0,
    attacks_per_hour: float = 4.0,
) -> Verdict:
    """Decide whether to attack or skip a village based on loot, TH diff, storages, and mode."""
    if mode not in VALID_TARGET_MODES:
        raise ValueError(f"mode must be one of {sorted(VALID_TARGET_MODES)}, got {mode!r}")
    if type(enemy_th) is not int or enemy_th < 1:
        raise ValueError(f"enemy_th must be an int >= 1, got {enemy_th!r}")
    if type(own_th) is not int or own_th < 1:
        raise ValueError(f"own_th must be an int >= 1, got {own_th!r}")
    if type(full_threshold) not in (int, float) or not (0.0 < float(full_threshold) <= 1.0):
        raise ValueError(f"full_threshold must be in (0.0, 1.0], got {full_threshold!r}")

    parsed_loot = _normalize_loot(loot, field_name="loot")
    parsed_storages = _normalize_storages(storages)
    parsed_events = _normalize_events(events)

    upg_hint = next_upgrade
    if upg_hint is None and advice is not None:
        upg_hint = advice.resource_plan.next_expensive_upgrade

    # Wiki: Town Hall loot modifications do not apply in Clan Wars.
    th_mult = 1.0 if mode == "war" else th_loot_multiplier(own_th, enemy_th)
    ev_mult = float(parsed_events.loot_multiplier)
    search_cost = 0 if mode == "war" else next_search_cost(own_th)

    bonus = parsed_events.league_bonus or LootAvailable()
    if parsed_events.loot_already_adjusted:
        adj_gold = parsed_loot.gold + bonus.gold
        adj_elixir = parsed_loot.elixir + bonus.elixir
        adj_de = parsed_loot.dark_elixir + bonus.dark_elixir
    else:
        combined = th_mult * ev_mult
        adj_gold = int(round(parsed_loot.gold * combined)) + bonus.gold
        adj_elixir = int(round(parsed_loot.elixir * combined)) + bonus.elixir
        adj_de = int(round(parsed_loot.dark_elixir * combined)) + bonus.dark_elixir

    raw_by_res = {"gold": adj_gold, "elixir": adj_elixir, "dark_elixir": adj_de}
    ignored: list[str] = []
    usable: dict[str, int] = {}
    for res in HV_RESOURCES:
        st = parsed_storages[res]
        if st.amount >= st.capacity or st.fill_ratio >= float(full_threshold):
            ignored.append(res)
            usable[res] = 0
        else:
            free_space = max(0, st.capacity - st.amount)
            usable[res] = min(raw_by_res[res], free_space)

    eff_loot = LootAvailable(
        gold=usable["gold"],
        elixir=usable["elixir"],
        dark_elixir=usable["dark_elixir"],
    )
    threshold = compute_min_threshold(
        own_th, upg_hint, attacks_per_hour=attacks_per_hour, skips_so_far=skips_so_far
    )

    if len(ignored) == len(HV_RESOURCES):
        if mode == "farm":
            return Verdict(
                attack=False,
                score=0.0,
                reason="Alle Lager sind voll — im Farm-Modus kein Angriff nötig.",
                effective_loot=eff_loot,
                th_multiplier=th_mult,
                event_multiplier=ev_mult,
                threshold=threshold,
                search_cost_gold=search_cost,
                ignored_resources=tuple(ignored),
            )
        # Exception: war, stars, or trophies modes still attack when storages are full.
        th_diff = enemy_th - own_th
        mode_score = round(max(10.0, 100.0 - max(0, th_diff) * 25.0), 2)
        return Verdict(
            attack=True,
            score=mode_score,
            reason=(
                f"Alle Lager sind voll, aber Modus '{mode}' erlaubt Angriff für "
                f"Sterne/Trophäen/Krieg (Gegner TH{enemy_th} vs. TH{own_th})."
            ),
            effective_loot=eff_loot,
            th_multiplier=th_mult,
            event_multiplier=ev_mult,
            threshold=0.0,
            search_cost_gold=search_cost,
            ignored_resources=tuple(ignored),
        )

    gross_score = float(eff_loot.gold + eff_loot.elixir + eff_loot.dark_elixir * DE_TO_GOLD_EQUIV)
    net_score = round(max(0.0, gross_score - float(search_cost or 0)), 2)

    if mode != "farm":
        return Verdict(
            attack=True,
            score=net_score,
            reason=(
                f"Modus '{mode}': Angriff gegen TH{enemy_th} (nutzbarer Score {net_score:,.0f}, "
                f"TH-Faktor {th_mult:.2f}, Event {ev_mult:.2f}x)."
            ),
            effective_loot=eff_loot,
            th_multiplier=th_mult,
            event_multiplier=ev_mult,
            threshold=0.0,
            search_cost_gold=search_cost,
            ignored_resources=tuple(ignored),
        )

    attack = net_score >= threshold and gross_score > 0.0
    ign_txt = f", voll/ignoriert: {', '.join(ignored)}" if ignored else ""
    cost_txt = f", Next-Kosten: {search_cost:,} Gold" if search_cost is not None else ""
    verdict_word = "Angreifen" if attack else "Überspringen"
    reason = (
        f"{verdict_word}: Netto-Score {net_score:,.0f} "
        f"{'>=' if attack else '<'} Schwelle {threshold:,.0f} "
        f"(TH{own_th} vs. TH{enemy_th}, TH-Faktor {th_mult:.2f}, Event {ev_mult:.2f}x"
        f"{cost_txt}{ign_txt})."
    )
    return Verdict(
        attack=attack,
        score=net_score,
        reason=reason,
        effective_loot=eff_loot,
        th_multiplier=th_mult,
        event_multiplier=ev_mult,
        threshold=threshold,
        search_cost_gold=search_cost,
        ignored_resources=tuple(ignored),
    )
