"""The panel's own German sentences in English, for the window.

The panel in the terminal is German and stays so; the window shows the same messages in
English and without the names of keys. What is not known here is left out, never shown as it
is: an error of the bot is for the log, not for the user (``tests/test_app_text.py`` checks
that every sentence of the panel is known).
"""

import logging
import re
from collections.abc import Callable

from cocbot.events import format_event
from cocbot.panel_ranked import CRASHED, CUT_OFF_OVER, DRY_RUN, ENDED
from cocbot.panel_run import (
    NO_MODE,
    NO_MODE_WIDE,
    NOT_BACK,
    NOT_FIXED,
    NOT_READY,
    SCREEN_BUSY,
    SHAPE_READY,
    TOO_OFTEN,
    WRONG_SHAPE,
    Mode,
)

log = logging.getLogger("cocbot.panel")

MODE_NAMES = {
    Mode.CARE: "Village Care",
    Mode.FARM: "Home Farm",
    Mode.WAR: "Clan War",
    Mode.NIGHT: "Night Farm",
    Mode.BOTH: "Home + Night Farm",
    Mode.SINGLE: "Single Attack",
    Mode.NIGHT_SINGLE: "Night Attack",
    Mode.WALLS: "Wall Farm",
    Mode.RANKED: "Ranked",
    Mode.RANKED_ONE: "Ranked (one attack)",
}
_BY_TITLE = {mode.title: name for mode, name in MODE_NAMES.items()}

# What the window itself says through the panel.
LATE = "Something changed in the meantime. Please click again."
REACTS = "The bot reacts again, so it was not ended."
NEW_LIST = "The list is new by now. Please choose again."
WENT_WRONG = "That did not work. Take a quick look at the game and try again."
_OURS = {LATE, REACTS, NEW_LIST}

