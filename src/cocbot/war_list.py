"""``cocbot war --list``: reads all enemies of the clan war for the page of the panel.

The way: own map, "War Details", "Enemy Team", "Defenses", down the list, back home. The list
goes to ``<logs>/war_list.json``; the pictures of the names, which ``war_target`` compares
later, to ``<logs>/war/<list_id>``. Names never go into a log line. ``armed`` is always False:
no picture proves the battle day or that we are in the line-up, so the list is a preview.
"""

import logging
import re
import shutil
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

import cv2
import numpy as np

from cocbot.control_files import new_id
from cocbot.events import error_text, format_event
from cocbot.geometry import Frame
from cocbot.night_hand import Finder
from cocbot.war_files import (
    ListPhase,
    WarBase,
    WarList,
    clean_name,
    war_identity,
    write_list,
)
from cocbot.war_hand import LOOK_S, MAX_STEPS, OPEN_S, READ_S, WarEnd, WarHand, WarStatus
from cocbot.war_look import (
    WarLook,
    WarPhase,
    WarScreen,
    details_x,
    to_own,
    view_map,
    war_details,
    war_screen,
)
from cocbot.war_names import NameText, names_as_text, same_war
from cocbot.war_tap import SWIPE
from cocbot.war_team import (
    TeamList,
    TeamPage,
    TeamTab,
    clan_names,
    defenses_button,
    enemy_team_button,
    merge_pages,
    same_page,
    team_page,
    team_tab,
)

log = logging.getLogger("cocbot.war")

FOLDER = "war"
OURS, THEIRS = "clan_ours.png", "clan_theirs.png"
KEEP_S = 7 * 86400.0
# The end is where the list stands still after so many swipes in a row. One is not enough: a
# swipe may be swallowed just where a row happens to stand like the last one.
STILL_PAGES = 2
# How often a button is pressed that leads nowhere.
PRESSES = 2
_FOLDER_RE = re.compile(r"[0-9a-f]{32}")

Clans = tuple[Frame, Frame]


@dataclass
class TeamHand(WarHand):
    """The steps both jobs need: to the own map, into the list and down the list."""

    def go(self, kind: str, find: Finder, there: Callable[[Frame], bool]) -> Frame:
        """Press ``kind`` until ``there`` is proven on two frames."""
        for _ in range(PRESSES):
            self.check_halt()
            if self.tapper.left(kind) <= 0 or not self.press(kind, find):
                break
            frame, arrived = self.wait(there, OPEN_S)
            if arrived:
                return frame
        raise self.lost(self.device.screenshot(), f"{kind}: no way on")

    def own_map(self) -> tuple[Frame, WarLook]:
        """From any war screen to the own map, read."""
        back: dict[WarScreen, tuple[str, Finder]] = {
            WarScreen.RESULTS: ("view_map", view_map),
            WarScreen.DETAILS: ("details_x", details_x),
            WarScreen.MAP_ENEMY: ("to_own", to_own),
        }
        for _ in range(MAX_STEPS):
            frame, look = self.read()
            if look is None:
                raise self.lost(frame, "the war screen cannot be read")
            if look.screen is WarScreen.MAP_OWN:
                self.result.own = look
                return frame, look
            self.result.results |= look.screen is WarScreen.RESULTS
            before = look.screen
            self.go(*back[before], lambda shot, at=before: war_screen(shot) not in (None, at))
        raise self.lost(self.device.screenshot(), "the own map was not reached")

    def clan_pair(self) -> Clans:
        """Both clan names, alike on two frames in a row."""
        deadline = self.clock() + READ_S
        last: Clans | None = None
        while True:
            frame = self.device.screenshot()
            pair = clan_names(frame)
            if pair is not None and last is not None and same_war(pair, last):
                return pair
            if self.clock() >= deadline:
                raise self.lost(frame, "the names of the clans cannot be read")
            last = pair
            self.sleep(LOOK_S)

    def open_team(self) -> None:
        """From the own map to the list "Defenses" of the enemy team."""
        shown = lambda shot: war_screen(shot) is WarScreen.DETAILS  # noqa: E731
        frame = self.go("war_details", war_details, shown)
        # The game may open the tab that was open last.
        if team_tab(frame) is None:
            frame = self.go(
                "enemy_team", enemy_team_button, lambda shot: team_tab(shot) is not None
            )
        if team_tab(frame) is not TeamTab.DEFENSES:
            shown = lambda shot: team_tab(shot) is TeamTab.DEFENSES  # noqa: E731
            self.go("defenses", defenses_button, shown)

    def page(self) -> tuple[Frame, TeamPage]:
        """The view of the list once it stands still."""
        deadline = self.clock() + READ_S
        last: TeamPage | None = None
        while True:
            frame = self.device.screenshot()
            page = team_page(frame)
            if page is not None and last is not None and same_page(last, page):
                return frame, page
            if self.clock() >= deadline:
                raise self.lost(frame, "the list of the enemies cannot be read")
            last = page
            self.sleep(LOOK_S)

    def pages(self, wanted: int | None = None) -> list[TeamPage]:
        """Down the list to its end, or until the row of enemy ``wanted`` is in view."""
        pages: list[TeamPage] = []
        still = 0
        while True:
            _, page = self.page()
            still = still + 1 if pages and same_page(pages[-1], page) else 0
            pages.append(page)
            if wanted is not None and any(row.number == wanted for row in page.rows):
                return pages
            if still >= STILL_PAGES or self.tapper.left(SWIPE) <= 0:
                return pages
            self.check_halt()
            self.tapper.swipe_team()


