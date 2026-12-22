"""The scheduler of the obstacles in ``cocbot run`` and the command line."""

from dataclasses import replace

import pytest
import upgrade_rig
from fakes import FakeClock, FakeDevice, FakeGame
from frames import REPO_ROOT, SIZE, data, put, rig_classifier
from obstacles_game import A, config, put_obstacle, with_bar

from cocbot import cli
from cocbot.config import load_config
from cocbot.device import sends_input, session_locked
from cocbot.errors import CommandTimeout, SessionLocked
from cocbot.geometry import Point
from cocbot.handlers import DryRunDevice
from cocbot.obstacles_cli import format_result, obstacles_village_wrap
from cocbot.obstacles_result import STOPS, ObstacleResult, Removed
from cocbot.obstacles_result import ObstacleStatus as S
from cocbot.obstacles_run import MAX_TIDY_TICKS, RETRY_S, InputCounter, ObstacleRoutine
from cocbot.obstacles_state import ObstacleLog
from cocbot.obstacles_tap import ObstacleError
from cocbot.screencap import encode_png
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

FRAME = upgrade_rig.home()


class FakeFlow:
    def __init__(self, result=None, *, raises=None, selected=False, taps=(), clean=True):
        self.result = result if result is not None else ObstacleResult()
        self.raises, self.selected, self._taps, self.clean = raises, selected, taps, clean
        self.limits: list[int] = []
        self.tidied = 0

    @property
    def taps(self):
        return tuple(self._taps)

    def run(self, limit):
        self.limits.append(limit)
        if self.raises is not None:
            raise self.raises
        return self.result

    def tidy(self):
        self.tidied += 1
        return self.clean


class Rig:
    def __init__(self, *flows: FakeFlow, cfg=None, builders=(1, 5)) -> None:
        self.flows = list(flows) or [FakeFlow()]
        self.made: list[FakeFlow] = []
        self.memory = ObstacleLog(None)
        self.builders = builders
        self.device = FakeDevice([FRAME], SIZE)
        self.state = GameState(resources=Resources(1, 2, 3, 4))
        self.state.update_screen(Screen.VILLAGE, 1.0, 0.0)
        self.inner = lambda ctx: None
        self.seen: list[TickContext] = []
        self.routine = ObstacleRoutine(
            cfg or config(), self._flow, self.memory, settle_s=5,
            read_builders=lambda _frame: self.builders,
        )  # fmt: skip
        self.handler = self.routine.wrap(self._village)

    def _village(self, ctx):
        self.seen.append(ctx)
        self.inner(ctx)

    def _flow(self, _device):
        self.made.append(self.flows.pop(0) if len(self.flows) > 1 else self.flows[0])
        return self.made[-1]

    def tick(self, now: float, screen: Screen = Screen.VILLAGE) -> None:
        shown = Classification(screen, 1.0, (), None)
        self.handler(
            TickContext(self.device, FakeGame(), self.state, FRAME, shown, now)  # type: ignore
        )

    @property
    def calls(self) -> int:
        return sum(len(flow.limits) for flow in {id(f): f for f in self.made}.values())


def test_a_free_tick_starts_a_call_and_the_interval_the_next():
    rig = Rig()
    rig.tick(10)
    assert rig.calls == 1 and rig.made[0].limits == [3]
    rig.tick(10 + 1799)
    assert rig.calls == 1
    rig.tick(10 + 1800)
    assert rig.calls == 2


@pytest.mark.parametrize("send", ["tap", "swipe", "wheel"])
def test_a_tick_in_which_anything_else_sent_input_is_not_used(send):
    rig = Rig()
    arguments = {
        "tap": (Point(5, 5),),
        "swipe": (Point(5, 5), Point(9, 9)),
        "wheel": (Point(5, 5), 1),
    }[send]
    rig.inner = lambda ctx: getattr(ctx.device, send)(*arguments)
    rig.tick(10)
    assert rig.calls == 0 and rig.device.actions[0][0] == send
    rig.inner = lambda ctx: ctx.device.screenshot()
    rig.tick(12)
    assert rig.calls == 1


