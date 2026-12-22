"""Farming in ``cocbot run --attack``: when the farm starts an attack and when it stops.

The attack itself is a fake here; tests/test_farm_attack.py runs the real routine."""

import logging
from dataclasses import replace

import frames
import pytest
from fakes import FakeDevice
from supervisor_rig import Rig

from cocbot.attack import AttackResult, AttackStatus
from cocbot.cli import build_parser
from cocbot.errors import ConfigError, InputError, ScreenshotError
from cocbot.farm import Farm, storages_full
from cocbot.farm_config import FarmConfig
from cocbot.handlers import build_registry
from cocbot.state import GameState, Resources, Screen
from cocbot.supervisor import TickContext
from cocbot.vision import Classification

SETTLE_S = 3.0


def farm_cfg(**changes) -> FarmConfig:
    values = dict(
        min_interval_s=900.0,
        max_attacks=20,
        max_attacks_per_hour=4,
        min_troops=10,
        full_fraction=0.95,
        gold_capacity=0,
        elixir_capacity=0,
        dark_elixir_capacity=0,
    )
    values.update(changes)
    return FarmConfig(**values)


class ScreenSequence:
    """Classifier that answers the screens of a script (the last one repeats)."""

    def __init__(self, *screens: Screen) -> None:
        self.screens = list(screens) or [Screen.VILLAGE]
        self.calls = 0
        self.has_definitions = True

    def defines(self, screen: Screen) -> bool:
        return True

    def classify(self, frame) -> Classification:
        screen = self.screens[min(self.calls, len(self.screens) - 1)]
        self.calls += 1
        return Classification(screen, 1.0, ())


class Attacks:
    """Fake ``AttackStarter``: hands out results in order (the last one repeats)."""

    def __init__(self, *results: AttackResult | BaseException) -> None:
        self.results = list(results) or [AttackResult(AttackStatus.DONE, home=True)]
        self.devices: list[object] = []

    def __call__(self, device) -> AttackResult:
        item = self.results[min(len(self.devices), len(self.results) - 1)]
        self.devices.append(device)
        if isinstance(item, BaseException):
            raise item
        return item


class Harness:
    def __init__(self, cfg=None, attacks=None, classifier=None) -> None:
        self.attacks = attacks or Attacks()
        self.classifier = classifier or ScreenSequence()
        self.village_calls: list[float] = []
        self.state = GameState()
        self.device = FakeDevice([frames.village_frame(1)], frames.SIZE)
        self.farm = Farm(cfg or farm_cfg(), SETTLE_S, self.village, self.attacks, self.classifier)

    def village(self, ctx: TickContext) -> None:
        self.village_calls.append(ctx.now)

    def tick(self, now: float, screen: Screen = Screen.VILLAGE) -> None:
        if self.state.screen_since is None or self.state.screen is not screen:
            self.state.update_screen(screen, 1.0, now - 10.0)
        self.state.update_screen(screen, 1.0, now)
        ctx = TickContext(
            self.device,
            None,
            self.state,
            frames.village_frame(1),
            Classification(screen, 1.0, ()),
            now,
        )
        self.farm.handle(ctx)

    @property
    def attacked(self) -> int:
        return len(self.attacks.devices)


def aborted(reason="the home village was not reached") -> AttackResult:
    return AttackResult(AttackStatus.ABORTED, reason, home=False)


@pytest.fixture
def farm_logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def messages(caplog, name: str) -> list[str]:
    return [r.getMessage() for r in caplog.records if r.getMessage().startswith(f"event={name}")]


# -- the flag ---------------------------------------------------------------------------


def test_run_attacks_only_with_the_flag():
    parser = build_parser()
    assert parser.parse_args(["run"]).attack is False
    assert parser.parse_args(["run", "--attack"]).attack is True


def test_without_the_flag_the_village_handler_is_the_plain_routine(window_config, clock):
    registry = build_registry(window_config, ScreenSequence(), sleep=clock.sleep)
    assert registry.get(Screen.VILLAGE).__self__.__class__.__name__ == "VillageRoutine"


