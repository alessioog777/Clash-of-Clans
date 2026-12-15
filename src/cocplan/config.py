"""Configuration objects defining upgrade planner priorities and rules."""

from dataclasses import dataclass

from cocdata import ResourceType

# Default coarse priority ordering:
# offense -> resource -> defense -> storage -> town_hall -> wall.
# When ``max_before_town_hall=False``, Town Hall uses its position in
# ``priority_groups`` (by default after regular building groups and before
# walls; if omitted from custom ``priority_groups``, it ranks last).
DEFAULT_PRIORITY_GROUPS: tuple[tuple[str, tuple[str, ...]], ...] = (
    ("offense", ("army_camp", "barracks", "laboratory", "clan_castle")),
    ("resource", ("gold_mine", "elixir_collector", "dark_elixir_drill")),
    ("defense", ("air_defense", "wizard_tower", "mortar", "archer_tower", "cannon")),
    ("storage", ("gold_storage", "elixir_storage", "dark_elixir_storage")),
    ("town_hall", ("town_hall",)),
    ("wall", ("wall",)),
)

DEFAULT_STORAGE_BY_RESOURCE: tuple[tuple[ResourceType, str], ...] = (
    ("gold", "gold_storage"),
    ("elixir", "elixir_storage"),
    ("dark_elixir", "dark_elixir_storage"),
)


VALID_RESOURCES: frozenset[str] = frozenset({"gold", "elixir", "dark_elixir"})


@dataclass(frozen=True, slots=True)
class PlannerConfig:
    """Configurable priority and gating rules for the upgrade planner.

    Priority tiers (from highest to lowest):

    1. ``wall_overflow`` (only when ``wall_overflow_before_last_builder`` is
       enabled, ``free_builders <= last_builder_threshold``, storage fill ratio
       is at least ``wall_overflow_threshold``, and the wall costs ``> 0``).
       This guard protects only the single highest-priority timed upgrade per
       resource from being starved by the instant wall spend.
    2. ``storage_bottleneck`` (ranks above all normal priority groups whenever
       ``storage_bottleneck_enabled`` is ``True`` and a resource's storage
       capacity is smaller than its highest-priority pending target).
    3. Normal ``priority_groups`` in configured order. When
       ``max_before_town_hall`` is ``False``, the Town Hall upgrade uses its
       position in ``priority_groups`` (by default after all non-wall building
       groups and before ``wall``, or last if omitted from custom
       ``priority_groups``).
    """

    max_before_town_hall: bool = True
    require_max_walls_before_town_hall: bool = True
    storage_bottleneck_enabled: bool = True
    wall_overflow_threshold: float = 0.85
    wall_overflow_before_last_builder: bool = True
    last_builder_threshold: int = 1
    priority_groups: tuple[tuple[str, tuple[str, ...]], ...] = DEFAULT_PRIORITY_GROUPS
    storage_by_resource: tuple[tuple[ResourceType, str], ...] = DEFAULT_STORAGE_BY_RESOURCE

    def __post_init__(self) -> None:
        if type(self.wall_overflow_threshold) not in (int, float) or not (
            0.0 <= self.wall_overflow_threshold <= 1.0
        ):
            raise ValueError("wall_overflow_threshold must be between 0.0 and 1.0")
        if type(self.last_builder_threshold) is not int or self.last_builder_threshold < 1:
            raise ValueError("last_builder_threshold must be an integer >= 1")
        if not self.priority_groups:
            raise ValueError("priority_groups must not be empty")
        seen_groups: set[str] = set()
        seen_buildings: set[str] = set()
        for group_name, building_types in self.priority_groups:
            if not isinstance(group_name, str) or not group_name:
                raise ValueError("priority group name must be a non-empty string")
            if group_name in seen_groups:
                raise ValueError(f"Duplicate group name in priority_groups: {group_name!r}")
            seen_groups.add(group_name)
            if not building_types:
                raise ValueError(f"Priority group {group_name!r} must not be empty")
            for btype in building_types:
                if btype in seen_buildings:
                    raise ValueError(f"Duplicate building type in priority_groups: {btype!r}")
                seen_buildings.add(btype)
        for resource, _ in self.storage_by_resource:
            if resource not in VALID_RESOURCES:
                raise ValueError(f"Invalid resource key in storage_by_resource: {resource!r}")

    def building_rank(self, building_type: str) -> tuple[int, int, str]:
        """Return ``(group_index, position_in_group, group_name)`` for a building type."""
        for group_idx, (group_name, members) in enumerate(self.priority_groups):
            if building_type in members:
                return (group_idx, members.index(building_type), group_name)
        fallback = "town_hall" if building_type == "town_hall" else "other"
        return (len(self.priority_groups), 0, fallback)

    def storage_building_for(self, resource: ResourceType) -> str | None:
        """Return the storage building type associated with a resource."""
        for res, building_type in self.storage_by_resource:
            if res == resource:
                return building_type
        return None


DEFAULT_PLANNER_CONFIG = PlannerConfig()
