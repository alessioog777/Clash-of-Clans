"""When ``SpeedUp`` taps the speed button: at most three taps per battle, far enough
apart, judged on the look after each tap; an unknown look is saved and tapped again only
while it is still a green button; "4x", a vanished button and the second tap that changed
the look stop it (so 1x -> 2x -> 4x -> 1x never ends on "1x"). Last, the whole
attack: the wait for the end of the battle taps it, and nothing else."""

import logging
import shutil
from dataclasses import replace

import cv2
import frames
import pytest
from attack_rig import AttackSim, quick_classifier, shipped_attack_layout
from attack_tap_rig import SPEED_AT, SPEED_CENTER, enemy, tapper_for, with_speed, with_state
from fakes import FakeClock

from cocbot.attack import Attack, AttackStatus
from cocbot.battle_layout import RULES, contains
from cocbot.battle_speed import MAX_CHANGES, SETTLE_S, SpeedUp, load_speed_looks
from cocbot.geometry import Frame, Point
from cocbot.vision import TEMPLATES_DIR
from cocbot.zoom_dump import speed_dump_for

RULE = RULES[frames.SIZE]
PICTURE = frames.template("battle/speed_1x.png")
# The look after a tap on "1x" in the first live battle (the shipped picture).
FAST = frames.template("battle/speed_4x.png")


def look_of(name: str) -> Frame | None:
    """A picture of the button: "1x" and "4x" as captured; "other" a green button with another
    label (the label of "1x" mirrored: no picture matches it); "grey" no button."""
    if name == "1x":
        return PICTURE
    if name == "4x":
        return FAST
    picture = PICTURE.copy()
    if name == "other":
        picture[8:52, 7:50] = picture[8:52, 7:50][:, ::-1]
    elif name == "grey":
        picture[:] = (90, 90, 90)
    return picture


class SpeedGame:
    """A running battle; every tap on the button shows the next look of ``after``."""

    def __init__(
        self, clock: FakeClock, after: list[str], first: str = "1x", shot_s: float = 0.0
    ) -> None:
        self.size = frames.SIZE
        self._clock = clock
        # How long a screenshot takes.
        self._shot_s = shot_s
        self.look = first
        self.after = list(after)
        self.taps: list[tuple[float, Point]] = []
        self._base = enemy("surrender")

    def screenshot(self) -> Frame:
        self._clock.advance(self._shot_s)
        if self.look == "gone":
            return self._base.copy()
        frame = self._base.copy()
        frames.put(frame, look_of(self.look), SPEED_AT)
        return frame

    def tap(self, point: Point) -> None:
        self.taps.append((self._clock.now, point))
        if self.after:
            self.look = self.after.pop(0)

    def wheel(self, point: Point, notches: int) -> None:
        raise AssertionError("no wheel in this test")


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def events(logs, name: str) -> list[str]:
    return [r.getMessage() for r in logs.records if f"event={name}" in r.getMessage()]


def wait(game: SpeedGame, clock: FakeClock, layout=None, seconds: float = 20, dump=None):
    """The wait for the end of the battle: a look every 0.2 s, each one to ``SpeedUp``."""
    tapper = tapper_for(game, with_state("pekka"), clock, layout)
    tapper.committed = True
    layout = layout or shipped_attack_layout()
    speed = SpeedUp(tapper, layout.battle.speed, dump)
    end = clock.now + seconds
    while clock.now < end:
        speed.see(tapper.look())
        clock.advance(0.2)
    return speed, tapper


def test_a_tap_without_effect_is_repeated_three_times_at_most(logs):
    clock = FakeClock()
    game = SpeedGame(clock, after=[])
    speed, tapper = wait(game, clock)
    assert speed.taps == 3 and [point for _, point in game.taps] == [SPEED_CENTER] * 3
    times = [at for at, _ in game.taps]
    assert all(b - a >= 2.0 for a, b in zip(times, times[1:], strict=False))
    assert [t.kind for t in tapper.taps] == ["speed"] * 3
    assert len(events(logs, "attack_speed")) == 3
    assert all("look=1x" in e and "effect=none" in e for e in events(logs, "attack_speed"))
    assert all("kind=speed" in e for e in events(logs, "attack_tap"))


