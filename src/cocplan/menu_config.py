"""Configuration and TH12-TH17 meta priority rules for the builder-menu engine.

Priority order synthesized from current 2025/2026 Clash of Clans upgrade guides:
- Clash Ninja Upgrade Tracker & TH Guides: https://www.clash.ninja/upgrade-tracker
- CallMeTee's Strategic Rush Bible:
  https://docs.google.com/document/d/1zP792qWKVN14hVX_RW4Mui65yRTqqtHaEaj_jwUY-us/edit
- Clash Guides with Dusk: https://clashguideswithdusk.net/
- Judo Sloth TH12-TH17 Upgrade Priority Guides (offense-first & parallel hero/ore progression)

Core philosophy ("always upgrade what matters most, Town Hall last"):
1. New buildings ("Neu") first: cheap/free and strictly required to unlock the next Town Hall.
2. Core offense: Laboratory, Clan Castle, Army Camps, Hero Hall, Blacksmith, Pet House.
   These raise army/hero/equipment caps directly and give the highest farming + war return.
3. Heroes: Keep heroes leveling continuously (while keeping at least one hero awake for
   attacks when ``keep_one_hero_for_attacks`` is enabled).
4. Storage bottlenecks: Promoted dynamically whenever a resource's storage cap is too small
   for a valid pending upgrade in the menu.
5. Secondary offense buildings: Spell factories, Siege Workshop, Barracks, Squad Barracks.
6. Resource buildings: Non-bottlenecked storages, drills, collectors, mines.
7. Key defenses: High-impact TH12-TH17 defenses (Monolith, Eagle, Scattershot, Spell Tower,
   Inferno, merged TH16-TH17 towers, X-Bow, Air Defense, weaponized Builder Huts).
8. Other defenses: Point and legacy splash defenses (Wizard Tower, Sweeper, Tesla, Bomb
   Tower, Archer Tower, Cannon, Mortar, Crafting Station).
9. Traps last: Lowest defensive ROI per builder-day compared to major towers.
10. Walls are never chosen here (separate resource sink; reported via ``wall_budget``).
11. Town Hall last, gated behind five explicit safety checks.
"""

from dataclasses import dataclass

from cocplan.menu_models import TRACKED_RESOURCES

# Ordered priority tiers for known non-new, non-wall, non-Town-Hall entities.
# Dynamic tiers inserted by the engine:
# - ``new_building`` always ranks before all tiers below.
# - ``storage_bottleneck`` ranks between ``heroes`` and ``offense_buildings``
#   whenever a resource's storage capacity blocks a pending upgrade in the menu.
# - ``other_buildings`` is the fallback tier between ``other_defenses`` and ``traps``.
# - ``town_hall`` always ranks last and requires all five hard gates to pass.
DEFAULT_MENU_PRIORITY_TIERS: tuple[tuple[str, tuple[str, ...]], ...] = (
    # Core army & hero-cap bottlenecks across TH12-TH17.
    (
        "core_offense",
        (
            "laboratory",
            "clan_castle",
            "army_camp",
            "hero_hall",
            "blacksmith",
            "pet_house",
        ),
    ),
    # Heroes stay busy in parallel; Grand Warden / Queen / Royal Champion lead the meta.
    (
        "heroes",
        (
            "grand_warden",
            "archer_queen",
            "royal_champion",
            "barbarian_king",
            "minion_prince",
            "dragon_duke",
        ),
    ),
    # Troop, spell, and siege unlockers.
    (
        "offense_buildings",
        (
            "spell_factory",
            "dark_spell_factory",
            "workshop",
            "barracks",
            "dark_barracks",
            "squad_barracks",
        ),
    ),
    # Storages (when not bottlenecked) and passive loot generators.
    (
        "resource_buildings",
        (
            "dark_elixir_storage",
            "elixir_storage",
            "gold_storage",
            "dark_elixir_drill",
            "elixir_collector",
            "gold_mine",
        ),
    ),
    # Signature high-impact defenses from TH12 through TH19.
    (
        "key_defenses",
        (
            "monolith",
            "eagle_artillery",
            "scattershot",
            "spell_tower",
            "inferno_tower",
            "multi_archer_tower",
            "ricochet_cannon",
            "multi_gear_tower",
            "firespitter",
            "revenge_tower",
            "super_wizard_tower",
            "firecracker_tower",
            "spiky_tower",
            "x_bow",
            "air_defense",
            "builder_hut",
        ),
    ),
    # Standard point and splash defenses.
    (
        "other_defenses",
        (
            "wizard_tower",
            "air_sweeper",
            "hidden_tesla",
            "bomb_tower",
            "archer_tower",
            "cannon",
            "mortar",
            "crafting_station",
        ),
    ),
    # Traps have lower impact per builder-day and are finished after defenses.
    (
        "traps",
        (
            "tornado_trap",
            "seeking_air_mine",
            "giga_bomb",
            "giant_bomb",
            "air_bomb",
            "skeleton_trap",
            "spring_trap",
            "bomb",
        ),
    ),
)

