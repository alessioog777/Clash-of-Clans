"""Builder Base (Nachtwelt) upgrade priority engine and advisor using PR 39 cocdata."""

from dataclasses import dataclass
from typing import Any, Literal

from cocdata import BuilderBaseData, display_name, load_builder_base_data
from cocplan._account_validation import validate_builder_base_profile
from cocplan.account import (
    BB_RESOURCES,
    AccountProfile,
    AccountValidationError,
    BuilderBaseProfile,
)

BuilderBasePriority = Literal["offense_first", "defense_first"]
VALID_BB_PRIORITIES: frozenset[str] = frozenset({"offense_first", "defense_first"})

_OFFENSE_TIERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    (
        "otto_bob",
        ("bob_control",),
    ),
    (
        "core_offense",
        (
            "army_camp",
            "reinforcement_camp",
            "star_laboratory",
            "builder_barracks",
            "healing_hut",
            "battle_machine_altar",
            "battle_copter_altar",
        ),
    ),
    (
        "heroes",
        ("battle_machine", "battle_copter"),
    ),
    (
        "utility_resources",
        (
            "clock_tower",
            "gem_mine",
            "gold_storage",
            "elixir_storage",
            "gold_mine",
            "elixir_collector",
        ),
    ),
    (
        "key_defenses",
        (
            "x_bow",
            "mega_tesla",
            "lava_launcher",
            "roaster",
            "giant_cannon",
            "multi_mortar",
            "crusher",
            "air_bombs",
            "ottos_outpost",
        ),
    ),
    (
        "other_defenses",
        (
            "guard_post",
            "hidden_tesla",
            "firecrackers",
            "double_cannon",
            "archer_tower",
            "cannon",
        ),
    ),
    (
        "traps",
        ("mega_mine", "mine", "push_trap", "spring_trap"),
    ),
)

_DEFENSE_FIRST_ORDER: tuple[str, ...] = (
    "otto_bob",
    "key_defenses",
    "other_defenses",
    "core_offense",
    "heroes",
    "utility_resources",
    "traps",
)

_BB_STORAGE_BY_RESOURCE: dict[str, str] = {
    "builder_gold": "gold_storage",
    "builder_elixir": "elixir_storage",
}

_BB_REASON_DE: dict[str, str] = {
    "new_building": "Neues Builder-Base-Gebäude/Falle — Pflicht für die nächste Builder Hall",
    "otto_bob": "O.T.T.O.-Hütte / B.O.B Control — schaltet den 6. Heimatdorf-Bauarbeiter frei",
    "core_offense": "Builder-Base-Offensive (Truppen-, Labor- oder Lagerkapazität)",
    "heroes": "Builder-Base-Held (starker Angriff und Fortschritt für B.O.B Control)",
    "storage_bottleneck": "Lager-Engpass in der Builder Base: Kapazität für nächstes Upgrade nötig",
    "utility_resources": "Clock Tower, Gem Mine sowie Ressourcen-Lager und Sammler",
    "key_defenses": "Schlüssel-Verteidigung der Builder Base",
    "other_defenses": "Standard-Verteidigung der Builder Base",
    "traps": "Builder-Base-Falle",
    "wall": "Mauer-Fallback: kein reguläres Builder-Base-Upgrade bezahlbar",
    "builder_hall": "Alle regulären Builder-Base-Gebäude, Fallen, Helden und Mauern sind max",
}

_RawBBItem = tuple[str, Literal["building", "trap", "hero"], int, int, int, str, int, bool]