_FOREIGN = "Another copy of the bot is using the game. Please stop it there first."
_SENTENCES = {
    "Ein anderer cocbot-Befehl oder ein Bot ohne Steuerung benutzt das Spiel. "
    "Bitte zuerst dort mit Strg+C stoppen.": _FOREIGN,
    "Ein anderer Bot benutzt das Spiel.": _FOREIGN,
    "Das Spiel ist von einem anderen Befehl belegt.": _FOREIGN,
    "Nachtwelt ist in der config ausgeschaltet ([night] enabled = false).": "The Builder Base "
    "is switched off in the settings.",
    "Der Clankrieg ist noch offen: bitte zuerst dort aufhören.": "Clan War is still on. Please "
    "leave it first.",
    "Gut, ich warte weiter.": "OK, still waiting.",
    "Der Bot läuft gleich weiter.": "The bot carries on in a moment.",
    "Der Bot startet noch: bitte gleich noch einmal.": "The bot is still starting. Try again in "
    "a moment.",
    "Der Clankrieg hört gerade auf: bitte kurz warten.": "Clan War is just finishing. One moment.",
    "Der Bot startet gerade: bitte kurz warten.": "The bot is just starting. One moment.",
    "Weiter geht's.": "On we go.",
    "Es läuft kein Bot, den man anhalten kann.": "There is no bot to pause.",
    "Es läuft kein Bot, den man stoppen kann.": "There is no bot to stop.",
    "Beim Clankrieg gibt es keine Pause, nur [S] stoppen.": "Clan War has no pause. You can only "
    "stop it.",
    "Der Stopp ist zurückgenommen.": "Stop cancelled. The bot carries on.",
    "Der Bot macht noch fertig, dann ist Pause.": "The bot finishes up, then it takes a break.",
    "Der Bot macht noch fertig, dann stoppt er.": "The bot finishes up, then it stops.",
    "Bitte warten, der Bot wird beendet ...": "Ending the bot. Please wait ...",
    "Der Bot ist beendet. Bitte kurz ins Spiel schauen, ob etwas offen ist.": "The bot was ended. "
    "Take a quick look at the game in case something is still open.",
    "Das hat nicht geklappt. Bitte den Bot im Task-Manager beenden.": "That did not work. Please "
    "end the bot in the Task Manager.",
    "Der Auftrag konnte nicht geschrieben werden. Bitte noch einmal.": "The bot did not get the "
    "order. Please try again.",
    "Der Bot ist inzwischen schon gestoppt.": "The bot has already stopped.",
    "Im Probelauf gibt es den Clankrieg nicht.": "Clan War is not part of a trial run.",
    "Der Bot konnte nicht gestartet werden (siehe logs/panel.log).": "The bot could not be "
    "started. Please try again.",
    "Neue Version. Bitte den Bot noch einmal starten.": "Cocbot was updated. Please start the bot "
    "again.",
    "Der Bot ist auf dem neuesten Stand und läuft weiter.": "Cocbot was updated, and the bot "
    "carries on.",
    "Neue Version: Der Bot macht noch fertig, dann geht es von selbst weiter.": "A new version is "
    "here. The bot finishes up, then everything carries on by itself.",
    # The clan war.
    "Der Bot steht still. [W] lässt ihn weiterlaufen.": "The bot is stopped. You can let it carry "
    "on.",
    "Der Auftrag konnte nicht gestartet werden (siehe logs/panel.log).": WENT_WRONG,
    "Die Gegner werden gelesen, das dauert etwa eine Minute ...": "Reading all enemies. This takes "
    "about a minute ...",
    "Die Gegner werden gelesen ...": "Reading all enemies ...",
    "Der Bot konnte nicht gestoppt werden. Bitte noch einmal.": "The bot could not be stopped. "
    "Please try again.",
    "Der gewünschte Stopp bleibt bestellt.": "The bot still stops as soon as it is done.",
    "Gut, der Bot macht weiter wie vorher.": "OK, the bot carries on as before.",
    "Der Clankrieg hört auf, der Bot geht noch ins Dorf zurück.": "Leaving Clan War. The bot goes "
    "back to the village first.",
    "Der Bot reagiert nicht. [Esc], dann [H] beendet ihn hart.": "The bot does not react. You can "
    "end it now.",
    "Es wurde keine Liste gelesen.": "No enemies were found.",
    "Kein Ergebnis.": "No result.",
    "Die Auswahl konnte nicht gespeichert werden.": WENT_WRONG,
    "Das Spiel ist gerade belegt: bitte kurz warten.": "The game is busy. One moment, please.",
    # How the last run ended (``panel_run``).
    "sauber gestoppt": "Stopped cleanly.",
    "mit Strg+C gestoppt": "Stopped by hand.",
    "fertig (Anzahl Runden erreicht)": "Finished.",
    "beendet: Das Fenster des Spiels hat keine Größe, die der Bot lesen kann. Bitte das Spiel "
    "schließen und neu starten": "The game window has no size the bot can read. Close the game "
    "and open it again.",
    "Farmen + Nachtwelt": "Home + Night Farm",
    "Mauern farmen": "Wall Farm",
    "Gewertet (nur einer)": "Ranked (one attack)",
    "fertig: Der eine Angriff ist gemacht": "The one attack is done.",
    "beendet: Es kam kein Angriff zustande, es wurde nicht gekämpft": "No attack came about. "
    "Nothing was fought.",
    "beendet: Der Angriff wurde unterbrochen. Bitte kurz ins Spiel schauen": "The attack was "
    "interrupted. Please take a look at the game.",
    "beendet: Für heute sind in der Nachtwelt alle erlaubten Angriffe gemacht": "All attacks "
    "allowed for today at the Builder Base are done.",
    WRONG_SHAPE: "The game picture has the wrong shape. The bot can put that right.",
    NO_MODE: "This screen has no 16:10 size, so the bot cannot use it.",
    NO_MODE_WIDE: "This screen has no 16:10 size. Ranked attacks and Clan War bases need one, "
    "everything else works.",
    NOT_READY: "This does not work in the 16:9 shape yet, so the bot did not go on. It can bring "
    "the game into the 16:10 shape.",
    NOT_FIXED: "The game could not be set to 16:10. Please start the bot again.",
    TOO_OFTEN: "The bot stopped because the game needed too many restarts.",
    SCREEN_BUSY: "The bot could not change your screen. Close any full-screen program, then start "
    "the bot again.",
    NOT_BACK: "The screen could not be set back. Please choose its size in the display settings "
    "of Windows.",
    SHAPE_READY: "The game is ready now.",
    "Das Spiel startet neu, der Bildschirm flackert etwa 20 Sekunden lang.": "The game restarts. "
    "The screen flickers for about 20 seconds.",
    "unerwartet beendet: abgestürzt oder von außen geschlossen": "The bot ended unexpectedly.",
    "aufgegeben: das Spiel kam nicht wieder in Gang, bitte nachsehen": "The bot gave up because "
    "the game did not come back.",
    "beendet, weil Windows gesperrt war": "Ended because Windows was locked.",
    "beendet, weil das Spielfenster minimiert war": "Ended because the bot could not see the game.",
    ENDED["done"]: "The ranked attacks are done.",
    ENDED["none_left"]: "There are no ranked attacks left.",
    ENDED["not_signed_up"]: "You are not signed up for ranked battles.",
    ENDED["not_open"]: "The bot could not read the ranked battles.",
    ENDED["not_ranked"]: "The army window for ranked battles did not open.",
    ENDED["army_not_full"]: "The army is not full. No ranked attack was started.",
    ENDED["no_battle"]: "No ranked attack came about.",
    ENDED["interrupted"]: "A ranked battle was interrupted. Please look at the game.",
    ENDED["unsure"]: "A ranked battle did not go as expected. Please look at the game.",
    ENDED["count_unread"]: "The ranked attacks are over, but the count was not read.",
    CUT_OFF_OVER: "A ranked battle was interrupted. Check in the game how it went.",
    CRASHED: "A ranked battle may still be going on. Look at the game now.",
    DRY_RUN: "A trial run starts no ranked battle.",
    "Clankrieg: fertig": "Clan War finished.",
    "Clankrieg: im Dorf ist kein Knopf dafür": "There is no war button in the village right now.",
    "Clankrieg: Bild nicht sicher erkannt": "The bot could not read the war map.",
    "Clankrieg: im Spiel war ein Fenster offen": "Something was open in the game, so the bot left "
    "the war map alone.",
    "Clankrieg: gestoppt": "Clan War stopped.",
    "Clankrieg: kein Heimweg gefunden, bitte ins Spiel schauen": "The bot did not find the way "
    "back to the village. Please look at the game.",
    "Clankrieg: abgebrochen, Näheres steht im Protokoll": "Clan War was cancelled.",
}


