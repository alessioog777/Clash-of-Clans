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


@dataclass(frozen=True, slots=True)
class PlannerConfig:
    """Configurable priority and gating rules for the upgrade planner.

    When ``max_before_town_hall`` is ``False``, the Town Hall upgrade is ranked
    according to its position in ``priority_groups`` (by default after all
    non-wall building groups and before ``wall``, or last if omitted from a
    custom ``priority_groups``).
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
        seen: set[str] = set()
        for group_name, building_types in self.priority_groups:
            if not group_name:
                raise ValueError("priority group name must be non-empty")
            for btype in building_types:
                if btype in seen:
                    raise ValueError(f"Duplicate building type in priority_groups: {btype!r}")
                seen.add(btype)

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
