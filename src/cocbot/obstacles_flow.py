"""One call of the obstacle routine: find, select, read the bar, "Remove", prove, deselect.

Every step takes fresh frames and sends a tap only when all its checks hold on them:

O1 the village is plain, a builder is free, the counters are readable (``Village.look``);
   something left selected is deselected and the call ends;
O2 the view is found, else the village is zoomed out once (``upgrade_zoom.ZoomOut``);
O3 the obstacles of the view, without the points remembered as something else and those
   where no map tap may go and the trees of an event (unless ``remove_event_trees``);
   kinds whose title is known come first;
O4 frames A and B show the village of O1 in one view with the obstacle where it was found;
   the obstacle is tapped;
O5 its bar is read until two looks in a row agree, ``bar_problem`` finds nothing;
O6 any other bar: deselect, remember the point, next target (``MAX_REJECTS`` end the call);
O7 frame C right before "Remove" shows the same bar with a builder still free; the removal
   is written to the log file, then "Remove" is tapped, once;
O8 the bar is gone and the storage fell by exactly the price on two looks in a row; then
   the call waits for the builder (one builder at a time);
O9 the last look shows the village with nothing selected.

On any screen but the village nothing is tapped. The gem counter falling ends everything.
"""

import logging
from collections.abc import Callable
from dataclasses import replace
from typing import NoReturn

from cocbot.collect import CollectLayout, detect_bubbles
from cocbot.device import Device
from cocbot.errors import UpgradeError
from cocbot.geometry import Frame, Point, Region
from cocbot.obstacles_bar import KIND_TITLES, ObstacleBar, bar_problem, read_bar, same_bar
from cocbot.obstacles_config import ObstaclesConfig
from cocbot.obstacles_look import SELECTED, Look, Village
from cocbot.obstacles_pay import Payment, Saver
from cocbot.obstacles_result import STOPS, ObstacleEnd, ObstacleResult, ObstacleStatus, Removed
from cocbot.obstacles_state import ObstacleLog
from cocbot.obstacles_tap import DryStop, ObstacleTapper
from cocbot.obstacles_vision import EVENT_KINDS, Obstacle, find_obstacles, still_there
from cocbot.state import Screen
from cocbot.supervisor import format_event
from cocbot.upgrade_free_grass import free_at, free_grass
from cocbot.upgrade_tap import OVERLAYS
from cocbot.upgrade_view import NO_VIEW, ViewFit
from cocbot.upgrade_zoom import NotZoomed, Passing, ZoomOut

log = logging.getLogger("cocbot.obstacles")

LOOK_S = 0.5
FIRST_LOOKS = 3
BAR_LOOKS = 5
DESELECT_TRIES = 3
MAX_REJECTS = 3
# Not paid today, but no mistake either: the kind is left for the call, others go on.
TOO_DEAR = ("over_price", "no_storage")
MAX_WITHHELD = 3
# Verdicts whose bar is saved: the crop shows what could not be read.
UNREAD = ("unknown_title", "price_unread")
# Title and buttons, no player name: what is saved of a bar.
BAR_CROP = Region(120, 512, 960, 148)