@dataclass(frozen=True, slots=True)
class BuilderBaseConfig:
    """Configurable priority policy for the Builder Base advisor."""

    priority: BuilderBasePriority = "offense_first"
    promote_storage_bottlenecks: bool = True
    prioritize_otto_and_bob: bool = True
    max_concurrent_hero_upgrades: int = 1

    def __post_init__(self) -> None:
        if self.priority not in VALID_BB_PRIORITIES:
            raise ValueError(
                f"BuilderBaseConfig.priority must be one of {sorted(VALID_BB_PRIORITIES)}, "
                f"got {self.priority!r}"
            )
        if type(self.promote_storage_bottlenecks) is not bool:
            raise ValueError("BuilderBaseConfig.promote_storage_bottlenecks must be a bool")
        if type(self.prioritize_otto_and_bob) is not bool:
            raise ValueError("BuilderBaseConfig.prioritize_otto_and_bob must be a bool")
        if type(self.max_concurrent_hero_upgrades) is not int or (
            self.max_concurrent_hero_upgrades < 1
        ):
            raise ValueError(
                f"BuilderBaseConfig.max_concurrent_hero_upgrades must be an int >= 1, "
                f"got {self.max_concurrent_hero_upgrades!r}"
            )

    def ordered_tiers(self) -> tuple[tuple[str, tuple[str, ...]], ...]:
        tier_map = dict(_OFFENSE_TIERS)
        if self.priority == "offense_first":
            tiers = list(_OFFENSE_TIERS)
        else:
            tiers = [(name, tier_map[name]) for name in _DEFENSE_FIRST_ORDER]
        if not self.prioritize_otto_and_bob:
            tiers = [(n, m) for n, m in tiers if n != "otto_bob"] + [
                ("otto_bob", tier_map["otto_bob"])
            ]
        return tuple(tiers)


DEFAULT_BUILDER_BASE_CONFIG = BuilderBaseConfig()


@dataclass(frozen=True, slots=True)
class OttoStatus:
    """Status of O.T.T.O's Outpost (2nd BB builder) and B.O.B Control (6th HV builder)."""

    second_builder_unlocked: bool
    ottos_outpost_level: int
    bob_control_level: int
    sixth_home_builder_unlocked: bool
    summary_de: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "second_builder_unlocked": self.second_builder_unlocked,
            "ottos_outpost_level": self.ottos_outpost_level,
            "bob_control_level": self.bob_control_level,
            "sixth_home_builder_unlocked": self.sixth_home_builder_unlocked,
            "summary_de": self.summary_de,
        }


@dataclass(frozen=True, slots=True)
class BuilderBaseUpgrade:
    """One recommended Builder Base upgrade with English display name and German reason."""

    entity_id: str
    display_name: str
    entity_kind: Literal["building", "trap", "hero", "wall", "builder_hall"]
    from_level: int
    to_level: int
    cost: int
    resource: str
    build_time_seconds: int
    priority_tier: str
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "entity_id": self.entity_id,
            "display_name": self.display_name,
            "entity_kind": self.entity_kind,
            "from_level": self.from_level,
            "to_level": self.to_level,
            "cost": self.cost,
            "resource": self.resource,
            "build_time_seconds": self.build_time_seconds,
            "priority_tier": self.priority_tier,
            "reason": self.reason,
        }


@dataclass(frozen=True, slots=True)
class BuilderBaseAdvice:
    """Deterministic Builder Base upgrade plan and O.T.T.O./B.O.B. progress summary."""

    builder_hall_level: int
    priority: BuilderBasePriority
    free_builders: int
    total_builders: int
    otto_status: OttoStatus
    upgrades: tuple[BuilderBaseUpgrade, ...]
    notes: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "builder_hall_level": self.builder_hall_level,
            "priority": self.priority,
            "free_builders": self.free_builders,
            "total_builders": self.total_builders,
            "otto_status": self.otto_status.to_dict(),
            "upgrades": [u.to_dict() for u in self.upgrades],
            "notes": list(self.notes),
        }


