"""The scheduler of the rewards in ``cocbot run``, its log, its config and its command."""

from dataclasses import replace

import pytest
import upgrade_rig
from fakes import FakeClock, FakeDevice, FakeGame
from frames import REPO_ROOT, SIZE, rig_classifier
from rewards_game import pass_screen, village

from cocbot import cli
from cocbot.config import load_config
from cocbot.errors import CommandTimeout, ConfigError, SessionLocked
from cocbot.geometry import Point
from cocbot.obstacles_run import MAX_TIDY_TICKS
from cocbot.rewards_cli import rewards_village_wrap
from cocbot.rewards_result import STOPS, RewardResult
from cocbot.rewards_result import RewardStatus as S
from cocbot.rewards_run import RETRY_S, RewardRoutine
from cocbot.rewards_state import FILE_NAME, RewardLog
from cocbot.rewards_tap import RewardsError
from cocbot.screencap import encode_png
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

FRAME = upgrade_rig.home()


class FakeFlow:
    def __init__(self, result=None, *, raises=None, selected=False, taps=(), clean=True):
        self.result = result if result is not None else RewardResult()
        self.raises, self.selected, self.taps, self.clean = raises, selected, tuple(taps), clean
        self.runs = self.tidied = 0

    def run(self):
        self.runs += 1
        if self.raises is not None:
            raise self.raises
        return self.result

    def tidy(self):
        self.tidied += 1
        return self.clean


class Rig:
    def __init__(self, cfg, *flows: FakeFlow) -> None:
        self.flows = list(flows) or [FakeFlow()]
        self.all = list(self.flows)
        self.memory = RewardLog(None)
        self.device = FakeDevice([FRAME], SIZE)
        self.state = GameState(resources=Resources(1, 2, 3, 4))
        self.state.update_screen(Screen.VILLAGE, 1.0, 0.0)
        self.inner = lambda ctx: None
        self.seen = 0
        self.routine = RewardRoutine(cfg, self._flow, self.memory, settle_s=5)
        self.handler = self.routine.wrap(self._village)

    def _village(self, ctx):
        self.seen += 1
        self.inner(ctx)

    def _flow(self, _device):
        return self.flows.pop(0) if len(self.flows) > 1 else self.flows[0]

    def tick(self, now, screen=Screen.VILLAGE):
        shown = Classification(screen, 1.0, (), None)
        self.handler(
            TickContext(self.device, FakeGame(), self.state, FRAME, shown, now)  # type: ignore
        )

    @property
    def calls(self):
        return sum(flow.runs for flow in self.all)


@pytest.fixture
def cfg(config):
    return config.rewards


def test_a_call_and_the_next_after_the_interval(cfg):
    rig = Rig(cfg)
    rig.tick(4)  # settling
    assert rig.calls == 0
    for now, calls in ((10, 1), (10 + cfg.interval_s - 1, 1), (10 + cfg.interval_s, 2)):
        rig.tick(now)
        assert rig.calls == calls


def test_a_used_tick_another_screen_and_the_day_limit_wait(cfg):
    rig = Rig(replace(cfg, max_per_day=1))
    rig.inner = lambda ctx: ctx.device.tap(Point(5, 5))
    rig.tick(10)
    rig.inner = lambda ctx: None
    rig.tick(11, Screen.UNKNOWN)
    rig.memory.record("pass_card")
    rig.tick(30)
    assert rig.calls == 0 and rig.seen == 3


@pytest.mark.parametrize(
    ("status", "wait"),
    [
        (S.CLAIMED, 1800),
        (S.NOTHING, 1800),
        (S.DRY_RUN, 1800),
        (S.REFUSED, 3600),
        (S.SKIPPED, 3600),
        (S.NOT_READY, RETRY_S),
    ],
)
def test_how_long_each_end_waits(cfg, status, wait):
    rig = Rig(cfg, FakeFlow(RewardResult(status)))
    rig.tick(10)
    assert rig.routine.next_at == 10 + wait and rig.routine.stopped is None


@pytest.mark.parametrize("status", sorted(STOPS))
def test_a_bad_end_stops_the_rewards_and_nothing_else(cfg, status):
    rig = Rig(cfg, FakeFlow(RewardResult(status, "why")))
    rig.tick(10)
    rig.tick(100_000)
    assert status.value in rig.routine.stopped and rig.calls == 1 and rig.seen == 2