@dataclass
class ListHand(TeamHand):
    """Reads the war and all enemies."""

    clans: Clans | None = None
    team: TeamList | None = None

    def visit(self) -> None:
        frame, look = self.own_map()
        if look.phase is WarPhase.UNKNOWN:
            self.save(frame, "war_phase")
        self.clans = self.clan_pair()
        self.open_team()
        team = merge_pages(self.pages())
        if not team.complete:
            self.save(self.device.screenshot(), "war_team")
        if not team.rows:
            raise WarEnd(WarStatus.UNREADABLE, "no enemy was read")
        self.team = team


def png(frame: Frame) -> bytes:
    return cv2.imencode(".png", frame)[1].tobytes()


def crops_folder(directory: Path, list_id: str) -> Path:
    return directory / FOLDER / list_id


def name_file(number: int) -> str:
    return f"name_{number:02}.png"


def _picture(raw: bytes) -> Frame | None:
    if not raw:
        return None
    return cv2.imdecode(np.frombuffer(raw, np.uint8), cv2.IMREAD_COLOR)


def saved_clans(directory: Path, war_list: WarList) -> Clans | None:
    """The clan names the list was made with; None when the files are not those any more."""
    folder = crops_folder(directory, war_list.list_id)
    try:
        ours, theirs = (folder / OURS).read_bytes(), (folder / THEIRS).read_bytes()
    except OSError:
        return None
    if war_identity(ours, theirs) != war_list.war_id:
        return None
    pair = _picture(ours), _picture(theirs)
    return None if pair[0] is None or pair[1] is None else (pair[0], pair[1])


def saved_name(directory: Path, war_list: WarList, number: int) -> Frame | None:
    try:
        raw = (crops_folder(directory, war_list.list_id) / name_file(number)).read_bytes()
    except OSError:
        return None
    return _picture(raw)


def _drop_old(directory: Path, keep: str, now: float) -> None:
    """The pictures of lists nobody can pick from any more."""
    for folder in (directory / FOLDER).iterdir():
        try:
            if folder.name == keep or not _FOLDER_RE.fullmatch(folder.name):
                continue
            if now - folder.stat().st_mtime > KEEP_S:
                shutil.rmtree(folder)
        except OSError as exc:
            log.warning(format_event("war_folder_kept", error=error_text(exc)))


def _shown(read: NameText) -> str | None:
    """The name as the user sees it: "?" behind it when it may be wrong."""
    text = clean_name(read.text or "")
    return text if text is None or read.sure else clean_name(f"{text} ?")


def save_team(
    directory: Path,
    look: WarLook,
    clans: Clans,
    team: TeamList,
    now: float,
    read_names: Callable[[Sequence[Frame]], list[NameText]] = names_as_text,
) -> WarList:
    """Write the pictures, then the list that points to them. Raises ``OSError``."""
    list_id = new_id()
    folder = crops_folder(directory, list_id)
    folder.mkdir(parents=True)
    ours, theirs = png(clans[0]), png(clans[1])
    (folder / OURS).write_bytes(ours)
    (folder / THEIRS).write_bytes(theirs)
    for row in team.rows:
        (folder / name_file(row.number)).write_bytes(png(row.name))
    names = read_names([row.name for row in team.rows])
    war_list = WarList(
        list_id=list_id,
        war_id=war_identity(ours, theirs),
        at=now,
        phase=ListPhase((look.phase or WarPhase.UNKNOWN).value),
        spectator=look.spectator,
        armed=False,
        complete=team.complete,
        bases=tuple(
            WarBase(row.number, row.stars, _shown(name))
            for row, name in zip(team.rows, names, strict=True)
        ),
    )
    write_list(directory, war_list)
    _drop_old(directory, list_id, now)
    log.info(
        format_event(
            "war_list",
            enemies=len(war_list.bases),
            complete=team.complete,
            missing=team.missing or "-",
            phase=war_list.phase.value,
        )
    )
    return war_list
