"""Pure reward-card selection and title normalization for 'Choose a reward' prompts."""

from collections.abc import Mapping, Sequence
from typing import Literal

__all__ = [
    "FARM_BOOST_ORDER",
    "KNOWN_REWARD_CARDS",
    "RESOURCE_CARDS",
    "WAR_BOOST_ORDER",
    "RewardMode",
    "choose_reward",
    "normalize_card",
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
_CARD_TITLE_MAP: dict[str, str] = {
    "gold": "gold",
    "gold loot": "gold",
    "pile of gold": "gold",
    "elixir": "elixir",
    "elixir loot": "elixir",
    "pile of elixir": "elixir",
    "dark elixir": "dark_elixir",
    "dark": "dark_elixir",
    "dark elixir loot": "dark_elixir",
    "troop boost": "troop_boost",
    "troops boost": "troop_boost",
    "army boost": "troop_boost",
    "troop": "troop_boost",
    "spell boost": "spell_boost",
    "spells boost": "spell_boost",
    "spell": "spell_boost",
    "hero boost": "hero_boost",
    "heroes boost": "hero_boost",
    "hero potion": "hero_boost",
    "hero": "hero_boost",
    "builder boost": "builder_boost",
    "builder potion": "builder_boost",
    "builder": "builder_boost",
    "research boost": "research_boost",
    "research potion": "research_boost",
    "lab boost": "research_boost",
    "laboratory boost": "research_boost",
    "research": "research_boost",
    "resource potion": "resource_potion",
    "resource boost": "resource_potion",
    "power potion": "power_potion",
    "power boost": "power_potion",
    "gems": "gems",
    "gem": "gems",
}
KNOWN_REWARD_CARDS: frozenset[str] = frozenset(
    (*RESOURCE_CARDS, *FARM_BOOST_ORDER, *WAR_BOOST_ORDER, "gems")
)


def normalize_card(text: str) -> str:
    """Map an English in-game reward card title to a canonical snake_case ID.

    Examples:
        ``"Gold"`` -> ``"gold"``
        ``"Dark Elixir"`` -> ``"dark_elixir"``
        ``"Builder Potion"`` -> ``"builder_boost"``
        ``"Clock Tower Potion"`` -> ``"unknown:Clock Tower Potion"``
    """
    if not isinstance(text, str) or not text.strip():
        raise ValueError(f"text must be a non-empty string, got {text!r}")
    cleaned = " ".join(text.strip().split())
    if cleaned.lower().startswith("unknown:"):
        return cleaned
    key = " ".join(cleaned.lower().replace("_", " ").replace("-", " ").split())
    if key in _CARD_TITLE_MAP:
        return _CARD_TITLE_MAP[key]
    return f"unknown:{cleaned}"


def _normalize_card_arg(raw: object, idx: int) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise ValueError(f"cards[{idx}] must be a non-empty string, got {raw!r}")
    return normalize_card(raw)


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
        out[normalize_card(key)] = float(val)
    return out


def _farm_rank(card: str, fill_map: Mapping[str, float]) -> tuple[int, float]:
    if card in RESOURCE_CARDS:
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
    """Return the index of the best reward card for ``mode`` (``'farm'`` or ``'war'``)."""
    if isinstance(cards, (str, bytes)) or not isinstance(cards, Sequence) or len(cards) == 0:
        raise ValueError("cards must be a non-empty sequence of card names")
    if mode not in _VALID_MODES:
        raise ValueError(f"mode must be 'farm' or 'war', got {mode!r}")

    norm_cards = [_normalize_card_arg(c, i) for i, c in enumerate(cards)]
    fill_map = _normalize_fill(fill)
    rank_fn = _farm_rank if mode == "farm" else _war_rank
    scored = [(rank_fn(card, fill_map), idx) for idx, card in enumerate(norm_cards)]
    scored.sort(key=lambda pair: (pair[0][0], pair[0][1], pair[1]))
    return scored[0][1]
