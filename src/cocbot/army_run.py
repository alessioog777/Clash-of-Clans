"""The army routine in ``cocbot run --army`` and what it shares with ``cocbot army``.

``ArmyRoutine.wrap(village)`` is a village handler: the village chores first, then one
``army_flow.ArmySelect`` call when one is due: the village has been on screen for
``village.settle_s``, no collect tap was sent in this tick, and either no call was made in
this run yet, or ``min_interval_h`` passed since the last one and the wanted recipe is not
the one last selected (``<logs>/army_state.json``, written after a selection). One more is
due as soon as the builder menu sent a hero to be upgraded (``hero_buys``): the slot of that
hero stays empty until another one is picked. When that call or the swap in it fails it is
repeated after ``HERO_RETRY_S``, ``HERO_TRIES`` calls in all. A call
whose "Use" led to an unknown screen (``danger``) or ``MAX_FAILURES`` failed calls in a row
end the routine for the run (``army_stopped``).
"""

import json
import logging
import time
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from pathlib import Path

from cocbot.army_config import FILE, ArmyConfig, load_army_config
from cocbot.army_cookbook import CookbookVision, load_cookbook_vision
from cocbot.army_flow import ArmyResult, ArmySelect, ArmyStatus, Saver
from cocbot.army_heroes import HeroOutcome, HeroVision, load_hero_vision
from cocbot.army_layout import SIZE, ArmyButton
from cocbot.config import Config
from cocbot.device import Device
from cocbot.errors import ConfigError, VisionError
from cocbot.geometry import Frame
from cocbot.scout_layout import load_scout_layout
from cocbot.screencap import save_png
from cocbot.state import Screen
from cocbot.supervisor import Handler, TickContext, format_event
from cocbot.unknown_dump import SUBDIR
from cocbot.vision import TEMPLATES_DIR, ScreenClassifier

log = logging.getLogger("cocbot.army")

STATE_FILE = "army_state.json"
MAX_FAILURES = 3
HOUR_S = 3600.0
HERO_RETRY_S = 600.0
HERO_TRIES = 3
_SCREENS = (Screen.VILLAGE, Screen.ATTACK_MENU, Screen.ARMY_EDITOR)


@dataclass(frozen=True)
class ArmyFiles:
    cfg: ArmyConfig
    vision: CookbookVision
    attack: ArmyButton
    heroes: HeroVision


def load_army_files(
    config: Config, classifier: ScreenClassifier, templates_dir: Path = TEMPLATES_DIR
) -> ArmyFiles:
    """Every file of the routine, loaded and checked before anything is tapped."""
    if config.size != SIZE:
        raise VisionError(f"the army routine knows {SIZE} frames only, not {config.size}")
    missing = [screen.value for screen in _SCREENS if not classifier.defines(screen)]
    if missing:
        raise VisionError(f"the screen definitions lack {', '.join(missing)}")
    vision = load_cookbook_vision(templates_dir)
    cfg = load_army_config(config.root / FILE, vision.recipes)
    if config.bot.detect_account and config.upgrade.town_hall_level:
        cfg = replace(cfg, town_hall=config.upgrade.town_hall_level)
    scout = load_scout_layout(config.scout.layout_file, templates_dir, config.size)
    if scout is None:
        raise VisionError("the scout layout has no attack button for these frames")
    button = scout.buttons["attack"]
    attack = ArmyButton("attack", frozenset({Screen.VILLAGE}), button.tap, button.rect)
    return ArmyFiles(cfg, vision, attack, load_hero_vision(templates_dir))


def army_saver(capture_dir: Path) -> Saver:
    """Saves into ``<capture dir>/unknown`` (gitignored); never raises."""

    def save(frame: Frame, label: str) -> Path | None:
        try:
            path = save_png(frame, capture_dir / SUBDIR, label, datetime.now(UTC))
        except (OSError, ValueError) as exc:
            log.warning(format_event("army_save_failed", error=exc))
            return None
        log.info(format_event("army_saved", path=path, label=label))
        return path

    return save


def make_select(
    config: Config,
    files: ArmyFiles,
    classifier: ScreenClassifier,
    device: Device,
    *,
    dry_run: bool | None = None,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> ArmySelect:
    """One call; ``dry_run`` True overrides the file's ``dry_run`` (never the other way)."""
    cfg = files.cfg
    if dry_run and not cfg.dry_run:
        cfg = replace(cfg, dry_run=True)
    return ArmySelect(
        cfg,
        config.scout,
        classifier,
        files.vision,
        files.attack,
        device,
        save=army_saver(config.capture.dir),
        heroes=files.heroes,
        sleep=sleep,
        clock=clock,
    )


def read_state(path: Path) -> str | None:
    """The recipe the last selection set (None: none or unreadable)."""
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    recipe = data.get("recipe") if isinstance(data, dict) else None
    return recipe if isinstance(recipe, str) else None


def write_state(path: Path, recipe: str, town_hall: int) -> None:
    data = {"recipe": recipe, "town_hall": town_hall, "at": datetime.now(UTC).isoformat()}
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(data, indent=1), encoding="utf-8")
    except OSError as exc:
        log.warning(format_event("army_state_failed", error=exc))


