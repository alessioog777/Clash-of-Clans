"""Pure-stdlib attack-side chooser for Clash of Clans enemy village snapshots.

Evaluates the four diamond playfield edges (``"nw"``, ``"ne"``, ``"sw"``,
``"se"``) from detected enemy building centers on the 44x44 tile grid:
- ``"nw"`` is ``tx = 0`` (inward ``+x``)
- ``"ne"`` is ``ty = 0`` (inward ``+y``)
- ``"sw"`` is ``ty = 44`` (inward ``-y``)
- ``"se"`` is ``tx = 44`` (inward ``-x``)

Defense air/ground targeting classifications follow the Clash of Clans Fandom
Wiki (verified 2026-12-22):
- Air only: ``air_defense``, ``air_sweeper``
  (https://clashofclans.fandom.com/wiki/Air_Defense/Home_Village,
  https://clashofclans.fandom.com/wiki/Air_Sweeper)
- Ground only: ``cannon``, ``mortar``, ``bomb_tower``
  (https://clashofclans.fandom.com/wiki/Cannon/Home_Village,
  https://clashofclans.fandom.com/wiki/Mortar,
  https://clashofclans.fandom.com/wiki/Bomb_Tower/Home_Village)
- Ground & Air: ``archer_tower``, ``wizard_tower``, ``inferno_tower`` (both
  Single and Multi modes), ``x_bow`` (Ground or Air & Ground mode; conservatively
  counted as both), ``eagle_artillery``, ``clan_castle``, ``hidden_tesla``,
  ``scattershot``, ``monolith``
  (https://clashofclans.fandom.com/wiki/Archer_Tower/Home_Village,
  https://clashofclans.fandom.com/wiki/Wizard_Tower,
  https://clashofclans.fandom.com/wiki/Inferno_Tower/Home_Village,
  https://clashofclans.fandom.com/wiki/X-Bow/Home_Village,
  https://clashofclans.fandom.com/wiki/Eagle_Artillery,
  https://clashofclans.fandom.com/wiki/Clan_Castle,
  https://clashofclans.fandom.com/wiki/Hidden_Tesla/Home_Village,
  https://clashofclans.fandom.com/wiki/Scattershot,
  https://clashofclans.fandom.com/wiki/Monolith)
"""

import json
import math
from collections.abc import Iterable, Mapping
from pathlib import Path

from coctarget.attack_side_models import (
    BOARD_MAX,
    DEFAULT_SIDE_CONFIG,
    DEFENSE_TARGET_TYPES,
    KNOWN_BUILDING_KINDS,
    SIDES,
    STORAGE_KINDS,
    ArmyType,
    EnemyBuilding,
    GoalType,
    Side,
    SideConfig,
    SideDecision,
)

__all__ = [
    "BOARD_MAX",
    "DEFAULT_SIDE_CONFIG",
    "DEFENSE_TARGET_TYPES",
    "KNOWN_BUILDING_KINDS",
    "SIDES",
    "STORAGE_KINDS",
    "ArmyType",
    "EnemyBuilding",
    "GoalType",
    "Side",
    "SideConfig",
    "SideDecision",
    "choose_attack_side",
    "load_buildings_json",
]

_SCORE_ROUND_DIGITS = 9
_CORRIDOR_EPS = 1e-9


def _side_coords(tx: float, ty: float, side: Side) -> tuple[float, float]:
    """Return ``(depth_from_edge, lateral_along_edge)`` for ``(tx, ty)`` relative to ``side``."""
    if side == "nw":
        return tx, ty
    if side == "se":
        return BOARD_MAX - tx, ty
    if side == "ne":
        return ty, tx
    return BOARD_MAX - ty, tx


def _defense_hits_army(kind: str, army_type: ArmyType) -> bool:
    domain = DEFENSE_TARGET_TYPES.get(kind)
    if domain is None:
        return False
    if domain == "ground_and_air":
        return True
    return domain == army_type