def test_an_unknown_look_is_saved_and_tapped_again_while_it_is_a_green_button(logs):
    clock = FakeClock()
    game = SpeedGame(clock, after=["other", "other", "other"])
    dumped: list[list] = []
    speed, _ = wait(game, clock, dump=dumped.append)
    # 1x -> unknown (2x?) -> unknown (4x?): two changes, then no third tap.
    assert speed.taps == MAX_CHANGES == 2 and speed.changes == 2
    unknown = events(logs, "attack_speed")
    assert len(unknown) == 2 and all("look=unknown" in e for e in unknown)
    assert all("effect=changed" in e for e in unknown)
    assert len(dumped) == 2
    labels = [[label for label, _ in shots] for shots in dumped]
    assert labels == [["button", "frame"]] * 2
    button, frame = dumped[0][0][1], dumped[0][1][1]
    assert button.shape == (170, 105, 3) and frame.shape == (750, 1200, 3)
    # The look after the first tap was judged no earlier than SETTLE_S after it.
    assert game.taps[1][0] - game.taps[0][0] >= max(2.0, SETTLE_S)


def test_the_cycle_1x_2x_4x_1x_does_not_end_on_1x(logs):
    # The cycle the task names as most likely, with no picture of 2x or 4x: the third
    # tap (4x -> 1x) is never sent, though the budget would allow it.
    clock = FakeClock()
    game = SpeedGame(clock, after=["other", "other", "1x"])
    speed, _ = wait(game, clock)
    assert speed.taps == 2 and len(game.taps) == 2
    assert game.look == "other" and game.after == ["1x"]


def test_a_look_back_at_1x_gets_one_more_tap_then_none(logs):
    # A cycle of two looks (1x -> X -> 1x): one more tap ends on X.
    clock = FakeClock()
    game = SpeedGame(clock, after=["other", "1x", "other", "1x"])
    speed, _ = wait(game, clock)
    assert speed.taps == 3 and game.look == "other" and game.after == ["1x"]
    judged = events(logs, "attack_speed")
    assert ["effect=back" in e for e in judged] == [False, True, False]


def test_the_look_after_a_tap_is_judged_from_the_input_not_the_look_before_it(logs, monkeypatch):
    # Every screenshot takes 0.3 s: the tap is sent 0.6 s after the first look of
    # ``AttackTapper.speed``. The judged look must still be SETTLE_S after the tap.
    clock = FakeClock()
    game = SpeedGame(clock, after=["other", "other"], shot_s=0.3)
    judged_at: list[float] = []
    judge = SpeedUp._judge

    def spy(self, seen, sight):
        judged_at.append(sight.at)
        judge(self, seen, sight)

    monkeypatch.setattr(SpeedUp, "_judge", spy)
    wait(game, clock)
    assert len(judged_at) == 2
    for (tapped, _), at in zip(game.taps, judged_at, strict=True):
        assert at - tapped >= SETTLE_S


def test_a_look_that_is_no_green_button_is_not_tapped(logs):
    clock = FakeClock()
    game = SpeedGame(clock, after=["grey"])
    speed, _ = wait(game, clock)
    assert speed.taps == 1
    assert "look=gone" in events(logs, "attack_speed")[-1]


def test_a_button_that_is_gone_ends_the_taps():
    clock = FakeClock()
    game = SpeedGame(clock, after=["gone", "1x"])
    speed, _ = wait(game, clock)
    assert speed.taps == 1


def test_4x_stops_the_taps_when_its_picture_exists(tmp_path, logs):
    # Whatever picture "4x" has (here the mirrored label of "1x"), it ends the taps.
    (tmp_path / "battle").mkdir()
    shutil.copy(TEMPLATES_DIR / "battle/speed_1x.png", tmp_path / "battle/speed_1x.png")
    other = look_of("other")

    cv2.imwrite(str(tmp_path / "battle/speed_4x.png"), other)
    layout = replace(shipped_attack_layout(), speed=load_speed_looks(tmp_path))
    clock = FakeClock()
    game = SpeedGame(clock, after=["other", "1x"])
    speed, _ = wait(game, clock, layout)
    assert speed.taps == 1
    assert "look=4x" in events(logs, "attack_speed")[-1]