@pytest.mark.parametrize("builders", [None, (0, 5)])
def test_no_free_builder_no_call(builders):
    rig = Rig(builders=builders)
    rig.tick(10)
    assert rig.calls == 0
    rig.builders = (1, 5)
    rig.tick(11)
    assert rig.calls == 1


def test_the_other_gates():
    rig = Rig(cfg=config(max_per_day=1))
    rig.tick(4)  # settling
    rig.tick(10, Screen.UNKNOWN)
    rig.state.last_collect_at = 11
    rig.tick(11)
    rig.memory.record_removal()
    rig.tick(12)  # the daily limit
    assert rig.calls == 0 and len(rig.seen) == 4


@pytest.mark.parametrize(
    ("result", "wait"),
    [
        (ObstacleResult(S.REMOVED), 1800),
        (ObstacleResult(S.DRY_RUN), 1800),
        (ObstacleResult(S.REJECTED, taps=["obstacle"]), 3600),
        (ObstacleResult(S.REFUSED), 3600),
        (ObstacleResult(S.NO_VIEW), 3600),
        (ObstacleResult(S.SKIPPED), 3600),
        (ObstacleResult(S.NOT_READY), RETRY_S),
        (ObstacleResult(S.NOT_READY, taps=["deselect"]), 3600),
    ],
)
def test_how_long_each_end_waits(result, wait):
    rig = Rig(FakeFlow(result))
    rig.tick(10)
    assert rig.routine.next_at == 10 + wait and rig.routine.stopped is None


@pytest.mark.parametrize("status", sorted(STOPS))
def test_a_bad_end_stops_the_obstacles_and_nothing_else(status):
    rig = Rig(FakeFlow(ObstacleResult(status, "why")))
    rig.tick(10)
    assert status.value in rig.routine.stopped
    rig.tick(100_000)
    assert rig.calls == 1 and len(rig.seen) == 2


def test_a_locked_session_is_raised_and_tidied_before_the_next_tick():
    broken = FakeFlow(raises=SessionLocked("locked"), selected=True, taps=("obstacle",))
    clean = FakeFlow(taps=("deselect",))
    rig = Rig(broken, clean)
    with pytest.raises(SessionLocked):
        rig.tick(10)
    assert rig.routine.stopped is None and rig.routine.next_at == 10 + 3600
    rig.tick(12, Screen.POPUP)  # not the village: the other handlers' matter
    assert clean.tidied == 0 and len(rig.seen) == 2
    rig.tick(14)
    # A tap was sent: the tick ends there, the walls never see the selection.
    assert clean.tidied == 1 and len(rig.seen) == 2
    rig.tick(16)
    assert clean.tidied == 1 and len(rig.seen) == 3


def test_a_selection_that_cannot_be_tidied_stops_the_obstacles():
    rig = Rig(FakeFlow(ObstacleResult(S.SKIPPED), selected=True), FakeFlow(clean=False))
    rig.tick(10)
    for number in range(MAX_TIDY_TICKS):
        assert rig.routine.stopped is None and rig.routine.untidy
        rig.tick(12 + number)
    # Nothing else ran on those frames: they did not show the plain village.
    assert "stayed" in rig.routine.stopped and len(rig.seen) == 1
    rig.tick(30)
    assert len(rig.seen) == 2


def test_a_popup_while_tidying_passes():
    popup, clean = FakeFlow(clean=False), FakeFlow(taps=("deselect",))
    rig = Rig(FakeFlow(ObstacleResult(S.SKIPPED), selected=True), popup, popup, clean)
    for now in (10, 12, 14, 16):
        rig.tick(now)
    assert popup.tidied == 2 and clean.tidied == 1 and len(rig.seen) == 1
    assert rig.routine.stopped is None and not rig.routine.untidy
    rig.tick(18)
    assert len(rig.seen) == 2


def test_errors_of_the_device_escape_and_back_off_a_refused_tap_stops():
    rig = Rig(FakeFlow(raises=CommandTimeout(["x"], 1.0)))
    with pytest.raises(CommandTimeout):
        rig.tick(10)
    assert rig.routine.next_at == 3610 and rig.routine.stopped is None
    rig = Rig(FakeFlow(raises=ObstacleError("budget")))
    rig.tick(10)
    assert "budget" in rig.routine.stopped