def _in_corridor(
    defense: EnemyBuilding,
    target: EnemyBuilding,
    side: Side,
    half_width: float,
    past_target: float,
) -> bool:
    d_def, l_def = _side_coords(defense.tx, defense.ty, side)
    d_tgt, l_tgt = _side_coords(target.tx, target.ty, side)
    return (
        d_def <= d_tgt + past_target + _CORRIDOR_EPS
        and abs(l_def - l_tgt) <= half_width + _CORRIDOR_EPS
    )


def _default_order(default_side: Side) -> tuple[Side, Side, Side, Side]:
    ordered = (default_side, *(s for s in SIDES if s != default_side))
    return (ordered[0], ordered[1], ordered[2], ordered[3])


def _default_decision(
    config: SideConfig,
    reason: str,
    scores: dict[Side, float] | None = None,
    ranked: tuple[Side, Side, Side, Side] | None = None,
) -> SideDecision:
    final_scores = {s: 0.0 for s in SIDES} if scores is None else dict(scores)
    if ranked is None:
        order = _default_order(config.default_side)
    else:
        rest = [s for s in ranked if s != config.default_side]
        order = (config.default_side, rest[0], rest[1], rest[2])
    return SideDecision(
        side=config.default_side,
        order=order,
        scores=final_scores,
        reason=reason,
        used_default=True,
    )


def _score_side(
    side: Side,
    targets: tuple[EnemyBuilding, ...],
    defenses: tuple[EnemyBuilding, ...],
    config: SideConfig,
) -> tuple[float, int]:
    """Compute ``(score, corridor_defense_count)`` for one side."""
    if config.goal == "stars":
        th = targets[0]
        depth, _ = _side_coords(th.tx, th.ty, side)
        closeness = (BOARD_MAX - depth) / BOARD_MAX
        target_score = config.town_hall_weight * closeness
    else:
        weighted_closeness: list[float] = []
        weights: list[float] = []
        for st in targets:
            w = config.storage_weight(st.kind)
            depth, _ = _side_coords(st.tx, st.ty, side)
            weighted_closeness.append(w * ((BOARD_MAX - depth) / BOARD_MAX))
            weights.append(w)
        total_w = math.fsum(weights)
        avg_closeness = math.fsum(weighted_closeness) / total_w if total_w > 0.0 else 0.0
        target_score = config.loot_weight * avg_closeness

    half_width = config.corridor_width * 0.5
    penalties: list[float] = []
    for df in defenses:
        if any(
            _in_corridor(df, tgt, side, half_width, config.corridor_past_target) for tgt in targets
        ):
            penalties.append(config.defense_weight(df.kind))
    penalties.sort()
    penalty_total = math.fsum(penalties)
    return round(target_score - penalty_total, _SCORE_ROUND_DIGITS), len(penalties)


