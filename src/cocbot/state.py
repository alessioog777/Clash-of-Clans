"""What the bot currently knows about the game."""

from collections.abc import Mapping
from dataclasses import dataclass, field
from enum import StrEnum


class Screen(StrEnum):
    UNKNOWN = "unknown"
    LOADING = "loading"
    VILLAGE = "village"
    # The attack menu that the attack button of the village opens (multiplayer tab).
    ATTACK_MENU = "attack_menu"
    # The army window over the dimmed village; its green button starts the search.
    ARMY_WINDOW = "army_window"
    # The same window opened by "Edit Army" of the attack menu (dimmed below it): tabs My
    # Army, Saved Recipes and Cookbook. ``cocbot army`` acts on it.
    ARMY_EDITOR = "army_editor"
    # The clouds while the game looks for an opponent or travels home.
    ATTACK_SEARCH = "attack_search"
    # An enemy village during the preparation countdown: "next" is still offered.
    SCOUT = "scout"
    # An enemy village with the battle timer running and nothing deployed yet.
    BATTLE = "battle"
    # A battle in which something is deployed and no star is won yet: the red button
    # says "surrender". (With a star it says "end battle" again, which is ``BATTLE``.)
    BATTLE_ACTIVE = "battle_active"
    # "Choose a reward": three cards over the dimmed battle, or over the dimmed village
    # of the enemy once the battle is over. It closes by itself; nothing on it is tapped.
    REWARD_POPUP = "reward_popup"
    # Stars, damage and loot after a battle, with the button that leads home.
    BATTLE_RESULT = "battle_result"
    # The game asks to turn on notifications, over the dimmed village.
    NOTIFICATION_POPUP = "notification_popup"
    # "Welcome Back Chief!": who attacked while the game was closed; one button, "Okay".
    WELCOME_BACK = "welcome_back"
    # What an attack on the own village cost ("Defender / Attacker", "Troops expended:"), over
    # the darkened village; shown at a start or after a pause. One button, "Return Home".
    ATTACKED = "attacked"
    # "Star bonus earned": a window over the dimmed village with one green button that
    # claims it (free; it leads to the chest).
    STAR_BONUS = "star_bonus"
    # The star bonus chest waits to be tapped open ("tap!").
    BONUS_CHEST = "bonus_chest"
    # What the chest held, with the button that continues.
    CHEST_REWARD = "chest_reward"
    # A pack of cards of an event, whole or half torn, waits for a tap.
    CARD_PACK = "card_pack"
    # The pig with the savings of the last season waits for a tap.
    SEASON_BANK = "season_bank"
    # The trader tells of an event; a tap goes on, or opens the free starter pack.
    EVENT_TALK = "event_talk"
    DISCONNECTED = "disconnected"
    # "Rate Clash of Clans" with "LATER", "NEVER" and "REVIEW": "NEVER" is tapped.
    RATE_DIALOG = "rate_dialog"
    # "Connection lost" with its one button "TRY AGAIN".
    CONNECTION_LOST = "connection_lost"
    # A news or offer window over the dimmed village, with a red close button.
    POPUP = "popup"
    # A modal dialog of the game's standard style that is not one of the known dialogs.
    SYSTEM_DIALOG = "system_dialog"
    # "Upgrade <Building> to Level N?": the confirmation of an upgrade. Its green button
    # pays; only ``cocbot upgrade`` (and ``cocbot run --upgrade``) acts on it.
    UPGRADE_DIALOG = "upgrade_dialog"
    # The builder menu ("Builders & Heroes"): the panel at the right edge with the list
    # of upgrades, opened from the builder face above "4/5". Read only (``cocbot upgrade
    # --read-menu``); nothing acts on it yet.
    BUILDER_MENU = "builder_menu"
    # A new building being placed (tapped "New" row of the menu): the village with a red X
    # and a green check over the building. Nothing is paid until the check is tapped.
    PLACEMENT = "placement"
    # "Upgrade Locked": the town hall needs a building first. Only its X is ever tapped,
    # never "Okay".
    TH_BLOCKED = "th_blocked"
    # -- the night village ("Builder Base"); only ``cocbot night`` acts on these --
    NIGHT_VILLAGE = "night_village"
    # The panel behind its Build button, with the builders' or the laboratory's list.
    NIGHT_MENU = "night_menu"
    # "Upgrade to level N?": its green button pays.
    NIGHT_UPGRADE_DIALOG = "night_upgrade_dialog"
    # The same of a troop (star laboratory): a wider window, with an arrow back.
    NIGHT_TROOP_DIALOG = "night_troop_dialog"
    # "Upgrade Units", shown after a troop was paid. Its green button costs gems: only its
    # X is ever tapped.
    NIGHT_UPGRADE_UNITS = "night_upgrade_units"
    # "Elixir Cart": what the defenses earned, with "Collect".
    NIGHT_CART = "night_cart"
    # "Free Boost!" of the clock tower.
    NIGHT_BOOST_DIALOG = "night_boost_dialog"
    NIGHT_START_ATTACK = "night_start_attack"
    # "Choose Army", behind "Edit Army" of the window before.
    NIGHT_ARMY = "night_army"
    # "Searching for opponents..." in the clouds after "Find Now!", with a red "Cancel".
    NIGHT_SEARCH = "night_search"
    # An enemy base before each of the two stages ("Battle starts in:"), and the battle.
    NIGHT_SCOUT = "night_scout"
    NIGHT_BATTLE = "night_battle"
    NIGHT_RESULT = "night_result"
    # "Star Bonus!" with its one button "Okay".
    NIGHT_STAR_BONUS = "night_star_bonus"


