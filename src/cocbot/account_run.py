"""The first minute of ``cocbot run`` with ``[bot] detect_account``: read the account.

A supervisor of its own, with the handlers of every run and no routine but this one: it
starts the game, closes what lies over the village and stops as soon as the look is over. A
look that did not work is repeated twice; what is still unknown then stays 0, and what needs
it does nothing in this run.
"""

import logging
from collections.abc import Callable
from dataclasses import replace

from cocbot.account import (
    MAX_TOWN_HALL,
    MOST_GOLD_12,
    Account,
    apply_account,
    look_at_storages,
    save_account,
)
from cocbot.config import Config
from cocbot.control import RunControl, Step
from cocbot.device import Device
from cocbot.dimming import is_dimmed
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.events import error_text, format_event, is_fatal
from cocbot.geometry import Frame, Point
from cocbot.handlers import build_registry
from cocbot.menu_filter import clear_filter
from cocbot.night_home import add_way_home
from cocbot.scout_home import stray_clouds
from cocbot.state import Screen
from cocbot.supervisor import Handler, HandlerRegistry, Supervisor, TickContext
from cocbot.upgrade_free_grass import free_grass
from cocbot.upgrade_menu_close import StrayCloser
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import NO_TOWN_HALL, MenuListing
from cocbot.upgrade_menu_run import make_menu_upgrade, run_menu
from cocbot.upgrade_menu_snapshot import MenuSnapshot
from cocbot.upgrade_priority import MenuDecision
from cocbot.upgrade_run import load_upgrade_files
from cocbot.village import read_resources
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.supervisor")

LOOKS = 3
PAUSE_S = 15.0
# A list this long without a town hall was read, not missed.
MIN_ROWS = 5


class NothingToBuy:
    """The chooser of a call that only reads the list."""

    def choose(self, snapshot: MenuSnapshot) -> MenuDecision:
        return MenuDecision(None, None, "only reading the town hall")

    def refuse_row(self, item: str, level: int | None) -> None:
        """Nothing is ever opened here."""

    def row_bought(self, item: str) -> None:
        """Nothing is ever bought here."""

    def refuse_free(self, item: str) -> None:
        return None


def town_hall_of(listing: MenuListing | None) -> int:
    """The menu offers the next level; the highest town hall has no row any more."""
    if listing is None or any(row.in_progress and row.name_id is None for row in listing.rows):
        return 0  # a row in progress without a name may be the town hall itself
    levels = {row.th_level for row in listing.rows if row.kind is RowKind.TOWN_HALL}
    if levels:
        level = levels.pop() if len(levels) == 1 else None
        return level - 1 if level is not None and level > 1 else 0
    read = [row for row in listing.rows if row.name_id is not None]
    if listing.reason == NO_TOWN_HALL and len(read) >= MIN_ROWS:
        return MAX_TOWN_HALL
    return 0


class AccountRoutine:
    """Wraps the village handler; ``done`` once the look is over."""

    def __init__(self, look: Callable[[Device, Account], Account], settle_s: float) -> None:
        self._look = look
        self._settle_s = settle_s
        self._next_at = 0.0
        self.account = Account()
        self.looks = 0
        self.done = False

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            if (
                not self.done
                and ctx.classification.screen is Screen.VILLAGE
                and ctx.state.screen_age(ctx.now) >= self._settle_s
                and ctx.state.last_collect_at != ctx.now
                and ctx.now >= self._next_at
            ):
                self._try(ctx)

        return handle

    def _try(self, ctx: TickContext) -> None:
        self.looks += 1
        self._next_at = ctx.now + PAUSE_S
        try:
            self.account = self._look(ctx.device, self.account)
        except (SessionLocked, WindowMinimized):
            self.looks -= 1  # nothing was sent; the loop waits for the window
            raise
        except BotError as exc:
            if is_fatal(exc):
                raise
            log.warning(format_event("account_look_failed", error=error_text(exc)))
        read = self.account.town_hall and self.account.gold and self.account.elixir
        self.done = bool(read) or self.looks >= LOOKS


class UntilDone:
    """The control of the run, which also ends this first part of it."""

    def __init__(self, control: RunControl, routine: AccountRoutine) -> None:
        self._control = control
        self._routine = routine
        self.stopped = False

    def step(self, now: float, *, idle: bool = False) -> Step:
        step = self._control.step(now, idle=idle)
        self.stopped = step is Step.STOP
        return Step.STOP if self._routine.done and step is Step.TICK else step

    def holds(self, screen: Screen) -> bool:
        return self._control.holds(screen)


def make_look(
    config: Config,
    classifier: ScreenClassifier,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> Callable[[Device, Account], Account]:
    files = load_upgrade_files(config)
    # The whole list is read here: a walls-only call looks for a wall, not for the town hall.
    menu = replace(config.upgrade.menu, menu_walls=True, walls_only=False)
    counters = files.village.counters

    def village(frame: Frame) -> bool:
        screen = classifier.classify(frame).screen
        return screen is Screen.VILLAGE and is_dimmed(frame) is False

    collect = files.village.collect

    def grass(frame: Frame) -> Point | None:
        return free_grass(frame, collect.safe_region, collect.exclusions)

    def read_menu(device: Device) -> MenuListing | None:
        upgrade = make_menu_upgrade(
            config, classifier, device, files, NothingToBuy(), menu,
            decide_only=True, sleep=sleep, clock=clock,
        )  # fmt: skip
        run_menu(upgrade, device)
        return upgrade.listing

    def look(device: Device, account: Account) -> Account:
        """What ``account`` lacks is looked for again."""
        if not account.town_hall:
            listing = read_menu(device)
            if listing is None and clear_filter(device, sleep):
                listing = read_menu(device)
            account = replace(account, town_hall=town_hall_of(listing))
        if not (account.gold and account.elixir):
            hud = lambda frame: read_resources(frame, counters)  # noqa: E731
            account = replace(account, **look_at_storages(device, village, hud, sleep, grass))
        if account.town_hall == MAX_TOWN_HALL and account.gold <= MOST_GOLD_12:
            # Storages this small are not those of the highest town hall: its row was missed.
            account = replace(account, town_hall=0)
        return account

    return look


def detect_account(
    config: Config,
    classifier: ScreenClassifier,
    control: RunControl,
    make_supervisor: Callable[[HandlerRegistry, UntilDone], Supervisor],
    *,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    farms: bool = False,
) -> Config | None:
    """The configuration for the account that is open; None when the user stopped the run."""
    look = make_look(config, classifier, sleep, clock)
    routine = AccountRoutine(look, config.village.settle_s)
    closers = StrayCloser(classifier, clock).handlers()
    if farms:
        closers |= stray_clouds(config, classifier, sleep=sleep, clock=clock)
    extra: dict[str, object] = {"closers": closers}
    add_way_home(config, classifier, extra, sleep, clock)  # the account is read at home
    registry = build_registry(config, classifier, sleep=sleep, farm=routine.wrap, **extra)  # type: ignore[arg-type]
    until = UntilDone(control, routine)
    log.info(format_event("account_look"))
    make_supervisor(registry, until).run()
    if until.stopped:
        return None
    found = routine.account
    log.info(
        format_event(
            "account", town_hall=found.town_hall or "unknown", gold=found.gold or "unknown",
            elixir=found.elixir or "unknown", dark_elixir=found.dark_elixir or "unknown",
        )
    )  # fmt: skip
    save_account(config.logging.dir, found)
    return apply_account(config, found)
