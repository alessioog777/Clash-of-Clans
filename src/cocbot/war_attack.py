"""The one attack on the base the user picked, from its open panel on the Battle Day.

``AttackHand`` first looks at the army from the village (menu, "Edit Army", back) and only goes
on when it is full. Then it does what ``war_target`` does. Only a panel that is "found" is
attacked, never one whose name is not sure. ``WarSearch`` taps its "Attack!" and waits for the
enemy village, and ``ranked_run.make_fight`` plays the battle: one that counts, played to its
end, never surrendered.

Until 29.12.2026 nothing behind that "Attack!" had been seen. The first attack went as the ranked
battles do: the army window (its own army must be full again), the question "Confirm Attack",
clouds, the enemy village. There is no other opponent, so nothing here knows "Next". Whatever is
none of these is saved and not tapped. The result has "War Map" where the others have "Return
Home" (``battle_result``): it leads to the enemy map with the panel still open, which ends the
battle (``back_on_war``), and ``WarHand`` goes home from there.

A slow server may begin the battle long after the tap, and a tap that is repeated too early then
lands in it. So everything gets ``WAIT_S`` before it is tapped again or given up. Only the army
window or the question that was closed proves that nothing has begun; a panel or a map that just
stays does not ("attack_unsure"). A battle that shows on the way home is played (``called_away``).

The note on the disk (``war_attack_file``) is made right before the first tap on "Attack!".
"""

import logging
from collections.abc import Callable
from dataclasses import dataclass, field, replace

from cocbot.attack import AttackResult, AttackStatus
from cocbot.battle_layout import MAP_SCREENS
from cocbot.castle_look import Fill, castle_fill
from cocbot.castle_request import ASK, FIELD, SEND, CastleRequest, CastleStatus
from cocbot.castle_request import _Stop as ArmyStop
from cocbot.config import Config, ScoutConfig
from cocbot.device import Device, sends_input
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.events import error_text, format_event
from cocbot.geometry import Frame, Point
from cocbot.handlers import DryRunDevice
from cocbot.loot import Loot
from cocbot.night_hand import Saver, near
from cocbot.ranked_look import RankedArmy, army_counts, confirm_shown
from cocbot.ranked_run import make_fight
from cocbot.ranked_search import RankedSearch, _Stop
from cocbot.ranked_tap import CONFIRM, START, RankedButton, RankedTapper, TapRecord, ranked_buttons
from cocbot.scout import ScoutedEnemy, ScoutResult, ScoutStatus
from cocbot.scout_layout import ScoutLayout
from cocbot.scout_tap import no_effect
from cocbot.state import Screen
from cocbot.vision import Classification, ScreenClassifier
from cocbot.war_attack_file import AttackNote, begin_note, end_note
from cocbot.war_attack_look import SEARCH, attack_button
from cocbot.war_files import TargetCode, WarPick
from cocbot.war_hand import HOME_S, OPEN_S, SAME_PX, WarEnd, WarStatus
from cocbot.war_look import WarPhase, war_look
from cocbot.war_names import same_title, same_war
from cocbot.war_question import WarQuestions
from cocbot.war_target import TargetHand
from cocbot.war_team import WarPanel, clan_names, war_panel

log = logging.getLogger("cocbot.war")

Proof = Callable[[Frame], bool]
# "Attack!" of the army window, if one opens behind the panel.
WINDOW = "war_window"
# So long the panel, the war map, the army window or the question may stay after "Attack!".
WAIT_S = 60.0
# So long two equal looks at the army are waited for, and a button that is not certain.
ARMY_S, AIM_S = 4.0, 3.0


def on_war_screen(frame: Frame) -> bool:
    return war_look(frame) is not None


def back_on_war(frame: Frame) -> bool:
    """A war screen without the question, which may leave the header of the map to be seen."""
    return on_war_screen(frame) and not confirm_shown(frame)


def army_is_full(frame: Frame) -> bool:
    army = army_counts(frame)
    return army is not None and army.full


