"""Magic items and event treats in ``cocbot run --items`` and in ``cocbot items``.

``ItemsScheduler`` decides when ``items_flow.ItemsFlow`` runs, at two moments:

- ``wrap`` (village ticks, inside the farm): the builder, research and resource potions
  by ``items_rules``, every ``interval_s``; the treats by their expiry alone (an unused
  loot treat that expires within ``treat_expire_hours``), every ``treat_check_interval_s``;
- ``before_attack`` (``farm.Farm`` calls it right before it starts an attack, with its
  ``farm.Outlook``): the power and hero potions and the loot treats (``about_to_attack``;
  only when the last attack of the run was done, see ``items_rules``). It returns whether
  the village is shown afterwards; the attack waits for the next tick otherwise.

Gates for both: ``[items] enabled``, the village settled for ``village.settle_s``, no
collect tap in this tick, items not stopped, fewer than ``max_uses_per_run`` uses
(``used`` and ``dry_run`` results). A potion the backpack does not show or whose dialog
has no "Use" is not tried again in this run; ``dry_run`` tries each potion once per
run. A call that found no village with nothing open (``not_ready``: nothing tapped)
ends this look; ``MAX_NOT_READY`` of them in a row stop items. Any other outcome than
those of ``items_flow.GOES_ON`` stops items for the run; a locked session or a minimized
window ends a call without stopping anything. Farming is never stopped by items: their
errors are caught here.

When each potion was used comes from ``items_state.PotionLog`` (kept across runs; the flow
writes it right before "Use") and from this run's own results.
"""

import logging
import time
from collections.abc import Callable

from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import BotError, SessionLocked, WindowMinimized
from cocbot.farm import Outlook
from cocbot.geometry import Frame
from cocbot.glyphs import read_fraction
from cocbot.items_config import ItemsConfig
from cocbot.items_flow import GOES_ON, ItemsFlow, ItemsResult, ItemsStatus
from cocbot.items_layout import ITEM_NAMES, TARGETED
from cocbot.items_rules import ATTACK_POTIONS, VILLAGE_POTIONS, Facts, choose_treat, potion_decision
from cocbot.items_state import PotionLog, potion_log
from cocbot.items_vision import find_slot
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.upgrade_layout import BUILDER_STRIP
from cocbot.vision import ScreenClassifier

log = logging.getLogger("cocbot.items")

FlowFactory = Callable[[Device], ItemsFlow]
_COUNTS = (ItemsStatus.USED, ItemsStatus.DRY_RUN)
# Calls in a row that found the village not ready stop items for the run.
MAX_NOT_READY = 5


def log_targets(frame: Frame) -> list[str]:
    """ "would use X on Y" for every item with a target the open backpack shows."""
    lines = []
    for name in TARGETED:
        if find_slot(frame, name) is not None:
            line = f"would use {name} on {ITEM_NAMES[name].target} (dry-run only)"
            log.info(format_event("items_would_use", item=name) + f" - {line}")
            lines.append(line)
    return lines


