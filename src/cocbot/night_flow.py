"""One trip to the night village: there, the wanted parts, and always back.

The order: the boat, the star bonus window when it is open, bubbles, the elixir cart,
upgrades, the laboratory, the free boost, battles, collecting and upgrades once more after
them, the boat home. Whatever ends the trip once it has begun (an unknown screen, a refused
input, an error of a reader or of the device), the way home is tried. Only a locked session
or a minimized window goes straight up: no input would arrive; ``away`` then says that
``tidy`` has to bring the game home later.
"""

import logging
import time
from collections.abc import Callable
from enum import StrEnum

from cocbot import scaled
from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked, UpgradeError, VisionError, WindowMinimized
from cocbot.handlers import DryRunDevice
from cocbot.night_collect import NightCollector
from cocbot.night_config import NightConfig
from cocbot.night_hand import LOOK_S, NightHand, Saver
from cocbot.night_layout import FRAME
from cocbot.night_result import STOPS, BattleSummary, NightEnd, NightResult, NightStatus
from cocbot.night_state import NightLog
from cocbot.night_tap import DryStop, NightError, NightTapper
from cocbot.night_travel import NIGHT_ARRIVAL, NightTravel
from cocbot.night_upgrade import NightUpgrader
from cocbot.night_vision import night_resources, night_village_shown, star_bonus_okay
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_run import load_upgrade_files
from cocbot.upgrade_tap import NOTHING, OVERLAYS, UpgradeTapper
from cocbot.upgrade_zoom import NotZoomed, Passing, ZoomOut
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.night")

# Fights up to that many battles; starts and ends in the plain night village.
Battles = Callable[[int], BattleSummary]
# So often the amounts are looked at for the log: on arrival they count up for a second.
AMOUNT_LOOKS = 4


class Part(StrEnum):
    COLLECT = "collect"
    CART = "cart"
    UPGRADE = "upgrade"
    LAB = "lab"
    CLOCK = "clock"
    BATTLE = "battle"


def configured_parts(cfg: NightConfig) -> frozenset[Part]:
    wanted = {
        Part.COLLECT: cfg.collect,
        Part.CART: cfg.elixir_cart,
        Part.UPGRADE: cfg.upgrade,
        Part.LAB: cfg.lab,
        Part.CLOCK: cfg.clock_tower,
        Part.BATTLE: cfg.attack,
    }
    return frozenset(part for part, on in wanted.items() if on)


