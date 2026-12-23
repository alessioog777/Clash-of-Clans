"""The zoom-out proof of a battle (``attack_battle``, step 2), as a part of ``Battle``.

Zoom out as far as it goes and prove it: a notch in and the turn out must each move the
view (the game takes the wheel), then test turns out follow until one does not move the
view, at most ``MAX_ZOOM_TESTS``. The view at rest after each turn is kept for the
``dump`` callback when the proof fails.
"""

import logging
from collections.abc import Callable

import numpy as np

from cocbot.attack_layout import (
    MAX_ZOOM_TESTS,
    ZOOM_IN_NOTCHES,
    ZOOM_OUT_NOTCHES,
    ZOOM_TEST_NOTCHES,
    AttackLayout,
    view_change,
    view_moved,
    view_signature,
)
from cocbot.attack_plan import Timing
from cocbot.attack_tap import AttackTapper, Outcome, Sight
from cocbot.geometry import Frame
from cocbot.supervisor import format_event

log = logging.getLogger("cocbot.attack")

# A slow machine takes few looks in ``zoom_settle_s`` (live 23.12.: 3 in 4 s, the view had
# rested since the second): the wait ends only after this many, or after SLOW_FACTOR times
# as long.
REST_LOOKS = 7
SLOW_FACTOR = 3


class PlanStopped(Exception):
    """The plan was given up; the message says why."""


class ZoomOut:
    """The zoom-out methods of ``Battle``, which sets every attribute named here."""

    _tapper: AttackTapper
    _layout: AttackLayout
    _timing: Timing
    _sleep: Callable[[float], None]
    _clock: Callable[[], float]
    _dump: Callable[[list[tuple[str, Frame]]], None] | None
    _view: np.ndarray | None
    _sent: bool
    rest_frames: list[tuple[str, Frame]]

    def _sight(self) -> Sight:
        raise NotImplementedError

    def _try(self, action: Callable[[], Outcome]) -> Outcome:
        raise NotImplementedError

    def _rest(self, label: str) -> np.ndarray | None:
        """The signature of the view once three looks in a row show the same; its last
        frame is kept in ``rest_frames`` (the last three when it does not come to rest)."""
        started = self._clock()
        wait_s = self._timing.zoom_settle_s
        pause = max(self._timing.poll_interval_s, 0.4)
        views: list[np.ndarray | None] = []
        shots: list[Frame] = []
        while True:
            self._sleep(pause)
            shots = [*shots[-2:], self._sight().frame]
            views.append(view_signature(shots[-1], self._layout.size))
            if len(views) >= 3 and not any(
                view_moved(a, b) is not False
                for a, b in ((views[-3], views[-2]), (views[-2], views[-1]), (views[-3], views[-1]))
            ):
                self.rest_frames.append((label, shots[-1]))
                return views[-1]
            waited = self._clock() - started
            if waited >= wait_s * (1 if len(views) >= REST_LOOKS else SLOW_FACTOR):
                self.rest_frames.extend(
                    (f"{label}-moving{n}", shot) for n, shot in enumerate(shots)
                )
                raise PlanStopped("the view of the enemy village did not come to rest")

    def _compared(self, notches: int, before: np.ndarray | None, label: str) -> bool | None:
        """Turn the wheel, wait for the view to rest and log how much it changed: whether
        it moved; None also when no turn could be sent (``self._sent`` is False then)."""
        tapper = self._tapper
        self._sent = self._try(lambda: tapper.zoom(notches)).sent
        if not self._sent:
            return None
        self._view = self._rest(label)
        change = view_change(before, self._view)
        median, share = ("-", "-") if change is None else (f"{change[0]:.1f}", f"{change[1]:.2f}")
        moved = view_moved(before, self._view)
        log.info(
            format_event(
                "attack_zoom_view", notches=notches, median=median, share=share, moved=moved
            )
        )
        return moved

    def _turned(self, notches: int, before: np.ndarray | None) -> np.ndarray | None:
        """Turn the wheel and return the view at rest after it, which must differ from
        ``before``: posted input has been swallowed by the game, and a wheel that does
        nothing looks exactly like a view that cannot zoom out any further."""
        label = f"in{notches}" if notches > 0 else f"out{-notches}"
        moved = self._compared(notches, before, label)
        if not self._sent:
            raise PlanStopped("the mouse wheel could not be turned")
        if moved is not True:
            raise PlanStopped(
                f"a turn of the mouse wheel ({notches:+d}) did not move the view: "
                "nothing is deployed"
            )
        return self._view

    def _zoom_out(self) -> None:
        """Zoom out and prove it; the frames at rest go to ``dump`` when the proof fails."""
        self.rest_frames = []
        try:
            self._prove_zoomed_out()
        except PlanStopped:
            if self._dump is not None:
                self._dump(list(self.rest_frames))
            raise
        finally:
            # Full frames: not kept through the battle.
            self.rest_frames = []

    def _prove_zoomed_out(self) -> None:
        closer = self._turned(ZOOM_IN_NOTCHES, self._rest("start"))
        before = self._turned(ZOOM_OUT_NOTCHES, closer)
        for number in range(1, MAX_ZOOM_TESTS + 1):
            moved = self._compared(ZOOM_TEST_NOTCHES, before, f"test{number}")
            if not self._sent:
                break
            if moved is False:
                log.info(format_event("attack_zoomed_out", tests=number))
                return
            before = self._view
        raise PlanStopped("the enemy village is not known to be zoomed out: nothing is deployed")
