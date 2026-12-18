"""Data models and priority configuration for the Builder Base advisor."""

from dataclasses import dataclass
from typing import Any, Literal

BuilderBasePriority = Literal["offense_first", "defense_first"]
VALID_BB_PRIORITIES: frozenset[str] = frozenset({"offense_first", "defense_first"})

OFFENSE_TIERS: tuple[tuple[str, tuple[str, ...]], ...] = (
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

DEFENSE_FIRST_ORDER: tuple[str, ...] = (
    "otto_bob",
    "key_defenses",
    "other_defenses",
    "core_offense",
    "heroes",
    "utility_resources",
    "traps",
)

BB_STORAGE_BY_RESOURCE: dict[str, str] = {
    "builder_gold": "gold_storage",
    "builder_elixir": "elixir_storage",
}

BB_REASON_DE: dict[str, str] = {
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
        tier_map = dict(OFFENSE_TIERS)
        if self.priority == "offense_first":
            tiers = list(OFFENSE_TIERS)
        else:
            tiers = [(name, tier_map[name]) for name in DEFENSE_FIRST_ORDER]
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
