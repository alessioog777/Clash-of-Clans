"""What the bot reads about the account by itself. The crops are from the live game."""

from pathlib import Path
from types import SimpleNamespace

import cv2
import numpy as np
import pytest

from cocbot.account import (
    BESIDE,
    TIPS,
    Account,
    apply_account,
    load_account,
    look_at_storages,
    read_capacity,
    save_account,
    tip_open,
)
from cocbot.account_run import AccountRoutine, UntilDone, detect_account, town_hall_of
from cocbot.brightness import HOLD_S, LOOKS, AutoGain, digit_white
from cocbot.config import parse_config
from cocbot.control import Step
from cocbot.errors import ScreenshotError, WindowMinimized
from cocbot.geometry import Point
from cocbot.images import read_image
from cocbot.menu_filter import BUTTON, chosen, clear_filter, filter_on, window_open
from cocbot.state import Screen
from cocbot.upgrade_menu_layout import RowKind
from cocbot.upgrade_menu_listing import NO_TOWN_HALL

DATA = Path(__file__).parent / "data" / "account"


def frame(name: str, x: int = 850, y: int = 0) -> np.ndarray:
    crop = cv2.imread(str(DATA / f"{name}.png"))
    whole = np.zeros((750, 1200, 3), np.uint8)
    whole[y : y + crop.shape[0], x : x + crop.shape[1]] = crop
    return whole


GOLD, ELIXIR, DARK = frame("tip_gold"), frame("tip_elixir"), frame("tip_dark")
PLAIN = np.zeros_like(GOLD)


class Phone:
    """A game whose picture follows from the taps: ``after(point, picture)``."""

    def __init__(self, picture, after) -> None:
        self.picture = picture
        self.after = after
        self.taps: list[Point] = []

    def screenshot(self):
        return self.picture

    def tap(self, point: Point) -> None:
        self.taps.append(point)
        self.picture = self.after(point, self.picture)


# -- storages ------------------------------------------------------------------------------


@pytest.mark.parametrize(
    ("picture", "name", "size"),
    [(GOLD, "gold", 29_000_000), (ELIXIR, "elixir", 29_000_000), (DARK, "dark_elixir", 470_000)],
)
def test_the_window_of_a_storage_is_read(picture, name, size):
    assert read_capacity(picture, name) == size
    for other in set(TIPS) - {name}:
        assert not tip_open(picture, other)
        assert read_capacity(picture, other) is None


def storages(point: Point, _picture):
    pictures = {
        TIPS["gold"].bar: GOLD,
        TIPS["elixir"].bar: ELIXIR,
        TIPS["dark_elixir"].bar: DARK,
    }
    return pictures.get(point, PLAIN)


def test_every_window_is_closed_beside_the_bars():
    phone = Phone(PLAIN, storages)
    held = {"gold": 5, "elixir": 5, "dark_elixir": 5}
    found = look_at_storages(phone, lambda f: f is PLAIN, lambda f: held, lambda s: None)
    assert found == {"gold": 29_000_000, "elixir": 29_000_000, "dark_elixir": 470_000}
    assert phone.taps == [
        TIPS["gold"].bar, BESIDE, TIPS["elixir"].bar, BESIDE, TIPS["dark_elixir"].bar, BESIDE,
    ]  # fmt: skip


def test_a_bar_that_is_not_there_is_not_tapped():
    phone = Phone(PLAIN, storages)
    held = {"gold": 5, "elixir": None, "dark_elixir": None}
    look_at_storages(phone, lambda f: f is PLAIN, lambda f: held, lambda s: None)
    assert phone.taps == [TIPS["gold"].bar, BESIDE]
    phone = Phone(PLAIN, storages)
    assert look_at_storages(phone, lambda f: False, lambda f: held, lambda s: None) == {}
    assert phone.taps == []


def test_a_storage_smaller_than_what_it_holds_was_misread():
    phone = Phone(PLAIN, storages)
    held = {"gold": 30_000_000, "elixir": None, "dark_elixir": None}
    assert look_at_storages(phone, lambda f: f is PLAIN, lambda f: held, lambda s: None) == {}