# Optional utility / cosmetic-like structures that do not block a Town Hall upgrade
# once all real buildings, heroes, and traps are finished.
DEFAULT_DECO_ONLY_IDS: frozenset[str] = frozenset({"helper_hut", "guardian_shrine", "bobs_hut"})

DEFAULT_STORAGE_ID_BY_RESOURCE: tuple[tuple[str, str], ...] = (
    ("gold", "gold_storage"),
    ("elixir", "elixir_storage"),
    ("dark_elixir", "dark_elixir_storage"),
)


@dataclass(frozen=True, slots=True)
class MenuDecisionConfig:
    """Configurable policy for the live builder-menu upgrade decision engine.

    Attributes:
        allow_town_hall_upgrade: Master safety switch for Town Hall upgrades
            (off by default so the bot never upgrades the TH unexpectedly).
        town_hall_max_price: Hard user-set price ceiling for a Town Hall upgrade;
            must be set when ``allow_town_hall_upgrade`` is enabled.
        keep_one_hero_for_attacks: Prevent starting a hero upgrade if it would
            leave zero unlocked heroes awake for attacks.
        promote_storage_bottlenecks: Promote a resource's storage above
            ``offense_buildings`` whenever its capacity is smaller than a valid
            pending upgrade in the menu for that resource.
        resource_reserves: Minimum loot amount to retain per resource after a
            paid upgrade (also subtracted from ``wall_budget``).
        known_event_discounts: Extra discount multipliers in ``(0, 1]`` accepted
            in addition to normal price (``1.0``) and ``snapshot.event_discount``.
        price_rounding_tolerance: Relative rounding tolerance (default 0.5 %)
            for Clash of Clans discounted price rounding.
        deco_only_ids: Entity IDs treated as optional/deco-only (they do not
            block Town Hall upgrades).
        priority_tiers: Ordered ``(tier_name, entity_ids)`` mapping defining
            relative upgrade priority.
    """

    allow_town_hall_upgrade: bool = False
    town_hall_max_price: int | None = None
    keep_one_hero_for_attacks: bool = True
    promote_storage_bottlenecks: bool = True
    resource_reserves: tuple[tuple[str, int], ...] = (
        ("gold", 0),
        ("elixir", 0),
        ("dark_elixir", 0),
    )
    known_event_discounts: tuple[float, ...] = ()
    price_rounding_tolerance: float = 0.005
    deco_only_ids: frozenset[str] = DEFAULT_DECO_ONLY_IDS
    priority_tiers: tuple[tuple[str, tuple[str, ...]], ...] = DEFAULT_MENU_PRIORITY_TIERS

    def __post_init__(self) -> None:
        if type(self.allow_town_hall_upgrade) is not bool:
            raise ValueError(
                f"MenuDecisionConfig.allow_town_hall_upgrade must be a bool, "
                f"got {self.allow_town_hall_upgrade!r}"
            )
        if self.town_hall_max_price is not None and (
            type(self.town_hall_max_price) is not int or self.town_hall_max_price < 0
        ):
            raise ValueError(
                f"MenuDecisionConfig.town_hall_max_price must be a non-negative int or None, "
                f"got {self.town_hall_max_price!r}"
            )
        if type(self.keep_one_hero_for_attacks) is not bool:
            raise ValueError("MenuDecisionConfig.keep_one_hero_for_attacks must be a bool")
        if type(self.promote_storage_bottlenecks) is not bool:
            raise ValueError("MenuDecisionConfig.promote_storage_bottlenecks must be a bool")
        seen_res: set[str] = set()
        for res, amount in self.resource_reserves:
            if res not in TRACKED_RESOURCES:
                raise ValueError(
                    f"MenuDecisionConfig.resource_reserves has invalid resource {res!r}"
                )
            if res in seen_res:
                raise ValueError(
                    f"MenuDecisionConfig.resource_reserves has duplicate resource {res!r}"
                )
            if type(amount) is not int or amount < 0:
                raise ValueError(
                    f"MenuDecisionConfig.resource_reserves[{res!r}] must be a non-negative int, "
                    f"got {amount!r}"
                )
            seen_res.add(res)
        for mult in self.known_event_discounts:
            if type(mult) not in (int, float) or not (0.0 < float(mult) <= 1.0):
                raise ValueError(
                    f"MenuDecisionConfig.known_event_discounts entries must be in (0.0, 1.0], "
                    f"got {mult!r}"
                )
        if type(self.price_rounding_tolerance) not in (int, float) or not (
            0.0 <= float(self.price_rounding_tolerance) <= 0.05
        ):
            raise ValueError(
                f"MenuDecisionConfig.price_rounding_tolerance must be in [0.0, 0.05], "
                f"got {self.price_rounding_tolerance!r}"
            )
        if not self.priority_tiers:
            raise ValueError("MenuDecisionConfig.priority_tiers must not be empty")
        seen_tiers: set[str] = set()
        seen_ids: set[str] = set()
        for tier_name, members in self.priority_tiers:
            if not isinstance(tier_name, str) or not tier_name:
                raise ValueError("MenuDecisionConfig.priority_tiers tier name must be non-empty")
            if tier_name in seen_tiers:
                raise ValueError(
                    f"MenuDecisionConfig.priority_tiers has duplicate tier {tier_name!r}"
                )
            seen_tiers.add(tier_name)
            if not members:
                raise ValueError(
                    f"MenuDecisionConfig.priority_tiers[{tier_name!r}] must not be empty"
                )
            for entity_id in members:
                if entity_id in seen_ids:
                    raise ValueError(
                        f"MenuDecisionConfig.priority_tiers has duplicate entity {entity_id!r}"
                    )
                seen_ids.add(entity_id)

    def reserve_for(self, resource: str) -> int:
        """Return configured reserve amount for ``resource`` (0 if omitted)."""
        for res, amount in self.resource_reserves:
            if res == resource:
                return amount
        return 0

    def tier_rank(self, entity_id: str) -> tuple[int, int, str]:
        """Return ``(tier_index, position_in_tier, tier_name)`` for an entity ID."""
        for idx, (tier_name, members) in enumerate(self.priority_tiers):
            if entity_id in members:
                return (idx, members.index(entity_id), tier_name)
        # Fallback for known buildings not listed explicitly: right before traps if present.
        for idx, (tier_name, _) in enumerate(self.priority_tiers):
            if tier_name == "traps":
                return (idx, -1, "other_buildings")
        return (len(self.priority_tiers), 0, "other_buildings")


DEFAULT_MENU_DECISION_CONFIG = MenuDecisionConfig()