def test_without_the_flag_run_never_builds_a_farm(window_config, monkeypatch):
    import cocbot.cli as cli

    def refuse(*args, **kwargs):
        raise AssertionError("a farm was built without --attack")

    def registry(config, classifier, *, sleep, farm):
        assert farm is None
        raise InputError("stop")

    monkeypatch.setattr(cli, "make_farm", refuse)
    monkeypatch.setattr(cli, "_build_classifier", lambda config: ScreenSequence())
    monkeypatch.setattr(cli, "build_registry", registry)
    args = build_parser().parse_args(["run"])
    with pytest.raises(InputError, match="stop"):
        cli._cmd_run(args, window_config, lambda: None, lambda s: None, lambda: 0.0)


@pytest.mark.parametrize("extra", [[], ["--dry-run"]])
def test_with_the_flag_run_hands_the_farm_to_the_registry(window_config, monkeypatch, extra):
    import cocbot.cli as cli

    classifier = ScreenSequence()
    built: list[tuple] = []

    def wrap(village):
        raise AssertionError("not called here")

    def make_farm(config, seen, *, sleep, clock):
        built.append((config, seen, sleep, clock))
        return wrap

    def registry(config, seen, *, sleep, farm):
        assert farm is wrap and seen is classifier
        raise InputError("stop")

    def sleep(_s):
        return None

    def clock():
        return 0.0

    monkeypatch.setattr(cli, "make_farm", make_farm)
    monkeypatch.setattr(cli, "_build_classifier", lambda config: classifier)
    monkeypatch.setattr(cli, "build_registry", registry)
    args = build_parser().parse_args(["run", "--attack", *extra])
    with pytest.raises(InputError, match="stop"):
        cli._cmd_run(args, window_config, lambda: None, sleep, clock)
    assert built == [(window_config, classifier, sleep, clock)]


def test_the_farm_wraps_the_village_handler(window_config, clock):
    wrapped = []

    def farm(village):
        wrapped.append(village)
        return lambda ctx: None

    registry = build_registry(window_config, ScreenSequence(), sleep=clock.sleep, farm=farm)
    assert wrapped[0].__self__.__class__.__name__ == "VillageRoutine"
    assert registry.get(Screen.VILLAGE) is not wrapped[0]


def test_the_farm_section_is_validated(default_data, tmp_path):
    from cocbot.config import parse_config

    assert parse_config(default_data, tmp_path).farm == farm_cfg()
    default_data["farm"]["full_fraction"] = 0
    with pytest.raises(ConfigError, match="farm.full_fraction"):
        parse_config(default_data, tmp_path)
    default_data["farm"]["full_fraction"] = 0.9
    del default_data["farm"]["min_troops"]
    with pytest.raises(ConfigError, match="farm.min_troops: missing key"):
        parse_config(default_data, tmp_path)


# -- when an attack starts --------------------------------------------------------------


def test_a_due_attack_starts_after_the_village_chores(farm_logs):
    h = Harness()
    h.tick(100.0)
    assert h.village_calls == [100.0]
    assert h.attacks.devices == [h.device]
    assert h.farm.started == [100.0] and h.farm.stopped is None
    assert messages(farm_logs, "farm_attack_end") == [
        "event=farm_attack_end status=done home=True reason=-"
    ]
    assert messages(farm_logs, "farm_home") == ["event=farm_home"]


def test_the_next_attack_waits_for_the_interval(farm_logs):
    h = Harness()
    h.tick(100.0)
    for now in (102.0, 500.0, 999.0):
        h.tick(now)
    assert h.attacked == 1
    assert messages(farm_logs, "farm_wait") == ["event=farm_wait why=interval"]
    h.tick(1000.0)
    assert h.attacked == 2
    assert len(h.village_calls) == 5


