"""``cocbot run --ranked [--once]``: the ranked attacks of the tournament, then the run ends.

A village handler like the farm, and never together with it. One tick is at most one attack,
so a pause or a stop is obeyed between two of them (and up to "Attack!" of the next one). Every
attack begins with the card of the attack menu: the game's own count decides how many are left,
and it must be exactly what it was before this run plus the attacks the run has made, else the
run ends.

After "Attack!" there is no second one for this battle. It is never ended or surrendered, and
when its plan is stopped by something it goes on as soon as the battle is seen again; a battle
that did not go by the plan to its end is the last one of the run. What goes wrong before it
costs nothing and is tried ``TRIES`` times. With ``[castle] enabled`` each attack waits for a
full clan castle first (``castle_wait``), from tick to tick. Only an army that ``--army`` could
not set ends the run at once. ``ended`` is one of ``control_files.RANKED_ENDS``.
"""

import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Protocol

from cocbot.attack import Attack, AttackResult, AttackStatus, require_attack_screens
from cocbot.attack_tap import Sight
from cocbot.castle_wait import CastleWait
from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import SessionLocked
from cocbot.events import error_text, format_event
from cocbot.geometry import Frame
from cocbot.handlers import Handler, TickContext
from cocbot.night_hand import Saver
from cocbot.ranked_look import CardState
from cocbot.ranked_search import RankedSearch
from cocbot.ranked_status import StatusFile
from cocbot.scout_layout import ScoutLayout
from cocbot.scout_tap import no_effect
from cocbot.state import Screen
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.ranked")

# Looks and starts that fail before "Attack!", in a row, and the pause after each, in seconds.
TRIES = 3
WAIT_S = 20.0
# An unknown screen of a ranked battle is saved once it has stayed so long; so many per attack.
UNKNOWN_S = 4.0
PICTURES = 4


class MakeSearch(Protocol):
    def __call__(
        self, device: Device, *, expected: int | None, look_only: bool, began: Callable[[], None]
    ) -> RankedSearch: ...


# One battle with this search; ``Attack.run`` with every option of a counted battle.
Fight = Callable[[Device, RankedSearch], AttackResult]


class Pictures:
    """Saves what nobody has seen yet on the way through a battle that counts: every screen that
    stays unknown, and the result."""

    def __init__(self, save: Saver, label: str = "ranked") -> None:
        self._save = save
        self._label = label
        self._left = PICTURES
        self._unknown_at: float | None = None
        self._result = False

    def see(self, sight: Sight) -> None:
        if sight.screen is Screen.BATTLE_RESULT and not self._result:
            self._result = True
            self._save(sight.frame, f"{self._label}_result")
        if sight.screen is not Screen.UNKNOWN:
            self._unknown_at = None
        elif self._unknown_at is None:
            self._unknown_at = sight.at
        elif self._left > 0 and sight.at - self._unknown_at >= UNKNOWN_S:
            self._left -= 1
            self._unknown_at = sight.at + 30.0  # the same screen again only after a while
            self._save(sight.frame, f"{self._label}_unknown")


class RankedRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self,
        settle_s: float,
        village: Handler,
        make_search: MakeSearch,
        fight: Fight,
        status: StatusFile,
        *,
        once: bool = False,
        not_ready: Callable[[], str] = lambda: "",
        castle: CastleWait | None = None,
        halt: Callable[[], bool] = lambda: False,
    ) -> None:
        self._halt = halt
        # Waits for the troops of the clan before each attack; None: nobody waits.
        self._castle = castle
        # While it waits: the card was read, and after which look that was tried last.
        self._card_seen = False
        self._card_try = 0
        # The wait for this attack was begun anew because the game had ignored every look.
        self._waits_anew = False
        # Why no attack may be made yet, asked before each: the army of ``--army`` was not set.
        self._not_ready = not_ready
        self._settle_s = settle_s
        self._village = village
        self._make_search = make_search
        self._fight = fight
        self._file = status
        self._once = once
        # Why the run is over (``RANKED_ENDS``); "" while it goes on.
        self.ended = ""
        # Attacks this run has made, and what the card said before the first one.
        self.made = 0
        self._used_before: int | None = None
        self._most: int | None = 1 if once else None
        self._tries = 0
        self._resume_at: float | None = None

    def handle(self, ctx: TickContext) -> None:
        self._village(ctx)
        if self.ended or not self._ready(ctx):
            return
        if self._most is not None and self.made >= self._most:
            self._last_look(ctx)
        elif why := self._not_ready():
            self._end("no_battle", f"the army was not selected: {why}")
        elif self._castle is None or self._castle_ready(self._castle, ctx):
            self._attack(ctx)

    def _castle_ready(self, castle: CastleWait, ctx: TickContext) -> bool:
        """Look into the castle when it is time. A wait goes on only for an attack there is: the
        card is looked at until it was read once, at most one time per look."""
        looks = castle.looks
        ready = castle.ready(ctx.device, ctx.now)
        if castle.looks != looks and castle.ignored and self._wake(ctx):
            if castle.waiting:
                castle.look_soon(ctx.now)
            elif self._wait_anew():
                return False
        if ready:
            return True
        away = castle.looks != looks and not castle.home
        due = castle.waiting and not self._card_seen and castle.looks != self._card_try
        if due and not away and not self._halt():
            self._card_try = castle.looks
            self._card_look(ctx)
        return False

    def _wake(self, ctx: TickContext) -> bool:
        """The game ignored the taps: wake its window, which has its own limit for that."""
        wake_up = getattr(ctx.game, "wake_up", None)
        if wake_up is None or not wake_up():
            return False
        log.warning(format_event("ranked_window_woken"))
        return True

    def _wait_anew(self) -> bool:
        """The window was woken, and no look of this wait had reached the castle, so nobody was
        asked for troops: begin the wait again, once per attack."""
        if self._castle is None or self._castle.reached or self._waits_anew:
            return False
        self._waits_anew = True
        self._forget_wait(self._castle)
        return True

    def _forget_wait(self, castle: CastleWait) -> None:
        castle.reset()
        self._card_seen, self._card_try = False, 0

    def _card_look(self, ctx: TickContext) -> None:
        """End the run now when the card forbids the attack. A card that is not seen says
        nothing: the way into the battle reads it again."""
        search = self._search(ctx, look_only=True)
        result = search.run()
        self._read(search)
        card = search.card
        if card is None:
            return
        self._card_seen = True
        if card.state is not CardState.OPEN or self._expected not in (None, card.used):
            said = f"the card says {card.state.value}, {card.used} attacks used"
            self._end(self._why(search), result.reason or said)

    def _ready(self, ctx: TickContext) -> bool:
        return (
            ctx.classification.screen is Screen.VILLAGE
            and ctx.state.screen_age(ctx.now) >= self._settle_s
            and ctx.state.last_collect_at != ctx.now
            and (self._resume_at is None or ctx.now >= self._resume_at)
        )

    @property
    def _expected(self) -> int | None:
        """What the card must say; None before the first read."""
        return None if self._used_before is None else self._used_before + self.made

    def _search(self, ctx: TickContext, look_only: bool) -> RankedSearch:
        return self._make_search(
            ctx.device, expected=self._expected, look_only=look_only, began=self._file.began
        )

    def _read(self, search: RankedSearch) -> None:
        """Keep what the card said."""
        card = search.card
        if card is None or card.used is None or card.total is None:
            return
        if self._used_before is None:
            self._used_before = card.used
            if not self._once:
                self._most = card.total - card.used
        self._file.now.used, self._file.now.total = card.used, card.total
        self._file.save()

    def _last_look(self, ctx: TickContext) -> None:
        """The attacks are made: what does the game count now?"""
        search = self._search(ctx, look_only=True)
        result = search.run()
        self._read(search)
        card = search.card
        if card is None or card.used is None:
            self._again(ctx, result.reason or "the card was not read", "count_unread")
        elif self._expected not in (None, card.used):
            why = f"the game counts {card.used} used attacks, not {self._expected}"
            self._end("unsure", why)
        else:
            self._end("done", "")

    def _attack(self, ctx: TickContext) -> None:
        search = self._search(ctx, look_only=False)
        try:
            result = self._fight(ctx.device, search)
        except BaseException as exc:
            self._read(search)
            if not search.begun and len(self._file.now.attacks) > self.made:
                self._file.not_begun()
            if search.begun:
                self._end("interrupted", f"cut off by {type(exc).__name__}: {error_text(exc)}")
            elif not isinstance(exc, SessionLocked):
                # A locked session is no try: the run waits for the unlock.
                self._again(ctx, error_text(exc), "no_battle")
            raise
        self._read(search)
        if not search.begun and len(self._file.now.attacks) > self.made:
            self._file.not_begun()
        if search.begun:
            self._fought(result)
        elif search.halted:
            return  # the pause or the stop is carried out before the next tick
        else:
            self._not_fought(ctx, search, result)

    def _fought(self, result: AttackResult) -> None:
        self.made += 1
        self._tries = 0
        if self._castle is not None:
            self._forget_wait(self._castle)
            self._waits_anew = False
        attack = self._file.now.attacks[-1]
        if result.battle is not None:
            attack.stars, attack.percent = result.battle.stars, result.battle.percent
        attack.finished = result.home or result.battle is not None
        self._file.save()
        log.info(
            format_event(
                "ranked_attack_end", number=self.made, status=result.status.value,
                stars=attack.stars, percent=attack.percent, home=result.home,
                reason=result.reason or "-",
            )
        )  # fmt: skip
        if result.status is not AttackStatus.DONE:
            self._end("unsure", result.reason or f"attack status {result.status.value}")

    def _not_fought(self, ctx: TickContext, search: RankedSearch, result: AttackResult) -> None:
        reason = result.reason or "-"
        if result.status is AttackStatus.DRY_RUN:
            self._end("no_battle", reason)
        elif search.refused:
            self._end(self._why(search), reason)
        else:
            if result.reason == no_effect("attack") and self._wake(ctx):
                self._wait_anew()
            self._again(ctx, reason, "no_battle")

    def _why(self, search: RankedSearch) -> str:
        """What the card or the army window said against the battle."""
        card = search.card
        if card is None or card.state is CardState.UNKNOWN:
            return "not_open"
        if card.state is CardState.SIGN_UP:
            return "not_signed_up"
        if self._expected not in (None, card.used or 0):
            return "unsure"
        if card.state is CardState.NONE_LEFT:
            return "done" if self.made else "none_left"
        if search.army is None:
            return "not_ranked"
        return "army_not_full"

    def _again(self, ctx: TickContext, reason: str, end: str) -> None:
        self._tries += 1
        self._resume_at = ctx.now + WAIT_S
        log.warning(format_event("ranked_try_failed", tries=self._tries) + f" - {reason}")
        if self._tries >= TRIES:
            self._end(end, reason)

    def _end(self, end: str, reason: str) -> None:
        self.ended = end
        now = self._file.now
        now.end, now.reason = end, reason
        self._file.save()
        log.info(
            format_event(
                "ranked_end", end=end, attacks=len(now.attacks), stars=now.stars, used=now.used,
                total=now.total, reason=reason or "-",
            )
        )  # fmt: skip