def test_the_live_toggle_1x_4x_ends_on_4x_after_one_tap(logs):
    # The first live battle: 1x -> 4x -> 1x -> 4x with three taps, because "4x" had no
    # picture. With it, the tap that shows "4x" is the last one.
    clock = FakeClock()
    game = SpeedGame(clock, after=["4x", "1x", "4x"])
    speed, tapper = wait(game, clock)
    assert speed.taps == 1 and len(game.taps) == 1 and game.look == "4x"
    assert [t.target for t in tapper.taps] == ["1x"]
    judged = events(logs, "attack_speed")
    assert len(judged) == 1 and "look=4x" in judged[0] and "effect=changed" in judged[0]


def test_4x_is_never_tapped(logs):
    clock = FakeClock()
    game = SpeedGame(clock, after=["1x"], first="4x")
    speed, _ = wait(game, clock)
    assert speed.taps == 0 and game.taps == [] and game.look == "4x"


def test_1x_is_tapped_until_4x_shows(logs):
    # A tap the game did not take (still "1x") is repeated; "4x" ends the taps.
    clock = FakeClock()
    game = SpeedGame(clock, after=["1x", "4x", "1x"])
    speed, _ = wait(game, clock)
    assert speed.taps == 2 and game.look == "4x" and game.after == ["1x"]
    judged = events(logs, "attack_speed")
    assert ["effect=none" in e for e in judged] == [True, False]


def test_a_look_back_at_1x_gets_one_more_tap_within_the_cap(logs):
    # 1x -> unknown -> 1x: one more tap, which shows "4x"; the cap of three still holds.
    clock = FakeClock()
    game = SpeedGame(clock, after=["other", "1x", "4x", "1x"])
    speed, _ = wait(game, clock)
    assert speed.taps == 3 and game.look == "4x" and game.after == ["1x"]


def test_nothing_is_tapped_while_the_switch_is_off():
    layout = shipped_attack_layout()
    battle = replace(layout.battle, speed=replace(layout.battle.speed, enabled=False))
    clock = FakeClock()
    game = SpeedGame(clock, after=[])
    speed, _ = wait(game, clock, replace(layout, battle=battle))
    assert speed.taps == 0 and game.taps == []


def test_fewer_taps_when_the_file_asks_for_fewer():
    layout = shipped_attack_layout()
    battle = replace(layout.battle, speed=replace(layout.battle.speed, max_taps=1))
    clock = FakeClock()
    game = SpeedGame(clock, after=[])
    speed, _ = wait(game, clock, replace(layout, battle=battle))
    assert speed.taps == 1


# --- the whole attack -------------------------------------------------------------------


class SpeedSim(AttackSim):
    """The battle shows the button from 50 s on its clock (after the plan); a tap on it
    is counted, not judged as a tap on the HUD."""

    def __init__(self, clock, **kwargs) -> None:
        super().__init__(clock, **kwargs)
        self.speed_taps: list[tuple[str, Point]] = []

    def screenshot(self):
        frame = super().screenshot()
        if self.state == "fighting" and self._battle_clock >= 50:
            frame = frame.copy()
            frames.put(frame, PICTURE, SPEED_AT)
        return frame

    def tap(self, point: Point) -> None:
        self._settle()
        if contains(RULE.speed, point):
            self.speed_taps.append((self.state, point))
            return
        super().tap(point)


def test_the_wait_for_the_end_of_the_battle_taps_the_button(config, clock, logs):
    sim = SpeedSim(clock)
    attack = Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
    )
    result = attack.run(0, lambda _loot: True)
    assert result.status is AttackStatus.DONE and sim.bad == []
    # The game here never changes the look: three taps, each without effect.
    assert sim.speed_taps == [("fighting", SPEED_CENTER)] * 3
    assert [t.kind for t in result.taps].count("speed") == 3


def test_an_unknown_look_is_written_at_full_size_into_the_log_dir(tmp_path, logs):
    dump = speed_dump_for(tmp_path, max_per_run=1)
    frame = with_speed(enemy("surrender"))
    button = frame[370:490, 1095:1200]
    dump([("button", button), ("frame", frame)])
    dump([("button", button), ("frame", frame)])
    written = sorted((tmp_path / "speed").rglob("*.png"))
    assert len(written) == 2
    assert [cv2.imread(str(path)).shape for path in written] == [(120, 105, 3), (750, 1200, 3)]
    assert len(events(logs, "attack_speed_frames")) == 1
