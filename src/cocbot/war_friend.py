"""The way from "Plan for a friend" to the war planner (``war_plan_cli``).

HOOK: the planner needs pictures of the member's profile and of the enemy base, so it cannot
run in the panel. The page asks for both numbers and starts the job ``cocbot war --friend N
--target M`` (``run_plan``), which hands over to the planner. That one leaves ``war_plan.json``
in the log directory, and the page shows it. Whoever only watches the war may use it too: it
attacks nothing. Without the planner the page says "Not available yet.".
"""

import argparse
import importlib
import importlib.util
import json
import time
from collections.abc import Callable
from pathlib import Path

from cocbot.errors import InputError
from cocbot.war_advice import shipped_rules
from cocbot.war_files import MAX_BASES
from cocbot.war_status import span

MODULE, PLAN_FILE = "cocbot.war_plan_cli", "war_plan.json"
NOT_YET = "Not available yet."
NO_PLAN = "There is no plan for our member no. {number} yet."
HOW = "Give the number of an enemy base too: the bot looks at both and makes the plan."
MAX_LINES = 200


def can_plan() -> bool:
    """Whether this version has the planner."""
    return importlib.util.find_spec(MODULE) is not None


def newest_hall() -> int:
    """The highest town hall the planner takes with ``--hall``."""
    return max(shipped_rules().camp)


def _number(value: object) -> bool:
    return type(value) is int and 1 <= value <= MAX_BASES


def saved_plan(
    directory: Path, number: int, now: float, *, enemy: int | None = None, since: float = 0.0
) -> tuple[str, ...]:
    """The plan of the last job; empty when it is another member's, not for a friend, against
    another base than ``enemy``, older than ``since``, damaged or not there."""
    try:
        data = json.loads((directory / PLAN_FILE).read_text(encoding="utf-8"))
        member, base, at, lines = (data[k] for k in ("member", "enemy", "made_at", "lines"))
        friend = data["friend"]
    except (OSError, ValueError, KeyError, TypeError, RecursionError):
        return ()
    # A plan for the user himself speaks of "you" and prefers what the bot can play.
    if friend is not True or not (_number(member) and _number(base) and member == number):
        return ()
    if type(at) not in (int, float) or not max(since, 1.0) <= at < 1e11:
        return ()
    if enemy not in (None, base) or not isinstance(lines, list) or not lines:
        return ()
    if not all(isinstance(line, str) for line in lines):
        return ()
    # Names of players may be in it: they must not steer the console.
    clean = ("".join(c if c.isprintable() else " " for c in x) for x in lines[:MAX_LINES])
    return (f"Against enemy no. {base}, made {span(now - at)} ago.", *clean)


def friend_plan(directory: Path, number: int, now: float | None = None) -> tuple[str, ...]:
    """The lines to show for our member ``number`` on our war map, without asking the game."""
    if not can_plan():
        return (NOT_YET,)
    lines = saved_plan(directory, number, time.time() if now is None else now)
    return lines or (NO_PLAN.format(number=number), HOW)


def run_plan(args: argparse.Namespace, *rest: object) -> int:
    """``cocbot war --friend N --target M``: the planner's own command, for a friend. ``rest``
    is what ``cmd_war`` got after its arguments."""
    enemy = args.target if args.target is not None and args.target.isascii() else ""
    if not (enemy.isdigit() and len(enemy) <= 2 and _number(int(enemy)) and _number(args.friend)):
        raise InputError(
            f"--friend N needs --target M: both are numbers of a war map (1 to {MAX_BASES})"
        )
    if not can_plan():
        raise InputError("the war planner is not part of this version")
    planner = importlib.import_module(MODULE)
    # Its own parser, so that an option it gets later has its default here.
    parser = argparse.ArgumentParser()
    planner.add_war_plan_parser(parser.add_subparsers())
    words = ["war-plan", "--friend", "--member", str(args.friend), "--enemy", str(int(enemy))]
    if args.hall is not None:
        words += ["--hall", str(args.hall)]
    run: Callable[..., int] = planner.cmd_war_plan
    return run(parser.parse_args(words), *rest)
