"""``attack_rig.AttackSim`` with the ranked card: a model of a tournament.

What the card and the army window say is modelled, not drawn (``test_ranked_look`` reads the
real crops): ``wire`` lets the readers ask the model. Whatever costs or commits something and
is not "Attack!" of the ranked window is collected in ``bad``.
"""

from attack_rig import AttackSim, quick_classifier, shipped_attack_layout
from fakes import FakeClock
from frames import shipped_scout_layout, texture, village_frame

from cocbot import ranked_search, ranked_tap
from cocbot.attack import Attack
from cocbot.battle_layout import contains
from cocbot.geometry import Point, Region
from cocbot.ranked_look import CardState, RankedArmy, RankedCard
from cocbot.ranked_run import Pictures, RankedRoutine
from cocbot.ranked_search import RankedSearch
from cocbot.ranked_status import StatusFile, read_status
from cocbot.state import GameState, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

CARD = Region(358, 486, 252, 82)
START = Region(915, 594, 204, 43)
CLOSE_X = Region(1088, 108, 36, 36)
CONFIRM, CANCEL = Region(613, 436, 190, 84), Region(394, 436, 192, 88)
VILLAGE_SIDE = Region(640, 100, 540, 640)
FULL = RankedArmy((4, 4), (340, 340), (11, 11))
# A battle in which nobody does anything is over after this time.
IDLE_S = 210.0


class RankedSim(AttackSim):
    def __init__(self, clock: FakeClock, used: int = 0, total: int = 2, **kwargs) -> None:
        super().__init__(clock, ("e1", "e2", "e3"), **kwargs)
        self.used, self.total = used, total
        self.signed_up = True
        self.unreadable = False
        self.army = FULL
        # The army window of the farm opens instead.
        self.plain_window = False
        # The game does not count the attacks.
        self.forgets = False
        self.fights = 0
        # The question "Confirm Attack" behind "Attack!" (live 26.12.).
        self.asks = True
        # It opens so many seconds after the tap; a "no" of the game closes it again.
        self.asks_after = 0.0
        self.refuses = 0
        self._asks_at: float | None = None
        # The answer leads back to the army window for so many seconds before the clouds.
        self.window_after = 0.0
        self._begins_at: float | None = None

    def look_card(self, _frame) -> RankedCard | None:
        if self.state != "attack_menu":
            return None
        if self.unreadable:
            return RankedCard(CardState.UNKNOWN)
        if not self.signed_up:
            return RankedCard(CardState.SIGN_UP)
        state = CardState.OPEN if self.used < self.total else CardState.NONE_LEFT
        return RankedCard(state, self.used, self.total)

    def look_army(self, _frame) -> RankedArmy | None:
        return self.army if self.state == "army_window" and not self.plain_window else None

    def look_confirm(self, _frame) -> bool:
        return self.state == "confirm"

    def screenshot(self):
        self._settle()
        if self.state == "confirm" and self.interrupt_screenshot_in != "confirm":
            return texture(11)
        return super().screenshot()

    def _begin(self) -> None:
        self.fights += 1
        self.used += not self.forgets
        self._enter("searching")

    def _settle(self) -> None:
        super()._settle()
        if self._begins_at is not None and self._clock.now >= self._begins_at:
            self._begins_at = None
            self._begin()
        if self._asks_at is not None and self._clock.now >= self._asks_at:
            self._asks_at = None
            self._enter("confirm")
        if self.state == "scout":
            self.state = "battle"  # no "next" in a ranked battle
        if self.state == "battle" and self.state_age >= IDLE_S:
            self._enter("result")

    def tap(self, point: Point) -> None:
        self._settle()
        if self.state not in ("attack_menu", "army_window", "confirm"):
            super().tap(point)
            return
        self.taps.append((self.state, point))
        if self.interrupt_tap_in == self.state:
            self.interrupt_tap_in = None
            raise KeyboardInterrupt
        if self.state == "attack_menu":
            if contains(CARD, point):
                if not self.signed_up or self.used >= self.total:
                    self.bad.append(("commit", self.state, point))
                self._enter("army_window")
            elif contains(VILLAGE_SIDE, point):
                self._enter("village")
            else:
                self.bad.append(("menu", self.state, point))
        elif self.state == "confirm":
            if contains(CANCEL, point):
                self._enter("army_window")
            elif not contains(CONFIRM, point):
                self.bad.append(("confirm", self.state, point))
            elif "confirm" in self.ignore:
                self.ignore.remove("confirm")
            elif self.window_after:
                self._begins_at = self._clock.now + self.window_after
                self._enter("army_window")
            elif self.refuses:
                self.refuses -= 1
                self._enter("army_window")
            else:
                self._begin()
        elif contains(CLOSE_X, point):
            self._enter("attack_menu")
        elif not contains(START, point) or self.plain_window or not self.army.full:
            self.bad.append(("window", self.state, point))
        elif "start" in self.ignore:
            self.ignore.remove("start")
        elif self.asks_after:
            self._asks_at = self._asks_at or self._clock.now + self.asks_after
        elif self.asks:
            self._enter("confirm")
        else:
            self._begin()