def choose_attack_side(
    buildings: Iterable[EnemyBuilding],
    config: SideConfig | None = None,
) -> SideDecision:
    """Choose the best attack edge (``'sw'``, ``'se'``, ``'nw'``, or ``'ne'``)."""
    cfg = DEFAULT_SIDE_CONFIG if config is None else config
    if not isinstance(cfg, SideConfig):
        raise ValueError(f"config must be a SideConfig or None, got {type(cfg).__name__}")
    if isinstance(buildings, (str, bytes)):
        raise ValueError("buildings must be an iterable of EnemyBuilding, not str/bytes")
    try:
        items = list(buildings)
    except TypeError as exc:
        raise ValueError("buildings must be an iterable of EnemyBuilding") from exc

    for idx, b in enumerate(items):
        if not isinstance(b, EnemyBuilding):
            raise ValueError(f"buildings[{idx}] must be an EnemyBuilding, got {type(b).__name__}")

    if not items:
        return _default_decision(
            cfg, f"No buildings provided; using default side {cfg.default_side}."
        )

    # Canonical sort guarantees identical float arithmetic regardless of input ordering.
    confident = sorted(
        (b for b in items if b.confidence >= cfg.min_confidence),
        key=lambda b: (b.kind, b.tx, b.ty, b.confidence),
    )

    town_halls = tuple(b for b in confident if b.kind == "town_hall")
    if len(town_halls) > 1:
        return _default_decision(
            cfg,
            f"Multiple confident town halls detected ({len(town_halls)}); "
            f"falling back to default side {cfg.default_side}.",
        )

    if cfg.goal == "stars":
        if not town_halls:
            return _default_decision(
                cfg,
                f"No confident town hall detected; using default side {cfg.default_side}.",
            )
        targets = town_halls
    else:
        storages = tuple(
            b for b in confident if b.kind in STORAGE_KINDS and cfg.storage_weight(b.kind) > 0.0
        )
        if not storages:
            return _default_decision(
                cfg,
                f"No confident storages with positive weight detected; "
                f"using default side {cfg.default_side}.",
            )
        targets = storages

    defenses = tuple(b for b in confident if _defense_hits_army(b.kind, cfg.army_type))

    scores: dict[Side, float] = {}
    corridor_counts: dict[Side, int] = {}
    for side in SIDES:
        sc, cnt = _score_side(side, targets, defenses, cfg)
        scores[side] = sc
        corridor_counts[side] = cnt

    ranked_list = sorted(
        SIDES,
        key=lambda s: (-scores[s], 0 if s == cfg.default_side else 1, SIDES.index(s)),
    )
    ranked: tuple[Side, Side, Side, Side] = (
        ranked_list[0],
        ranked_list[1],
        ranked_list[2],
        ranked_list[3],
    )
    best = ranked[0]
    second = ranked[1]
    margin_over_default = round(scores[best] - scores[cfg.default_side], _SCORE_ROUND_DIGITS)

    if best != cfg.default_side and margin_over_default < cfg.min_margin:
        return _default_decision(
            cfg,
            f"Best side {best} leads default {cfg.default_side} by {margin_over_default:.2f} "
            f"(< min_margin {cfg.min_margin:.2f}); keeping default side {cfg.default_side}.",
            scores=scores,
            ranked=ranked,
        )

    if best == cfg.default_side and scores[best] == scores[second]:
        return _default_decision(
            cfg,
            f"Top sides tied at {scores[best]:.2f}; keeping default side {cfg.default_side}.",
            scores=scores,
            ranked=ranked,
        )

    goal_label = "town hall" if cfg.goal == "stars" else f"{len(targets)} storage(s)"
    reason = (
        f"Selected {best} for {cfg.army_type}/{cfg.goal} (score {scores[best]:.2f}, "
        f"closest safe approach to {goal_label} with {corridor_counts[best]} corridor threat(s))."
    )
    return SideDecision(
        side=best,
        order=ranked,
        scores=scores,
        reason=reason,
        used_default=False,
    )


def load_buildings_json(path: str | Path) -> tuple[EnemyBuilding, ...]:
    """Load enemy building entries from a JSON file (list or ``{'buildings': [...]}``)."""
    file_path = Path(path)
    if not file_path.is_file():
        raise FileNotFoundError(f"Building JSON file not found: {path}")
    raw = json.loads(file_path.read_text(encoding="utf-8"))
    if isinstance(raw, Mapping):
        entries = raw.get("buildings")
        if not isinstance(entries, list):
            raise ValueError(f"{file_path.name}: 'buildings' must be a JSON list")
    elif isinstance(raw, list):
        entries = raw
    else:
        raise ValueError(f"{file_path.name}: top-level JSON must be a list or object")

    result: list[EnemyBuilding] = []
    for idx, entry in enumerate(entries):
        if not isinstance(entry, Mapping):
            raise ValueError(f"{file_path.name}: buildings[{idx}] must be a JSON object")
        for req in ("kind", "tx", "ty"):
            if req not in entry:
                raise ValueError(f"{file_path.name}: buildings[{idx}] missing required key {req!r}")
        result.append(
            EnemyBuilding(
                kind=entry["kind"],
                tx=entry["tx"],
                ty=entry["ty"],
                confidence=entry.get("confidence", 1.0),
            )
        )
    return tuple(result)