def test_errors_of_the_device_escape_and_a_refused_tap_stops(cfg):
    rig = Rig(cfg, FakeFlow(raises=CommandTimeout(["x"], 1.0)))
    with pytest.raises(CommandTimeout):
        rig.tick(10)
    assert rig.routine.next_at == 10 + cfg.backoff_s and rig.routine.stopped is None
    rig = Rig(cfg, FakeFlow(raises=RewardsError("budget")))
    rig.tick(10)
    assert "budget" in rig.routine.stopped


def test_a_cut_off_call_is_tidied_before_anything_else(cfg):
    broken, clean = FakeFlow(raises=SessionLocked("locked"), selected=True), FakeFlow()
    rig = Rig(cfg, broken, clean)
    with pytest.raises(SessionLocked):
        rig.tick(10)
    rig.tick(12, Screen.POPUP)
    assert clean.tidied == 0 and rig.seen == 2
    rig.tick(14)
    assert clean.tidied == 1 and rig.seen == 2
    rig.tick(16)
    assert clean.tidied == 1 and rig.seen == 3


def test_a_bar_that_stays_stops_the_rewards_only(cfg):
    rig = Rig(cfg, FakeFlow(RewardResult(S.SKIPPED), selected=True), FakeFlow(clean=False))
    rig.tick(10)
    for number in range(MAX_TIDY_TICKS):
        assert rig.routine.stopped is None
        rig.tick(12 + number)
    assert "stayed" in rig.routine.stopped and rig.seen == 1
    rig.tick(30)
    assert rig.seen == 2


def test_a_claim_makes_the_counters_stale(cfg):
    rig = Rig(cfg, FakeFlow(RewardResult(S.CLAIMED), taps=("pass_open", "pass_claim")))
    rig.tick(10)
    assert rig.state.resources.gold is None and rig.state.resources.gems is None


# -- the log ------------------------------------------------------------------------------
def test_the_log_survives_a_restart_and_forgets_after_a_day(tmp_path):
    now = [1000.0]
    path = tmp_path / "logs" / FILE_NAME
    RewardLog(path, wall=lambda: now[0]).record("pass_card")
    again = RewardLog(path, wall=lambda: now[0])
    assert again.claimed_today() == 1
    now[0] += 86400
    assert again.claimed_today() == 0


@pytest.mark.parametrize("text", ["{", '{"claimed": 3}', "[]", '{"claimed": [["x", "y"]]}'])
def test_an_unreadable_log_counts_as_the_limit_for_a_day(tmp_path, text):
    now = [1000.0]
    path = tmp_path / FILE_NAME
    path.write_text(text, encoding="utf-8")
    assert RewardLog(path, wall=lambda: now[0]).claimed_today() == 200
    now[0] += 86400
    assert RewardLog(path, wall=lambda: now[0]).claimed_today() == 0


# -- config and command line --------------------------------------------------------------
def local(tmp_path, text):
    path = tmp_path / "over.toml"
    path.write_text(f"[rewards]\n{text}\n", encoding="utf-8")
    return load_config(path, root=REPO_ROOT)


def test_the_shipped_section_is_off_and_dry(cfg):
    assert not cfg.enabled and cfg.dry_run and cfg.interval_s == 1800


@pytest.mark.parametrize(
    "text", ["cart_max_share = 1.5", "interval_s = 10", "max_per_day = 0", "shop = true"]
)
def test_bad_values_are_refused(tmp_path, text):
    with pytest.raises(ConfigError):
        local(tmp_path, text)


def test_run_wraps_the_farm_only_when_enabled(config, tmp_path):
    clock = FakeClock()

    def farm(handler):
        def handle(ctx):
            handler(ctx)
            order.append("farm")

        return handle

    assert rewards_village_wrap(config, rig_classifier(), farm, clock.sleep, clock) is farm
    on = local(tmp_path, "enabled = true")
    on = replace(on, logging=replace(on.logging, dir=tmp_path))
    order: list[str] = []
    wrap = rewards_village_wrap(on, rig_classifier(), farm, clock.sleep, clock)
    assert wrap is not farm
    rig = Rig(on.rewards)
    rig.handler = wrap(lambda _ctx: order.append("village"))
    rig.tick(1)  # settling: no call
    assert order == ["village", "farm"]


def test_read_prints_what_is_seen(tmp_path, capsys):
    paths = []
    for name, frame in (
        ("a", village(pass_badge=True)),
        ("b", pass_screen({370: "gold", 600: "done"})),
    ):
        paths.append(tmp_path / f"{name}.png")
        paths[-1].write_bytes(encode_png(frame))
    assert cli.main(["rewards", "--read", *map(str, paths)]) == 0
    out = capsys.readouterr().out
    assert "badges: pass=True profile=False" in out and "pass: 1 card(s) to claim" in out
