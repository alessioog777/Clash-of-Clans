"""Pure data models for the live Clash of Clans builder-menu upgrade engine."""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Literal

MenuRowKind = Literal["building", "hero", "trap", "wall", "town_hall", "new_building"]
MenuResource = Literal["gold", "elixir", "dark_elixir", "free", "gems", "unknown"]
SpendResource = Literal["gold", "elixir", "dark_elixir", "free"]
EntityKind = Literal["building", "hero", "trap"]

VALID_MENU_ROW_KINDS: frozenset[str] = frozenset(
    {"building", "hero", "trap", "wall", "town_hall", "new_building"}
)
VALID_MENU_RESOURCES: frozenset[str] = frozenset(
    {"gold", "elixir", "dark_elixir", "free", "gems", "unknown"}
)
TRACKED_RESOURCES: frozenset[str] = frozenset({"gold", "elixir", "dark_elixir"})


@dataclass(frozen=True, slots=True)
class MenuRow:
    """One row read from the in-game builder upgrade menu.

    Attributes:
        name_de: German display name as shown in the builder menu.
        kind: Coarse row category reported by the live reader.
        count: Multiplicity suffix (the ``x N`` badge); ``1`` if not shown.
        target_level: Level badge showing the level the item upgrades TO,
            or ``None`` when no badge is displayed (e.g. traps or new builds).
        price: Numeric price read from the row, or ``None`` if absent/free.
        resource: Resource icon read from the row.
        busy: ``True`` if the row is currently being upgraded by a builder.
        locked: ``True`` if the row is locked (e.g. higher Town Hall or Hero Hall required).
    """

    name_de: str
    kind: MenuRowKind
    count: int = 1
    target_level: int | None = None
    price: int | None = None
    resource: MenuResource = "unknown"
    busy: bool = False
    locked: bool = False

    def __post_init__(self) -> None:
        if not isinstance(self.name_de, str):
            raise ValueError(f"MenuRow.name_de must be a str, got {type(self.name_de).__name__}")
        if self.kind not in VALID_MENU_ROW_KINDS:
            raise ValueError(
                f"MenuRow.kind must be one of {sorted(VALID_MENU_ROW_KINDS)}, got {self.kind!r}"
            )
        if type(self.count) is not int or self.count < 1:
            raise ValueError(f"MenuRow.count must be an integer >= 1, got {self.count!r}")
        if self.target_level is not None and (
            type(self.target_level) is not int or self.target_level < 1
        ):
            raise ValueError(
                f"MenuRow.target_level must be an integer >= 1 or None, got {self.target_level!r}"
            )
        if self.price is not None and (type(self.price) is not int or self.price < 0):
            raise ValueError(
                f"MenuRow.price must be a non-negative integer or None, got {self.price!r}"
            )
        if self.resource not in VALID_MENU_RESOURCES:
            raise ValueError(
                f"MenuRow.resource must be one of {sorted(VALID_MENU_RESOURCES)}, "
                f"got {self.resource!r}"
            )
        if type(self.busy) is not bool:
            raise ValueError(f"MenuRow.busy must be a bool, got {self.busy!r}")
        if type(self.locked) is not bool:
            raise ValueError(f"MenuRow.locked must be a bool, got {self.locked!r}")


