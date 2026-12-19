"""The last page of the list read on eight looks (live 19.12. run 38): the menu call
aborted on "the page was not read twice alike" and stopped the menu for the run.

The town hall row at the end flickers: the glow of its icon (animated) lights the left
end of the row's own upper border (y 574) so that it misses the border share on 2 of 8
looks (p5_3, p5_5): the box started at the light band above (570), and the icon probe and
"Level" were read 5 px too high (unknown, no level). The row's top is now found below
that border, so every look reads the same page.

``menu_twice_p5_1`` / ``_3`` are panel strips (x 808..1199) of
``captures/en/twice/*p5_1.png`` and ``*p5_3.png``; ``th_twice_p5_1`` .. ``_8`` are the
panel's rows 560..659 (the bomb row's lower part and the town hall row) of all eight.
Checked by eye: no player name in any of them.
"""

import cv2
import frames
import menu_game as mg
import menu_rig as rig
import numpy as np
import pytest
from test_upgrade_menu_flow import flow, menu_config

from cocbot import upgrade_menu_dump
from cocbot.geometry import Point
from cocbot.upgrade_menu_flow import PAGE_LOOKS
from cocbot.upgrade_menu_layout import PRICE_AREA, RowKind
from cocbot.upgrade_menu_listing import same_page
from cocbot.upgrade_menu_rows import row_boxes
from cocbot.upgrade_menu_vision import read_page
from cocbot.upgrade_result import UpgradeStatus

LOOKS = range(1, 9)
FLICKER = (3, 5)  # the looks whose town hall box started at the band above it
STRIP_AT = Point(808, 560)
BOMB_TOP = 510


def look(number: int) -> np.ndarray:
    """The page of p5_1 with the town hall strip of look ``number``."""
    frame = rig.panel("menu_twice_p5_1")
    frames.put(frame, frames.data(f"menu/th_twice_p5_{number}.png"), STRIP_AT)
    return frame


def page_of(frame):
    page = read_page(frame)
    assert page is not None
    return page


def test_the_glow_hides_the_town_halls_border_on_two_looks():
    tops = {n: row_boxes(look(n))[-1].top for n in LOOKS}
    assert {n for n, top in tops.items() if top == 570} == set(FLICKER)
    assert {top for n, top in tops.items() if n not in FLICKER} == {575}


@pytest.mark.parametrize("number", LOOKS)
def test_every_look_reads_the_town_hall_alike(number):
    town_hall = page_of(look(number)).rows[-1]
    assert (town_hall.kind, town_hall.top, town_hall.th_level) == (RowKind.TOWN_HALL, 575, 13)
    assert (town_hall.price, town_hall.resource.value, town_hall.busy) == (4_500_000, "coin", False)
    assert town_hall.reason == ""


def test_every_look_gives_the_same_page():
    first = page_of(look(1))
    names = [row.name_id for row in first.rows if not row.partial]
    assert names[-2:] == ["bomb", "town_hall"]
    for number in LOOKS:
        assert same_page(first, page_of(look(number))), number
    # The whole captured frame of a flickering look, not only its strip.
    assert same_page(first, page_of(rig.panel("menu_twice_p5_3")))


def test_a_real_difference_in_a_buyable_row_still_refuses():
    # The bomb row's price painted over on one look: never the same page.
    frame = look(1)
    x, dy, w, h = PRICE_AREA
    frame[BOMB_TOP + dy : BOMB_TOP + dy + h, x : x + w] = frame[BOMB_TOP + dy, x - 4]
    changed = page_of(frame)
    bomb = [row for row in changed.rows if row.name_id == "bomb"][0]
    assert bomb.price is None
    assert not same_page(page_of(look(1)), changed)


class Flicker(mg.MenuGame):
    """The menu serves ``looks`` in turn (one per screenshot) while it is open."""

    def __init__(self, looks, **kwargs) -> None:
        super().__init__(**kwargs)
        self.looks = list(looks)
        self.served = 0

    def frame(self):
        if self.state != "menu":
            return super().frame()
        frame = self.looks[self.served % len(self.looks)]
        self.served += 1
        out = frame.copy()
        frames.put(out, frames.data("menu/hud_c1.png"), Point(550, 10))
        return self.stamp(out)


def test_flickering_looks_of_the_town_hall_are_one_page(window_config):
    # 3, 1, 5, 2: no two in a row alike with the old reading; now the first two agree.
    game = Flicker([look(n) for n in (3, 1, 5, 2)], pages=("menu_twice_p5_1",))
    dumps = []
    upgrade = flow(menu_config(window_config), game)
    upgrade._dump = dumps.append
    result = upgrade.run()
    assert result.status is UpgradeStatus.NOTHING_ELIGIBLE and dumps == []
    assert (game.state, game.strays) == ("home", [])


def test_looks_never_alike_are_dumped_and_abort_for_free(window_config):
    p1, p2 = mg.mf.menu_frame("menu_e01_p1", hud=None), mg.mf.menu_frame("menu_e01_p2", hud=None)
    game = Flicker([p1, p2])
    dumps = []
    upgrade = flow(menu_config(window_config), game)
    upgrade._dump = dumps.append
    result = upgrade.run()
    assert (result.status, result.reason) == (
        UpgradeStatus.ABORTED,
        "the page was not read twice alike",
    )
    assert result.free_abort and "menu_confirm" not in result.taps
    assert len(dumps) == 1 and len(dumps[0]) == PAGE_LOOKS
    assert [label for label, _ in dumps[0]] == [f"menu_look{n}" for n in range(1, 6)]
    assert (game.state, game.strays) == ("home", [])


# -- the dump ------------------------------------------------------------------------------


@pytest.fixture
def fresh(monkeypatch):
    monkeypatch.setattr(upgrade_menu_dump, "_saved", [])


def test_the_dump_saves_half_size_frames_into_logs_menu(tmp_path, fresh):
    dump = upgrade_menu_dump.menu_dump_for(tmp_path)
    dump([("menu_look1", look(1)), ("menu_look2", look(3))])
    folders = list((tmp_path / "menu").iterdir())
    assert len(folders) == 1
    pngs = sorted(folders[0].glob("*.png"))
    assert len(pngs) == 2
    assert cv2.imread(str(pngs[0])).shape == (375, 600, 3)


def test_the_dump_is_bounded_per_process(tmp_path, fresh):
    # Two callbacks share the limit: the third failure of the process is not saved.
    first = upgrade_menu_dump.menu_dump_for(tmp_path / "a", max_per_run=2)
    second = upgrade_menu_dump.menu_dump_for(tmp_path / "b", max_per_run=2)
    frame = look(1)
    first([("x", frame)])
    first([])
    second([("x", frame)])
    second([("x", frame)])
    assert len(list(tmp_path.rglob("*.png"))) == 2


def test_saving_never_raises(tmp_path, fresh, caplog):
    blocker = tmp_path / "file"
    blocker.write_text("x")
    paths = upgrade_menu_dump.save_menu_frames(
        [("x", look(1))], blocker, upgrade_menu_dump.datetime.now(upgrade_menu_dump.UTC)
    )
    assert paths == [] and "menu_frames_failed" in caplog.text
    # Not a frame at all, and no time: still a warning only.
    assert upgrade_menu_dump.save_menu_frames([("x", None)], tmp_path, None) == []