class ArmyRoutine:
    """One instance lives for the whole run."""

    def __init__(
        self,
        cfg: ArmyConfig,
        settle_s: float,
        start: Callable[[Device], ArmyResult],
        state_path: Path,
    ) -> None:
        self._cfg = cfg
        self._settle_s = settle_s
        self._start = start
        self._state_path = state_path
        self.started: list[float] = []
        self.results: list[ArmyResult] = []
        self.failures = 0
        self.stopped: str | None = None
        self._waiting: str | None = None
        # How many hero upgrades this run has bought (``cli`` connects the builder menu), and
        # how many of them the army has dealt with; the last count a call was made for, and
        # how many calls that were.
        self.hero_buys: Callable[[], int] = lambda: 0
        self._heroes_known = 0
        self._heroes_tried = 0
        self._hero_tries = 0

    def wrap(self, village: Handler) -> Handler:
        def handle(ctx: TickContext) -> None:
            village(ctx)
            self.handle(ctx)

        return handle

    @property
    def failed(self) -> str:
        """Why the last call did not do what it was made for; "" when it did, or none was made."""
        if len(self.results) < len(self.started):
            return "it was cut off"
        if self.results and self.results[-1].status is ArmyStatus.ABORTED:
            return self.results[-1].reason or "it was given up"
        return ""

    def not_now(self, ctx: TickContext) -> str | None:
        """Why no call starts in this tick; None when one is due."""
        if self.stopped is not None:
            return "stopped"
        if ctx.classification.screen is not Screen.VILLAGE:
            return "not_village"
        if ctx.state.screen_age(ctx.now) < self._settle_s:
            return "settling"
        if ctx.state.last_collect_at == ctx.now:
            return "collected"
        if not self.started:
            return None
        heroes = self.hero_buys()
        if heroes != self._heroes_known:
            tried = heroes == self._heroes_tried and ctx.now - self.started[-1] < HERO_RETRY_S
            return "hero_retry" if tried else None
        if ctx.now - self.started[-1] < self._cfg.min_interval_h * HOUR_S:
            return "interval"
        wanted = self._cfg.wanted()
        if wanted and read_state(self._state_path) == wanted[0]:
            return "selected"
        return None

    def handle(self, ctx: TickContext) -> None:
        why = self.not_now(ctx)
        if why is not None:
            if why != self._waiting and why not in ("not_village", "settling", "collected"):
                log.info(format_event("army_wait", why=why))
            self._waiting = why
            return
        self._waiting = None
        self.started.append(ctx.now)
        heroes = self.hero_buys()
        for_hero = heroes != self._heroes_known
        self._hero_tries = self._hero_tries + 1 if heroes == self._heroes_tried else 1
        self._heroes_tried = heroes
        result = self._start(ctx.device)
        self.results.append(result)
        filled = result.status is not ArmyStatus.ABORTED and result.heroes != HeroOutcome.FAILED
        if filled or self._hero_tries >= HERO_TRIES:
            self._heroes_known = heroes
        if result.status is ArmyStatus.SELECTED and result.recipe is not None:
            write_state(self._state_path, result.recipe, self._cfg.town_hall)
            self.failures = 0
        elif result.status is ArmyStatus.ABORTED:
            # A call for a hero has its own limit (``HERO_TRIES``).
            self.failures += 0 if for_hero else 1
            if result.danger or self.failures >= MAX_FAILURES:
                self.stopped = result.reason
                log.warning(format_event("army_stopped", reason=result.reason))


def make_army_routine(
    config: Config,
    classifier: ScreenClassifier,
    *,
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
    templates_dir: Path = TEMPLATES_DIR,
) -> ArmyRoutine:
    """For ``cocbot run --army``: refused while ``enabled`` is false."""
    files = load_army_files(config, classifier, templates_dir)
    if not files.cfg.enabled:
        raise ConfigError(f"{FILE}: enabled is false; set it to true for `cocbot run --army`")

    def start(device: Device) -> ArmyResult:
        select = make_select(config, files, classifier, device, sleep=sleep, clock=clock)
        return select.run(files.cfg.wanted())

    routine = ArmyRoutine(
        files.cfg, config.village.settle_s, start, config.logging.dir / STATE_FILE
    )
    if config.bot.detect_account and not files.cfg.wanted():
        # No recipe for the town hall that was read: the army stays as the player set it.
        routine.stopped = "no recipe"
        log.info(format_event("army_kept", town_hall=files.cfg.town_hall))
    return routine