@dataclass(frozen=True, slots=True)
class MenuSnapshot:
    """Snapshot of the live builder menu and village HUD state.

    Attributes:
        rows: Ordered rows read from the builder menu.
        complete: ``True`` only if the reader scrolled all the way to the
            bottom of the list (down to the Town Hall row).
        resources: Current loot amounts keyed by ``"gold"``, ``"elixir"``,
            ``"dark_elixir"``.
        storage_caps: Storage capacities keyed by resource name (entries may be
            omitted or ``None`` if unknown).
        free_builders: Number of currently idle builders.
        total_builders: Total number of builders in the village.
        town_hall_level: Current Town Hall level of the village.
        event_discount: Active event discount fraction in ``[0, 1)`` (e.g.
            ``0.5`` for 50 % off, ``0.2`` for 20 % off, ``0.0`` for normal prices),
            or ``None`` if unspecified.
    """

    rows: Sequence[MenuRow]
    complete: bool
    resources: Mapping[str, int]
    storage_caps: Mapping[str, int | None]
    free_builders: int
    total_builders: int
    town_hall_level: int
    event_discount: float | None = None

    def __post_init__(self) -> None:
        if isinstance(self.rows, (str, bytes)) or not isinstance(self.rows, Sequence):
            raise ValueError("MenuSnapshot.rows must be a sequence of MenuRow")
        for idx, row in enumerate(self.rows):
            if not isinstance(row, MenuRow):
                raise ValueError(
                    f"MenuSnapshot.rows[{idx}] must be a MenuRow, got {type(row).__name__}"
                )
        if type(self.complete) is not bool:
            raise ValueError(f"MenuSnapshot.complete must be a bool, got {self.complete!r}")
        if not isinstance(self.resources, Mapping):
            raise ValueError("MenuSnapshot.resources must be a mapping")
        for res, amount in self.resources.items():
            if res not in TRACKED_RESOURCES:
                raise ValueError(f"MenuSnapshot.resources has invalid resource key {res!r}")
            if type(amount) is not int or amount < 0:
                raise ValueError(
                    f"MenuSnapshot.resources[{res!r}] must be a non-negative int, got {amount!r}"
                )
        if not isinstance(self.storage_caps, Mapping):
            raise ValueError("MenuSnapshot.storage_caps must be a mapping")
        for res, cap in self.storage_caps.items():
            if res not in TRACKED_RESOURCES:
                raise ValueError(f"MenuSnapshot.storage_caps has invalid resource key {res!r}")
            if cap is not None and (type(cap) is not int or cap <= 0):
                raise ValueError(
                    f"MenuSnapshot.storage_caps[{res!r}] must be a positive int or None, "
                    f"got {cap!r}"
                )
        if type(self.total_builders) is not int or self.total_builders < 1:
            raise ValueError(
                f"MenuSnapshot.total_builders must be an integer >= 1, got {self.total_builders!r}"
            )
        if (
            type(self.free_builders) is not int
            or self.free_builders < 0
            or self.free_builders > self.total_builders
        ):
            raise ValueError(
                f"MenuSnapshot.free_builders must be between 0 and total_builders "
                f"({self.total_builders}), got {self.free_builders!r}"
            )
        if type(self.town_hall_level) is not int or self.town_hall_level < 1:
            raise ValueError(
                f"MenuSnapshot.town_hall_level must be an integer >= 1, "
                f"got {self.town_hall_level!r}"
            )
        if self.event_discount is not None:
            if type(self.event_discount) not in (int, float) or not (
                0.0 <= float(self.event_discount) < 1.0
            ):
                raise ValueError(
                    f"MenuSnapshot.event_discount must be in [0.0, 1.0) or None, "
                    f"got {self.event_discount!r}"
                )


@dataclass(frozen=True, slots=True)
class ResolvedEntity:
    """Result of resolving a ``MenuRow.name_de`` to a ``cocdata`` catalog entry."""

    cocdata_id: str
    entity_kind: EntityKind
    name_de: str
    match_mode: Literal["exact", "normalized"]


@dataclass(frozen=True, slots=True)
class UpgradeDecision:
    """A validated, eligible upgrade chosen or ranked by the menu decision engine."""

    row: MenuRow
    cocdata_id: str
    entity_kind: EntityKind
    from_level: int
    to_level: int
    price: int
    resource: SpendResource
    priority_tier: str
    build_time_seconds: int
    reason: str


@dataclass(frozen=True, slots=True)
class NoDecision:
    """Returned when no safe, eligible upgrade can be started from the snapshot."""

    reason: str


@dataclass(frozen=True, slots=True)
class SkippedRow:
    """Audit entry explaining why a menu row was rejected or skipped."""

    row: MenuRow
    cocdata_id: str | None
    skip_code: str
    reason: str


@dataclass(frozen=True, slots=True)
class MenuDecisionResult:
    """Complete deterministic output of ``decide_menu_upgrade``."""

    decision: UpgradeDecision | NoDecision
    ranked: tuple[UpgradeDecision, ...]
    skipped: tuple[SkippedRow, ...]
    wall_budget: dict[str, int]
