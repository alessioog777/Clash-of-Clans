"""``cocbot war``: look at the clan war, find a chosen enemy and, only when asked, attack it.

``--look`` opens the war from the village, reads both maps, goes back to the village and
prints the finding. ``--dry-run`` says what is on the screen and logs the first tap instead
of sending it. ``--read IMAGE ...`` reads saved frames (no device, no lock), ``--base IMAGE
...`` saved scout pictures of enemy bases: what stands there and how an attack may go.

The panel starts the two jobs behind its enemy page: ``--list`` (``war_list``) and ``--target
ID`` (``war_target``). While one goes on the panel can stop it like a run (``control``).
``--friend N --target M`` is the third one: the plan for a member of ours (``war_friend``).

Every visit that read a map leaves what it saw for the panel (``war_status``).

``--target ID --attack on`` goes on from the found base with one attack (``war_attack``), when
``[war] attack`` in the configuration says so too ("dry": the tap on "Attack!" is only logged).
The flag is what the user has confirmed: of the two the weaker one counts.
No other way of this command attacks. A Battle Day was seen as "War Spectator" only, so the lit
button and all behind it are not from pictures of a war.
"""

import argparse
import contextlib
import time
from collections.abc import Callable, Sequence
from pathlib import Path

from cocbot.config import Config
from cocbot.control import RunControl
from cocbot.control_files import WAR_REASON
from cocbot.errors import InputError
from cocbot.geometry import Frame
from cocbot.items_cli import dump_saver
from cocbot.screencap import decode_frame
from cocbot.vision import ScreenClassifier
from cocbot.war_attack import AttackHand, attack_parts
from cocbot.war_base import AIR_DEFENSE, CLAN_CASTLE, INFERNO, SWEEPER, WarBase, load_war_reader
from cocbot.war_config import WarAttack, war_config
from cocbot.war_estimate import estimate
from cocbot.war_files import TargetCode, WarPick, is_pick_id, read_list, take_pick
from cocbot.war_friend import run_plan
from cocbot.war_hand import STOPS, WarHand, WarResult, WarStatus, make_war_hand
from cocbot.war_list import ListHand, save_team, saved_clans, saved_name
from cocbot.war_look import WarLook, WarScreen, war_button, war_look
from cocbot.war_names import NameText, names_as_text
from cocbot.war_status import save_now
from cocbot.war_target import TargetHand, report


def add_war_parser(commands: argparse._SubParsersAction) -> None:
    war = commands.add_parser(
        "war",
        help="look at the clan war and go back to the village",
        description="Reads the clan war: the phase, whether we only watch, the enemy bases and "
        "their stars; finds the base chosen in the panel. It attacks only that base and only "
        "with --attack and [war] attack; it never starts a war and never chooses a base.",
    )
    how = war.add_mutually_exclusive_group(required=True)
    how.add_argument(
        "--look", action="store_true", help="open both war maps, print the finding, go back"
    )
    how.add_argument(
        "--dry-run", action="store_true", help="log the first tap instead of sending it"
    )
    how.add_argument(
        "--list", action="store_true", help="read all enemies for the page of cocbot panel"
    )
    how.add_argument(
        "--target",
        metavar="ID",
        help="open the panel of the base picked in cocbot panel (ID of the pick) and stop there",
    )
    war.add_argument(
        "--attack",
        choices=[WarAttack.DRY.value, WarAttack.ON.value],
        help="with --target ID, on the Battle Day: attack that base once, with a full army "
        '("dry": "Attack!" is only logged). Needs [war] attack in the configuration, too',
    )
    war.add_argument(
        "--friend",
        type=int,
        metavar="N",
        help="with --target M: look at our member no. N and at the enemy base no. M (instead of "
        "an ID) and say which army fits and how to attack; attacks nothing",
    )
    war.add_argument(
        "--hall", type=int, metavar="N", help="with --friend: the town hall of that member"
    )
    how.add_argument(
        "--read",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="print what the reader sees on saved frames; sends nothing",
    )
    how.add_argument(
        "--base",
        nargs="+",
        type=Path,
        metavar="IMAGE",
        help="judge enemy bases on saved, zoomed out scout pictures; sends nothing",
    )


