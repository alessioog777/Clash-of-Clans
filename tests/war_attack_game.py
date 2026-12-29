"""``war_team_game.TeamGame`` on a Battle Day we take part in, with the attack behind it.

**Nobody had seen these screens in a war when this was drawn.** The lit button is the grey one
of the real game in colour, and what follows "Attack!" is that of a ranked battle: army window,
question, clouds, enemy village (``attack_rig.AttackSim``, on the same clock). ``way`` says which
of them come.
``war_end``: the battle ends as the first real one did (29.12.2026), with the pictures of it: its
result, "War Map", and the enemy map with the panel open.
"""

from dataclasses import dataclass, field

import battle_frames
import frames
import numpy as np
from army_rig import editor_frame
from attack_rig import BATTLE_STATES, AttackSim
from fakes import FakeClock
from ranked_rig import CANCEL, CLOSE_X, CONFIRM, IDLE_S, START, VILLAGE_SIDE
from war_game import HOME, ground, inside, war
from war_team_frames import panel_frame
from war_team_game import CREAM, NEVER, TeamGame, write

from cocbot.geometry import Frame, Point, Region
from cocbot.scout_layout import contains

ATTACK = NEVER["Attack! (Battle Day)"]
EDIT_ARMY = Region(24, 692, 128, 46)
BATTLE = "battle_no_spectator"
# The corner with the own gold, elixir and dark elixir.
COUNTERS = Region(1000, 0, 200, 150)


class WarBattle(AttackSim):
    """The battle; there is no "Next" in it, and it begins when ``begin`` is called."""

    def begin(self) -> None:
        self._enter("searching")

    def _settle(self) -> None:
        super()._settle()
        if self.state == "scout":
            self.state = "battle"
        if self.state == "battle" and self.state_age >= IDLE_S:
            self._enter("result")


def army_counters(frame: Frame, full: bool, window: bool = False) -> Frame:
    frame = frame.copy()
    if window:
        # Its crop holds the heroes, "4/4"; the editor has its own.
        frames.put(frame, frames.data("ranked/army_title.png"), Point(74, 168))
    frames.put(frame, frames.data("ranked/army_camps.png"), Point(525, 200))
    spells = "army_spells" if full else "army_spells_10"
    frames.put(frame, frames.data(f"ranked/{spells}.png"), Point(525, 350))
    return frame


def war_result_frame(seed: int = 0, *, share: float = 1.0, stars: int = 2) -> Frame:
    """The result of a real attack of a war: two stars, 62 %; 0 and 3 stars where the clan had
    one before, which is pale. ``share``: fading in.

    The picture of 3 stars is a JPEG, whose "100%" is not sharp enough to be read: it has the one
    of ``battle/result_won.png``. In the game it was read (event=attack_result percent=100)."""
    frame = battle_frames.dimmed(frames.texture(seed + 350))
    frames.put(frame, war(f"battle_result_{stars}_stars"), Point(400, 60))
    frames.put(frame, frames.template("battle/war_map_en.png"), Point(541, 641))
    return battle_frames.dimmed(frame, share)


def light(frame: Frame, color: tuple[float, float, float]) -> None:
    """The button of the Battle Day in ``color``, its letters white."""
    crop = war("panel_buttons_day")[:50]
    white = crop.min(axis=2, keepdims=True) >= 235
    tinted = np.clip(crop * np.array(color), 0, 255).astype(np.uint8)
    frames.put(frame, np.where(white, crop, tinted), Point(610, 583))


