"""Full storages are recognised by their bars, with nothing set. The crops are from the game."""

from dataclasses import replace

import cv2
import frames
import numpy as np
import pytest
from test_farm import SETTLE_S, Attacks, Harness, ScreenSequence, farm_cfg

from cocbot.account import Account, apply_account
from cocbot.attack import AttackResult, AttackStatus
from cocbot.config import parse_config
from cocbot.farm import SKIPPED_WAIT_S, Farm
from cocbot.geometry import Point
from cocbot.scaled import reading_scaled
from cocbot.state import Resources
from cocbot.storage_fill import BARS, MISSING, bar_fill, full_by_bar, look_again, storages_full
from cocbot.village import VillageRoutine

NAMES = tuple(BARS)


def hud(name: str) -> np.ndarray:
    frame = np.zeros((750, 1200, 3), np.uint8)
    frames.put(frame, frames.data(f"storage_fill/{name}.png"), Point(948, 14))
    return frame


FULL, MIXED, ROOM = hud("full_12"), hud("mixed_19"), hud("room_19")


def no_dark(frame: np.ndarray) -> np.ndarray:
    """A low town hall: the gems (here those of the night village) in the third row."""
    frame = frame.copy()
    frame[100:142] = hud("night_12")[100:142]
    return frame


# -- the bars ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("frame", "shares"),
    [
        # Gold and elixir 14,000,000 of as much; dark elixir more than its 240,000.
        (FULL, (1.0, 1.0, 1.0)),
        # Of 29,000,000 and 470,000: 28,998,200, 18,064,944 and 470,000.
        (MIXED, (1.0, 0.623, 1.0)),
        # 22,714,816, 26,598,104 and 470,000.
        (ROOM, (0.783, 0.917, 1.0)),
    ],
)
def test_the_bars_tell_how_full_the_storages_are(frame, shares):
    assert [bar_fill(frame, name) for name in NAMES] == pytest.approx(shares, abs=0.012)


def test_map_in_the_colour_of_a_bar_does_not_make_it_full():
    bar, frame = BARS["elixir"], ROOM.copy()  # 0.917 full
    frame[80:95, bar.left : bar.left + 7] = bar.color
    assert bar_fill(frame, "elixir") is None


@pytest.mark.parametrize("size", ["1446", "1294"])
def test_the_bars_of_a_scaled_picture(size):
    """6,103,149 and 4,193,988 of 29,000,000 (the second hardly shows); 274,391 of 470,000."""
    frame = np.zeros((750, 1200, 3), np.uint8)
    frames.put(frame, frames.data(f"scaled/hud_{size}.png"), Point(1026, 18))
    with reading_scaled():
        gold, elixir, dark = (bar_fill(frame, name) for name in NAMES)
    assert gold == pytest.approx(0.21, abs=0.012) and dark == pytest.approx(0.584, abs=0.012)
    assert elixir is None or elixir == pytest.approx(0.145, abs=0.012)


@pytest.mark.parametrize("width", [1100, 1294, 1446, 1680, 1920])
def test_full_and_not_full_at_other_window_sizes(width):
    for frame, full in ((FULL, "111"), (MIXED, "101"), (ROOM, "001")):
        other = cv2.resize(frame, (width, round(width * 0.625)), interpolation=cv2.INTER_LINEAR)
        back = cv2.resize(other, (1200, 750), interpolation=cv2.INTER_AREA)
        fills = [bar_fill(back, name) for name in NAMES]
        assert "".join("1" if fill and fill >= 0.95 else "0" for fill in fills) == full


def test_without_dark_elixir_the_storage_is_missing():
    assert bar_fill(no_dark(FULL), "dark_elixir") == MISSING
    assert bar_fill(no_dark(FULL), "gold") == 1.0


