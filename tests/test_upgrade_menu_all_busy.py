"""Every builder busy: the list is opened again once the village shows a free one."""

from dataclasses import replace

from test_upgrade_menu_run import DONE, NOTHING, Rig

from cocbot.upgrade_menu_run import BUSY_LIST_S, INCOMPLETE_RETRY_S


def busy_rig(window_config, *counts, **menu):
    """The list was read with every builder busy; then the village shows ``counts``."""
    busy = replace(NOTHING, reason="no free builder")
    rig = Rig(window_config, busy, DONE, walls_first_when_full=True, menu_retry_s=21600, **menu)
    left = list(counts)
    rig.scheduler._builders = lambda frame, screen: left.pop(0) if len(left) > 1 else left[0]
    rig.tick(100.0)
    return rig


def test_with_every_builder_busy_the_list_is_not_opened_again_for_nothing(window_config):
    """Live 28.12.: all six builders busy for days, the list of 17 pages every 15 minutes."""
    rig = busy_rig(window_config, (0, 6), (0, 6), (1, 6))
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    rig.tick(100.0 + 2 * INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 1
    # One is free: at once, and it may go to a wall first.
    rig.tick(101.0 + 2 * INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2 and rig.menu_calls.walls[1] > 0


def test_a_free_builder_is_used_before_the_usual_wait_is_over(window_config):
    rig = busy_rig(window_config, (1, 6))
    rig.tick(161.0)
    assert len(rig.menu_calls.devices) == 2


def test_every_two_hours_the_list_is_read_all_the_same(window_config):
    rig = busy_rig(window_config, (0, 6))
    rig.tick(100.0 + BUSY_LIST_S - 1)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(100.0 + BUSY_LIST_S)
    assert len(rig.menu_calls.devices) == 2


def test_an_unread_counter_leaves_the_usual_wait(window_config):
    rig = busy_rig(window_config, None)
    rig.tick(100.0 + INCOMPLETE_RETRY_S - 1)
    assert len(rig.menu_calls.devices) == 1
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2


def test_an_unread_list_does_not_count_as_every_builder_busy(window_config):
    unread = replace(NOTHING, reason="no free builder", complete=False)
    rig = Rig(window_config, unread, unread)
    rig.scheduler._builders = lambda frame, screen: (0, 6)
    rig.tick(100.0)
    rig.tick(100.0 + INCOMPLETE_RETRY_S)
    assert len(rig.menu_calls.devices) == 2