@dataclass
class WarAttackGame(TeamGame):
    header: str = BATTLE
    # What comes between "Attack!" and the battle: "stars", "window", "confirm" or some of them.
    way: tuple[str, ...] = ()
    # Of the button: "lit", "grey" or "none".
    button_look: str = "lit"
    color: tuple[float, float, float] = (0.35, 0.75, 1.0)
    army_full: bool = True
    window_full: bool = True
    # So many taps on "Attack!" of the panel are swallowed.
    ignored: int = 0
    # "Attack!" leads to the bare map, or to a screen nobody knows, and stays there.
    leads: str = ""
    # Where "Return Home" of the result leads.
    back: str = "enemy"
    war_end: bool = False
    struck: int = 0
    # The server takes "Attack!" on the screen ``slow`` ("enemy", "window", "confirm") only so
    # many seconds later. Until then that screen, or the bare map (``bare``), is shown.
    slow: str = ""
    lag: float = 0.0
    bare: bool = False
    # Whether the battle shows the own resource counters: the scout view of a war does not.
    counters: bool = True
    pressed: int = 0
    # When a question was answered.
    answered: list[float] = field(default_factory=list)
    due: float | None = None
    battle: WarBattle = field(init=False)

    def __post_init__(self) -> None:
        self.clock = FakeClock()
        self.battle = WarBattle(self.clock, state="village")
        self.ahead: list[str] = []

    @property
    def fought(self) -> bool:
        return self.battle.state != "village" or bool(self.battle.deployed)

    # -- looking -----------------------------------------------------------------------
    def screenshot(self) -> Frame:
        if self.due is not None and self.clock.now >= self.due:
            self.due = None
            self.battle.begin()
            self._go("fight")
        if self.place == "fight":
            frame = self.battle.screenshot()
            if self.war_end and self.battle.state == "result":
                return war_result_frame()
            if self.battle.state != "village":
                if not self.counters and self.battle.state in BATTLE_STATES:
                    frame = frame.copy()
                    COUNTERS.crop(frame)[:] = COUNTERS.crop(ground((60, 90, 60)))
                return frame
            self._go(self.back)
        shown = {
            "menu": lambda: frames.attack_menu_frame(1).copy(),
            "editor": lambda: army_counters(editor_frame("my_army"), self.army_full),
            "window": lambda: army_counters(frames.army_window_frame(1), self.window_full, True),
            "confirm": self._question,
            "stars": self._stars_question,
            "nowhere": lambda: ground((60, 60, 60)),
        }.get(self.place)
        if shown is not None:
            self.looks += 1
            return shown()
        frame = super().screenshot()
        if self.place == "enemy" and self.panel and self.header == BATTLE:
            frame = self._day_panel()
            if self.war_end and self.battle.deployed:
                return war("map_after_battle").copy()
        return frame

    def _question(self) -> Frame:
        frame = (army_counters(frames.army_window_frame(1), True, True) * 0.4).astype(np.uint8)
        frames.put(frame, frames.data("ranked/confirm.png"), Point(330, 196))
        return frame

    def _stars_question(self) -> Frame:
        frame = ground((40, 50, 60)).copy()
        frames.put(frame, frames.data("ranked/stars_question.png"), Point(331, 206))
        return frame

    def _day_panel(self) -> Frame:
        name = self.titles.get(self.panel, self.names[self.panel - 1])
        frame = panel_frame(self.panel, name, header=self.header, left=self.panel > 1,
                            right=self.panel < len(self.names))  # fmt: skip
        frame[570:640, 680:820] //= 3
        if self.button_look == "lit":
            light(frame, self.color)
        elif self.button_look == "grey":
            frames.put(frame, war("panel_buttons_day"), Point(610, 583))
        frame[30:72, 340:865] = (30, 34, 40)
        for clan, x in zip(self.clans, (380, 690), strict=True):
            write(frame, clan, Point(x, 55), CREAM)
        return frame

    # -- acting ------------------------------------------------------------------------
    def tap(self, point: Point) -> None:
        if self.place == "fight":
            self.battle.tap(point)
            return
        there = self._attack_way(point)
        if there is None:
            super().tap(point)
            return
        self.taps.append(point)
        if there:
            self._go(there)
        self.after(len(self.taps) + len(self.swipes))

    def _attack_way(self, point: Point) -> str | None:
        """Where a tap leads that ``TeamGame`` does not know; None for all others."""
        if self.place == "village" and inside(point, HOME):
            return "menu"
        if self.place == "menu":
            if contains(EDIT_ARMY, point):
                return "editor"
            assert contains(VILLAGE_SIDE, point), f"menu: tapped {point}"
            return "village"
        if self.place == "editor":
            assert contains(CLOSE_X, point), f"editor: tapped {point}"
            return "menu"
        if self.slow and self.place == self.slow and self._starts(point):
            self.struck += self.place == "enemy"
            self.pressed += 1
            self.due = self.due or self.clock.now + self.lag
            if self.bare:
                self.panel, self.place = 0, "enemy"
            return ""
        if self.place == "enemy" and self.panel and inside(point, ATTACK):
            assert self.button_look == "lit" and self.header == BATTLE
            self.struck += 1
            if self.ignored:
                self.ignored -= 1
                return ""
            self.ahead = list(self.way)
            return self.leads or self._next()
        if self.place == "window":
            if contains(CLOSE_X, point):
                return "enemy"
            assert contains(START, point) and self.window_full, f"window: tapped {point}"
            return self._next()
        if self.place in ("confirm", "stars"):
            if contains(CANCEL, point):
                return "enemy"
            assert contains(CONFIRM, point), f"question: tapped {point}"
            self.answered.append(self.clock.now)
            return self._next()
        assert self.place != "nowhere", "a screen nobody knows was tapped"
        return None

    def _starts(self, point: Point) -> bool:
        if self.place == "enemy":
            return bool(self.panel) and inside(point, ATTACK)
        return contains(START if self.place == "window" else CONFIRM, point)

    def _next(self) -> str:
        if self.ahead:
            return self.ahead.pop(0)
        self.battle.begin()
        return "fight"

    def _go(self, there: str) -> None:
        panel = self.panel
        super()._go(there)
        if there in ("window", "confirm", "enemy", "fight"):
            self.panel = panel  # it is still open behind them

    def wheel(self, point: Point, notches: int) -> None:
        assert self.place == "fight", f"the wheel turned on {self.place}"
        self.battle.wheel(point, notches)