def _evaluate_otto_status(bb_profile: BuilderBaseProfile) -> OttoStatus:
    bh = bb_profile.builder_hall_level
    outpost_lvls = bb_profile.buildings.get("ottos_outpost", ())
    outpost_lvl = max(outpost_lvls) if outpost_lvls else 0
    bob_lvls = bb_profile.buildings.get("bob_control", ())
    bob_lvl = max(bob_lvls) if bob_lvls else 0
    second_unlocked = bh >= 6 and (outpost_lvl >= 1 or bb_profile.builders.total >= 2)
    sixth_unlocked = bob_lvl >= 5

    if bh < 6:
        summary = (
            f"Builder Hall {bh}: 1 Bauarbeiter aktiv. Ab Builder Hall 6 schaltet "
            f"O.T.T.O's Outpost den 2. Builder-Base-Bauarbeiter frei."
        )
    elif not second_unlocked:
        summary = (
            f"Builder Hall {bh}: O.T.T.O's Outpost noch nicht gebaut — sofort bauen, "
            f"um den 2. Builder-Base-Bauarbeiter freizuschalten."
        )
    elif bh < 9:
        summary = (
            f"O.T.T.O's Outpost Level {outpost_lvl} aktiv (2 Bauarbeiter). "
            f"Ab Builder Hall 9 schaltet B.O.B Control (O.T.T.O.-Hütte) den "
            f"6. Bauarbeiter fürs Heimatdorf frei."
        )
    elif not sixth_unlocked:
        summary = (
            f"O.T.T.O's Outpost Level {outpost_lvl} aktiv (2 Bauarbeiter); "
            f"B.O.B Control (O.T.T.O.-Hütte) auf Level {bob_lvl}/5 für den "
            f"6. Heimatdorf-Bauarbeiter."
        )
    else:
        summary = (
            f"O.T.T.O's Outpost Level {outpost_lvl} aktiv (2 Bauarbeiter) und "
            f"B.O.B Control Level 5/5 abgeschlossen (6. Heimatdorf-Bauarbeiter freigeschaltet)."
        )

    return OttoStatus(
        second_builder_unlocked=second_unlocked,
        ottos_outpost_level=outpost_lvl,
        bob_control_level=bob_lvl,
        sixth_home_builder_unlocked=sixth_unlocked,
        summary_de=summary,
    )


def _tier_rank(
    entity_id: str,
    is_new: bool,
    bottlenecks: frozenset[str],
    tiers: tuple[tuple[str, tuple[str, ...]], ...],
    promote_bottlenecks: bool,
) -> tuple[int, int, str]:
    if is_new:
        # Building O.T.T.O's Outpost (2nd builder) or B.O.B Control comes first among new builds
        pos = 0 if entity_id in ("ottos_outpost", "bob_control") else 1
        return (-1, pos, "new_building")
    if promote_bottlenecks and entity_id in bottlenecks:
        return (1, 900, "storage_bottleneck")
    for idx, (tier_name, members) in enumerate(tiers):
        if entity_id in members:
            return (idx, members.index(entity_id), tier_name)
    return (len(tiers), 0, "other_defenses")


def _collect_bb_candidates(
    bb_profile: BuilderBaseProfile,
    cfg: BuilderBaseConfig,
    bb: BuilderBaseData,
) -> tuple[list[tuple[tuple[int, int, int, int, int, str], BuilderBaseUpgrade]], bool]:
    bh = bb_profile.builder_hall_level
    limits = bb.builder_hall_limits[bh]
    raw_items: list[_RawBBItem] = []

    for bid, lim in sorted(limits.buildings.items()):
        if bid in ("builder_hall", "wall") or lim.max_count == 0:
            continue
        bdef = bb.buildings[bid]
        placed = list(bb_profile.buildings.get(bid, ()))
        for _ in range(lim.max_count - len(placed)):
            l1 = bdef.levels[0]
            raw_items.append(
                (bid, "building", 0, l1.level, l1.cost, l1.resource, l1.build_time_seconds, True)
            )
        for cur in placed:
            if cur < lim.max_level:
                nxt = bdef.get_level(cur + 1)
                raw_items.append(
                    (
                        bid,
                        "building",
                        cur,
                        cur + 1,
                        nxt.cost,
                        nxt.resource,
                        nxt.build_time_seconds,
                        False,
                    )
                )

    for tid, lim in sorted(limits.traps.items()):
        if lim.max_count == 0:
            continue
        tdef = bb.traps[tid]
        placed = list(bb_profile.traps.get(tid, ()))
        for _ in range(lim.max_count - len(placed)):
            l1 = tdef.levels[0]
            raw_items.append(
                (tid, "trap", 0, l1.level, l1.cost, l1.resource, l1.build_time_seconds, True)
            )
        for cur in placed:
            if cur < lim.max_level:
                nxt = tdef.get_level(cur + 1)
                raw_items.append(
                    (
                        tid,
                        "trap",
                        cur,
                        cur + 1,
                        nxt.cost,
                        nxt.resource,
                        nxt.build_time_seconds,
                        False,
                    )
                )

    any_hero_remaining = False
    for hid, lim in sorted(limits.heroes.items()):
        if lim.max_count == 0:
            continue
        hdef = bb.heroes[hid]
        hstate = bb_profile.heroes.get(hid)
        if hstate is None:
            any_hero_remaining = True
            first = hdef.levels[0]
            raw_items.append(
                (
                    hid,
                    "hero",
                    0,
                    first.level,
                    first.cost,
                    first.resource,
                    first.upgrade_time_seconds,
                    True,
                )
            )
            continue
        if hstate.level < lim.max_level:
            any_hero_remaining = True
            if hstate.status == "ready":
                nxt = hdef.get_level(hstate.level + 1)
                raw_items.append(
                    (
                        hid,
                        "hero",
                        hstate.level,
                        hstate.level + 1,
                        nxt.cost,
                        nxt.resource,
                        nxt.upgrade_time_seconds,
                        False,
                    )
                )

    bottlenecks: set[str] = set()
    for _eid, _kind, _fr, _to, cost, res, _dur, _is_new in raw_items:
        st = bb_profile.storages.get(res)
        if st is not None and cost > st.capacity and res in _BB_STORAGE_BY_RESOURCE:
            bottlenecks.add(_BB_STORAGE_BY_RESOURCE[res])

    tiers = cfg.ordered_tiers()
    frozen_bn = frozenset(bottlenecks)
    ranked: list[tuple[tuple[int, int, int, int, int, str], BuilderBaseUpgrade]] = []
    for eid, kind, fr, to, cost, res, dur, is_new in raw_items:
        t_idx, p_idx, t_name = _tier_rank(
            eid, is_new, frozen_bn, tiers, cfg.promote_storage_bottlenecks
        )
        reason = _BB_REASON_DE.get(t_name, "Priorisiertes Builder-Base-Upgrade")
        if eid == "ottos_outpost" and is_new:
            reason = "Schaltet den 2. Builder-Base-Bauarbeiter (O.T.T.O.) frei"
        item = BuilderBaseUpgrade(
            entity_id=eid,
            display_name=display_name(eid),
            entity_kind=kind,
            from_level=fr,
            to_level=to,
            cost=cost,
            resource=res,
            build_time_seconds=dur,
            priority_tier=t_name,
            reason=reason,
        )
        ranked.append(((t_idx, p_idx, fr, cost, dur, eid), item))

    ranked.sort(key=lambda pair: pair[0])
    return ranked, bool(raw_items) or any_hero_remaining


