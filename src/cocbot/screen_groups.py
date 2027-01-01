"""How the main loop judges a screen that stays (``supervisor.Supervisor.tick``)."""

from cocbot.dialog_restart import DIALOG_SCREENS
from cocbot.state import Screen

# Screens that must not last: an endless loading screen, a reload that does not work, a
# popup or an upgrade dialog that does not close (without --upgrade nothing taps the
# latter: the game is restarted when it stays). The placement of a new building and the
# "Upgrade Locked" popup of the town hall are left only through the builder-menu feature
# (its stray closers): when they stay, a game restart drops an unpaid placement.
TRANSIENT_SCREENS = (
    Screen.LOADING,
    *DIALOG_SCREENS,
    Screen.UPGRADE_DIALOG,
    Screen.PLACEMENT,
    Screen.TH_BLOCKED,
)
# The night village. Every run takes the boat home from there (`night_run.NightReturn`): a game
# that stays there all the same is restarted, and a restarted game shows the home village.
NIGHT_SCREENS = tuple(screen for screen in Screen if screen.value.startswith("night_"))
# Screens of the attack search and of a battle. This loop has no routine for them (only
# `cocbot scout` walks through the first five): a game that sits on one of them counts as
# an unknown screen, and nothing on them is ever tapped from here. The builder menu is
# one too: it was "unknown" before it had a screen, and nothing acts on it yet. Only the first
# three after the night village get one kind of tap: ``left_open`` closes them.
UNATTENDED_SCREENS = (
    *NIGHT_SCREENS,
    Screen.ATTACK_MENU,
    Screen.ARMY_WINDOW,
    Screen.ARMY_EDITOR,
    Screen.ATTACK_SEARCH,
    Screen.SCOUT,
    Screen.BATTLE,
    Screen.BATTLE_ACTIVE,
    Screen.REWARD_POPUP,
    Screen.BATTLE_RESULT,
    Screen.STAR_BONUS,
    Screen.BONUS_CHEST,
    Screen.CHEST_REWARD,
    Screen.CARD_PACK,
    Screen.SEASON_BANK,
    Screen.EVENT_TALK,
    Screen.BUILDER_MENU,
)