class ArmyLook(CastleRequest):
    """The army of the editor. Its way there and back is the one of the clan castle; it has no
    button to ask for troops."""

    without = frozenset({ASK, FIELD, SEND})
    halted = False
    # Only told: an attack does not wait for the troops of the clan.
    castle = Fill.UNKNOWN
    why = ""

    def read(self) -> tuple[RankedArmy | None, bool]:
        """(the army, None when it was not read; whether the village is shown again)."""
        army = None
        try:
            self._open()
            army = self._counts()
        except ArmyStop as stop:
            self.halted, self.why = stop.status is CastleStatus.HALTED, stop.reason
        except (SessionLocked, WindowMinimized):
            raise
        except BotError as exc:
            self.why = error_text(exc)
        return army, self._leave()

    def _counts(self) -> RankedArmy | None:
        until = self._clock() + ARMY_S
        last: RankedArmy | None = None
        while True:
            self._obey()
            frame = self._device.screenshot()
            now = army_counts(frame) if self._is(frame, Screen.ARMY_EDITOR) else None
            late = self._clock() >= until
            if now is not None and now == last and (now.full or late):
                self.castle = castle_fill(frame)
                return now
            if late and self._clock() >= until + ARMY_S:
                return None
            last = now
            self._sleep(0.3)


def war_buttons(scout: ScoutLayout, at: Point, ready: Proof) -> dict[str, RankedButton]:
    """``START`` is "Attack!" of the panel at ``at``. No screen of the classifier is a panel, so
    ``ready`` alone proves it. The others are those of the ranked battles."""
    known = ranked_buttons(scout)
    window = known[START]
    return {
        START: RankedButton(Screen.UNKNOWN, at, SEARCH, 2, ready),
        WINDOW: RankedButton(window.screen, window.tap, window.rect, 2, army_is_full),
        CONFIRM: replace(known[CONFIRM], most=2),
        **{name: known[name] for name in ("ranked_cancel", "close_window", "close_menu")},
    }


