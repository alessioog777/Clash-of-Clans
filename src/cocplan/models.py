"""Data models for the Clash of Clans upgrade planner."""

from dataclasses import dataclass

from cocdata import ResourceType


@dataclass(frozen=True, slots=True)
class BuildingInstance:
    """A single placed building in the village (``level=None`` means unknown)."""

    building_type: str
    level: int | None
    instance_id: str | None = None


@dataclass(frozen=True, slots=True)
class ActiveUpgrade:
    """A building construction or upgrade currently occupying a builder."""

    building_type: str
    target_level: int
    remaining_seconds: int
    instance_id: str | None = None


@dataclass(frozen=True, slots=True)
class VillageState:
    """Snapshot of the village used as input to the upgrade planner.

    ``buildings`` must be the COMPLETE inventory of placed buildings in the
    village (excluding the Town Hall, which is given by ``town_hall_level``).
    Any building missing relative to the current Town Hall's ``max_count`` is
    treated as not yet built and will be proposed as a new construction
    (``0 -> 1``).
    """

    town_hall_level: int
    buildings: tuple[BuildingInstance, ...]
    gold: int
    elixir: int
    gold_capacity: int | None
    elixir_capacity: int | None
    free_builders: int
    dark_elixir: int = 0
    dark_elixir_capacity: int | None = None
    active_upgrades: tuple[ActiveUpgrade, ...] = ()

    def resource_amount(self, resource: ResourceType) -> int:
        """Return available amount of the requested resource."""
        if resource == "gold":
            return self.gold
        if resource == "elixir":
            return self.elixir
        if resource == "dark_elixir":
            return self.dark_elixir
        raise ValueError(f"Unknown resource type: {resource!r}")

    def resource_capacity(self, resource: ResourceType) -> int | None:
        """Return storage capacity of the requested resource, or ``None`` if unknown."""
        if resource == "gold":
            return self.gold_capacity
        if resource == "elixir":
            return self.elixir_capacity
        if resource == "dark_elixir":
            return self.dark_elixir_capacity
        raise ValueError(f"Unknown resource type: {resource!r}")


@dataclass(frozen=True, slots=True)
class UpgradeChoice:
    """A single recommended construction or upgrade with an explanation."""

    building_type: str
    current_level: int
    target_level: int
    cost: int
    resource: ResourceType
    build_time_seconds: int
    priority_group: str
    reason: str
    instance_id: str | None = None