class ObstacleFlow:
    def __init__(
        self,
        device: Device,
        village: Village,
        collect: CollectLayout,
        cfg: ObstaclesConfig,
        memory: ObstacleLog,
        *,
        save: Saver,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        after_tap_s: float,
    ) -> None:
        self._device = device
        self._village = village
        self._collect = collect
        self._cfg = cfg
        self._memory = memory
        self._save = save
        self._sleep = sleep
        self._clock = clock
        self._after_tap_s = after_tap_s
        self._result = ObstacleResult()
        self._rejects = 0
        self._withheld = 0
        self._tap: ObstacleTapper = self._tapper(1)
        # True from an obstacle tap until a look shows no bar.
        self.selected = False
        # Whether the last look of a deselect showed the plain village.
        self._plain = True

    @property
    def taps(self) -> tuple[str, ...]:
        """What was sent so far (also after an error)."""
        return tuple(self._tap.taps)

    # -- the call ----------------------------------------------------------------------

    def run(self, limit: int) -> ObstacleResult:
        limit = min(limit, self._cfg.max_per_day - self._memory.removed_today())
        if limit < 1:
            return replace(self._result, reason="the daily limit is reached")
        self._tap = self._tapper(limit)
        try:
            self._call(limit)
            status, reason = self._verdict(), ""
        except ObstacleEnd as end:
            status, reason = end.status, end.reason
        except DryStop as stop:
            self.selected = False
            status, reason = ObstacleStatus.DRY_RUN, f"dry run: {stop} was not sent"
        status, reason = self._finish(status, reason)
        result = replace(self._result, status=status, reason=reason, taps=list(self._tap.taps))
        log.info(
            format_event(
                "obstacles_end",
                status=status.value,
                removed=len(result.removed),
                spent_gold=result.spent("gold"),
                spent_elixir=result.spent("elixir"),
                taps=len(result.taps),
                reason=reason or "-",
            )
        )
        return result

    def tidy(self) -> bool:
        """After a call that was cut off: take away a bar it may have left. Whether the
        village shows with nothing selected."""
        self._tap = self._tapper(1)
        self.selected = True
        return self._deselect()

    def _tapper(self, limit: int) -> ObstacleTapper:
        return ObstacleTapper(
            self._device,
            self._collect,
            limit,
            sleep=self._sleep,
            clock=self._clock,
            after_tap_s=self._after_tap_s,
        )

    def _verdict(self) -> ObstacleStatus:
        if self._result.removed:
            return ObstacleStatus.REMOVED
        return ObstacleStatus.DRY_RUN if self._result.would else ObstacleStatus.NOTHING

    def _call(self, limit: int) -> None:
        look = self._first_look()
        self._payment = Payment(
            self._village, look.hud["gems"], save=self._save, sleep=self._sleep, clock=self._clock
        )
        fit = self._view(look.frame)
        if not fit.ok:
            look, fit = self._zoom_out()
        targets = self._targets(look.frame, fit)
        passed: set[str] = set()
        while targets:
            done = len(self._result.removed) + len(self._result.would)
            if done >= limit or self._tap.left("obstacle") <= 0:
                return
            obstacle, reference = targets.pop(0)
            if obstacle.kind in passed:
                continue
            why = self._one(obstacle, reference, fit)
            untitled = why == "unknown_title" and not KIND_TITLES.get(obstacle.kind)
            if untitled or why in TOO_DEAR:
                passed.add(obstacle.kind)

    # -- O1 to O3 ----------------------------------------------------------------------

    def _first_look(self) -> Look:
        for number in range(FIRST_LOOKS):
            if number:
                self._sleep(LOOK_S)
            look = self._village.look()
            if not look.why:
                return look
        if look.why == SELECTED:
            # Not ours (or of a call that was cut off): it would stop the upgrades.
            self.selected = True
        raise ObstacleEnd(ObstacleStatus.NOT_READY, look.why)

    def _view(self, frame: Frame) -> ViewFit:
        return self._village.tapper.view(frame)

    def _zoom_out(self) -> tuple[Look, ViewFit]:
        def stuck(frame: Frame, why: str) -> NoReturn:
            self._lost(frame, why)

        tapper = self._village.tapper
        zoom = ZoomOut(tapper, self._device, self._device.size, self._sleep, self._clock, stuck)
        try:
            why = zoom.run()
        except NotZoomed as exc:
            raise ObstacleEnd(ObstacleStatus.ABORTED, str(exc)) from exc
        except (Passing, UpgradeError) as exc:
            raise ObstacleEnd(ObstacleStatus.SKIPPED, str(exc)) from exc
        finally:
            self._tap.zoomed(tapper.taps)
        if why:
            raise ObstacleEnd(ObstacleStatus.SKIPPED, why)
        look = self._village.look()
        if look.why:
            raise ObstacleEnd(ObstacleStatus.SKIPPED, look.why)
        fit = self._view(look.frame)
        if not fit.ok:
            raise ObstacleEnd(ObstacleStatus.NO_VIEW, NO_VIEW)
        return look, fit

    def _targets(self, frame: Frame, fit: ViewFit) -> list[tuple[Obstacle, tuple[float, float]]]:
        found = find_obstacles(frame, fit, detect_bubbles(frame, self._collect))
        targets, blocked, remembered, kept = [], 0, 0, 0
        for obstacle in found:
            reference = obstacle.reference(fit)
            titles = KIND_TITLES.get(obstacle.kind, ())
            if obstacle.kind in EVENT_KINDS and not self._cfg.remove_event_trees:
                kept += 1
            elif self._tap.map_problem(obstacle.point):
                blocked += 1
            elif self._memory.rejected(obstacle.kind, reference, titles, dry_run=self._cfg.dry_run):
                remembered += 1
            else:
                targets.append((obstacle, reference))
        kinds = sorted({o.kind for o in found})
        log.info(
            format_event(
                "obstacles_found",
                total=len(found),
                blocked=blocked,
                remembered=remembered,
                kept=kept,
                kinds=",".join(f"{k}:{sum(o.kind == k for o in found)}" for k in kinds) or "-",
            )
        )
        # What can be removed comes first; a dry run looks at the unknown titles first (one
        # of each kind, to cut them). Within each half the best score stays first.
        dry = self._cfg.dry_run
        return sorted(targets, key=lambda target: bool(KIND_TITLES.get(target[0].kind)) == dry)

    # -- O4 to O6 ----------------------------------------------------------------------

    def _one(self, obstacle: Obstacle, reference: tuple[float, float], fit: ViewFit) -> str:
        """One target. Why it was not removed ("" when it was, or would have been)."""
        self._tap.pause("obstacle")
        for _ in ("A", "B"):
            why = self._still(obstacle, reference, fit)
            if why:
                return self._withhold("obstacle", why)
        # Set before the tap: an error out of it may leave the bar open.
        self.selected = True
        self._tap.obstacle(obstacle.kind, obstacle.point)
        bar, why = self._read_bar(obstacle)
        if why:
            self._reject(obstacle, reference, bar, why)
            return why
        assert bar.price is not None and bar.resource is not None
        item = Removed(obstacle.kind, bar.title, bar.resource, bar.price)
        self._remove(obstacle, reference, bar, item)
        return ""

    def _still(self, obstacle: Obstacle, reference: tuple[float, float], fit: ViewFit) -> str:
        look = self._village.look()
        if look.why:
            return look.why
        now = self._view(look.frame)
        if not now.ok:
            return NO_VIEW
        if not fit.same_view(now, Point(round(reference[0]), round(reference[1]))):
            return "the view moved"
        return "" if still_there(look.frame, now, obstacle) else f"the {obstacle.kind} is not seen"

    def _withhold(self, kind: str, why: str) -> str:
        log.info(format_event("obstacles_tap_withheld", kind=kind, why=why))
        self._withheld += 1
        if self._withheld >= MAX_WITHHELD:
            raise ObstacleEnd(
                ObstacleStatus.SKIPPED, f"{self._withheld} taps withheld, last: {why}"
            )
        return why

    def _read_bar(self, obstacle: Obstacle) -> tuple[ObstacleBar, str]:
        """The bar two looks in a row agreed on and why it must not be paid ("": it may)."""
        last: tuple[ObstacleBar, str] | None = None
        bar, why = None, "unstable"
        for number in range(BAR_LOOKS):
            if number:
                self._sleep(LOOK_S)
            look = self._village.look(selected=True)
            if look.selected is None:
                last = None
                continue
            bar = read_bar(look.frame)
            if not look.selected:
                problem = "no_bar"
            elif look.why:
                problem = "not_ready"
            else:
                problem = self._bar_problem(bar, obstacle, look)
            agreed = last is not None and last[1] == problem and same_bar(last[0], bar)
            last = (bar, problem)
            why = problem if agreed else "unstable"
            # A bar that is not there yet, or not complete yet, is looked at to the end.
            if agreed and (not problem or (bar.removes == 1 and problem != "not_ready")):
                break
        if bar is None or look.selected is None:
            self._lost(look.frame, f"after the obstacle tap: {look.why}")
        log.info(
            format_event(
                "obstacles_bar",
                kind=obstacle.kind,
                title=bar.title or "?",
                resource=bar.resource or "-",
                price="-" if bar.price is None else bar.price,
                verdict=why or "ok",
            )
        )
        if why in UNREAD or (self._cfg.dry_run and bar.removes):
            self._save(BAR_CROP.crop(look.frame), f"obstacle_bar_{obstacle.kind}")
        return bar, why

    def _bar_problem(self, bar: ObstacleBar, obstacle: Obstacle, look: Look) -> str:
        return bar_problem(
            bar,
            obstacle.kind,
            max_price=self._cfg.max_price_of(obstacle.kind),
            storages=look.hud,
            reserve=self._cfg.reserve,
        )

    def _reject(
        self, obstacle: Obstacle, reference: tuple[float, float], bar: ObstacleBar, why: str
    ) -> None:
        log.info(
            format_event(
                "obstacles_rejected",
                kind=obstacle.kind,
                x=obstacle.point.x,
                y=obstacle.point.y,
                why=why,
            )
        )
        self._memory.reject(obstacle.kind, reference, why, KIND_TITLES.get(obstacle.kind, ()))
        self._away()
        if why == "unknown_title" and not KIND_TITLES.get(obstacle.kind):
            return  # expected, and once a day per kind
        if why in TOO_DEAR:
            return
        self._rejects += 1
        if self._rejects >= MAX_REJECTS:
            raise ObstacleEnd(
                ObstacleStatus.REJECTED, f"{self._rejects} targets rejected, last: {why}"
            )

    # -- O7 and O8 ---------------------------------------------------------------------

    def _remove(
        self,
        obstacle: Obstacle,
        reference: tuple[float, float],
        bar: ObstacleBar,
        item: Removed,
    ) -> None:
        look = self._village.look(selected=True)
        now = read_bar(look.frame) if not look.why else None
        why = look.why
        if now is not None and not why:
            why = self._bar_problem(now, obstacle, look)
            why = why or ("" if same_bar(bar, now) else "the bar changed")
        if why or now is None:
            self._withhold("remove", why)
            self._away()
            return
        event = {"kind": item.kind, "title": item.title, "resource": item.resource}
        if self._cfg.dry_run:
            log.info(format_event("obstacles_would_remove", **event, price=item.price))
            self._result.would.append(item)
            self._memory.reject(obstacle.kind, reference, "dry_run")
            self._away()
            return
        try:
            self._memory.record_removal()
        except OSError as exc:
            self._away()
            raise ObstacleEnd(ObstacleStatus.REFUSED, f"the log cannot be written: {exc}") from exc
        started = self._clock()
        self._tap.remove(now)
        if not self._payment.proven(look, item):
            self._away()
            raise ObstacleEnd(ObstacleStatus.REFUSED, "the bar stayed and nothing was paid")
        self.selected = False
        self._result.removed.append(item)
        back = self._payment.builder_back(obstacle, look.free or 0, self._cfg.verify_s)
        log.info(
            format_event(
                "obstacles_removed",
                **event,
                price=item.price,
                took_s=round(self._clock() - started, 1),
                builder_back=back,
            )
        )
        if not back:
            raise ObstacleEnd(ObstacleStatus.REMOVED, "the builder is still at work")

    # -- deselect and O9 ---------------------------------------------------------------

    def _away(self) -> None:
        if not self._deselect():
            # Something over the village (a popup) passes: the routine tidies up after it.
            status = ObstacleStatus.NOT_HOME if self._plain else ObstacleStatus.SKIPPED
            raise ObstacleEnd(status, "the selection stayed")

    def _deselect(self) -> bool:
        """Tap open grass until no bar is shown; whether the village shows none."""
        for number in range(DESELECT_TRIES):
            if number:
                self._sleep(LOOK_S * 2)
            self._tap.pause("deselect")
            look = self._village.look(selected=True)
            self._plain = look.selected is not None
            if not self._plain:
                continue
            if not look.selected:
                self.selected = False
                return True
            safe, exclusions = self._collect.safe_region, self._collect.exclusions
            spot = free_grass(look.frame, safe, exclusions)
            again = self._village.look(selected=True)
            if spot is None or not again.selected or not free_at(again.frame, spot):
                log.info(format_event("obstacles_tap_withheld", kind="deselect", why="no grass"))
                continue
            if self._tap.left("deselect") <= 0:
                break
            self._tap.deselect(spot)
            log.info(format_event("obstacles_deselect", x=spot.x, y=spot.y))
            after = self._village.look()
            self._plain = after.selected is not None
            if after.selected is False:
                self.selected = False
                return True
        return False

    def _lost(self, frame: Frame, why: str) -> NoReturn:
        """Another screen than the village: no input. A disconnect, a popup or a system
        dialog passes (the supervisor deals with it); any other ends the routine."""
        self._save(frame, "obstacles_stuck")
        screen = self._village.tapper.screen(frame)
        if screen in OVERLAYS:
            raise ObstacleEnd(ObstacleStatus.SKIPPED, f"{why} ({screen.value})")
        raise ObstacleEnd(ObstacleStatus.STUCK, f"{why} ({screen.value})")

    def _finish(self, status: ObstacleStatus, reason: str) -> tuple[ObstacleStatus, str]:
        """O9: a call that may have left something selected takes it away first."""
        if not self.selected:
            return status, reason
        frame = self._village.tapper.shot()
        screen = self._village.tapper.screen(frame)
        if screen is not Screen.VILLAGE:
            # Nothing may be tapped here. ``selected`` stays set: the routine tidies up on
            # the next village tick, before anything else runs.
            return status, reason
        try:
            if self._deselect():
                return status, reason
        except DryStop:
            self.selected = False
            return status, reason
        if status in (ObstacleStatus.UNVERIFIED, ObstacleStatus.DANGER):
            return status, f"{reason}; the selection stayed"
        joined = f"{reason}; " if reason else ""
        if not self._plain and status not in STOPS:
            return ObstacleStatus.SKIPPED, f"{joined}the selection stayed"
        return ObstacleStatus.NOT_HOME, f"{joined}the selection stayed"
