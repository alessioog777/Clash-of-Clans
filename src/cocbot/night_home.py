"""The way home from the night village for everything that plays at home.

``cocbot run`` without ``--night`` (farm, care, a single attack, ranked), the look at the
account before any run and the jobs of the clan war may all find the game in the night village.
The boat, its budgets and what is closed before are those of a trip (``night_travel``): nothing
is collected, bought or fought there. ``[night] enabled`` and its ``dry_run`` are about trips and
do not count here; a dry run of the whole bot sends nothing here either.
"""

import logging
import time
from collections.abc import Callable, Mapping

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError
from cocbot.events import error_text, format_event
from cocbot.items_cli import dump_saver
from cocbot.night_config import NightConfig
from cocbot.night_flow import make_flow_factory
from cocbot.night_layout import FRAME
from cocbot.night_run import MAX_RETURNS, RETURN_PAUSE_S, FlowFactory, NightReturn
from cocbot.night_state import NightLog
from cocbot.night_tap import NightError
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.night")


def home_flow(
    config: Config,
    classifier: ScreenClassifier,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> FlowFactory | None:
    """Flows that are only good for ``tidy``; None where the night village is not known."""
    if config.size != FRAME:
        return None
    try:
        return make_flow_factory(
            config,
            NightConfig(enabled=True, dry_run=False),
            classifier,
            NightLog(None),
            save=dump_saver(config.capture.dir),
            sleep=sleep,
            clock=clock,
        )
    except BotError as exc:  # a layout of the user's own: the run goes on without the way home
        log.warning(format_event("night_way_home_off", error=error_text(exc)))
        return None


def add_way_home(
    config: Config,
    classifier: ScreenClassifier,
    extra: dict[str, object],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
) -> None:
    """The way home among ``extra["closers"]`` of a run that has no trips."""
    flow = home_flow(config, classifier, sleep, clock)
    if flow is None:
        return
    found = extra.get("closers")
    closers = found if isinstance(found, Mapping) else {}
    extra["closers"] = {**closers, **NightReturn(flow).handlers()}


def sail_home(
    flow: FlowFactory,
    device: Device,
    sleep: Callable[[float], None],
    halt: Callable[[], bool] = lambda: False,
) -> str:
    """For a job without a main loop: "" once the home village is shown, else why not. As often
    as a run tries it. ``DryStop`` goes up."""
    why = ""
    for number in range(1, MAX_RETURNS + 1):
        if number > 1:
            sleep(RETURN_PAUSE_S)
            if halt():
                break
        log.info(format_event("night_return", number=number))
        try:
            if flow(device).tidy():
                return ""
            why = "the boat home was not found or did not sail"
        except NightError as exc:
            why = str(exc)
        log.warning(
            format_event("night_return_failed", number=number, limit=MAX_RETURNS) + f" - {why}"
        )
    return f"the game stays in the night village: {why}"
