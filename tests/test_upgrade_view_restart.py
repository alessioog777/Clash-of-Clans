"""The zoomed-out village after the game restart of run 54 (21.12.), on crops (no names).

The camera stood 78 pixels lower than the reference view at scale 1.01
(captures/en/more/20261221-104639-981): past the old ``VIEW_PAN`` of 60, and the left
probe (the shore rocks) reached under the HUD's event arrow. Every wall call then ended
"the view is not the zoomed-out village" and the third one stopped walls for the run.
"""

import cv2
import frames
import numpy as np
import pytest
import upgrade_rig as rig

from cocbot import upgrade_view
from cocbot.geometry import Point
from cocbot.upgrade_view import view_fit

LEFT_AT, RIGHT_AT = Point(150, 490), Point(880, 480)


def _fit(frame):
    return view_fit(frame, rig.shipped_upgrade_layout().view_probes)


def restarted(dx: int = 0, dy: int = 0, seed: int = 0):
    frame = frames.village_frame(seed)
    left = frames.data("upgrade/view_left_restart54.png")
    right = frames.data("upgrade/view_right_restart54.png")
    frames.put(frame, left, Point(LEFT_AT.x + dx, LEFT_AT.y + dy))
    frames.put(frame, right, Point(RIGHT_AT.x + dx, RIGHT_AT.y + dy))
    return frame


def test_the_view_after_the_restart_is_found_78_pixels_lower():
    fit = _fit(restarted())
    assert (fit.ok, fit.scale, round(fit.dx), round(fit.dy)) == (True, 1.01, 0, 78)
    assert fit.score >= 0.8
    # The wall the routine taps first lies where the camera put it.
    assert fit.map(rig.WALL_POINT) == Point(761, 303)


def test_the_left_probe_is_found_only_with_the_event_arrow_left_out(monkeypatch):
    monkeypatch.setattr(upgrade_view, "HUD_COVER", ())
    assert not _fit(restarted()).ok


def test_a_probe_mostly_under_the_hud_is_not_found():
    # 60 pixels further down most of the shore rocks lie under the arrow and the shield.
    assert not _fit(restarted(dy=60)).ok


@pytest.mark.parametrize("dy", [-8, 8, 20])
def test_the_view_is_found_a_little_further_up_or_down(dy):
    # The crops carry the arrow along: only small moves keep it under HUD_COVER.
    fit = _fit(restarted(dy=dy))
    assert (fit.ok, round(fit.dy)) == (True, 78 + dy)


def test_a_view_zoomed_in_stays_not_found_with_the_wider_pan():
    for frame in (rig.home(view="zin1"), rig.zoomed(3), np.full((750, 1200, 3), 50, np.uint8)):
        assert (_fit(frame).ok, _fit(frame).reason) == (
            False,
            "the view is not the zoomed-out village",
        )


def test_the_restart_view_scaled_further_in_is_not_found():
    frame = restarted()
    big = cv2.resize(frame, None, fx=1.15, fy=1.15)
    assert not _fit(np.ascontiguousarray(big[:750, :1200])).ok
