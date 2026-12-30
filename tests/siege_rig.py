"""``AttackSim`` with a filled clan castle (seen live on 2026-12-24): the banner on the
siege card with the green button, the window "Change Troops" and its faults, and the Rage
of the clan castle right of the army's spells."""

from collections.abc import Callable
from dataclasses import replace

import battle_frames
import frames
from attack_rig import KINDS, AttackSim, Card
from scout_rig import shown

from cocbot.battle_layout import contains
from cocbot.geometry import Frame, Point, Region
from cocbot.siege_look import BANNER, SLAMMER
from cocbot.troop_bar import CardState, SlotKind, TroopBar

RAGE = "rage_spell"
CLAN_RAGE = "rage_spell_clan"
SIEGE_KINDS = {
    **KINDS,
    BANNER: (SlotKind.SIEGE, None),
    SLAMMER: (SlotKind.SIEGE, None),
    CLAN_RAGE: (SlotKind.SPELL, 1),
}
SIEGE_X = dict(frames.DRAGON_ARMY)["wall_wrecker"]
CLAN_RAGE_X = 997
WINDOW = "troop_bar/live/change_troops.png"
WINDOW_AT = Point(SIEGE_X - 5, 460)
# The cards of the window and the green button of the siege card, as measured.
BANNER_CARD = Region(SIEGE_X + 11, 501, 76, 98)
SLAMMER_CARD = Region(SIEGE_X + 95, 501, 76, 98)
ARROWS_AT = Point(SIEGE_X + 33, 712)
BUTTON = Region(SIEGE_X + 32, 710, 43, 27)


def clan_army(siege: str = BANNER) -> list[Card]:
    """The dragon army with ``siege`` on the siege card and the clan castle's Rage."""
    units = [(siege if unit == "wall_wrecker" else unit, x) for unit, x in frames.DRAGON_ARMY]
    units.append((CLAN_RAGE, CLAN_RAGE_X))
    return [Card(unit, x, *SIEGE_KINDS[unit]) for unit, x in units]


class SiegeSim(AttackSim):
    """``faults``: "no_open" (the green button does nothing), "no_slammer" (the window has
    none), "slammer_dead" (a tap on it does nothing), "stuck" (no tap closes the window),
    "popup" (a reward popup opens instead of the window). ``swallow``: so many taps on the
    green button are lost, ``swallow_banner``: so many on the banner in the window.
    ``slammer_s``: how long the tap on the slammer takes to show, ``card_s``: how long the card
    then still shows the banner. ``look_s``: how long a screenshot takes."""

    def __init__(self, clock, faults=(), siege: str = BANNER):
        super().__init__(clock)
        self.cards = clan_army(siege)
        self.faults = set(faults)
        self.swallow = 0
        self.swallow_banner = 0
        self.slammer_s = self.card_s = 0.0
        self.look_s = 0.0
        self._later: list[tuple[float, Callable[[], None]]] = []
        self.window = False
        self.siege_taps: list[tuple[str, float]] = []

    @property
    def siege(self) -> Card:
        return next(card for card in self.cards if card.kind is SlotKind.SIEGE)

    def _arrive(self) -> None:
        self.cards = [Card(c.unit, c.x, c.kind, SIEGE_KINDS[c.unit][1]) for c in self.cards]
        self._zoom, self._moved_at, self._bounced_at = 0, None, None
        self._bars.append(self._bar_now())
        self._shown = [(self._clock.now, len(self._bars) - 1)]

    def _bar_now(self) -> TroopBar:
        """What the reader says: the pictures of the two Rages are the same."""
        slots = super()._bar_now().slots
        return TroopBar(tuple(replace(s, unit=RAGE) if s.unit == CLAN_RAGE else s for s in slots))

    def _settle(self) -> None:
        # The model's popup leads into a battle with troops out; here none is out yet.
        if self.state == "popup" and not self.deployed and self.state_age >= self.popup_s:
            self._enter("battle")
        super()._settle()
        due = [action for at, action in self._later if self._clock.now >= at]
        self._later = [one for one in self._later if self._clock.now < one[0]]
        for action in due:
            action()

    def screenshot(self) -> Frame:
        self._clock.advance(self.look_s)
        frame = super().screenshot()
        if self.state not in ("scout", "battle"):
            return frame
        frame = frame.copy()
        if self.window:
            frame = battle_frames.dimmed(frame)
            window = frames.data(WINDOW).copy()
            if "no_slammer" in self.faults:
                window[41:139, 100:176] = (30, 40, 30)
            frames.put(frame, window, WINDOW_AT)
        elif self.siege.unit in (BANNER, SLAMMER):
            frames.put(frame, frames.template("siege/swap_arrows.png"), ARROWS_AT)
        return shown(frame)

    def tap(self, point: Point) -> None:
        self._settle()
        if self.state not in ("scout", "battle"):
            super().tap(point)
        elif self.window:
            self.taps.append((self.state, point))
            self._window_tap(point)
        elif contains(BUTTON, point):
            self.taps.append((self.state, point))
            self._button_tap()
        else:
            super().tap(point)

    def _note(self, what: str) -> None:
        self.siege_taps.append((what, self._clock.now))

    def _button_tap(self) -> None:
        self._note("swap")
        if self.swallow:
            self.swallow -= 1
        elif "popup" in self.faults:
            self.popup_s = 5.0
            self._enter("popup")
        elif "no_open" not in self.faults:
            self.window = True

    def _window_tap(self, point: Point) -> None:
        if contains(SLAMMER_CARD, point) and "no_slammer" not in self.faults:
            self._note("slammer")
            unit = None if self.faults & {"slammer_dead", "stuck"} else SLAMMER
        elif contains(BANNER_CARD, point):
            self._note("banner")
            if self.swallow_banner:
                self.swallow_banner -= 1
                return
            unit = None if "stuck" in self.faults else BANNER
        else:
            self.bad.append(("beside_the_window", self.state, point))
            return
        if unit == SLAMMER and self.slammer_s:
            self._later.append((self._clock.now + self.slammer_s, lambda: self._choose(SLAMMER)))
        elif unit is not None:
            self._choose(unit)

    def _choose(self, unit: str) -> None:
        if not self.window:
            return
        self.window = False
        self.siege.state = CardState.SELECTED
        if unit == SLAMMER and self.card_s:
            self._later.append((self._clock.now + self.card_s, lambda: self._show(SLAMMER)))
        else:
            self.siege.unit = unit
        self._changed()

    def _show(self, unit: str) -> None:
        self.siege.unit = unit
        self._changed()