def _has_upgradeable_bb_walls(bb_profile: BuilderBaseProfile, bb: BuilderBaseData) -> bool:
    wall_lim = bb.builder_hall_limits[bb_profile.builder_hall_level].buildings.get("wall")
    if wall_lim is None or wall_lim.max_count == 0:
        return False
    if sum(bb_profile.walls.values()) < wall_lim.max_count:
        return True
    return any(lvl < wall_lim.max_level for lvl in bb_profile.walls)


def _cheapest_bb_wall(
    bb_profile: BuilderBaseProfile,
    available: dict[str, int],
    bb: BuilderBaseData,
) -> BuilderBaseUpgrade | None:
    wall_lim = bb.builder_hall_limits[bb_profile.builder_hall_level].buildings.get("wall")
    if wall_lim is None or wall_lim.max_count == 0:
        return None
    wdef = bb.buildings["wall"]
    levels = sorted(
        lvl for lvl, cnt in bb_profile.walls.items() if cnt > 0 and lvl < wall_lim.max_level
    )
    for lvl in levels:
        nxt = wdef.get_level(lvl + 1)
        if available.get(nxt.resource, 0) >= nxt.cost:
            return BuilderBaseUpgrade(
                entity_id="wall",
                display_name=display_name("wall"),
                entity_kind="wall",
                from_level=lvl,
                to_level=lvl + 1,
                cost=nxt.cost,
                resource=nxt.resource,
                build_time_seconds=0,
                priority_tier="wall",
                reason=_BB_REASON_DE["wall"],
            )
    return None