def test_no_attack_while_the_village_settles_or_after_a_collect_tap():
    h = Harness()
    h.state.update_screen(Screen.VILLAGE, 1.0, 100.0)
    h.farm.handle(
        TickContext(
            h.device,
            None,
            h.state,
            frames.village_frame(1),
            Classification(Screen.VILLAGE, 1.0, ()),
            102.0,
        )
    )
    assert h.attacked == 0
    h.state.last_collect_at = 110.0
    h.tick(110.0)
    assert h.attacked == 0
    h.tick(112.0)
    assert h.attacked == 1


def test_no_attack_on_another_screen():
    h = Harness()
    h.tick(100.0, Screen.POPUP)
    assert h.attacked == 0 and h.village_calls == [100.0]


@pytest.mark.parametrize(
    ("resources", "why"),
    [
        (Resources(gold=9_600_000, elixir=9_500_000, dark_elixir=200_000), "storages_full"),
        (Resources(gold=9_600_000, elixir=None, dark_elixir=200_000), "resources_unknown"),
    ],
)
def test_no_attack_while_the_storages_are_full_or_not_read(farm_logs, resources, why):
    cfg = farm_cfg(
        gold_capacity=10_000_000, elixir_capacity=10_000_000, dark_elixir_capacity=200_000
    )
    h = Harness(cfg)
    h.state.resources = resources
    h.tick(100.0)
    h.tick(102.0)
    assert h.attacked == 0
    assert messages(farm_logs, "farm_wait") == [f"event=farm_wait why={why}"]
    h.state.resources = replace(resources, elixir=9_499_999)
    h.tick(104.0)
    assert h.attacked == 1


def test_an_attack_forgets_the_storages_until_the_village_confirms_new_ones(farm_logs):
    cfg = farm_cfg(min_interval_s=0, gold_capacity=10_000_000, elixir_capacity=10_000_000)
    h = Harness(cfg)
    before = Resources(gold=5_000_000, elixir=5_000_000, dark_elixir=100, gems=50)
    h.state.resources = before
    h.tick(100.0)
    assert h.attacked == 1
    # The values from before the attack are gone; gems are not a storage.
    assert h.state.resources == Resources(gems=50)
    assert h.state.resources_at == 100.0
    # The village has read the full storages only once: nothing is confirmed yet.
    h.tick(102.0)
    assert h.attacked == 1
    assert messages(farm_logs, "farm_wait") == ["event=farm_wait why=resources_unknown"]
    # Confirmed: full, so no second attack with the storages full.
    h.state.resources = Resources(gold=9_900_000, elixir=9_800_000, gems=50)
    h.tick(104.0)
    assert h.attacked == 1
    assert messages(farm_logs, "farm_wait")[-1] == "event=farm_wait why=storages_full"


def test_full_storages_only_slow_the_attacks_down_with_an_interval(farm_logs):
    full = Resources(gold=10_000_000, elixir=10_000_000, dark_elixir=200_000)
    cfg = farm_cfg(
        gold_capacity=10_000_000,
        elixir_capacity=10_000_000,
        dark_elixir_capacity=200_000,
        full_interval_s=3600.0,
    )
    h = Harness(cfg)
    h.state.resources = full
    h.tick(100.0)
    h.tick(104.0)
    assert h.attacked == 1
    # The interval of a village with room (900 s) is over, that of a full one is not.
    h.state.resources = full
    h.tick(100.0 + 3500)
    assert h.attacked == 1
    assert messages(farm_logs, "farm_wait")[-1] == "event=farm_wait why=storages_full"
    h.state.resources = full
    h.tick(104.0 + 3600)
    assert h.attacked == 2


