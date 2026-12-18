"""English Clash of Clans dialog, tab, banner, and button UI text constants.

Every entry documents its source and explicitly flags whether it was verified
live in-game (``verified_in_game=False`` -> "nicht im Spiel geprüft").
"""

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class UiTextSpec:
    """Documented English in-game UI string with provenance metadata."""

    key: str
    text: str
    alternatives: tuple[str, ...]
    source: str
    verified_in_game: bool
    note: str


# Action bar and dialog buttons
BTN_UPGRADE: str = "Upgrade"
BTN_CONFIRM: str = "Confirm"
BTN_RELOAD_GAME: str = "Reload Game"
BTN_SELECT_ROW: str = "Select Row"
BTN_UPGRADE_MORE: str = "Upgrade more"
BTN_OKAY: str = "Okay"

# Idle / disconnect dialogs (the real in-game prompt is "Anyone there?", not "Are you still there?")
DIALOG_IDLE_TITLE: str = "Anyone there?"
DIALOG_IDLE_BODY: str = "Anyone there? Click the button to reload the game."
DIALOG_OUT_OF_SYNC: str = "Client and server are out of sync"
DIALOG_CONNECTION_LOST: str = "Connection lost"

# Builder menu (Builder Menu 2.0) tabs and section headers
TAB_BUILDERS: str = "Builders"
TAB_BUILDINGS_AND_HEROES: str = "Buildings and Heroes"
TAB_ARMY_UPGRADES: str = "Army Upgrades"
TAB_HERO_EQUIPMENT: str = "Hero Equipment"
TAB_HERO_PETS: str = "Hero Pets"
HEADER_SUGGESTED_UPGRADES: str = "Suggested Upgrades"
HEADER_UPGRADES_IN_PROGRESS: str = "Upgrades in Progress"

# Selection banners and upgrade confirmation dialogs
WALL_LEVEL_TITLE_TEMPLATE: str = "Wall (Level {level})"
ENTITY_LEVEL_TITLE_TEMPLATE: str = "{name} (Level {level})"
UPGRADE_DIALOG_TITLE_TEMPLATE: str = "Upgrade to level {level}?"
UPGRADE_TIME_LABEL: str = "Upgrade time"

# Town Hall blocked / requirement messages
MSG_TOWN_HALL_BLOCKED_UPGRADE_TEMPLATE: str = (
    "You need to upgrade your Town Hall to level {level} to unlock more upgrades!"
)
MSG_TOWN_HALL_BLOCKED_SHORT_TEMPLATE: str = "Upgrade Town Hall to level {level} to unlock"
MSG_TOWN_HALL_BLOCKED_PLACE_MORE: str = "You need to upgrade your Town Hall to place more"

# Combat / attack flow buttons (useful for English bot templates)
BTN_ATTACK: str = "Attack!"
BTN_FIND_A_MATCH: str = "Find a Match"
BTN_NEXT: str = "Next"
BTN_END_BATTLE: str = "End Battle"
BTN_SURRENDER: str = "Surrender"
BTN_RETURN_HOME: str = "Return Home"


UI_TEXT_SPECS: tuple[UiTextSpec, ...] = (
    UiTextSpec(
        key="btn_upgrade",
        text=BTN_UPGRADE,
        alternatives=(),
        source="https://clashofclans.fandom.com/wiki/Buildings",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; Standard-Aktionsbutton beim Auswählen "
            "eines Gebäudes/einer Mauer."
        ),
    ),
    UiTextSpec(
        key="btn_confirm",
        text=BTN_CONFIRM,
        alternatives=("Okay",),
        source="https://clashofclans.fandom.com/wiki/Clash_of_Clans_Wiki",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; im Gebäude-Upgrade-Dialog zeigt der grüne Bestätigungsbutton "
            "meist den Preis + Ressourcensymbol, 'Confirm' erscheint in Bestätigungsdialogen."
        ),
    ),
    UiTextSpec(
        key="dialog_idle_title",
        text=DIALOG_IDLE_TITLE,
        alternatives=(
            DIALOG_IDLE_BODY,
            "Anyone there? Press the button below to reload the game",
        ),
        source="https://clashofclans.fandom.com/wiki/Personal_Break",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; der echte englische Inaktivitäts-Text lautet 'Anyone there?' "
            "(nicht 'Are you still there?')."
        ),
    ),
    UiTextSpec(
        key="btn_reload_game",
        text=BTN_RELOAD_GAME,
        alternatives=("Try Again",),
        source="https://clashofclans.fandom.com/wiki/Personal_Break",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; Button unterhalb von 'Anyone there?' bzw. Out-of-Sync-Dialog."
        ),
    ),
    UiTextSpec(
        key="tab_buildings_and_heroes",
        text=TAB_BUILDINGS_AND_HEROES,
        alternatives=(TAB_BUILDERS, HEADER_SUGGESTED_UPGRADES, HEADER_UPGRADES_IN_PROGRESS),
        source="https://supercell.com/en/games/clashofclans/blog/",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; Builder-Menü 2.0 gruppiert nach 'Buildings and Heroes' "
            "sowie 'Suggested Upgrades' und 'Upgrades in Progress'."
        ),
    ),
    UiTextSpec(
        key="wall_level_title",
        text=WALL_LEVEL_TITLE_TEMPLATE,
        alternatives=(ENTITY_LEVEL_TITLE_TEMPLATE,),
        source="https://clashofclans.fandom.com/wiki/Wall/Home_Village",
        verified_in_game=False,
        note="nicht im Spiel geprüft; entspricht dem deutschen Auswahlbanner 'Mauer (Level N)'.",
    ),
    UiTextSpec(
        key="btn_select_row",
        text=BTN_SELECT_ROW,
        alternatives=("Select row",),
        source="https://clashofclans.fandom.com/wiki/Wall/Home_Village",
        verified_in_game=False,
        note="nicht im Spiel geprüft; Button in der Mauer-Aktionsleiste zum Auswählen einer Reihe.",
    ),
    UiTextSpec(
        key="btn_upgrade_more",
        text=BTN_UPGRADE_MORE,
        alternatives=("Upgrade More", "+1", "+10"),
        source="https://clashofclans.fandom.com/wiki/Wall/Home_Village",
        verified_in_game=False,
        note="nicht im Spiel geprüft; Mehrfach-Upgrade-Button für Mauern in der Aktionsleiste.",
    ),
    UiTextSpec(
        key="msg_town_hall_blocked",
        text=MSG_TOWN_HALL_BLOCKED_UPGRADE_TEMPLATE,
        alternatives=(
            MSG_TOWN_HALL_BLOCKED_SHORT_TEMPLATE,
            MSG_TOWN_HALL_BLOCKED_PLACE_MORE,
        ),
        source="https://clashofclans.fandom.com/wiki/Town_Hall",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; erscheint wenn ein Gebäude/eine Mauer das Maximum für das "
            "aktuelle Rathaus erreicht hat oder im Shop das Limit erreicht ist."
        ),
    ),
    UiTextSpec(
        key="upgrade_dialog_title",
        text=UPGRADE_DIALOG_TITLE_TEMPLATE,
        alternatives=(UPGRADE_TIME_LABEL,),
        source="https://clashofclans.fandom.com/wiki/Buildings",
        verified_in_game=False,
        note=(
            "nicht im Spiel geprüft; entspricht dem deutschen Titel "
            "'<Gebäude> auf Level N verbessern?'."
        ),
    ),
)

UI_TEXT_BY_KEY: dict[str, UiTextSpec] = {spec.key: spec for spec in UI_TEXT_SPECS}
