"""One-time creation of the dedicated LDPlayer instance.

Only used by ``scripts/create_instance.py``, which the user runs by hand. The only
settings touched are the resolution and two window options of the new instance.
"""

import logging
import time
from collections.abc import Callable

from cocbot.config import EmulatorConfig
from cocbot.errors import CommandFailed, EmulatorError, ProtectedInstanceError
from cocbot.ldconsole import Instance, is_protected, parse_list2, require_resolution
from cocbot.proc import Runner, run_command

log = logging.getLogger(__name__)

_POLL_TRIES = 10
_POLL_PAUSE_S = 1.0


def planned_commands(cfg: EmulatorConfig) -> list[list[str]]:
    """The two changing commands ``create_instance`` runs, in order."""
    exe = str(cfg.ldconsole_path)
    name = cfg.instance_name
    resolution = f"{cfg.width},{cfg.height},{cfg.dpi}"
    return [
        [exe, "add", "--name", name],
        [
            exe,
            "modify",
            "--name",
            name,
            "--resolution",
            resolution,
            "--autorotate",
            "0",
            "--lockwindow",
            "1",
        ],
    ]


def create_instance(
    cfg: EmulatorConfig,
    runner: Runner = run_command,
    timeout_s: float = 30,
    *,
    sleep: Callable[[float], None] = time.sleep,
) -> Instance:
    """Create the dedicated instance with the configured resolution and return it."""
    name = cfg.instance_name
    if is_protected(name, cfg):
        raise ProtectedInstanceError(f"instance {name!r} is protected and must not be created")
    exe = str(cfg.ldconsole_path)
    add_argv, modify_argv = planned_commands(cfg)

    def list_instances() -> list[Instance]:
        result = runner([exe, "list2"], timeout_s)
        if result.returncode != 0:
            raise CommandFailed(result.argv, result.returncode, result.stderr)
        return parse_list2(result.stdout)

    def run_unchecked(argv: list[str]) -> None:
        # ldconsole exit codes carry no meaning: `add` exits 1 after creating the instance
        # and `modify` exits 0 for an unknown one. Success is verified with `list2` below.
        result = runner(argv, timeout_s)
        log.debug("ldconsole %s -> exit %d", argv[1], result.returncode)

    before = list_instances()
    if any(inst.name == name for inst in before):
        raise EmulatorError(f"instance {name!r} already exists; nothing was changed")
    known_indexes = {inst.index for inst in before}

    log.info("creating LDPlayer instance %r", name)
    run_unchecked(add_argv)

    created: Instance | None = None
    for attempt in range(_POLL_TRIES):
        if attempt:
            sleep(_POLL_PAUSE_S)
        matches = [inst for inst in list_instances() if inst.name == name]
        if len(matches) == 1 and matches[0].index not in known_indexes:
            created = matches[0]
            break
    if created is None:
        raise EmulatorError(f"instance {name!r} did not appear in ldconsole list2 after 'add'")

    run_unchecked(modify_argv)

    matches = [inst for inst in list_instances() if inst.name == name]
    if len(matches) != 1 or matches[0].index != created.index:
        raise EmulatorError(f"instance {name!r} is missing or not unique after 'modify'")
    require_resolution(matches[0], cfg)
    return matches[0]