def test_no_attack_on_the_first_unconfirmed_read_after_an_attack(window_config, monkeypatch):
    """With the real village routine: the attack fills the storages, and the first read
    of the new counters is not confirmed yet. The values from before the attack must not
    let a second attack start."""
    import cocbot.village as village

    reads = iter([dict(gold=1000, elixir=1000)] * 2)
    monkeypatch.setattr(
        village, "read_resources", lambda frame, counters: next(reads, dict(gold=2000, elixir=2000))
    )
    quiet = replace(window_config.village, collect_enabled=False)
    routine = village.VillageRoutine(quiet, frames.shipped_layout(), ScreenSequence())
    cfg = farm_cfg(min_interval_s=0, gold_capacity=2000, elixir_capacity=2000)
    h = Harness(cfg)
    h.farm = Farm(cfg, SETTLE_S, routine.run, h.attacks, h.classifier)
    h.tick(100.0)  # read once: nothing confirmed, the farm waits
    assert h.attacked == 0
    h.tick(102.0)  # 1000/1000 confirmed, not full: the attack starts
    assert h.attacked == 1
    h.tick(104.0)  # 2000/2000 read once after the attack: not confirmed
    h.tick(106.0)  # confirmed: full
    h.tick(108.0)
    assert h.attacked == 1
    assert h.state.resources.gold == 2000 and storages_full(h.state.resources, cfg) is True


def test_storages_full():
    cfg = farm_cfg(gold_capacity=1000, elixir_capacity=2000)
    assert storages_full(Resources(gold=950, elixir=1900), cfg) is True
    assert storages_full(Resources(gold=949, elixir=2000), cfg) is False
    assert storages_full(Resources(gold=1000, elixir=None), cfg) is None
    # Dark elixir has no capacity: it is not looked at.
    assert storages_full(Resources(gold=1000, elixir=2000, dark_elixir=None), cfg) is True
    assert storages_full(Resources(), farm_cfg()) is False
    with pytest.raises(ValueError):
        cfg.capacity("gems")


def test_the_run_limit():
    h = Harness(farm_cfg(max_attacks=2, min_interval_s=0, max_attacks_per_hour=60))
    for now in range(100, 120, 2):
        h.tick(float(now))
    assert h.farm.started == [100.0, 102.0]
    assert h.farm.stopped is None
    assert len(h.village_calls) == 10


def test_the_hour_limit():
    h = Harness(farm_cfg(min_interval_s=600, max_attacks_per_hour=2))
    for now in range(100, 100 + 2 * 3600, 60):
        h.tick(float(now))
    # 100 and 700 fill the first hour; 3700 is the first start after 100 left it.
    assert h.farm.started[:4] == [100.0, 700.0, 3700.0, 4300.0]
    assert all(
        sum(1 for at in h.farm.started if start <= at < start + 3600) <= 2
        for start in h.farm.started
    )


# -- when farming stops -----------------------------------------------------------------


@pytest.mark.parametrize(
    "result",
    [
        aborted(),
        AttackResult(AttackStatus.DRY_RUN, "dry run", home=True),
    ],
)
def test_an_attack_that_is_not_done_stops_farming(farm_logs, result):
    h = Harness(
        farm_cfg(min_interval_s=0), Attacks(result, AttackResult(AttackStatus.DONE, home=True))
    )
    h.tick(100.0)
    for now in (2000.0, 4000.0, 9000.0):
        h.tick(now)
    assert h.attacked == 1
    assert h.farm.stopped == f"attack status {result.status.value}: {result.reason}"
    (stopped,) = messages(farm_logs, "farm_stopped")
    assert "no more attacks in this run" in stopped
    # The village chores go on.
    assert len(h.village_calls) == 4


def test_no_target_waits_and_three_in_a_row_stop_farming(farm_logs):
    none = AttackResult(AttackStatus.NO_TARGET, "no village was accepted", home=True)
    done = AttackResult(AttackStatus.DONE, home=True)
    cfg = farm_cfg(min_interval_s=0, max_attacks_per_hour=60)
    h = Harness(cfg, Attacks(none, none, done, none, none, none, done))
    for now in range(100, 140, 2):
        h.tick(float(now))
    # A done attack between them starts the count again: 2 + 3 searches, then the stop.
    assert h.attacked == 6
    assert h.farm.stopped == "3 searches in a row accepted no village"
    (stopped,) = messages(farm_logs, "farm_stopped")
    assert "no more attacks in this run" in stopped


