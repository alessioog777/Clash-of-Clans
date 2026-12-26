"""Where the units of a public player profile stand (1200x750), measured on 25.12.2026.

The profile is one long page behind a window. Everything here is a place on that page: ``y`` is
where it stands on a frame that is scrolled once; a header found on a frame tells how far that
frame is scrolled. The grid was the same for three members of town hall 13, 18 and 19: a unit
that is not unlocked keeps its place and is drawn grey. A unit the game adds later moves the
others, so every icon is compared with its stored picture (``profile_units``).
"""

from dataclasses import dataclass

from cocbot.geometry import Point, Region, Size

FRAME = Size(1200, 750)
TEMPLATE_DIR = "profile"
ICON = 50
# What of the page is seen, and how much of an icon the upper edge may cut off: the first row
# of the troops is always cut by two pixels on the frame that shows all others.
VIEW_TOP, VIEW_BOTTOM = 192, 687
CUT = 3

TROOPS = (
    "barbarian", "archer", "giant", "goblin", "wall_breaker", "balloon", "wizard", "healer",
    "dragon", "pekka", "baby_dragon", "miner", "electro_dragon", "yeti", "dragon_rider",
    "electro_titan", "root_rider", "thrower", "meteor_golem", "minion", "hog_rider", "valkyrie",
    "golem", "witch", "lava_hound", "bowler", "ice_golem", "headhunter", "apprentice_warden",
    "druid", "furnace", "ruin_witch",
    # The squads: only "barch" and "golem_witch" were seen with their names written out.
    "barch_squad", "squad_2", "squad_3", "squad_4", "squad_5", "golem_witch_squad", "squad_7",
    "squad_8", "squad_9", "squad_10", "squad_11", "squad_12",
)  # fmt: skip
SPELLS = (
    "lightning_spell", "healing_spell", "rage_spell", "jump_spell", "freeze_spell",
    "clone_spell", "invisibility_spell", "recall_spell", "revive_spell", "totem_spell",
    "heroic_spell", "poison_spell", "earthquake_spell", "haste_spell", "skeleton_spell",
    "bat_spell", "overgrowth_spell", "ice_block_spell", "angry_spell",
)  # fmt: skip
HEROES = (
    "barbarian_king", "archer_queen", "minion_prince", "grand_warden", "royal_champion",
    "dragon_duke",
)  # fmt: skip
PETS = (
    "lassi", "electro_owl", "mighty_yak", "unicorn", "frosty", "diggy", "poison_lizard",
    "phoenix", "spirit_fox", "angry_jelly", "sneezy", "greedy_raven",
)  # fmt: skip
GUARDIANS = ("longshot", "smasher", "guardian_3")
SIEGES = (
    "wall_wrecker", "battle_blimp", "stone_slammer", "siege_barracks", "log_launcher",
    "flame_flinger", "battle_drill", "troop_launcher", "sky_wagon",
)  # fmt: skip


@dataclass(frozen=True)
class Section:
    names: tuple[str, ...]
    left: int
    pitch: float
    rows: tuple[int, ...]  # the upper edge of the icons, on the page
    per_row: int


# From the frame scrolled once to the one scrolled twice the page moves by 405.
SECTIONS = {
    "troops": Section(TROOPS, 510, 54.2, (190, 252, 314, 376, 438), 10),
    "spells": Section(SPELLS, 511, 54.2, (552, 608), 10),
    "heroes": Section(HEROES, 141, 56.0, (439,), 6),
    "pets": Section(PETS, 141, 56.0, (552, 609), 6),
    "guardians": Section(GUARDIANS, 141, 56.0, (760,), 6),
    "sieges": Section(SIEGES, 508, 54.2, (760,), 10),
}
SECTION_OF = {name: key for key, section in SECTIONS.items() for name in section.names}


def places(key: str) -> list[tuple[str, int, int]]:
    """(name, x, y on the page) of every icon of a section."""
    s = SECTIONS[key]
    return [
        (name, round(s.left + s.pitch * (i % s.per_row)), s.rows[i // s.per_row])
        for i, name in enumerate(s.names)
    ]


# The headers: name of the picture -> its upper left corner on the page.
HEADERS = {"header_troops": Point(508, 158), "header_spells": Point(508, 522),
           "header_sieges": Point(507, 729)}  # fmt: skip
# The town hall, in the middle of its panel.
HALL = Region(190, 192, 260, 205)

# --- the buttons ---------------------------------------------------------------------------------
CLOSE_X = Region(1034, 60, 50, 50)
# "Add Friend?" with its green and its red button, on the frame that is not scrolled. Nothing on
# the left half of the profile is ever tapped.
ADD_FRIEND = Region(125, 395, 390, 95)
# One swipe up the page: between the two panels, where no icon stands.
SWIPE = (Point(494, 660), Point(494, 270))