def describe(look: WarLook | None) -> list[str]:
    if look is None:
        return ["war screen: none"]
    lines = [f"war screen: {look.screen.value}"]
    if look.phase is None:
        return lines
    part = "spectator" if look.spectator else "not said"
    left = "" if look.left_s is None else f" left={look.left_s // 60}min"
    lines.append(f"  phase={look.phase.value} part={part}{left}")
    if look.screen is WarScreen.MAP_ENEMY:
        seen = " ".join(f"{b.number}:{'?' if b.stars is None else b.stars}" for b in look.bases)
        lines.append(f"  enemy bases (number:stars): {seen or '-'}")
    return lines


def describe_frame(frame: Frame) -> list[str]:
    lines = describe(war_look(frame))
    if war_button(frame) is not None:
        lines.append("war button: shown")
    return lines


def summary(result: WarResult) -> list[str]:
    lines = [
        f"war: {result.status.value} results_window={result.results} "
        f"inputs={len(result.taps)} ({result.reason or '-'})"
    ]
    for look in (result.own, result.enemy):
        if look is not None:
            lines += describe(look)
    return lines


_COUNTED = {
    AIR_DEFENSE: "air defenses",
    INFERNO: "infernos",
    SWEEPER: "air sweepers",
    CLAN_CASTLE: "clan castle",
}


def describe_base(base: WarBase | None) -> list[str]:
    """Never "none": what was not found may stand there with a look nobody has stored."""
    said = estimate(base)
    lines = ["war base: none"]
    if base is not None:
        lines = [f"war base: town hall {base.town_hall or 'unknown'}"]
        for kind, name in _COUNTED.items():
            found, expected = base.found(kind), base.expected(kind)
            of = "" if expected is None else f" of {expected} expected"
            lines.append(f"  {name}: {'unknown' if found is None else f'found {found}{of}'}")
    return [*lines, f"  chance: {said.chance.value} - {said.reason}"]


def read_files(
    paths: Sequence[Path],
    config: Config,
    describe_one: Callable[[Frame], list[str]] = describe_frame,
) -> list[str]:
    lines = []
    for path in paths:
        try:
            raw = path.read_bytes()
        except OSError as exc:
            raise InputError(f"cannot read image {path}: {exc}") from exc
        frame = decode_frame(raw, config.size, reject_blank=False)
        lines += [f"== {path.name}", *describe_one(frame)]
    return lines


def _run(hand: WarHand, directory: Path) -> WarResult:
    """The visit; whatever ends it, what its maps said is kept."""
    try:
        return hand.run()
    finally:
        save_now(directory, hand.result.own, hand.result.enemy, time.time())


def _end(result: WarResult, control: RunControl, now: float) -> None:
    control.finish(f"{WAR_REASON}{result.status.value}", now)
    print("\n".join(summary(result)))


def _list(make: Callable[..., ListHand], directory: Path, control: RunControl) -> int:
    hand = make(kind=ListHand)
    result = _run(hand, directory)
    if hand.team is None or hand.clans is None or result.own is None:
        _end(result, control, hand.clock())
        return 1
    # Read before a way home that failed or a late request to stop: the list is good.
    names = names_as_text if not control.asked_to_halt() else _no_names
    war_list = save_team(directory, result.own, hand.clans, hand.team, time.time(), names)
    _end(result, control, hand.clock())
    print(f"enemies: {len(war_list.bases)} complete={war_list.complete} list={war_list.list_id}")
    return 1 if result.status in STOPS else 0


def _no_names(crops: Sequence[Frame]) -> list[NameText]:
    return [NameText()] * len(crops)


def _target(
    make: Callable[..., TargetHand],
    directory: Path,
    control: RunControl,
    pick_id: str,
    attack: Callable[[WarPick], dict[str, object]] | None = None,
) -> int:
    """``attack``: what the hand needs to attack the base it has found; None: it stops there."""
    war_list = read_list(directory)
    # Used up before anything is done, so no crash can make it count twice.
    pick = take_pick(directory, pick_id, war_list, time.time())
    if isinstance(pick, TargetCode):
        report(directory, war_list, pick_id, pick, time.time())
        control.finish(f"{WAR_REASON}{WarStatus.DONE.value}", 0.0)
        print(f"target: {pick.value}")
        return 1
    assert war_list is not None
    code, hand = TargetCode.FAILED, None
    try:
        more = {} if attack is None else attack(pick)
        hand = make(
            kind=TargetHand if attack is None else AttackHand,
            number=pick.number,
            clans=saved_clans(directory, war_list),
            name=saved_name(directory, war_list, pick.number),
            enemies=len(war_list.bases),
            **more,
        )
        result = _run(hand, directory)
        code = hand.outcome
    finally:
        # Also after an error of the device: the panel must not wait for an answer.
        note = getattr(hand, "note", None)
        if code is TargetCode.FAILED and note is not None and note.begun:
            code = hand.outcome  # cut off, but the attack was made
        said = (None, None) if note is None else (note.stars, note.percent)
        report(directory, war_list, pick_id, code, time.time(), pick.number, said)
    _end(result, control, hand.clock())
    print(f"target: {code.value} number={pick.number}")
    if note is not None:
        print(f"attack: begun={note.begun} stars={note.stars} percent={note.percent}")
    good = (TargetCode.FOUND, TargetCode.ATTACKED)
    return 0 if code in good and result.status not in STOPS else 1