def test_a_skipped_attack_does_not_stop_farming():
    skipped = AttackResult(AttackStatus.SKIPPED, "too few troops", home=True)
    h = Harness(attacks=Attacks(skipped, AttackResult(AttackStatus.DONE, home=True)))
    h.tick(100.0)
    h.tick(500.0)
    h.tick(1000.0)
    assert h.attacked == 2 and h.farm.stopped is None


@pytest.mark.parametrize(
    ("after", "why"),
    [
        (Screen.BATTLE_RESULT, "the screen after the attack is battle_result, not the village"),
        (None, "the village could not be verified: blank frame"),
    ],
)
def test_the_village_is_verified_after_an_attack(after, why):
    h = Harness(farm_cfg(min_interval_s=0), classifier=ScreenSequence(after or Screen.VILLAGE))
    if after is None:
        h.device = FakeDevice([ScreenshotError("blank frame")], frames.SIZE)
    h.tick(100.0)
    assert h.farm.stopped == why
    h.tick(102.0)
    assert h.attacked == 1


def test_an_error_in_the_attack_stops_farming_and_goes_on_to_the_supervisor():
    h = Harness(attacks=Attacks(InputError("max_next must be an integer")))
    with pytest.raises(InputError):
        h.tick(100.0)
    assert h.farm.stopped == "the attack failed: max_next must be an integer"
    h.tick(2000.0)
    assert h.attacked == 1


def test_ctrl_c_in_an_attack_stops_farming():
    h = Harness(attacks=Attacks(KeyboardInterrupt()))
    with pytest.raises(KeyboardInterrupt):
        h.tick(100.0)
    assert h.farm.stopped == "the attack was interrupted"


# -- in the supervisor ------------------------------------------------------------------


def test_the_supervisor_returns_to_its_loop_after_an_attack(window_config, clock):
    quiet = replace(window_config, village=replace(window_config.village, collect_enabled=False))
    classifier = frames.shipped_classifier()
    attacks = Attacks()
    farms: list[Farm] = []

    def wrap(village):
        farms.append(Farm(farm_cfg(min_interval_s=60), SETTLE_S, village, attacks, classifier))
        return farms[0].handle

    registry = build_registry(quiet, classifier, sleep=clock.sleep, farm=wrap)
    rig = Rig(
        quiet,
        clock,
        frames=[frames.village_frame(seed % 2) for seed in range(200)],
        classifier=classifier,
        registry=registry,
        size=frames.SIZE,
    )
    rig.supervisor.startup()
    rig.ticks(40)  # t = 0 .. 78
    assert farms[0].started == [4.0, 64.0]
    assert farms[0].stopped is None
    # No input of the supervisor's own: the attack was the fake.
    assert [a for a in rig.device.actions if a[0] != "screenshot"] == []
    assert rig.supervisor.state.screen is Screen.VILLAGE


def test_make_farm_loads_every_file_of_an_attack_before_the_run(window_config):
    import shutil

    from cocbot.errors import VisionError
    from cocbot.farm import make_farm

    for name in ("attack.toml", "battle.toml", "attack_plan.toml", "reward.toml"):
        shutil.copyfile(frames.REPO_ROOT / "config" / name, window_config.root / "config" / name)
    wrap = make_farm(window_config, ScreenSequence())
    handler = wrap(lambda ctx: None)
    assert isinstance(handler.__self__, Farm)
    assert handler.__self__._cfg == window_config.farm
    # The emulator backend has another frame size: no attack layout fits it.
    emulator = replace(window_config, bot=replace(window_config.bot, backend="emulator"))
    with pytest.raises(VisionError):
        make_farm(emulator, ScreenSequence())