@pytest.mark.parametrize("raises", [None, SessionLocked("locked")])
def test_a_remove_makes_the_counters_stale(raises):
    rig = Rig(FakeFlow(ObstacleResult(S.REMOVED), taps=("obstacle", "remove"), raises=raises))
    if raises is None:
        rig.tick(10)
    else:
        with pytest.raises(SessionLocked):
            rig.tick(10)
    resources = rig.state.resources
    assert (resources.gold, resources.elixir, resources.gems) == (None, None, 4)
    assert rig.state.resources_at == 10


def test_the_counter_lets_everything_else_through():
    device = FakeDevice([FRAME], SIZE)
    device.session_locked = lambda: True
    assert session_locked(InputCounter(device)) and sends_input(InputCounter(device))
    assert not sends_input(InputCounter(DryRunDevice(device)))


# -- the command line ---------------------------------------------------------------------


def test_run_without_the_section_enabled_keeps_the_farm(config):
    args = cli.build_parser().parse_args(["run"])
    farm = lambda village: village  # noqa: E731
    clock = FakeClock()
    wrap = obstacles_village_wrap(args, config, rig_classifier(), farm, clock.sleep, clock)
    assert wrap is farm


def test_run_without_the_file_keeps_the_farm(config, tmp_path, monkeypatch, caplog):
    monkeypatch.setattr("cocbot.obstacles_cli.find_root", lambda: tmp_path / "elsewhere")
    args = cli.build_parser().parse_args(["run"])
    farm = lambda village: village  # noqa: E731
    clock = FakeClock()
    wrap = obstacles_village_wrap(args, config, rig_classifier(), farm, clock.sleep, clock)
    assert wrap is farm
    assert "obstacles.toml is missing" in caplog.text


def test_run_with_it_enabled_wraps_the_farm(tmp_path):
    local = tmp_path / "over.toml"
    local.write_text("[obstacles]\nenabled = true\n", encoding="utf-8")
    args = cli.build_parser().parse_args(["--config", str(local), "run"])
    config = load_config(local, root=REPO_ROOT)
    order, clock = [], FakeClock()

    def farm(village):
        def handle(ctx):
            village(ctx)
            order.append("farm")

        return handle

    wrap = obstacles_village_wrap(args, config, rig_classifier(), farm, clock.sleep, clock)
    ctx = Rig()
    ctx.handler = wrap(lambda _ctx: order.append("village"))
    ctx.tick(1)  # settling: no call
    assert order == ["village", "farm"]


def test_read_prints_the_obstacles_and_the_bar(tmp_path, capsys):
    frame = with_bar(upgrade_rig.home(), "bar_bush")
    put_obstacle(frame, "snow_bush", A)
    path = tmp_path / "frame.png"
    path.write_bytes(encode_png(frame))
    assert cli.main(["obstacles", "--read", str(path)]) == 0
    out = capsys.readouterr().out
    assert "title=bush remove=1 price=250 resource=elixir removable as bush" in out
    assert f"bush at {A.x},{A.y}" in out


def test_a_limit_above_the_configured_one_is_refused(capsys):
    assert cli.main(["obstacles", "--limit", "4"]) != 0
    assert "--limit must be 1..3" in capsys.readouterr().err


def test_format_result():
    item = Removed("bush", "bush", "elixir", 250)
    lines = format_result(replace(ObstacleResult(S.REMOVED, taps=["obstacle"]), removed=[item]))
    assert lines == ["removed bush (bush) for 250 elixir", "removed taps=obstacle (-)"]


def test_the_free_builder_is_read_from_the_frame_of_the_tick():
    frame = upgrade_rig.home()
    put(frame, data("upgrade/builders_s5x01.png"), Point(1060, 560))
    from cocbot.obstacles_look import read_builder_strip

    free, total = read_builder_strip(frame)
    assert 0 <= free <= total == 5