class NightFlow:
    """One instance per trip. ``battles`` None: this trip cannot fight."""

    def __init__(
        self, hand: NightHand, travel: NightTravel, battles: Battles | None = None
    ) -> None:
        self.hand = hand
        self.travel = travel
        self.battles = battles
        self.collector = NightCollector(hand, travel)
        self.upgrader = NightUpgrader(hand, travel)
        # The game may stand in the night village.
        self.away = False

    @property
    def taps(self) -> tuple[str, ...]:
        return tuple(self.hand.tapper.sent)

    def run(self, parts: frozenset[Part], battles: int) -> NightResult:
        result = self.hand.result
        broken: BotError | None = None
        try:
            self._trip(parts, battles)
            result.status = NightStatus.DONE if result.useful else NightStatus.NOTHING
        except DryStop as stop:
            # The device is dry: nothing was sent, so there is no way to go back.
            result.status, result.reason = NightStatus.DRY, f"the first input: {stop}"
            self.away = False
            return self._done(result)
        except NightEnd as end:
            result.status, result.reason = end.status, end.reason
        except NightError as exc:
            result.status, result.reason = NightStatus.LOST, str(exc)
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            broken = exc
        if self.away:
            self._home(result)
        self._done(result)
        if broken is not None:
            raise broken
        return result

    def tidy(self) -> bool:
        """The way home after a trip that was cut off."""
        try:
            home = self.travel.back()
        except NightEnd as end:
            log.warning(format_event("night_not_home") + f" - {end.reason}")
            home = False
        self.away = not home
        return home

    # -- the trip --------------------------------------------------------------------------
    def _trip(self, parts: frozenset[Part], battles: int) -> None:
        hand = self.hand
        # From the first tap on the boat on: a trip that failed before it sent anything
        # leaves the game where it was.
        self.away = hand.screen(hand.frame()) in NIGHT_ARRIVAL
        try:
            self.travel.go()
        finally:
            self.away = self.away or bool(hand.tapper.sent)
        self.away = True
        try:
            hand.memory.trip()
        except OSError as exc:
            raise NightEnd(NightStatus.UNREADABLE, f"night.json: {exc}") from exc
        self._star_bonus()
        self._log_amounts("start")
        fights = self._fights(parts, battles)
        self._gather(parts)
        self._build(parts, battle_planned=fights > 0)
        if Part.CLOCK in parts and not scaled.wide():  # its bar was never seen on 16:9
            self.collector.clock_tower()
        if fights > 0 and self.battles is not None:
            summary = self.battles(fights)
            hand.result.battles += summary.fought
            hand.result.stars += summary.stars
            self._star_bonus()
            if summary.fought:
                self._gather(parts)
            # The battle machine may be upgraded now, also when no battle came about.
            self._build(parts, battle_planned=False)
            if summary.no_opponent:
                raise NightEnd(NightStatus.NO_OPPONENT, "the game found no opponent")

    def _fights(self, parts: frozenset[Part], battles: int) -> int:
        if Part.BATTLE not in parts or battles <= 0:
            return 0
        if self.battles is None:
            self.hand.note("battles: not available")
            return 0
        left = self.hand.config.max_battles_per_day - self.hand.memory.battles_today()
        if left <= 0:
            self.hand.note("battles: the limit of the day is reached")
        return max(min(battles, left), 0)

    def _star_bonus(self) -> None:
        """ "Star Bonus!" lies over the village on arrival or after a battle: Okay."""
        hand = self.hand
        if hand.screen(hand.frame()) is Screen.NIGHT_STAR_BONUS:
            hand.close("bonus_okay", star_bonus_okay, Screen.NIGHT_VILLAGE)

    def _gather(self, parts: frozenset[Part]) -> None:
        if Part.COLLECT in parts:
            self.collector.bubbles()
        if Part.CART in parts and not scaled.wide():
            self.collector.cart()
        elif Part.CART in parts:
            # Its window was never seen on 16:9. One that is not known ends the whole trip.
            self.hand.note("elixir cart: not ready on a 16:9 screen yet")

    def _build(self, parts: frozenset[Part], *, battle_planned: bool) -> None:
        if scaled.wide() and {Part.UPGRADE, Part.LAB} & parts:
            self.hand.note("upgrades: not ready on a 16:9 screen yet")
            return
        if Part.UPGRADE in parts:
            self.upgrader.run(battle_planned=battle_planned)
        if Part.LAB in parts:
            self.upgrader.research()

    def _log_amounts(self, when: str) -> None:
        """Gold and elixir there, for the log only: each as two looks in a row show it, else
        "unknown". Nothing depends on it, so an error of the device is left to the next step."""
        hand, last = self.hand, {}
        known: dict[str, int] = {}
        try:
            for look in range(AMOUNT_LOOKS):
                if look:
                    hand.sleep(LOOK_S)
                frame, seen = hand.frame(), {}
                if night_village_shown(frame):
                    have = night_resources(frame)
                    seen = {"gold": have.gold, "elixir": have.elixir}
                for kind, amount in seen.items():
                    if amount is not None and amount == last.get(kind):
                        known[kind] = amount
                    elif amount is not None and amount != known.get(kind):
                        known.pop(kind, None)  # it still counts: the older pair is outdated
                if len(known) == 2:
                    break
                last = seen
        except BotError:
            pass
        amounts = {kind: known.get(kind, "unknown") for kind in ("gold", "elixir")}
        log.info(format_event("night_resources", when=when, **amounts))

    # -- the end ---------------------------------------------------------------------------
    def _home(self, result: NightResult) -> None:
        """Back to the home village; not there is worse than how the trip itself ended."""
        self._log_amounts("end")
        why = "the way home was not found"
        try:
            home = self.travel.back()
        except DryStop as stop:
            self.away = False
            result.status, result.reason = NightStatus.DRY, f"the first input: {stop}"
            return
        except NightEnd as end:
            home, why = False, end.reason
        except NightError as exc:
            home, why = False, str(exc)
        self.away = not home
        if home:
            return
        reason = "; ".join(part for part in (result.reason, why) if part)
        if result.status not in STOPS:
            popup = self.hand.screen(self.hand.frame()) in OVERLAYS
            result.status = NightStatus.SKIPPED if popup else NightStatus.STUCK
        result.reason = reason

    def _done(self, result: NightResult) -> NightResult:
        result.taps = self.taps
        log.info(
            format_event(
                "night_trip",
                status=result.status.value,
                collected=len(result.collected),
                upgrades=len(result.upgrades),
                battles=result.battles,
                inputs=len(result.taps),
            )
            + (f" - {result.reason}" if result.reason else "")
        )
        return result


def make_flow_factory(
    config: Config,
    night: NightConfig,
    classifier: ScreenClassifier,
    memory: NightLog,
    *,
    save: Saver,
    battles: Callable[[NightHand], Battles] | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> Callable[[Device], NightFlow]:
    """``night.dry_run`` makes every device dry. ``battles`` builds the fights of a trip."""
    if config.size != FRAME:
        raise VisionError(f"the night village is known on {FRAME} frames only, not {config.size}")
    files = load_upgrade_files(config)

    def factory(device: Device) -> NightFlow:
        if night.dry_run:
            device = DryRunDevice(device)
        # Its looks at the home village and the zoom-out there; it buys nothing.
        eyes = UpgradeTapper(
            device, classifier, files.layout, files.village.collect, clock, cost_cap=0
        )
        hand = NightHand(
            device=device,
            tapper=NightTapper(device, sleep),
            classifier=classifier,
            config=night,
            memory=memory,
            save=save,
            sleep=sleep,
            clock=clock,
        )

        def zoom_out() -> str:
            """ "" once the home village is zoomed out, else why not."""
            stuck = lambda frame, why: hand.lost(frame, why)  # noqa: E731
            zoom = ZoomOut(eyes, device, device.size, sleep, clock, stuck)
            try:
                return zoom.run()
            except (NotZoomed, Passing, UpgradeError) as exc:
                return f"zoom-out: {exc}"

        travel = NightTravel(
            hand, lambda frame: eyes.home(frame, selected=NOTHING, view=False), zoom_out
        )
        return NightFlow(hand, travel, None if battles is None else battles(hand))

    return factory