# -- the filter of the builder menu --------------------------------------------------------

FILTERED = frame("menu_filtered", 806)
UNFILTERED = frame("menu_unfiltered", 806)
LIT = frame("filter_lit", 370)
OFF = frame("filter_off", 370)


def test_a_filter_is_seen():
    assert filter_on(FILTERED) and not window_open(FILTERED)
    assert not filter_on(UNFILTERED) and not window_open(UNFILTERED)
    assert window_open(LIT) and window_open(OFF)
    assert not filter_on(LIT) and not filter_on(OFF)
    assert chosen(LIT) == [Point(630, 411)] and chosen(OFF) == []


def test_the_filter_is_taken_off_and_the_menu_closed():
    def after(point, picture):
        if picture is FILTERED:
            return LIT if point == BUTTON else picture
        if picture is LIT:
            return OFF if point == Point(630, 411) else FILTERED
        return UNFILTERED if picture is OFF else PLAIN

    phone = Phone(FILTERED, after)
    assert clear_filter(phone, lambda s: None) is True
    assert phone.picture is PLAIN
    phone = Phone(UNFILTERED, after)
    assert clear_filter(phone, lambda s: None) is False
    assert phone.taps == []


def test_a_filter_that_stays_is_left_alone():
    phone = Phone(FILTERED, lambda point, picture: picture)
    assert clear_filter(phone, lambda s: None) is False
    assert phone.taps == [BUTTON]


# -- the town hall -------------------------------------------------------------------------


def listing(*rows, reason="complete"):
    return SimpleNamespace(rows=rows, reason=reason, complete=True)


def row(kind=RowKind.BUILDING, name="cannon", level=None, busy=False):
    return SimpleNamespace(kind=kind, name_id=name, th_level=level, in_progress=busy)


def hall(level):
    return row(RowKind.TOWN_HALL, "town_hall", level)


def test_the_menu_names_the_next_town_hall():
    assert town_hall_of(listing(row(), hall(13))) == 12
    assert town_hall_of(listing(row(), hall(None))) == 0
    assert town_hall_of(listing(hall(13), hall(12))) == 0
    assert town_hall_of(None) == 0
    assert town_hall_of(listing(*[row()] * 5, reason=NO_TOWN_HALL)) == 19
    assert town_hall_of(listing(*[row()] * 4, reason=NO_TOWN_HALL)) == 0
    maybe = row(RowKind.UNKNOWN, None, busy=True)  # the town hall itself in progress?
    assert town_hall_of(listing(maybe, *[row()] * 5, reason=NO_TOWN_HALL)) == 0
    assert town_hall_of(listing(*[row()] * 9, reason="no end proof")) == 0


# -- what follows from it ------------------------------------------------------------------


@pytest.fixture
def base(default_data, tmp_path):
    default_data["opponent"]["mode"] = default_data["zap"]["mode"] = "use"
    return parse_config(default_data, tmp_path)


@pytest.mark.parametrize(
    ("account", "level", "loot", "mode"),
    [
        (Account(12, 14_000_000, 14_000_000, 240_000), 12, 3_000_000, "use"),
        (Account(19, 29_000_000, 29_000_000, 470_000), 19, 1_400_000, "off"),
        (Account(0, 29_000_000, 29_000_000, 470_000), 0, 1_400_000, "off"),
        (Account(8, 2_000_000, 2_000_000, 0), 8, 400_000, "off"),
        (Account(), 0, 300_000, "off"),
    ],
)
def test_the_account_fills_what_is_not_set(base, account, level, loot, mode):
    config = apply_account(base, account)
    assert config.upgrade.town_hall_level == level
    assert config.attack.min_loot == loot
    assert config.opponent.mode == config.zap.mode == mode
    assert config.farm.capacity("gold") == account.gold


def test_a_number_in_the_configuration_wins(default_data, tmp_path):
    default_data["farm"]["gold_capacity"] = 8_000_000
    default_data["upgrade"]["town_hall_level"] = 11
    default_data["attack"]["min_loot"] = 111_111
    config = apply_account(parse_config(default_data, tmp_path), Account(12, 14_000_000, 9, 9))
    assert config.farm.capacity("gold") == 8_000_000
    assert config.upgrade.town_hall_level == 11
    assert config.attack.min_loot == 111_111


