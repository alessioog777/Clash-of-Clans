"""A supervisor wired to fakes, shared by the supervisor tests."""

import logging

from fakes import (
    FakeDevice,
    FakeGame,
    FakeSession,
    make_frame,
)

from cocbot.geometry import Size
from cocbot.supervisor import (
    Supervisor,
    default_registry,
)
from cocbot.vision import ScreenClassifier
from cocbot.watchdog import Action

SIZE = Size(1280, 720)
TICK_S = 2.0


def moving_frames(count: int = 400, first_seed: int = 100):
    """Frames that all differ, so the frozen check never fires."""
    return [make_frame(Size(64, 36), seed) for seed in range(first_seed, first_seed + count)]


def events(caplog, name: str) -> list[logging.LogRecord]:
    prefix = f"event={name}"
    return [
        record
        for record in caplog.records
        if record.name == "cocbot.supervisor"
        and (record.getMessage() == prefix or record.getMessage().startswith(prefix + " "))
    ]


class Rig:
    """A supervisor wired to fakes; ``tick`` advances the fake clock like the real loop."""

    def __init__(
        self,
        config,
        clock,
        *,
        frames=None,
        game=None,
        connects=None,
        classifier=None,
        registry=None,
        size=SIZE,
        dry_run=False,
        unknown_dump=None,
        lock_state=None,
    ):
        self.clock = clock
        self.device = FakeDevice(frames if frames is not None else moving_frames(), size)
        self.game = game if game is not None else FakeGame()
        self.session = FakeSession(connects if connects is not None else [self.device])
        self.games_built: list[object] = []
        self.registry = registry if registry is not None else default_registry()

        def game_factory(device):
            self.games_built.append(device)
            return self.game

        self.supervisor = Supervisor(
            config,
            self.session,
            classifier if classifier is not None else ScreenClassifier([]),
            self.registry,
            game_factory=game_factory,
            sleep=clock.sleep,
            clock=clock,
            dry_run=dry_run,
            unknown_dump=unknown_dump,
            lock_state=lock_state,
        )

    def tick(self):
        decision = self.supervisor.tick()
        self.clock.sleep(TICK_S)
        return decision

    def ticks(self, count: int) -> list[Action]:
        return [self.tick().action for _ in range(count)]