def test_what_is_no_bar_is_not_measured():
    for frame in (np.zeros_like(FULL), np.full_like(FULL, 255), FULL // 2, FULL[:700]):
        assert [bar_fill(frame, name) for name in NAMES] == [None] * 3
    covered = FULL.copy()
    covered[:, 970:1140] = 90  # a window over the middle
    assert bar_fill(covered, "gold") is None


def test_snow_before_the_bar_changes_nothing():
    snow = FULL.copy()
    snow[40:48, 1000:1008] = 255
    assert bar_fill(snow, "gold") == 1.0


def test_two_looks_must_say_the_same():
    assert full_by_bar((1.0,), 0.95) is None
    assert full_by_bar((0.9, 1.0), 0.95) is None
    assert full_by_bar((0.96, 1.0), 0.95) is True
    assert full_by_bar((None, 0.5), 0.95) is False
    looks = look_again(ROOM, look_again(FULL, look_again(FULL, {})))
    assert [len(looks[name]) for name in NAMES] == [2, 2, 2]
    assert looks["gold"][0] == 1.0 and looks["gold"][1] < 0.8


# -- all of them ---------------------------------------------------------------------------


def looks(*fills: float | None) -> dict[str, tuple[float | None, ...]]:
    return {name: (fill, fill) for name, fill in zip(NAMES, fills, strict=True)}


def test_nothing_set():
    cfg, unread = farm_cfg(), Resources()
    assert storages_full(unread, cfg, looks(1.0, 1.0, 1.0)) is True
    assert storages_full(unread, cfg, looks(1.0, 1.0, MISSING)) is True
    # A bar that was not measured is not full: farming goes on.
    assert storages_full(unread, cfg, looks(1.0, 1.0, None)) is False
    assert storages_full(unread, cfg, looks(1.0, 0.9, 1.0)) is False
    assert storages_full(unread, cfg, look_again(FULL, {})) is None
    # One storage with room is enough, whatever the others will say.
    assert storages_full(unread, cfg, {**look_again(FULL, {}), "gold": (0.1, 0.1)}) is False


def test_a_capacity_that_was_set_wins_over_the_bar():
    cfg = farm_cfg(gold_capacity=1000, elixir_capacity=1000)
    rich, poor = Resources(gold=1000, elixir=1000), Resources(gold=1000, elixir=5)
    assert storages_full(rich, cfg, looks(0.5, 0.5, 1.0)) is True
    assert storages_full(poor, cfg, looks(1.0, 1.0, 1.0)) is False
    assert storages_full(Resources(gold=1000), cfg, looks(1.0, 1.0, 1.0)) is None
    # Dark elixir has none, so its bar counts.
    assert storages_full(rich, cfg, looks(1.0, 1.0, 0.4)) is False


def test_a_storage_upgraded_since_its_capacity_was_looked_up(default_data, tmp_path):
    default_data["farm"]["elixir_capacity"] = 14_000_000
    account = Account(12, 14_000_000, 14_000_000, 240_000)
    cfg = apply_account(parse_config(default_data, tmp_path), account).farm
    assert cfg.looked_up == ("gold", "dark_elixir")
    held = Resources(gold=14_000_000, elixir=14_000_000, dark_elixir=240_000)
    assert storages_full(held, cfg, looks(1.0, 0.93, 1.0)) is True
    assert storages_full(held, cfg, looks(0.93, 1.0, 1.0)) is False
    assert storages_full(held, cfg, looks(None, 1.0, 1.0)) is True
    assert storages_full(held, cfg) is True


# -- the farm ------------------------------------------------------------------------------


class Village:
    """The real village routine before the farm, on pictures of the bars."""

    def __init__(self, window_config, **changes) -> None:
        quiet = replace(window_config.village, collect_enabled=False)
        routine = VillageRoutine(quiet, frames.shipped_layout(), ScreenSequence())
        self.h = Harness()
        self.h.farm = Farm(
            replace(window_config.farm, **changes), SETTLE_S, self.run, self.h.attacks,
            self.h.classifier,
        )  # fmt: skip
        self._routine = routine
        self.frame = ROOM
        self.now = 100.0

    def run(self, ctx) -> None:
        self._routine.run(replace(ctx, frame=self.frame))

    def ticks(self, frame, count: int, step: float = 2.0) -> int:
        """How many attacks start in ``count`` ticks with ``frame`` on the screen."""
        self.frame, before = frame, self.h.attacked
        for _ in range(count):
            self.h.tick(self.now)
            self.now += step
        return self.h.attacked - before


@pytest.mark.parametrize("full", [FULL, no_dark(FULL)], ids=["dark elixir", "low town hall"])
def test_with_the_defaults_it_attacks_until_the_storages_are_full(window_config, full):
    village = Village(window_config)
    assert village.h.farm._cfg.capacity("gold") == 0
    # Two looks, then the next attack: one follows the other.
    assert village.ticks(ROOM, 6, step=70.0) == 3
    assert village.ticks(MIXED, 6, step=70.0) == 3
    assert village.ticks(full, 12, step=70.0) == 0
    assert village.h.farm.free_s(village.now, village.h.state.resources) == float("inf")
    # Something was bought: it goes on.
    assert village.ticks(MIXED, 2, step=70.0) == 1


def test_full_storages_with_an_interval_give_one_attack_an_hour(window_config):
    village = Village(window_config, full_interval_s=3600.0)
    assert village.ticks(FULL, 3 * 3600 // 300, step=300.0) == 3


def test_battles_without_an_army_do_not_follow_each_other():
    h = Harness(
        farm_cfg(min_interval_s=20.0, max_attacks_per_hour=40),
        Attacks(AttackResult(AttackStatus.SKIPPED, "no troops", home=True)),
    )
    starts = []
    for now in range(100, 2100, 10):
        before = h.attacked
        h.tick(float(now))
        starts += [now] * (h.attacked - before)
    assert starts[:3] == [100, 120, 140]
    assert starts[3] - starts[2] == SKIPPED_WAIT_S == starts[4] - starts[3]