def test_the_account_is_kept_for_the_terminal(tmp_path):
    assert load_account(tmp_path) == Account()
    account = Account(12, 14_000_000, 14_000_000, 240_000)
    save_account(tmp_path, account)
    assert load_account(tmp_path) == account
    (tmp_path / "account.json").write_text('{"gold": "many"}', encoding="utf-8")
    assert load_account(tmp_path) == Account()


# -- the look itself -----------------------------------------------------------------------


def context(now, screen=Screen.VILLAGE):
    state = SimpleNamespace(screen_age=lambda _now: 60.0, last_collect_at=None)
    return SimpleNamespace(
        device=None, now=now, state=state, classification=SimpleNamespace(screen=screen)
    )


def test_the_look_is_repeated_and_then_given_up():
    answers = [ScreenshotError("blurred"), Account(0, 1000, 0, 0), Account(0, 1000, 0, 0)]

    def look(_device, _account):
        answer = answers.pop(0)
        if isinstance(answer, Exception):
            raise answer
        return answer

    routine = AccountRoutine(look, 3.0)
    handle = routine.wrap(lambda ctx: None)
    handle(context(0.0, Screen.BATTLE))
    handle(context(1.0))
    handle(context(2.0))  # too soon after the first
    assert routine.looks == 1 and not routine.done
    handle(context(30.0))
    handle(context(60.0))
    assert routine.done and routine.account.gold == 1000


def test_a_minimised_window_costs_no_look():
    def look(_device, _account):
        raise WindowMinimized("minimised")

    routine = AccountRoutine(look, 3.0)
    with pytest.raises(WindowMinimized):
        routine.wrap(lambda ctx: None)(context(0.0))
    assert routine.looks == 0 and not routine.done


@pytest.mark.parametrize("step", [Step.TICK, Step.STOP])
def test_the_first_part_ends_with_the_look_or_with_the_user(step):
    control = SimpleNamespace(step=lambda now, idle=False: step, holds=lambda screen: False)
    routine = SimpleNamespace(done=False)
    until = UntilDone(control, routine)
    assert until.step(0.0) is step
    routine.done = True
    assert until.step(0.0) is Step.STOP
    assert until.stopped is (step is Step.STOP)


def test_a_stop_during_the_look_ends_the_run(window_config):
    def make_supervisor(_registry, until):
        return SimpleNamespace(run=lambda: until.step(0.0))

    control = SimpleNamespace(step=lambda now, idle=False: Step.STOP, holds=lambda s: False)
    from cocbot.run_cli import build_classifier

    found = detect_account(
        window_config, build_classifier(window_config), control, make_supervisor,
        sleep=lambda s: None, clock=lambda: 0.0,
    )  # fmt: skip
    assert found is None


# -- brightness ----------------------------------------------------------------------------


def test_a_dark_picture_is_recognised_by_its_digits():
    dark = frame("dark_hud")
    assert digit_white(dark) == 224
    assert digit_white(PLAIN) is None


def test_a_dark_picture_is_brightened_after_a_while():
    dark, now = frame("dark_hud"), [0.0]
    gain = AutoGain(clock=lambda: now[0])
    assert np.array_equal(gain.apply(dark), dark)
    for _ in range(LOOKS + 1):
        now[0] += HOLD_S
        last = gain.apply(dark)
    assert digit_white(last) == 255
    normal = np.where(dark == 224, 255, dark).astype(np.uint8)
    assert digit_white(normal) == 255
    for _ in range(LOOKS + 1):
        now[0] += HOLD_S
        last = gain.apply(normal)
    assert np.array_equal(last, normal)


def test_a_picture_is_read_from_a_path_with_an_umlaut(tmp_path):
    folder = tmp_path / "Jörg Müller"
    folder.mkdir()
    (folder / "x.png").write_bytes((DATA / "menu_filtered.png").read_bytes())
    assert read_image(folder / "x.png").shape == (55, 394, 3)
    assert read_image(folder / "y.png") is None