class WarSearch(RankedSearch):
    """From the open panel to the enemy village. ``begun`` is what it is for the ranked battles:
    an attack of the war may be used up. ``late``: "Attack!" was tapped by another one, and a
    battle was seen after that: it is only waited for."""

    def __init__(
        self,
        cfg: ScoutConfig,
        layout: ScoutLayout,
        classifier: ScreenClassifier,
        device: Device,
        *,
        at: Point,
        ready: Proof,
        save: Saver,
        sleep: Callable[[float], None],
        clock: Callable[[], float],
        halt: Callable[[], bool],
        began: Callable[[], None],
        late: bool = False,
    ) -> None:
        super().__init__(
            cfg, layout, classifier, device, sleep=sleep, clock=clock, halt=halt, began=began,
            save=lambda frame, label: save(frame, label.replace("ranked", "war_battle", 1)),
        )  # fmt: skip
        self._buttons = war_buttons(layout, at, ready)
        self._tapper = RankedTapper(
            device, classifier, self._buttons, clock, cfg.tap_min_interval_s
        )
        self._late = self.begun = late
        self._questions = WarQuestions(self._buttons)
        self._window_done = self._question_kept = False
        self._map_since: float | None = None

    def _walk(self, result: ScoutResult) -> None:
        if self._late:
            self.begun_at = self._clock()
            seen = Classification(Screen.UNKNOWN, 0.0, ())
        else:
            self._obey()
            seen = self._strike(START)
        self._await_enemy(seen)
        result.enemies.append(ScoutedEnemy(1, Loot(), True))
        raise _Stop("the base was picked by the user", ScoutStatus.ACCEPTED)

    def _obey(self) -> None:
        if self._halt():
            self.halted = True
            raise _Stop("asked to stop")

    def _strike(self, name: str) -> Classification:
        """Tap "Attack!" until it is gone for two looks; what then showed."""
        button = self._buttons[name]
        for _ in range(button.most):
            if not self._sent(name):
                return Classification(Screen.UNKNOWN, 0.0, ())
            deadline = self._clock() + WAIT_S
            gone = 0
            while self._clock() < deadline or gone:
                self._sleep(self._cfg.poll_interval_s)
                frame, seen = super()._look_on()
                there = frame is None or (seen.screen is button.screen and button.proof(frame))
                gone = 0 if there else gone + 1
                if gone >= 2:
                    return seen
            log.warning(format_event("war_tap_ignored", button=name))
        # ``run`` closes the window: then nothing has begun. The panel says nothing about that.
        self._ignored = name == WINDOW
        raise _Stop(no_effect(name))

    def _sent(self, name: str) -> bool:
        """Whether the tap went out. False: the button is gone after an earlier one."""
        give_up = self._clock() + AIM_S
        while True:
            try:
                tapped, seen = self._tapper.press(name, self._begin)
            except SessionLocked:
                raise
            except BotError as exc:
                if not self.begun:
                    raise
                log.warning(format_event("war_tap_failed", error=error_text(exc)))
                return True  # it may have arrived all the same
            if tapped:
                if not sends_input(self._device):
                    raise _Stop(f"dry run: {name!r} would be tapped", ScoutStatus.DRY_RUN)
                return True
            if self._clock() >= give_up:
                if self.begun:
                    return False
                raise _Stop(f"{name!r} is not certain any more (screen: {seen.screen.value})")
            self._sleep(self._cfg.poll_interval_s)

    def _look_on(self, before: Frame | None = None) -> tuple[Frame | None, Classification]:
        """Every look while the enemy village is waited for (``_await_enemy``)."""
        frame, seen = super()._look_on(before)
        if frame is None or frame is before:
            return frame, seen
        if seen.screen is Screen.ARMY_WINDOW and not self._window_done:
            self._window_done = True
            self._through_window()
            return super()._look_on(frame)
        if self._asked(frame, seen) and not self._question_kept:
            self._question_kept = True
            self._save(frame, "ranked_question")
        if seen.screen is not Screen.UNKNOWN or not back_on_war(frame):
            self._map_since = None
        elif self._map_since is None:
            self._map_since = self._clock()
        elif self._clock() - self._map_since >= WAIT_S:
            self._save(frame, "ranked_map")
            raise _Stop("the war map stays: no battle was seen")
        return frame, seen

    def _asked(self, frame: Frame | None, seen: Classification) -> bool:
        return super()._asked(frame, seen) and self._questions.look(frame)

    def _answers(self) -> list[TapRecord]:
        return self._questions.answers(self._tapper.taps)

    def _confirm(self) -> bool:
        """A question gets its time, too, before it is answered again or cancelled."""
        sent = self._answers()
        waits = bool(sent) and self._clock() - sent[-1].at < WAIT_S
        return not waits and super()._confirm()

    def _through_window(self) -> None:
        """The army window stands there, so nothing has begun yet. Only a full army goes on."""
        self.begun, self.begun_at = False, None
        army = self.army = self._twice(self._window_army, lambda a: a.full)
        said = None if army is None else (army.heroes, army.camps, army.spells)
        log.info(format_event("war_army", at="window", counts=said))
        if army is None or not army.full:
            self._save(self._device.screenshot(), "ranked_army")
            self.refused = army is not None and bool(army.missing)
            missing = "" if army is None else army.missing
            raise _Stop(f"the army is not full: {missing}" if missing else
                        "it could not be read whether the army is full")  # fmt: skip
        self._obey()
        self._strike(WINDOW)

    def _window_army(self, frame: Frame) -> RankedArmy | None:
        shown = self._classifier.shows(frame, {Screen.ARMY_WINDOW})
        return army_counts(frame) if shown else None

    def _is_out(self, frame: Frame, seen: Classification) -> bool:
        """On the war map too: from there ``WarHand`` goes home."""
        return super()._is_out(frame, seen) or (
            seen.screen is Screen.UNKNOWN and back_on_war(frame)
        )


