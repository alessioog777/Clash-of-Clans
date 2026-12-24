"""What is upgraded in the night village, and how a purchase is made and proven.

Gold and elixir only. A row is bought only when all of it was read, its price is white and
the window behind it says the same name, level, price and resource twice in a row; the
purchase is noted in the log file before the one tap that pays, and proven afterwards by a
builder less (the laboratory taken) or by the price missing from the counter. When it
cannot be proven nothing else is bought and the trip ends as ``UNVERIFIED``.
The window of a troop does not say its name: ``night_troop`` proves whose offer it is.
"""

import logging
from collections.abc import Callable, Sequence

from cocbot.geometry import Frame, Point
from cocbot.night_config import NightConfig
from cocbot.night_hand import NightHand
from cocbot.night_menu import BUILDERS, LAB, NightMenu
from cocbot.night_names import BATTLE_MACHINE, STAR_LABORATORY, WALL
from cocbot.night_result import NightEnd, NightStatus
from cocbot.night_rows import NightDialog, NightRow, Paid, night_panel, read_night_dialog
from cocbot.night_travel import CLOSERS, NightTravel
from cocbot.night_troop import troop_dialog
from cocbot.night_vision import builders_free, lab_free, night_resources
from cocbot.state import Resources, Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_vision import GEM_LIMIT, gem_anywhere

log = logging.getLogger("cocbot.night")

MAX_WALLS = 5
MAX_ROUNDS = 8
DIALOG_S = 5.0
VERIFY_S = 12.0
LOOK_S = 0.4
# The mines of the night village fill no counter by themselves: the price itself is missing
# afterwards, but for what a bubble or a battle may have added meanwhile.
PRICE_SLACK = 0.02
# The window behind a row of each list, and the tap that pays in it.
BUILDING = (Screen.NIGHT_UPGRADE_DIALOG, "buy")
TROOP = (Screen.NIGHT_TROOP_DIALOG, "buy_troop")
# Everything a row may open; ``night_travel.CLOSERS`` closes each by its X.
WINDOWS = (Screen.NIGHT_UPGRADE_DIALOG, Screen.NIGHT_TROOP_DIALOG, Screen.NIGHT_UPGRADE_UNITS)

Reader = Callable[[Frame], tuple[NightDialog | None, str]]


def _left(row: NightRow, resources: Resources, cfg: NightConfig) -> int | None:
    """What stays above the reserve after paying ``row``; None when unknown."""
    amount, reserve = {
        Paid.GOLD: (resources.gold, cfg.gold_reserve),
        Paid.ELIXIR: (resources.elixir, cfg.elixir_reserve),
    }.get(row.resource, (None, 0))
    if amount is None or row.price is None:
        return None
    return amount - reserve - row.price


def buyable(row: NightRow, resources: Resources, cfg: NightConfig) -> bool:
    left = _left(row, resources, cfg)
    return (
        row.name is not None
        and not (row.new or row.busy or row.locked)
        and row.level is not None
        and row.affordable is True
        and left is not None
        and left >= 0
    )


def _open(rows: Sequence[NightRow], name: str) -> list[NightRow]:
    """The idle rows of ``name``, the cheapest first."""
    idle = [r for r in rows if r.name == name and not (r.new or r.busy or r.locked)]
    return sorted(idle, key=lambda row: row.price if row.price is not None else 10**9)


def saves_elixir(rows: Sequence[NightRow], resources: Resources, cfg: NightConfig) -> bool:
    """The star laboratory is wanted and cannot be paid yet: elixir waits for it."""
    if STAR_LABORATORY not in cfg.upgrade_order:
        return False
    waiting = _open(rows, STAR_LABORATORY)
    return bool(waiting) and not buyable(waiting[0], resources, cfg)


def _may_want_gold(row: NightRow, cfg: NightConfig) -> bool:
    """An idle row that waits for gold, or may: its name or its price was not read. Walls
    get only what no wanted building can still need."""
    if row.new or row.busy or row.locked or row.resource in (Paid.ELIXIR, Paid.GEM):
        return False
    return row.name is None or row.name in cfg.upgrade_order


def next_upgrade(
    rows: Sequence[NightRow],
    resources: Resources,
    cfg: NightConfig,
    *,
    battle_planned: bool,
    skip: frozenset[str] = frozenset(),
) -> NightRow | None:
    """The row a free builder starts next, by ``upgrade_order``; walls at the very end."""
    saving = saves_elixir(rows, resources, cfg)
    for name in cfg.upgrade_order:
        if name in skip or (name == BATTLE_MACHINE and battle_planned):
            continue  # a machine that is being upgraded does not fight
        for row in _open(rows, name):
            if saving and row.resource is Paid.ELIXIR:
                continue
            if buyable(row, resources, cfg):
                return row
    if not cfg.walls or WALL in skip:
        return None
    walls = [row for row in _open(rows, WALL) if row.resource is Paid.GOLD]
    if (
        any(_may_want_gold(row, cfg) for row in rows)
        or not walls
        or not buyable(walls[0], resources, cfg)
    ):
        return None
    return walls[0]


