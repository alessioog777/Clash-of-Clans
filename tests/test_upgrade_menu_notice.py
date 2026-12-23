""" "Turn on notifications to know when it's done" (live 23.12., run 119): the question over
the builder menu or the village is answered with "Not now" and the walls go on."""

from dataclasses import dataclass

import frames
import menu_long_game as long
import pytest
from test_upgrade_menu_long import live_call

from cocbot.geometry import Point
from cocbot.upgrade_result import UpgradeStatus


@dataclass
class Asking(long.LongGame):
    """The question lies over the game after the first wall was paid (``when`` "menu"),
    ``late`` looks after it, or once the menu was closed ("home"). It fades (an unknown
    screen) for ``fades`` looks before and after; ``swallowed`` taps do nothing. With the
    payment a busy builder comes back."""

    when: str = "menu"
    late: int = 0
    fades: int = 0
    swallowed: int = 0
    asks: bool = False
    asked: int = 0
    fading: int = 0

    def frame(self):
        frame = super().frame()
        if self.asks and self.late:
            self.late -= 1
        elif self.fading:
            self.fading -= 1
            frame = self.stamp(frames.texture(5))
        elif self.asks:
            frames.put(frame, frames.data("en/notifications.png"), Point(309, 173))
            frame = self.stamp(frame)
        return frame

    def tap(self, point):
        if self.asks and not self.late:
            self.actions.append(("tap", point))
            if self.fading or abs(point.x - 476) >= 60 or abs(point.y - 504) >= 25:
                self.strays.append(("question", point))
            elif self.swallowed:
                self.swallowed -= 1
            else:
                self.asks, self.fading = False, self.fades
            return
        paid, before = len(self.paid), self.state
        super().tap(point)
        if len(self.paid) == 1 and paid == 0:
            self.free += 1
        came = len(self.paid) > paid if self.when == "menu" else before != self.state == "home"
        if came and not self.asked and self.paid:
            self.asks, self.asked, self.fading = True, 1, self.fades


@pytest.mark.parametrize(
    "how",
    [
        {},
        {"when": "home"},
        {"fades": 2},
        {"swallowed": 1},
        {"when": "home", "fades": 1, "swallowed": 1},
        # Just after the payment was proven, while the next round reads the list.
        *({"late": looks, "fades": 1} for looks in (2, 3, 4)),
    ],
    ids=str,
)
def test_the_question_for_notifications_does_not_end_the_walls(window_config, how):
    game = Asking(**how)
    result = live_call(window_config, game, walls=3).run()
    assert (result.status, result.reason) == (UpgradeStatus.DONE, "")
    assert (result.walls, game.paid, game.asked) == (3, [long.PRICE] * 3, 1)
    assert (game.state, game.asks, game.strays) == ("home", False, [])
