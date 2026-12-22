"""The lab tab's whole list and the choice of one research. Pure.

The list is merged from its pages by the builders tab's union (``union_pages``: longest
overlap of row signatures, the loose join). It is complete when the first page is the top
of the list (its first box the header "Suggested upgrades" at the list's upper edge) and
its end is proven: a swipe that was sent did not move the list. There is no town hall at
the end of this list, so the union's NO_TOWN_HALL (moved, then still) and NEVER_MOVED (a
list of one page, still after a swipe) are its proven ends.

A row is a candidate when the whitelist read its name, it is fully read and proven idle
(price, resource icon, time), shows no gem and is paid with elixir or dark elixir. It is
chosen only when that storage holds at least ``min_fill`` of its capacity and the price
fits above the reserve. The priority's units come first, in their order; then (with
``suggested``) the rows under "Suggested upgrades" in list order. Gems never pay.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass

from cocbot.research_config import ResearchConfig
from cocbot.research_vision import ResearchPage
from cocbot.upgrade_menu_layout import LIST_TOP, Resource, RowKind
from cocbot.upgrade_menu_listing import NEVER_MOVED, NO_TOWN_HALL, same_row, union_pages
from cocbot.upgrade_menu_vision import SUGGESTED, MenuRow

# The storages a research is paid from, by the row's resource icon.
PAID_WITH = {Resource.ELIXIR: "elixir", Resource.DARK: "dark_elixir"}
RESEARCH_STORAGES = tuple(PAID_WITH.values())
COMPLETE = "complete"
NOT_AT_TOP = "first page not at the top"


@dataclass(frozen=True)
class ResearchListing:
    rows: tuple[MenuRow, ...]
    # The section of each row (``SUGGESTED``, ``OTHER``; None: never seen below a header).
    sections: tuple[str | None, ...]
    complete: bool
    reason: str


@dataclass(frozen=True)
class ResearchDecision:
    index: int | None
    item: str | None = None
    # The storage that pays ("elixir", "dark_elixir").
    pay: str | None = None
    reason: str = ""
    rejected: tuple[tuple[int, str], ...] = ()


def research_at_top(page: ResearchPage) -> bool:
    """The first box is the header "Suggested upgrades", whole, at the list's top."""
    if not page.rows:
        return False
    first = page.rows[0]
    return (
        first.kind is RowKind.HEADER
        and first.name_id == SUGGESTED
        and not first.partial
        and first.top == LIST_TOP
    )


def research_listing(pages: Sequence[ResearchPage]) -> ResearchListing:
    """The merged list of one pass down (see the module)."""
    union = union_pages([page.rows for page in pages])
    seen: list[tuple[MenuRow, str]] = [
        (row, section)
        for page in pages
        for row, section in zip(page.rows, page.sections, strict=True)
        if section is not None and row.kind is not RowKind.HEADER and not row.partial
    ]
    sections = tuple(
        next((section for other, section in seen if same_row(other, row)), None)
        for row in union.rows
    )
    reason = union.reason
    proven = reason in (NO_TOWN_HALL, NEVER_MOVED) and len(pages) >= 2
    if proven and not research_at_top(pages[0]):
        proven, reason = False, NOT_AT_TOP
    return ResearchListing(union.rows, sections, proven, COMPLETE if proven else reason)


def full_storages(
    resources: Mapping[str, int | None], caps: Mapping[str, int | None], min_fill: float
) -> tuple[str, ...]:
    """The research storages read at least ``min_fill`` of a known capacity."""
    return tuple(
        name
        for name in RESEARCH_STORAGES
        if (held := resources.get(name)) is not None
        and (cap := caps.get(name))
        and held >= min_fill * cap
    )


def row_problem(row: MenuRow) -> str:
    """Why ``row`` is no candidate ("" when it is)."""
    checks = (
        (row.kind is not RowKind.BUILDING or row.name_id is None, "unknown"),
        (row.partial, "cut"),
        (row.has_gem or row.resource is Resource.GEM, "gem"),
        (row.resource not in PAID_WITH, f"paid with {row.resource.value}"),
        (row.price is None or row.price <= 0, "no price"),
        (row.busy is not False or row.locked is not False, "not proven idle"),
        (row.selected, "selected"),
    )
    return next((why for bad, why in checks if bad), "")


def pay_problem(
    row: MenuRow,
    cfg: ResearchConfig,
    resources: Mapping[str, int | None],
    caps: Mapping[str, int | None],
) -> str:
    """Why the storage of ``row`` must not pay for it ("" when it may)."""
    name = PAID_WITH[row.resource]
    held, cap = resources.get(name), caps.get(name)
    if held is None:
        return f"{name} not read"
    if not cap:
        return f"{name} capacity unknown"
    if held < cfg.min_fill * cap:
        return f"{name} below {cfg.min_fill:.0%} full"
    assert row.price is not None
    if row.price > held - cfg.reserve(name):
        return f"{name} too low"
    return ""


def choose_research(
    listing: ResearchListing,
    cfg: ResearchConfig,
    resources: Mapping[str, int | None],
    caps: Mapping[str, int | None],
) -> ResearchDecision:
    """The research to start (see the module); ``index`` None when there is none."""
    if not listing.complete:
        return ResearchDecision(None, reason=f"list {listing.reason}")
    order = [
        index
        for name in cfg.priority
        for index, row in enumerate(listing.rows)
        if row.name_id == name and row.kind is RowKind.BUILDING
    ]
    if cfg.suggested:
        order += [
            index
            for index, section in enumerate(listing.sections)
            if section == SUGGESTED and index not in order
        ]
    rejected: list[tuple[int, str]] = []
    for index in order:
        row = listing.rows[index]
        why = row_problem(row) or pay_problem(row, cfg, resources, caps)
        if why:
            rejected.append((index, why))
            continue
        name = row.name_id
        reason = "priority" if name in cfg.priority else "suggested"
        return ResearchDecision(index, name, PAID_WITH[row.resource], reason, tuple(rejected))
    why = "no unit of the priority or the suggestions is offered"
    if rejected:
        why = "every candidate was rejected"
    return ResearchDecision(None, reason=why, rejected=tuple(rejected))