def next_research(
    rows: Sequence[NightRow],
    resources: Resources,
    cfg: NightConfig,
    skip: frozenset[str] = frozenset(),
) -> NightRow | None:
    """The first troop of ``lab_order`` the laboratory can do; too dear: it is waited for."""
    for name in cfg.lab_order:
        waiting = [] if name in skip else _open(rows, name)
        if waiting:
            return waiting[0] if buyable(waiting[0], resources, cfg) else None
    return None


class NightUpgrader:
    """One instance per trip."""

    def __init__(self, hand: NightHand, travel: NightTravel) -> None:
        self.hand = hand
        self.travel = travel
        self.menu = NightMenu(hand)
        self.skip: set[str] = set()
        self.walls = 0
        # The star laboratory waits for elixir. None: upgrades are wanted, but their list was
        # not read yet (no builder was free).
        self.saving: bool | None = False

    def run(self, *, battle_planned: bool) -> None:
        """Start upgrades while a builder is free and something is wanted and paid for."""
        self.saving = None
        self._rounds(BUILDERS, lambda rows, have: self._builders(rows, have, battle_planned))

    def research(self) -> None:
        if self.saving is None:
            self._look_for_saving()
        self._rounds(LAB, self._research)

    # -- choosing --------------------------------------------------------------------------
    def _builders(self, rows: list[NightRow], have: Resources, planned: bool) -> NightRow | None:
        cfg = self.hand.config
        for row in rows:
            if row.new:
                self.hand.note(f"{row.name or 'a new building'}: must be placed by hand")
        self._save_for_lab(rows, have)
        skip = set(self.skip)
        if self.walls >= MAX_WALLS:
            skip.add(WALL)
        return next_upgrade(rows, have, cfg, battle_planned=planned, skip=frozenset(skip))

    def _save_for_lab(self, rows: list[NightRow], have: Resources) -> None:
        self.saving = saves_elixir(rows, have, self.hand.config)
        if self.saving:
            self.hand.note("elixir is saved for the star laboratory")

    def _look_for_saving(self) -> None:
        """Read the builders' list although no builder is free: a free laboratory must not
        spend what the star laboratory waits for."""
        if STAR_LABORATORY not in self.hand.config.upgrade_order:
            self.saving = False
            return
        self.menu.open(BUILDERS)
        if self._free(LAB):
            rows = self.menu.listing()
            self._save_for_lab(rows, night_resources(self.hand.frame(), panel_open=True))

    def _research(self, rows: list[NightRow], have: Resources) -> NightRow | None:
        if self.saving is not False:
            return None
        return next_research(rows, have, self.hand.config, frozenset(self.skip))

    def _rounds(
        self, tab: str, choose: Callable[[list[NightRow], Resources], NightRow | None]
    ) -> None:
        hand = self.hand
        for _ in range(MAX_ROUNDS):
            if hand.tapper.left("buy") <= 0:
                return
            self.menu.open(tab)
            free = self._free(tab)
            if free is None or free < 1:
                hand.note(f"{tab}: " + ("not read" if free is None else "none free"))
                break
            rows = self.menu.listing()
            have = night_resources(hand.frame(), panel_open=True)
            row = choose(rows, have)
            if row is None:
                break
            self._buy(tab, row, have, free)
        self.menu.close()
        if not self.travel.restore_view():
            hand.note(f"{tab}: the view did not come back")

    def _free(self, tab: str) -> int | None:
        """The free builders (places of the laboratory) on two looks that agree."""
        read = builders_free if tab == BUILDERS else lab_free
        seen = []
        for _ in range(4):
            frame = self.hand.frame()
            value = read(frame, panel_open=True) if night_panel(frame) else read(frame)
            if value is not None and seen and seen[-1] == value:
                return value[0]
            seen.append(value)
            self.hand.sleep(LOOK_S)
        return None

    # -- buying ----------------------------------------------------------------------------
    def _leave(self, row: NightRow, why: str) -> None:
        """Do not buy ``row`` on this trip."""
        self.skip.add(row.name or "")
        self.hand.note(f"{row.name}: {why}")

    def _refusal(self, frame: Frame, dialog: NightDialog, row: NightRow, have: Resources) -> str:
        """ "" when the window offers exactly what the row said, and it can be paid."""
        said = (dialog.name, dialog.level, dialog.price, dialog.resource)
        if said != (row.name, row.level, row.price, row.resource):
            return f"the window says {dialog.name} {dialog.level} for {dialog.price}"
        if dialog.resource not in (Paid.GOLD, Paid.ELIXIR):
            return "not paid with gold or elixir"
        if gem_anywhere(frame, dialog.area) >= GEM_LIMIT:
            return "a gem on the button"
        left = _left(row, have, self.hand.config)
        return "" if left is not None and left >= 0 else "it cannot be paid"

    def _dialog(self, read: Reader) -> tuple[NightDialog | None, str]:
        """The window as two looks in a row read it."""
        hand = self.hand
        deadline = hand.clock() + DIALOG_S
        last: NightDialog | None = None
        while True:
            dialog, why = read(hand.frame())
            if dialog is not None and last is not None and _same_offer(dialog, last):
                return dialog, ""
            if hand.clock() >= deadline:
                return None, why or "the window changed"
            last = dialog
            hand.sleep(LOOK_S)

    def _buy(self, tab: str, row: NightRow, have: Resources, free: int) -> None:
        hand = self.hand
        tapped = self.menu.press_row(row.key)
        if tapped is None:
            self._leave(row, "its row was not found again")
            return
        frame, opened = hand.wait_screen(*WINDOWS)
        if not opened:
            # Another window (or only the building, selected): its layout is not known.
            hand.save(frame, "night_no_dialog")
            self._leave(row, "its upgrade window did not open")
            if hand.screen(frame) not in (Screen.NIGHT_MENU, Screen.NIGHT_VILLAGE):
                hand.lost(frame, f"{row.name}: an unknown window")
            self._village()
            return
        # A troop has its own window; the other one behind a row is no offer for it.
        wanted, pays = TROOP if tab == LAB else BUILDING
        if hand.screen(frame) is not wanted:
            self._leave(row, "another window opened")
            self._shut()
            return

        def read(frame: Frame) -> tuple[NightDialog | None, str]:
            if tab == LAB:
                return troop_dialog(frame, row, tapped)
            return read_night_dialog(frame)

        dialog, why = self._dialog(read)
        if dialog is None:
            hand.save(hand.frame(), "night_dialog_unread")
            why = f"unreadable, {why}"
        else:
            why = self._refusal(hand.frame(), dialog, row, have)
        if why or dialog is None:
            self._leave(row, why)
            self._shut()
            return
        what = f"{row.name} {row.level} for {row.price} {row.resource}"

        def button(frame: Frame) -> Point | None:
            seen, _ = read(frame)
            if seen is None or self._refusal(frame, seen, row, have):
                return None
            return seen.button

        if hand.press(pays, button, before=lambda: hand.memory.bought(what)) is None:
            self._leave(row, "the button was not seen twice")
            self._shut()
            return
        self._prove(tab, row, have, free, what)

    def _shut(self) -> None:
        """Close whichever window a row opened by its X, until the panel or the village is
        there: behind the window of a troop "Upgrade Units" may come up."""
        hand = self.hand
        for _ in WINDOWS:
            screen = hand.screen(hand.frame())
            if screen not in WINDOWS:
                break
            kind, find = CLOSERS[screen]
            others = [other for other in WINDOWS if other is not screen]
            hand.close(kind, find, Screen.NIGHT_VILLAGE, Screen.NIGHT_MENU, *others)

    def _village(self) -> None:
        """Whatever a tap on a row selected: the view is brought back."""
        self.travel.restore_view()

    def _prove(self, tab: str, row: NightRow, have: Resources, free: int, what: str) -> None:
        hand = self.hand

        def paid(frame: Frame) -> bool:
            if hand.not_now(frame) is not None:
                hand.press("not_now", hand.not_now)
                return False
            screen = hand.screen(frame)
            if screen is Screen.NIGHT_UPGRADE_UNITS:  # comes up once a troop is paid
                kind, find = CLOSERS[screen]
                if hand.tapper.left(kind) > 0:
                    hand.press(kind, find)
                return False
            if screen not in (Screen.NIGHT_VILLAGE, Screen.NIGHT_MENU):
                return False
            panel = screen is Screen.NIGHT_MENU
            read = builders_free if tab == BUILDERS else lab_free
            now = read(frame, panel_open=panel)
            if row.name != WALL and now is not None and now[0] == free - 1:
                return True
            return self._price_gone(row, have, night_resources(frame, panel_open=panel))

        frame, proven = hand.wait(paid, VERIFY_S)
        if not proven:
            hand.save(frame, "night_unverified")
            raise NightEnd(NightStatus.UNVERIFIED, f"{what}: not proven")
        self.walls += row.name == WALL
        hand.result.upgrades.append(what)
        log.info(format_event("night_upgrade", what=what))

    @staticmethod
    def _price_gone(row: NightRow, before: Resources, after: Resources) -> bool:
        name = "gold" if row.resource is Paid.GOLD else "elixir"
        old, new = getattr(before, name), getattr(after, name)
        if old is None or new is None or row.price is None:
            return False
        return abs((old - new) - row.price) <= row.price * PRICE_SLACK


def _same_offer(a: NightDialog, b: NightDialog) -> bool:
    return (a.name, a.level, a.price, a.resource) == (b.name, b.level, b.price, b.resource)