def make_fight(
    config: Config,
    classifier: ScreenClassifier,
    *,
    save: Saver,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    templates_dir: Path | None = None,
    label: str = "ranked",
    also_home: Callable[[Frame], bool] | None = None,
    by_button: bool = False,
) -> tuple[ScoutLayout, Fight]:
    """How one battle that counts is played: by the same plan as at the farm, but without its
    rules about loot, spared troops and speed. Every file is loaded and checked here. ``label``
    begins the names of the pictures it saves; ``also_home``: see ``attack_home.WayHome``,
    ``by_button``: ``attack_look``."""
    from cocbot.attack_layout import load_attack_layout
    from cocbot.enemy_aim import aim_for
    from cocbot.enemy_edge import edge_finder
    from cocbot.scout_layout import load_scout_layout
    from cocbot.vision import TEMPLATES_DIR
    from cocbot.zoom_dump import bar_dump_for, zoom_dump_for

    require_attack_screens(classifier)
    templates = TEMPLATES_DIR if templates_dir is None else templates_dir
    layout = load_attack_layout(config, templates)
    scout = load_scout_layout(config.scout.layout_file, templates, config.size)
    assert scout is not None  # load_attack_layout has refused a layout of another size
    zoom_dump = zoom_dump_for(config.logging.dir)
    bar_dump = bar_dump_for(config.capture.dir)
    aim = aim_for(config.zap, config.capture.dir)
    edges = edge_finder(config.edge_points, layout.battle)

    def fight(device: Device, search: RankedSearch) -> AttackResult:
        attack = Attack(
            config.scout,
            layout,
            scout,
            classifier,
            device,
            sleep=sleep,
            clock=clock,
            zoom_dump=zoom_dump,
            bar_dump=bar_dump,
            aim=aim,
            edge_finder=edges,
            step_out=config.edge_points.step_out,
            search=search,
            counted=True,
            on_look=Pictures(save, label).see,
            also_home=also_home,
            by_button=by_button,
        )
        return attack.run()

    return scout, fight


def make_ranked(
    config: Config,
    classifier: ScreenClassifier,
    *,
    run_id: str,
    halt: Callable[[], bool],
    save: Saver,
    once: bool = False,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    wall_clock: Callable[[], float] = time.time,
    templates_dir: Path | None = None,
    made: Callable[[RankedRoutine], None] = lambda _routine: None,
    not_ready: Callable[[], str] = lambda: "",
    castle: CastleWait | None = None,
) -> Callable[[Handler], Handler]:
    """For ``build_registry``, like ``farm.make_farm``: every file is loaded and checked here."""
    scout, fight = make_fight(
        config, classifier, save=save, sleep=sleep, clock=clock, templates_dir=templates_dir
    )

    def make_search(
        device: Device, *, expected: int | None, look_only: bool, began: Callable[[], None]
    ) -> RankedSearch:
        return RankedSearch(
            config.scout, scout, classifier, device, save=save, sleep=sleep, clock=clock,
            halt=halt, expected=expected, look_only=look_only, began=began,
        )  # fmt: skip

    def wrap(village: Handler) -> Handler:
        routine = RankedRoutine(
            config.village.settle_s, village, make_search, fight,
            StatusFile(config.logging.dir, run_id, wall_clock), once=once,
            not_ready=not_ready, castle=castle, halt=halt,
        )  # fmt: skip
        made(routine)
        return routine.handle

    return wrap
