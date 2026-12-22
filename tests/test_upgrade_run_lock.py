"""The wall path and the village check after a call under a locked Windows session: a
call that fails, or a screen other than the village afterwards, while the session is
locked now is the lock (``SessionLocked``, upgrading goes on after the unlock); while it
is unlocked it stops upgrading as before (live: a tap the game swallowed as Windows
locked stopped walls and the builder menu for the rest of the run)."""

import frames
import pytest
from fakes import FakeDevice
from test_upgrade_menu_run import BOUGHT, DONE, MenuCalls, menu_cfg
from test_upgrade_run import PAID, Calls, Harness, Screens, cfg

from cocbot.errors import ScreenshotError, SessionLocked
from cocbot.state import Resources, Screen
from cocbot.upgrade import UpgradeResult, UpgradeStatus
from cocbot.upgrade_menu_run import MenuScheduler
from cocbot.upgrade_result import MenuResult

FULL = 14_000_000
FAILED = [UpgradeStatus.ABORTED, UpgradeStatus.STUCK, UpgradeStatus.NOT_HOME]


class LockableDevice(FakeDevice):
    """A ``FakeDevice`` with the window backend's lock probe."""

    def __init__(self, items=None) -> None:
        super().__init__(items or [frames.village_frame(1)], frames.SIZE)
        self.locked = False
        self.probes = 0

    def session_locked(self) -> bool:
        self.probes += 1
        return self.locked


def harness(window_config, calls=None, screens=None, items=None, menu=None):
    rig = Harness(cfg(window_config), calls, screens)
    rig.device = LockableDevice(items)
    if menu is not None:
        rig.upgrader.menu = menu
    return rig


def menu_scheduler(window_config, *results):
    calls = MenuCalls(*results)
    config = cfg(window_config)
    return calls, MenuScheduler(menu_cfg(config), calls, min_interval_s=60)


# -- the wall call -----------------------------------------------------------------------


@pytest.mark.parametrize("status", FAILED)
def test_a_failed_wall_call_while_locked_is_the_lock_and_upgrading_goes_on(window_config, status):
    failed = UpgradeResult(status, reason="the tap selected no wall", taps=("zoom", "wall"))
    done = UpgradeResult(UpgradeStatus.DONE, price=1, spent=1, taps=PAID)
    rig = harness(window_config, Calls(failed, done))
    rig.device.locked = True
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    upgrader = rig.upgrader
    assert upgrader.stopped is None
    assert upgrader.started == [100.0] and upgrader.upgraded == []
    assert upgrader.results == [failed]
    assert rig.state.resources.gold is None
    # After the unlock the next call is due under the usual rules.
    rig.device.locked = False
    rig.refill()
    rig.tick(200.0)
    assert len(rig.calls.devices) == 2 and upgrader.upgraded == [200.0]
    assert upgrader.stopped is None


@pytest.mark.parametrize("status", FAILED)
def test_a_failed_wall_call_while_unlocked_still_stops_upgrading(window_config, status):
    rig = harness(window_config, Calls(UpgradeResult(status, reason="r")))
    rig.tick(100.0)
    assert rig.device.probes == 1
    assert rig.upgrader.stopped == f"upgrade status {status.value}: r"
    rig.refill()
    rig.tick(1000.0)
    assert len(rig.calls.devices) == 1


def test_an_unverified_wall_call_stands_while_locked(window_config):
    sent = UpgradeResult(UpgradeStatus.UNVERIFIED, reason="r", taps=PAID[:3])
    rig = harness(window_config, Calls(sent))
    rig.device.locked = True
    rig.tick(100.0)
    assert rig.upgrader.stopped is not None and rig.upgrader.upgraded == [100.0]
    assert rig.device.probes == 0


def test_a_sent_confirm_counts_when_the_lock_ends_the_wall_call(window_config):
    late = UpgradeResult(UpgradeStatus.NOT_HOME, price=1, spent=1, taps=PAID, reason="r")
    rig = harness(window_config, Calls(late))
    rig.device.locked = True
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    assert rig.upgrader.upgraded == [100.0] and rig.upgrader.stopped is None


def test_a_wall_call_that_goes_on_never_asks_for_the_lock(window_config):
    rig = harness(window_config, Calls(UpgradeResult(UpgradeStatus.DONE, taps=PAID)))
    rig.device.locked = True
    rig.tick(100.0)
    assert rig.device.probes == 0 and rig.upgrader.stopped is None


# -- the village check after a call ------------------------------------------------------


def test_no_village_after_a_wall_call_while_locked_is_the_lock(window_config):
    rig = harness(window_config, Calls(), Screens(Screen.POPUP, Screen.VILLAGE))
    rig.device.locked = True
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    assert rig.upgrader.stopped is None and rig.upgrader.upgraded == [100.0]
    rig.device.locked = False
    rig.refill()
    rig.tick(200.0)
    assert len(rig.calls.devices) == 2 and rig.upgrader.stopped is None


def test_no_village_after_a_wall_call_while_unlocked_still_stops(window_config):
    rig = harness(window_config, Calls(), Screens(Screen.POPUP))
    rig.tick(100.0)
    assert rig.device.probes == 1
    assert rig.upgrader.stopped == "the screen after the upgrade is popup, not the village"


def test_no_frame_after_a_call_while_locked_is_the_lock(window_config):
    rig = harness(window_config, Calls(), items=[ScreenshotError("gone")])
    rig.device.locked = True
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    assert rig.upgrader.stopped is None
    rig = harness(window_config, Calls(), items=[ScreenshotError("gone")])
    rig.tick(100.0)
    assert rig.upgrader.stopped == "the village could not be verified: gone"


def test_a_lock_refusing_the_frame_after_a_call_stops_nothing(window_config):
    refused = SessionLocked("the Windows session is locked")
    rig = harness(window_config, Calls(), items=[refused])
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    assert rig.upgrader.stopped is None


def test_no_village_after_a_menu_call_while_locked_is_the_lock(window_config):
    calls, menu = menu_scheduler(window_config, DONE, DONE)
    rig = harness(window_config, Calls(), Screens(Screen.POPUP, Screen.VILLAGE), menu=menu)
    rig.device.locked = True
    with pytest.raises(SessionLocked):
        rig.tick(100.0)
    assert rig.upgrader.stopped is None and menu.stopped is None
    assert menu.purchases == [100.0] and rig.state.resources.gold is None
    assert rig.calls.devices == []
    # After the unlock the menu runs again once its interval passed.
    rig.device.locked = False
    rig.state.resources = Resources(gold=FULL)
    rig.tick(200.0)
    assert len(calls.devices) == 2 and rig.upgrader.stopped is None


def test_no_village_after_a_menu_call_while_unlocked_still_stops(window_config):
    opened = MenuResult(UpgradeStatus.NOTHING_ELIGIBLE, taps=BOUGHT[:1], complete=True)
    _, menu = menu_scheduler(window_config, opened)
    rig = harness(window_config, Calls(), Screens(Screen.POPUP), menu=menu)
    rig.tick(100.0)
    assert rig.device.probes == 1
    assert rig.upgrader.stopped == "the screen after the menu call is popup, not the village"