def advise_builder_base(
    profile: AccountProfile | BuilderBaseProfile,
    *,
    priority: BuilderBasePriority | None = None,
    max_upgrades: int | None = None,
    config: BuilderBaseConfig | None = None,
    builder_base_data: BuilderBaseData | None = None,
) -> BuilderBaseAdvice:
    """Recommend Builder Base upgrades respecting builders, priority mode, and O.T.T.O./B.O.B."""
    if isinstance(profile, AccountProfile):
        if profile.builder_base is None:
            raise ValueError("AccountProfile.builder_base is None; no Builder Base data present")
        bb_profile = profile.builder_base
    elif isinstance(profile, BuilderBaseProfile):
        bb_profile = profile
    else:
        raise ValueError(
            f"profile must be AccountProfile or BuilderBaseProfile, got {type(profile).__name__}"
        )

    if max_upgrades is not None and (type(max_upgrades) is not int or max_upgrades < 0):
        raise ValueError(f"max_upgrades must be an int >= 0 or None, got {max_upgrades!r}")

    cfg = DEFAULT_BUILDER_BASE_CONFIG if config is None else config
    if priority is not None:
        cfg = BuilderBaseConfig(
            priority=priority,
            promote_storage_bottlenecks=cfg.promote_storage_bottlenecks,
            prioritize_otto_and_bob=cfg.prioritize_otto_and_bob,
            max_concurrent_hero_upgrades=cfg.max_concurrent_hero_upgrades,
        )

    bb = load_builder_base_data() if builder_base_data is None else builder_base_data
    errors = validate_builder_base_profile(bb_profile, bb)
    if errors:
        raise AccountValidationError(errors)

    otto = _evaluate_otto_status(bb_profile)
    ranked_pairs, regular_work_remains = _collect_bb_candidates(bb_profile, cfg, bb)
    ranked = [item for _, item in ranked_pairs]

    notes: list[str] = []
    upgrading_heroes = tuple(
        sorted(hid for hid, h in bb_profile.heroes.items() if h.status == "upgrading")
    )
    if upgrading_heroes:
        hero_names = ", ".join(display_name(h) for h in upgrading_heroes)
        notes.append(
            f"Builder-Base-Helden-Regel: {hero_names} ist bereits im Ausbau "
            f"(max. {cfg.max_concurrent_hero_upgrades} Held gleichzeitig)."
        )

    remaining_res = {res: bb_profile.storages[res].amount for res in BB_RESOURCES}
    slots = (
        bb_profile.builders.free
        if max_upgrades is None
        else min(max_upgrades, bb_profile.builders.free)
    )
    selected: list[BuilderBaseUpgrade] = []
    heroes_in_upgrade = len(upgrading_heroes)

    if bb_profile.builders.free == 0:
        notes.append(
            f"Kein freier Builder-Base-Bauarbeiter "
            f"({bb_profile.builders.free}/{bb_profile.builders.total} frei)."
        )
    else:
        for cand in ranked:
            if cand.entity_kind == "hero" and heroes_in_upgrade >= cfg.max_concurrent_hero_upgrades:
                continue
            if slots > 0 and remaining_res.get(cand.resource, 0) >= cand.cost:
                selected.append(cand)
                remaining_res[cand.resource] -= cand.cost
                slots -= 1
                if cand.entity_kind == "hero":
                    heroes_in_upgrade += 1

        walls_remaining = _has_upgradeable_bb_walls(bb_profile, bb)
        if not regular_work_remains and not walls_remaining:
            bh_next = bb_profile.builder_hall_level + 1
            bh_def = bb.buildings["builder_hall"]
            if bh_next in bb.builder_hall_limits and any(
                lv.level == bh_next for lv in bh_def.levels
            ):
                bh_lvl = bh_def.get_level(bh_next)
                if slots > 0 and remaining_res.get(bh_lvl.resource, 0) >= bh_lvl.cost:
                    selected.append(
                        BuilderBaseUpgrade(
                            entity_id="builder_hall",
                            display_name=display_name("builder_hall"),
                            entity_kind="builder_hall",
                            from_level=bb_profile.builder_hall_level,
                            to_level=bh_next,
                            cost=bh_lvl.cost,
                            resource=bh_lvl.resource,
                            build_time_seconds=bh_lvl.build_time_seconds,
                            priority_tier="builder_hall",
                            reason=_BB_REASON_DE["builder_hall"],
                        )
                    )
        elif not selected and slots > 0:
            wall_pick = _cheapest_bb_wall(bb_profile, remaining_res, bb)
            if wall_pick is not None:
                selected.append(wall_pick)

    return BuilderBaseAdvice(
        builder_hall_level=bb_profile.builder_hall_level,
        priority=cfg.priority,
        free_builders=bb_profile.builders.free,
        total_builders=bb_profile.builders.total,
        otto_status=otto,
        upgrades=tuple(selected),
        notes=tuple(notes),
    )