def _title(found: re.Match[str]) -> str:
    return mode_title(found[1])


# Sentences with a part that changes.
_PATTERNS: tuple[tuple[re.Pattern[str], Callable[[re.Match[str]], str]], ...] = (
    (re.compile(r"(.+) wird gestartet\."), lambda m: f"Starting {_title(m)}."),
    (re.compile(r"Der Bot macht noch fertig, dann startet (.+)\."),
     lambda m: f"The bot finishes up, then {_title(m)} starts."),
    (re.compile(r"(.+) startet nicht: Der Bot hat nicht sauber gestoppt\. .+"),
     lambda m: f"{_title(m)} was not started: the bot did not stop cleanly. Look at the game."),
    (re.compile(r"(.+) läuft schon\."), lambda m: f"{_title(m)} is already running."),
    (re.compile(r"Der Bot macht noch fertig \(seit .+\), dann wird gelesen\."),
     lambda _m: "The bot finishes up, then it reads the enemies ..."),
    (re.compile(r"Der Bot macht noch fertig \(seit .+\), dann der Plan\."),
     lambda _m: "The bot finishes up, then it makes the plan ..."),
    (re.compile(r"Nr\. (\d+) wird im Spiel gesucht, es wird nicht angegriffen \.\.\."),
     lambda m: f"Looking for no. {m[1]} in the game. Nothing is attacked ..."),
    (re.compile(r"Nr\. (\d+) wird im Spiel gesucht und angegriffen \.\.\."),
     lambda m: f"Looking for no. {m[1]} in the game, then attacking it once ..."),
    (re.compile(r"Kein Ergebnis\. (.+)", re.DOTALL), lambda m: f"No result. {english(m[1])}"),
    # What follows is the English line of an error.
    (re.compile(r"(mit einem Fehler beendet|Start fehlgeschlagen): .*", re.DOTALL),
     lambda _m: WENT_WRONG),
)  # fmt: skip


def mode_title(german: str) -> str:
    """ "Farmen + Nachtwelt" -> "Home + Night Farm"."""
    return _BY_TITLE.get(german, "the bot")


def english(text: str) -> str:
    """A sentence of the panel for the window; "" when it is not known."""
    text = text.strip()
    if not text or text in _OURS:
        return text
    if text in _SENTENCES:
        return _SENTENCES[text]
    for pattern, build in _PATTERNS:
        if found := pattern.fullmatch(text):
            return build(found)
    log.debug(format_event("window_unknown_text"))
    return ""