def wire(monkeypatch, sim: RankedSim) -> None:
    for module in (ranked_search, ranked_tap):
        monkeypatch.setattr(module, "ranked_card", sim.look_card)
        monkeypatch.setattr(module, "ranked_army", sim.look_army)
        monkeypatch.setattr(module, "confirm_shown", sim.look_confirm)


class RankedRig:
    """A run: the routine of ``ranked_run.make_ranked`` in front of the model."""

    def __init__(self, scout_cfg, sim: RankedSim, clock: FakeClock, folder, once=False) -> None:
        self.sim, self.clock, self.folder = sim, clock, folder
        self.device = sim
        self.halt = False
        self.saved: list[str] = []
        self.game = None
        # Why the army was not set; spells on buildings before the first troop.
        self.not_ready = ""
        self.aim = None

        def save(_frame, label: str) -> None:
            self.saved.append(label)

        def make_search(device, **kwargs) -> RankedSearch:
            return RankedSearch(
                scout_cfg, shipped_scout_layout(), quick_classifier(), device, save=save,
                sleep=sim.sleep, clock=clock, halt=lambda: self.halt, **kwargs,
            )  # fmt: skip

        def fight(device, search):
            self.attack = Attack(
                scout_cfg, shipped_attack_layout(), shipped_scout_layout(), quick_classifier(),
                device, sleep=sim.sleep, clock=clock, read_bar=sim.read_bar, search=search,
                counted=True, on_look=Pictures(save).see, aim=self.aim,
                step_out="use",
            )  # fmt: skip
            self.result = self.attack.run()
            return self.result

        self.routine = RankedRoutine(
            4.0, lambda ctx: None, make_search, fight,
            StatusFile(folder, "a" * 32, lambda: 1000.0 + clock.now), once=once,
            not_ready=lambda: self.not_ready, halt=lambda: self.halt,
        )  # fmt: skip

    def tick(self) -> None:
        self.clock.advance(30.0)
        now = self.clock.now
        state = GameState()
        state.update_screen(Screen.VILLAGE, 1.0, now - 10)
        self.routine.handle(
            TickContext(
                self.device, self.game, state, village_frame(1),
                Classification(Screen.VILLAGE, 1.0, ()), now,
            )
        )  # fmt: skip

    def run(self, ticks: int = 12) -> str:
        for _ in range(ticks):
            self.tick()
        return self.routine.ended

    @property
    def status(self):
        return read_status(self.folder)

    def clean(self) -> None:
        """Nothing was tapped that must never be tapped."""
        assert self.sim.bad == []
        assert not {"end_battle", "next", "find_match"} & set(self.sim.pressed)