class ItemsScheduler:
    """One instance lives for the whole run."""

    def __init__(
        self,
        cfg: ItemsConfig,
        flow: FlowFactory,
        *,
        settle_s: float,
        potions: PotionLog | None = None,
    ) -> None:
        self._cfg = cfg
        self._flow = flow
        self._settle_s = settle_s
        self._log = potions
        self.not_ready = 0
        self.uses = 0
        self.results: list[ItemsResult] = []
        self.stopped: str | None = None
        self.used_at: dict[str, float] = {}
        # Potions not to try again in this run (not found, no Use, dry run done).
        self.done: set[str] = set()
        self.last_look: float | None = None
        self.last_treats: float | None = None
        self.last_attack_treats: float | None = None
        self._waiting: str | None = None
        self._ready = True

    # --- the supervisor's side -------------------------------------------------------
    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.on_village(ctx)

        return handle

    def not_now(self, ctx: TickContext) -> str | None:
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if self.stopped is not None:
            return "stopped"
        if self.uses >= self._cfg.max_uses_per_run:
            return "run_limit"
        return None

    def _wait(self, why: str | None) -> bool:
        if why is not None and why != self._waiting:
            log.info(format_event("items_wait", why=why))
        self._waiting = why
        return why is not None

    def on_village(self, ctx: TickContext) -> None:
        if self._wait(self.not_now(ctx)):
            return
        builders = read_fraction(ctx.frame, BUILDER_STRIP)
        facts = Facts(now=ctx.now, builders=builders)
        self._ready = True
        if self.last_look is None or ctx.now - self.last_look >= self._cfg.interval_s:
            self.last_look = ctx.now
            self._potions(ctx.device, VILLAGE_POTIONS, facts)
        if self._go_on() and self._treats_due(ctx.now):
            self._treat(ctx.device, facts)

    def before_attack(self, ctx: TickContext, outlook: Outlook) -> bool:
        """Right before an attack: attack potions and loot treats. Whether the village is
        shown afterwards (True when nothing was tapped)."""
        if self._wait(self.not_now(ctx)):
            return True
        facts = Facts(
            now=ctx.now,
            about_to_attack=True,
            attacks_left=outlook.attacks_left,
            within_hour=outlook.within_hour,
            last_attack_done=outlook.last_done,
            storages_full=outlook.full,
        )
        self._ready = True
        tapped = self._potions(ctx.device, ATTACK_POTIONS, facts)
        if self._go_on() and self._cfg.treats and self._treats_due(ctx.now, soon=True):
            tapped = self._treat(ctx.device, facts) or tapped
        return self.stopped is None or not tapped

    # --- calls -----------------------------------------------------------------------
    def _go_on(self) -> bool:
        """Whether this look goes on: items not stopped, the last call found the village."""
        return self.stopped is None and self._ready

    def _used_at(self, now: float) -> dict[str, float]:
        used = dict(self._log.used_at(now)) if self._log is not None else {}
        for item, at in self.used_at.items():
            used[item] = max(at, used.get(item, at))
        return used

    def _treats_due(self, now: float, soon: bool = False) -> bool:
        if not self._cfg.treats or self.uses >= self._cfg.max_uses_per_run:
            return False
        # Before an attack the box is looked into again after a tenth of the interval
        # (counted from the last look before an attack: a village look does not count).
        last = self.last_attack_treats if soon else self.last_treats
        if last is None:
            return True
        wait = self._cfg.treat_check_interval_s / (10 if soon else 1)
        return now - last >= wait

    def _potions(self, device: Device, items: tuple[str, ...], facts: Facts) -> bool:
        tapped = False
        for item in items:
            if not self._go_on() or self.uses >= self._cfg.max_uses_per_run:
                break
            if item in self.done:
                continue
            decision = potion_decision(self._cfg, item, facts, self._used_at(facts.now))
            log.info(format_event("items_rule", item=item, use=decision.use) + f" - {decision.why}")
            if decision.use:
                result = self._call(device, lambda flow, item=item: flow.use_item(item))
                tapped = tapped or bool(result and result.taps)
                if result is not None:
                    self._after_potion(item, result, facts.now)
        return tapped

    def _after_potion(self, item: str, result: ItemsResult, now: float) -> None:
        # "Use" may have been tapped (a call that failed does not know): running from now.
        if result.status is ItemsStatus.USED or {"item_use", "?"} & set(result.taps):
            self.used_at[item] = now
        if result.status in (ItemsStatus.NOT_FOUND, ItemsStatus.NO_USE, ItemsStatus.DRY_RUN):
            self.done.add(item)

    def _treat(self, device: Device, facts: Facts) -> bool:
        if facts.about_to_attack:
            self.last_attack_treats = facts.now
        else:
            self.last_treats = facts.now
        result = self._call(
            device, lambda flow: flow.use_treat(lambda cards: choose_treat(self._cfg, cards, facts))
        )
        return bool(result and result.taps)

    def _call(self, device: Device, run: Callable[[ItemsFlow], ItemsResult]) -> ItemsResult | None:
        try:
            result = run(self._flow(device))
        except (SessionLocked, WindowMinimized):
            log.warning(format_event("items_interrupted"))
            raise
        except BotError as exc:
            # It may have tapped before it failed: the screen is not known to be home.
            why = " ".join(str(exc).split())
            self._stop(f"an items call failed: {why}")
            return ItemsResult("call", ItemsStatus.UNKNOWN, why, taps=["?"])
        self.results.append(result)
        if result.status is ItemsStatus.NOT_READY:
            # Nothing was tapped: this look ends, a later one tries again.
            self._ready = False
            self.not_ready += 1
            if self.not_ready >= MAX_NOT_READY:
                self._stop(f"{self.not_ready} calls in a row found the village not ready")
            return result
        self.not_ready = 0
        if result.status in _COUNTS:
            self.uses += 1
        if result.status not in GOES_ON:
            self._stop(f"{result.what}: {result.status.value} ({result.reason or '-'})")
        return result

    def _stop(self, why: str) -> None:
        self.stopped = why
        log.warning(format_event("items_stopped") + f" - {why}; no more items in this run")


def make_flow_factory(
    config: Config,
    classifier: ScreenClassifier,
    cfg: ItemsConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    dump: Callable[[Frame, str], None],
    potions: PotionLog | None = None,
) -> FlowFactory:
    def is_village(frame: Frame) -> bool:
        return classifier.classify(frame).screen is Screen.VILLAGE

    def factory(device: Device) -> ItemsFlow:
        return ItemsFlow(
            device,
            is_village,
            dry_run=cfg.dry_run,
            dump=dump,
            sleep=sleep,
            clock=clock,
            on_bag=log_targets if cfg.log_target_items else None,
            before_use=None if potions is None else potions.record,
        )

    return factory


def make_items(
    config: Config,
    classifier: ScreenClassifier,
    cfg: ItemsConfig,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    dump: Callable[[Frame, str], None],
) -> ItemsScheduler | None:
    """The scheduler of ``cocbot run --items``; None while ``[items] enabled`` is false."""
    if not cfg.enabled:
        log.info(format_event("items_off") + " - [items] enabled = false")
        return None
    potions = potion_log(config.logging.dir)
    factory = make_flow_factory(
        config, classifier, cfg, sleep=sleep, clock=clock, dump=dump, potions=potions
    )
    return ItemsScheduler(cfg, factory, settle_s=config.village.settle_s, potions=potions)
