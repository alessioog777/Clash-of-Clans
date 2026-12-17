"""Which storage pays for a wall: gold or elixir, whichever is fuller.

A resource qualifies when its counter was read (twice alike, where the caller looks twice),
its capacity is known (``farm.<name>_capacity`` above 0), it holds at least
``farm.full_fraction`` of that capacity and at least the cost cap. Of those that qualify
the fullest one (value / capacity) pays; on a tie the one configured first.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from cocbot.farm_config import FarmConfig


@dataclass(frozen=True)
class StorageChoice:
    # None when no configured resource qualifies; ``why`` then says why for each.
    resource: str | None
    value: int = 0
    capacity: int = 0
    why: str = ""


def storage_problem(name: str, value: int | None, farm: FarmConfig, cost_cap: int) -> str:
    """ "" when ``value`` of storage ``name`` may pay for a wall, else why not."""
    if value is None:
        return f"the {name} counter was not read twice alike"
    capacity = farm.capacity(name)
    if capacity <= 0:
        return f"farm.{name}_capacity is not set"
    if value < farm.full_fraction * capacity:
        return f"{name} {value} is not full"
    if value < cost_cap:
        return f"{name} {value} is below the cost cap {cost_cap}"
    return ""


def choose_storage(
    values: Mapping[str, int | None],
    resources: Sequence[str],
    farm: FarmConfig,
    cost_cap: int,
) -> StorageChoice:
    """The resource of ``resources`` (in config order) that pays, from ``values``: the
    counters read twice alike (None: not read, or two reads differed)."""
    problems: list[str] = []
    best: StorageChoice | None = None
    for name in resources:
        value = values.get(name)
        why = storage_problem(name, value, farm, cost_cap)
        if why:
            problems.append(why)
            continue
        assert value is not None
        capacity = farm.capacity(name)
        # Strictly fuller only: a tie keeps the resource configured first.
        if best is None or value / capacity > best.value / best.capacity:
            best = StorageChoice(name, value, capacity)
    if best is None:
        return StorageChoice(None, why="; ".join(problems) or "no resource is configured")
    return best