@dataclass(frozen=True)
class Resources:
    """The resource counters of the village; None = not read yet."""

    gold: int | None = None
    elixir: int | None = None
    dark_elixir: int | None = None
    gems: int | None = None


# For each storage how full its bar was on the last looks (``storage_fill``).
BarLooks = Mapping[str, tuple[float | None, ...]]


@dataclass
class GameState:
    screen: Screen = Screen.UNKNOWN
    screen_score: float = 0.0
    # Filled by a later detection stage; None = not yet detected.
    town_hall_level: int | None = None
    observed_at: float | None = None
    # Time at which the current screen was first seen; None = nothing classified yet.
    screen_since: float | None = None
    # Whether the game was in the foreground at the last check; None = not known.
    foreground: bool | None = None
    total_game_restarts: int = 0
    total_emulator_restarts: int = 0
    # Restarts since the last healthy period (mirrors the watchdog counters).
    consecutive_game_restarts: int = 0
    consecutive_emulator_restarts: int = 0
    last_recovery_at: float | None = None
    resources: Resources = field(default_factory=Resources)
    # Time at which ``resources`` last changed; None = never read.
    resources_at: float | None = None
    # The last two looks at the bars of the storages; empty = none since the last attack.
    bars: BarLooks = field(default_factory=dict)
    last_collect_at: float | None = None
    total_collect_taps: int = 0
    # Taps a dialog handler sent to the current screen, and when the first was sent; both
    # start afresh with the screen (``dialog_restart``).
    dialog_taps: int = 0
    dialog_first_tap_at: float | None = None

    def update_screen(self, screen: Screen, score: float, now: float) -> None:
        """Record the result of a screen classification made at time ``now``."""
        screen = Screen(screen)
        if self.screen_since is None or screen is not self.screen:
            self.screen_since = float(now)
            self.forget_dialog_taps()
        self.screen = screen
        self.screen_score = float(score)
        self.observed_at = float(now)

    def screen_age(self, now: float) -> float:
        """Seconds for which the current screen has been shown without a change."""
        if self.screen_since is None:
            return 0.0
        return max(0.0, float(now) - self.screen_since)

    def note_dialog_tap(self, now: float) -> None:
        """Record a tap a dialog handler sent to the current screen at time ``now``."""
        if self.dialog_taps == 0:
            self.dialog_first_tap_at = float(now)
        self.dialog_taps += 1

    def forget_dialog_taps(self) -> None:
        self.dialog_taps = 0
        self.dialog_first_tap_at = None
