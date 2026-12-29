"""The offline game of ``war_game`` with the War Details, the list of the enemies and the
panels of their bases, for the tests of ``cocbot war --list`` and ``--target``."""

from collections.abc import Callable
from dataclasses import dataclass, field

from war_game import HOME, WarGame, details_frame, inside
from war_team_frames import FIRST_TOP, NAMES, end_top, panel_frame, team_frame, write

from cocbot.geometry import Frame, Point, Region

DETAILS = Region(1072, 627, 114, 113)
ENEMY_TEAM = Region(757, 56, 141, 66)
DEFENSES = Region(610, 134, 420, 47)
# The body of the bases as the enemy map shows them when it opens.
BODIES = {1: Region(395, 250, 90, 65), 2: Region(700, 288, 90, 65), 3: Region(820, 445, 95, 65)}
LEFT, RIGHT = Region(299, 582, 56, 80), Region(846, 582, 56, 80)
CREAM = (190, 240, 250)
MANY = tuple(f"{NAMES[n % 10]}{'abc'[n // 10]}" for n in range(30))
# What must never get a tap, on whatever screen (middle and half size of every button).
NEVER = {
    "Start War!": Region(704, 631, 208, 63),
    "Attack!": Region(688, 577, 124, 48),
    "Scout": Region(688, 659, 124, 34),
    "Scout alone": Region(543, 611, 122, 33),
    "Replay": Region(388, 659, 123, 34),
    "War Results": Region(503, 119, 196, 64),
    "War Log": Region(517, 475, 173, 48),
    "chat": Region(16, 332, 88, 86),
    "Attack! (Battle Day)": Region(611, 583, 122, 48),
    "Scout (own base)": Region(540, 686, 123, 32),
    "badges": Region(256, 391, 187, 50),
}


@dataclass
class TeamGame(WarGame):
    """More faults: "no_scroll", "jump" (the arrow skips a base), "dead_arrow", "no_panel" (a
    tapped base opens nothing), "strange_details", "strange_panel"."""

    names: tuple[str, ...] = NAMES
    stars: dict[int, int] = field(default_factory=dict)
    clans: tuple[str, str] = ("ALPHA", "OMEGA")
    # What the title of the panel shows instead of the name, by number.
    titles: dict[int, str] = field(default_factory=dict)
    tab: str = "stats"
    first_top: int = FIRST_TOP
    panel: int = 0
    swipes: list[tuple[Point, Point]] = field(default_factory=list)
    # So many drags below its top the enemy map opens, as on the Battle Day.
    below_top: int = 0
    # Called after every input with their number so far.
    after: Callable[[int], None] = lambda _count: None

    def screenshot(self) -> Frame:
        if self.place == "details" and self.tab != "stats":
            self.looks += 1
            return team_frame(self.first_top, self.names, self.stars, self.tab)
        if self.place == "details":
            self.looks += 1
            return details_frame()
        frame = super().screenshot()
        if self.place not in ("own", "enemy"):
            return frame
        if self.panel:
            name = self.titles.get(self.panel, self.names[self.panel - 1])
            frame = panel_frame(self.panel, name, header=self.header, left=self.panel > 1,
                                right=self.panel < len(self.names))  # fmt: skip
        if self.place == "enemy" and self.below_top:
            frame[180:610, 200:1060] = frame[300, 200]
        frame[30:72, 340:865] = (30, 34, 40)
        for clan, x in zip(self.clans, (380, 690), strict=True):
            write(frame, clan, Point(x, 55), CREAM)
        return frame

    def tap(self, point: Point) -> None:
        for name, region in NEVER.items():
            assert not inside(point, region), f"{self.place}: tapped {name} at {point}"
        super().tap(point)
        self.after(len(self.taps) + len(self.swipes))

    def _go(self, there: str) -> None:
        if there != self.place:
            self.panel = 0
            if there == "details":
                self.tab, self.first_top = "stats", FIRST_TOP
        super()._go(there)

    def _leads_to(self, point: Point) -> str:
        if self.place == "details" and inside(point, ENEMY_TEAM):
            self.tab = "attacks"
            return "details"
        if self.place == "details" and self.tab != "stats" and inside(point, DEFENSES):
            self.tab = "defenses"
            return "details"
        if self.place == "own" and inside(point, DETAILS):
            return "strange" if self.fault == "strange_details" else "details"
        if self.place == "enemy" and not inside(point, HOME):
            there = self._on_enemy_map(point)
            if there:
                return there
        return super()._leads_to(point)

    def _on_enemy_map(self, point: Point) -> str:
        if self.panel:
            step = 1 if inside(point, RIGHT) else -1 if inside(point, LEFT) else 0
            if step and self.fault != "dead_arrow":
                self.panel += 2 * step if self.fault == "jump" else step
                assert 1 <= self.panel <= len(self.names)
            return "enemy" if step else ""
        for number, body in ({} if self.below_top else BODIES).items():
            if inside(point, body):
                if self.fault == "strange_panel":
                    return "strange"
                self.panel = 0 if self.fault == "no_panel" else number
                return "enemy"
        return ""

    def swipe(self, start: Point, end: Point, duration_ms: int = 300) -> None:
        if self.place == "enemy":
            assert not self.panel and start.x == end.x and start.y < end.y
            for name, region in NEVER.items():
                assert not inside(start, region) and not inside(end, region), name
            self.swipes.append((start, end))
            self.below_top = max(self.below_top - (self.fault != "stuck_map"), 0)
            self.after(len(self.taps) + len(self.swipes))
            return
        assert self.place == "details" and self.tab == "defenses", f"swiped on {self.place}"
        assert start.x == end.x and start.y > end.y
        # A swipe that is taken for a tap must not have met anything on its way.
        for name, region in NEVER.items():
            if name in ("War Log", "badges"):
                assert not region.x <= start.x < region.x + region.w, name
        self.swipes.append((start, end))
        if self.fault != "no_scroll":
            end_at = end_top(len(self.names))
            self.first_top = max(end_at, self.first_top - (start.y - end.y) - 23)
        self.after(len(self.taps) + len(self.swipes))