@dataclass
class AttackHand(TargetHand):
    """``TargetHand`` that attacks what it has found. ``look_army`` is asked in the village."""

    look_army: Callable[[], ArmyLook] = field(kw_only=True)
    make_search: Callable[..., WarSearch] = field(kw_only=True)
    fight: Callable[[RankedSearch], AttackResult] = field(kw_only=True)
    begin: Callable[[], AttackNote] = field(kw_only=True)
    end: Callable[[AttackNote], None] = field(kw_only=True)
    army_full: bool = False
    # The panel as it was found; "Attack!" must stand on the same.
    found: WarPanel | None = None
    note: AttackNote | None = None
    # Where "Attack!" was.
    at: Point | None = None
    # A battle on the way home was played, or waited for in vain.
    late: bool = False

    def _open(self) -> None:
        look = self.look_army()
        army, home = look.read()
        said = None if army is None else (army.heroes, army.camps, army.spells)
        log.info(format_event("war_army", at="editor", counts=said,
                              castle=look.castle.value, home=home))  # fmt: skip
        if not home:
            self.save(self.device.screenshot(), "war_stuck")
            raise WarEnd(WarStatus.STUCK, "the way back from the army was not found")
        if look.halted:
            raise WarEnd(WarStatus.STOPPED, "asked to stop")
        if army is None:
            raise self.ended(TargetCode.NOT_ATTACKED, look.why or "the army could not be read")
        if not army.full:
            code = TargetCode.ARMY_NOT_FULL if army.missing else TargetCode.NOT_ATTACKED
            missing = army.missing or "it could not be read whether it is"
            raise self.ended(code, f"the army is not full: {missing}")
        self.army_full = True
        self.wait(lambda shot: not self.home_problem(shot), OPEN_S)
        super()._open()

    def _keep(self, frame: Frame, panel: WarPanel) -> bool:
        self.found = panel
        return super()._keep(frame, panel)

    def visit(self) -> None:
        super().visit()
        if self.code is not TargetCode.FOUND:
            return
        self.code = None  # found is not the end here: a stop from now on is one
        if not self.army_full:
            # The visit began on a war screen, where the army cannot be seen.
            raise self.ended(TargetCode.NOT_ATTACKED, "the army was not looked at")
        self.check_halt()
        at = self.aim(self._ready)
        if at is None:
            frame = self.device.screenshot()
            self.save(frame, "war_attack_button")
            raise self.ended(TargetCode.NOT_ATTACKED, self._why_not(frame))
        self._attack(at)

    # -- the proof -------------------------------------------------------------------------
    def _why_not(self, frame: Frame) -> str:
        """Why "Attack!" may not be tapped on ``frame``, "" when it may."""
        panel, look, pair = war_panel(frame), war_look(frame), clan_names(frame)
        if panel is None or self.found is None or panel.number != self.number:
            return "the panel of the base is not shown any more"
        if not same_title(panel.title, self.found.title):
            return "the panel shows another name"
        if self.clans is None or pair is None or not same_war(pair, self.clans):
            return "another war than the list is of"
        if look is None or look.phase is not WarPhase.BATTLE:
            return "it is not the Battle Day"
        if look.spectator is True:
            return "we only watch this war"
        return "" if attack_button(frame) is not None else "no lit Attack! button was recognised"

    def _ready(self, frame: Frame) -> Point | None:
        return None if self._why_not(frame) else attack_button(frame)

    def _ready_at(self, at: Point) -> Proof:
        def ready(frame: Frame) -> bool:
            now = self._ready(frame)
            return now is not None and near(now, at, SAME_PX)

        return ready

    # -- the attack ------------------------------------------------------------------------
    def _begin(self) -> None:
        self.note = self.begin()

    def _attack(self, at: Point) -> None:
        self.at, self.code = at, None
        search, result = self._play(began=self._begin)
        if result.status is AttackStatus.DRY_RUN:
            raise self.ended(TargetCode.FOUND, result.reason)
        if search.halted and not search.begun:
            raise WarEnd(WarStatus.STOPPED, "asked to stop")
        if not search.begun:
            code = TargetCode.ARMY_NOT_FULL if search.refused else TargetCode.NOT_ATTACKED
            raise self.ended(code, result.reason)
        assert self.code is not None
        raise self.ended(self.code, result.reason)

    def _play(self, **more: object) -> tuple[WarSearch, AttackResult]:
        assert self.at is not None
        search = self.make_search(at=self.at, ready=self._ready_at(self.at), **more)
        result: AttackResult | None = None
        try:
            result = self.fight(search)
        finally:
            self._settle(search, result)
        return search, result

    # -- the way home ----------------------------------------------------------------------
    def _over(self) -> bool:
        """Nothing of an attack can still come: there was none, or its end was seen."""
        return self.note is None or self.note.finished or self.late

    def called_away(self, frame: Frame) -> bool:
        return not self._over() and self._screen(frame) in MAP_SCREENS

    def _late(self) -> bool:
        return super()._late() or not self._over()

    def _way_home(self) -> str:
        why = super()._way_home()
        if not why or self._over() or not self.wait(self.called_away, HOME_S)[1]:
            return why
        log.warning(format_event("war_attack_late"))
        self.late = True
        _, result = self._play(began=lambda: None, late=True)
        self.result.reason = result.reason
        return super()._way_home()

    def _settle(self, search: WarSearch, result: AttackResult | None) -> None:
        """What is known of the attack goes into its note, whatever ended it."""
        note = self.note
        if note is None:
            return
        note.begun = search.begun
        if result is None:
            note.reason = "cut off"
        else:
            note.reason = result.reason
            note.finished = search.begun and (
                result.battle is not None or result.status is AttackStatus.DONE
            )
            if result.battle is not None:
                note.stars, note.percent = result.battle.stars, result.battle.percent
        if note.begun:
            self.code = TargetCode.ATTACKED if note.finished else TargetCode.ATTACK_UNSURE
            if note.finished and result is not None and not _placed(result):
                self.code = TargetCode.NO_TROOPS
                note.reason = note.reason or "no troop was placed"
        log.info(
            format_event(
                "war_attack_end", number=note.number, begun=note.begun, finished=note.finished,
                stars=note.stars, percent=note.percent, reason=note.reason or "-",
            )
        )  # fmt: skip
        try:
            self.end(note)
        except OSError as exc:
            log.warning(format_event("war_attack_note", error=error_text(exc)))


