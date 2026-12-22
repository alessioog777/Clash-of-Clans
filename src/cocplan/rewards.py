"""Pure reward-card selection logic for in-battle 'Choose a reward' prompts."""

from collections.abc import Mapping, Sequence
from typing import Literal

__all__ = [
    "FARM_BOOST_ORDER",
    "KNOWN_REWARD_CARDS",
    "RESOURCE_CARDS",
    "WAR_BOOST_ORDER",
    "RewardMode",
    "choose_reward",
]

RewardMode = Literal["farm", "war"]
_VALID_MODES: frozenset[str] = frozenset({"farm", "war"})

RESOURCE_CARDS: tuple[str, ...] = ("gold", "elixir", "dark_elixir")
FARM_BOOST_ORDER: tuple[str, ...] = (
    "builder_boost",
    "research_boost",
    "resource_potion",
    "power_potion",
)
WAR_BOOST_ORDER: tuple[str, ...] = (
    "troop_boost",
    "spell_boost",
    "hero_boost",
    "power_potion",
)
_CARD_ALIASES: dict[str, str] = {
    "builder": "builder_boost",
    "research": "research_boost",
    "dark": "dark_elixir",
}
KNOWN_REWARD_CARDS: frozenset[str] = frozenset(
    (*RESOURCE_CARDS, *FARM_BOOST_ORDER, *WAR_BOOST_ORDER, "gems")
)


def _normalize_card(raw: object, idx: int) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"cards[{idx}] must be a non-empty string, got {raw!r}")
    norm = raw.strip().lower().replace(" ", "_").replace("-", "_")
    return _CARD_ALIASES.get(norm, norm)


def _normalize_fill(fill: Mapping[str, float] | None) -> dict[str, float]:
    if fill is None:
        return {}
    if not isinstance(fill, Mapping):
        raise ValueError(f"fill must be a mapping of resource -> float in [0, 1], got {fill!r}")
    out: dict[str, float] = {}
    for key, val in fill.items():
        if not isinstance(key, str) or not key.strip():
            raise ValueError(f"fill key must be a non-empty string, got {key!r}")
        if type(val) not in (int, float) or not (0.0 <= float(val) <= 1.0):
            raise ValueError(f"fill[{key!r}] must be a number in [0.0, 1.0], got {val!r}")
        norm_k = _CARD_ALIASES.get(key.strip().lower(), key.strip().lower())
        out[norm_k] = float(val)
    return out


def _farm_rank(card: str, fill_map: Mapping[str, float]) -> tuple[int, float]:
    if card in RESOURCE_CARDS:
        # Lowest fill ratio wins; missing resource defaults to 1.0 (full) so known-empty wins.
        return (0, fill_map.get(card, 1.0))
    if card in FARM_BOOST_ORDER:
        return (1, float(FARM_BOOST_ORDER.index(card)))
    if card in WAR_BOOST_ORDER:
        return (2, float(WAR_BOOST_ORDER.index(card)))
    if card == "gems":
        return (3, 0.0)
    return (4, 0.0)


def _war_rank(card: str, fill_map: Mapping[str, float]) -> tuple[int, float]:
    if card in WAR_BOOST_ORDER:
        return (0, float(WAR_BOOST_ORDER.index(card)))
    if card in RESOURCE_CARDS:
        return (1, fill_map.get(card, 1.0))
    if card in FARM_BOOST_ORDER:
        return (2, float(FARM_BOOST_ORDER.index(card)))
    if card == "gems":
        return (3, 0.0)
    return (4, 0.0)


def choose_reward(
    cards: Sequence[str],
    mode: RewardMode = "farm",
    fill: Mapping[str, float] | None = None,
) -> int:
    """Return the index of the best reward card for ``mode`` (``'farm'`` or ``'war'``).

    - ``farm``: picks the resource with the lowest storage ``fill`` (0..1); if no resource card
      is offered, prefers ``builder_boost > research_boost > resource_potion > power_potion``
      (then remaining combat boosts).
    - ``war``: prefers ``troop_boost > spell_boost > hero_boost > power_potion``; otherwise
      falls back to ``farm`` logic.
    - ``gems`` and unknown cards are chosen only when nothing higher-priority is present.
    - Ties break deterministically by lowest card index.
    """
    if isinstance(cards, (str, bytes)) or not isinstance(cards, Sequence) or len(cards) == 0:
        raise ValueError("cards must be a non-empty sequence of card names")
    if mode not in _VALID_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")

    norm_cards = [_normalize_card(c, i) for i, c in enumerate(cards)]
    fill_map = _normalize_fill(fill)
    rank_fn = _farm_rank if mode == "farm" else _war_rank
    scored = [(rank_fn(card, fill_map), idx) for idx, card in enumerate(norm_cards)]
    scored.sort(key=lambda pair: (pair[0][0], pair[0][1], pair[1]))
    return scored[0][1]