def _job(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    sleep: Callable[[float], None],
    clock: Callable[[], float],
    attack: WarAttack = WarAttack.OFF,
    potions: bool = False,
) -> int:
    directory = config.logging.dir
    save = dump_saver(config.capture.dir)
    with RunControl(directory, war=True) as control:
        # Says "running", so that the panel can send a request.
        control.step(clock())

        device: list[object] = []

        def connected() -> object:
            if not device:
                device.append(connect())
            return device[0]

        def make(**more: object) -> WarHand:
            return make_war_hand(
                config, classifier, connected(), dry_run=False,  # type: ignore[arg-type]
                save=save, sleep=sleep, clock=clock,
                halt=control.asked_to_halt, **more,  # type: ignore[arg-type]
            )  # fmt: skip

        def parts(pick: WarPick) -> dict[str, object]:
            return attack_parts(
                config, classifier, connected(), pick,  # type: ignore[arg-type]
                dry=attack is not WarAttack.ON, potions=potions, save=save, sleep=sleep,
                clock=clock, wall=time.time, halt=control.asked_to_halt,
            )  # fmt: skip

        if args.list:
            return _list(make, directory, control)  # type: ignore[arg-type]
        attacks = None if attack is WarAttack.OFF else parts
        return _target(make, directory, control, args.target, attacks)  # type: ignore[arg-type]


def cmd_war(
    args: argparse.Namespace,
    config: Config,
    classifier: ScreenClassifier,
    connect: Callable[[], object],
    locked: Callable[[str], contextlib.AbstractContextManager],
    sleep: Callable[[float], None] = time.sleep,
    clock: Callable[[], float] = time.monotonic,
) -> int:
    if args.attack and (args.target is None or args.friend is not None):
        raise InputError("--attack needs --target ID: the base picked in cocbot panel")
    if args.friend is not None:
        return run_plan(args, config, classifier, connect, locked, sleep, clock)
    if args.hall is not None:
        raise InputError("--hall needs --friend: whose town hall is it?")
    if args.read:
        print("\n".join(read_files(args.read, config)))
        return 0
    if args.base:
        reader = load_war_reader()
        lines = read_files(args.base, config, lambda frame: describe_base(reader.read(frame)))
        print("\n".join(lines))
        return 0
    if args.target is not None and not is_pick_id(args.target):
        raise InputError("--target needs the id of a pick (32 hex digits)")
    if args.list or args.target is not None:
        attack, potions = WarAttack.OFF, False
        if args.attack:
            allowed = war_config(args.config)
            attack = allowed.attack.at_most(WarAttack(args.attack))
            potions = allowed.potions
        if args.attack and attack is WarAttack.OFF:
            raise InputError('--attack needs [war] attack = "on" in config/local.toml')
        what = "attacking the chosen enemy" if args.attack else "looking for the chosen enemy"
        with locked("reading the clan war" if args.list else what):
            return _job(args, config, classifier, connect, sleep, clock, attack, potions)
    with locked("looking at the clan war"):
        device = connect()
        if args.dry_run:
            print("\n".join(describe_frame(device.screenshot())))  # type: ignore[attr-defined]
        hand = make_war_hand(
            config,
            classifier,
            device,  # type: ignore[arg-type]
            dry_run=args.dry_run,
            save=dump_saver(config.capture.dir),
            sleep=sleep,
            clock=clock,
        )
        result = _run(hand, config.logging.dir)
    print("\n".join(summary(result)))
    return 1 if result.status in STOPS else 0