def _placed(result: AttackResult) -> bool:
    """Whether a troop went out: seen in the troop bar, or in what the battle has won."""
    won = result.battle is not None and bool(result.battle.stars or result.battle.percent)
    return result.committed and (won or any(result.report.deployed.values()))


def attack_parts(
    config: Config,
    classifier: ScreenClassifier,
    device: Device,
    pick: WarPick,
    *,
    dry: bool,
    save: Saver,
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    wall: Callable[[], float],
    halt: Callable[[], bool],
) -> dict[str, object]:
    """The fields ``AttackHand`` has besides those of ``TargetHand``, for ``make_war_hand``.
    ``dry``: everything goes on as usual up to "Attack!", which is only logged."""
    scout, fight = make_fight(
        config, classifier, save=save, sleep=sleep, clock=clock, label="war_battle",
        also_home=back_on_war, by_button=True,
    )  # fmt: skip
    hands = DryRunDevice(device) if dry else device
    directory = config.logging.dir

    def make_search(**more: object) -> WarSearch:
        return WarSearch(
            config.scout, scout, classifier, hands, save=save, sleep=sleep, clock=clock,
            halt=halt, **more,  # type: ignore[arg-type]
        )  # fmt: skip

    return {
        "look_army": lambda: ArmyLook(
            device, classifier, scout, config.scout.tap_min_interval_s,
            sleep=sleep, clock=clock, halt=halt,
        ),
        "make_search": make_search,
        "fight": lambda search: fight(hands, search),
        "begin": lambda: begin_note(directory, pick, wall()),
        "end": lambda note: end_note(directory, note),
    }  # fmt: skip
