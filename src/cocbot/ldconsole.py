"""LDPlayer instance management through ldconsole.

External commands issued by this module: ``list2``, ``launch --name`` and ``quit --name``.
Launch and quit only ever target the dedicated instance from the configuration.
"""

import locale
import logging
from collections.abc import Sequence
from dataclasses import dataclass

from cocbot.config import EmulatorConfig
from cocbot.errors import (
    CommandFailed,
    EmulatorError,
    InstanceNotFound,
    MalformedToolOutput,
    ProtectedInstanceError,
    WrongResolutionError,
)
from cocbot.proc import Runner, run_command

log = logging.getLogger(__name__)

CREATE_HINT = "python scripts/create_instance.py --yes"


@dataclass(frozen=True)
class Instance:
    """One line of ``ldconsole list2``."""

    index: int
    name: str
    top_hwnd: int
    bind_hwnd: int
    android_started: bool
    pid: int
    vbox_pid: int
    width: int
    height: int
    dpi: int

    @property
    def is_running(self) -> bool:
        return self.pid > 0

    @property
    def is_booted(self) -> bool:
        return self.is_running and self.android_started


def parse_list2(raw: bytes) -> list[Instance]:
    """Parse the CSV output of ``ldconsole list2``.

    Format per line: index,name,topHwnd,bindHwnd,androidStarted,pid,vboxPid,width,height,dpi.
    The name may itself contain commas, so the last eight fields are taken from the right.
    """
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        text = raw.decode(locale.getencoding(), errors="replace")
    instances: list[Instance] = []
    for line in text.splitlines():
        if not line.strip():
            continue
        fields = line.split(",")
        if len(fields) < 10:
            raise MalformedToolOutput(f"unexpected ldconsole list2 line: {line!r}")
        try:
            index = int(fields[0])
            tail = [int(value) for value in fields[-8:]]
        except ValueError as exc:
            raise MalformedToolOutput(f"unexpected ldconsole list2 line: {line!r}") from exc
        if index < 0:
            raise MalformedToolOutput(f"unexpected ldconsole list2 line: {line!r}")
        top_hwnd, bind_hwnd, started, pid, vbox_pid, width, height, dpi = tail
        instances.append(
            Instance(
                index=index,
                name=",".join(fields[1:-8]),
                top_hwnd=top_hwnd,
                bind_hwnd=bind_hwnd,
                android_started=(started == 1),
                pid=pid,
                vbox_pid=vbox_pid,
                width=width,
                height=height,
                dpi=dpi,
            )
        )
    return instances


def serial_candidates(index: int) -> tuple[str, str]:
    """Return the two adb serials an instance with ``index`` can appear under."""
    if type(index) is not int or index < 0:
        raise ValueError(f"instance index must be a non-negative integer, got {index!r}")
    return (f"emulator-{5554 + 2 * index}", f"127.0.0.1:{5555 + 2 * index}")


def is_protected(name: str, cfg: EmulatorConfig) -> bool:
    return name.lower() in {item.lower() for item in cfg.protected_instances}


def select_own(instances: Sequence[Instance], cfg: EmulatorConfig) -> Instance:
    """Pick the dedicated instance out of ``instances``; it must exist exactly once."""
    name = cfg.instance_name
    if is_protected(name, cfg):
        raise ProtectedInstanceError(f"instance {name!r} is protected and must not be controlled")
    matches = [inst for inst in instances if inst.name == name]
    if not matches:
        raise InstanceNotFound(f"LDPlayer instance {name!r} does not exist; run: {CREATE_HINT}")
    if len(matches) > 1:
        indexes = ", ".join(str(inst.index) for inst in matches)
        raise EmulatorError(f"instance name {name!r} is not unique (indexes {indexes})")
    return matches[0]


def resolution_hint(cfg: EmulatorConfig) -> str:
    """Command the user can run (while the instance is stopped) to fix its resolution."""
    return (
        f"ldconsole modify --name {cfg.instance_name} "
        f"--resolution {cfg.width},{cfg.height},{cfg.dpi}"
    )


def require_resolution(inst: Instance, cfg: EmulatorConfig) -> None:
    expected = (cfg.width, cfg.height, cfg.dpi)
    actual = (inst.width, inst.height, inst.dpi)
    if actual != expected:
        raise WrongResolutionError(
            "{},{},{}".format(*expected),
            "{},{},{}".format(*actual),
            f"instance {inst.name!r}; fix while it is stopped: {resolution_hint(cfg)}",
        )


class LdConsole:
    def __init__(
        self, cfg: EmulatorConfig, runner: Runner = run_command, timeout_s: float = 15
    ) -> None:
        self._cfg = cfg
        self._runner = runner
        self._timeout_s = timeout_s
        self._exe = str(cfg.ldconsole_path)

    def list_instances(self) -> list[Instance]:
        result = self._runner([self._exe, "list2"], self._timeout_s)
        if result.returncode != 0:
            raise CommandFailed(result.argv, result.returncode, result.stderr)
        return parse_list2(result.stdout)

    def find_own(self) -> Instance:
        """Return the dedicated instance from a fresh ``list2``."""
        if is_protected(self._cfg.instance_name, self._cfg):
            raise ProtectedInstanceError(
                f"instance {self._cfg.instance_name!r} is protected and must not be controlled"
            )
        return select_own(self.list_instances(), self._cfg)

    def check_resolution(self, inst: Instance) -> None:
        """Raise ``WrongResolutionError`` unless ``inst`` has the configured size and dpi."""
        require_resolution(inst, self._cfg)

    def launch(self) -> None:
        """Ask LDPlayer to start the dedicated instance. The caller polls ``list2``."""
        self._guarded("launch")

    def quit(self) -> None:
        """Ask LDPlayer to stop the dedicated instance. The caller polls ``list2``."""
        self._guarded("quit")

    def _guarded(self, action: str) -> None:
        inst = self.find_own()
        if action == "launch":
            # Quitting must stay possible: a wrong resolution can only be fixed while stopped.
            self.check_resolution(inst)
        log.info("ldconsole %s --name %s", action, inst.name)
        # Success is never inferred from the exit code: ldconsole returns 0 for anything.
        self._runner([self._exe, action, "--name", inst.name], self._timeout_s)
