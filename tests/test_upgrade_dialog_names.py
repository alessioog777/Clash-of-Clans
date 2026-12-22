"""Every captured English dialog title names its own building and no other (no names).

title_d_* are the title bands of dialogs opened from the builder menu rows (18.12.):
"Upgrade Minion Prince to Level 37?", "Upgrade Grand Warden to Level 34?", "Upgrade
Cannon to Level 15?" and "... Level 14?", "Upgrade Seeking Air Mine to Level 3?",
"Upgrade Skeleton Trap to Level 4?", "Upgrade Spring Trap to Level 6?", "Upgrade Giant
Bomb to Level 4?", "Upgrade Air Bomb to Level 5?", "Upgrade Bomb to Level 8?"; title_e03 /
title_e05 Archer Tower 15 / Barbarian King 41. dialog_lower_d_prince: 21 000 dark elixir,
dialog_lower_d_warden: 3 700 000 elixir, dialog_lower_d_cannon14: 500 000 gold beside the
blue "Hammer of Building".
"""

import pytest
import upgrade_rig as rig

from cocbot.upgrade_dialog import HERO_SPEC, MENU_SPEC, check_dialog
from cocbot.upgrade_dialog_title import name_score, read_title

TITLES = {
    "title_d_prince": ("minion_prince", 37),
    "title_d_warden": ("grand_warden", 34),
    "title_d_queen": ("archer_queen", 50),
    "title_d_cannon6": ("cannon", 15),
    "title_d_cannon14": ("cannon", 14),
    "title_d_seeking": ("seeking_air_mine", 3),
    "title_d_skeleton": ("skeleton_trap", 4),
    "title_d_spring": ("spring_trap", 6),
    "title_d_giant": ("giant_bomb", 4),
    "title_d_air": ("air_bomb", 5),
    "title_d_bomb": ("bomb", 8),
    "title_e03": ("archer_tower", 15),
    "title_e05": ("barbarian_king", 41),
}
NAMES = sorted({name for name, _ in TITLES.values()})
HEROES = {
    "minion_prince": "dark_elixir",
    "archer_queen": "dark_elixir",
    "grand_warden": "elixir",
    "barbarian_king": "dark_elixir",
}


def title_frame(title: str):
    return rig.dialog(title=title)


def named(frame, name_id: str, level: int):
    """The title part of the check of a row ``name_id`` / ``level`` on ``frame``."""
    spec = HERO_SPEC if name_id in HEROES else MENU_SPEC
    resource = HEROES.get(name_id, "gold")
    return check_dialog(
        frame, spec, resource=resource, storage=10**8, name_id=name_id, level=level
    ).reason


@pytest.mark.parametrize("title", sorted(TITLES))
def test_each_title_gives_its_level_and_fits_only_its_own_name(title):
    own, level = TITLES[title]
    read = read_title(title_frame(title))
    assert (read.level, read.reason) == (level, "")
    for name_id in NAMES:
        score = name_score(read, name_id)
        assert score >= 0.95 if name_id == own else score < 0.7, name_id


@pytest.mark.parametrize("title", sorted(TITLES))
def test_each_title_refuses_every_other_name_and_another_level(title):
    own, level = TITLES[title]
    frame = title_frame(title)
    for name_id in NAMES:
        if name_id != own:
            assert named(frame, name_id, level) == "title", name_id
    assert named(frame, own, level + 1) == "level"
    # The wall dialog's lower part: the title passed, a later check fails.
    assert named(frame, own, level) not in ("title", "level")


def test_bomb_names_and_traps_are_told_apart_by_their_width():
    for title, other in [
        ("title_d_bomb", "air_bomb"),
        ("title_d_air", "bomb"),
        ("title_d_giant", "bomb"),
        ("title_d_bomb", "giant_bomb"),
        ("title_d_spring", "skeleton_trap"),
        ("title_d_skeleton", "spring_trap"),
    ]:
        assert name_score(read_title(title_frame(title)), other) == 0.0


def test_the_minion_prince_dialog_passes_the_hero_spec_for_dark_elixir_only():
    frame = rig.dialog(lower="dialog_lower_d_prince", title="title_d_prince")
    args = dict(storage=240_000, name_id="minion_prince", level=37, list_price=21_000)
    verdict = check_dialog(frame, HERO_SPEC, resource="dark_elixir", **args)
    assert (verdict.ok, verdict.price) == (True, 21_000)
    assert check_dialog(frame, HERO_SPEC, resource="elixir", **args).reason == "resource"
    assert check_dialog(frame, MENU_SPEC, resource="dark_elixir", **args).reason == "title"


def test_the_archer_queen_dialog_passes_the_hero_spec_for_dark_elixir_only():
    frame = rig.dialog(lower="dialog_lower_d_queen", title="title_d_queen")
    args = dict(storage=240_000, name_id="archer_queen", level=50, list_price=42_500)
    verdict = check_dialog(frame, HERO_SPEC, resource="dark_elixir", **args)
    assert (verdict.ok, verdict.price) == (True, 42_500)
    assert check_dialog(frame, HERO_SPEC, resource="elixir", **args).reason == "resource"
    # "Upgrade Archer Tower to" starts the same and is another name, both ways.
    assert name_score(read_title(frame), "archer_tower") < HERO_SPEC.min_title_score
    tower = read_title(title_frame("title_e03"))
    assert name_score(tower, "archer_queen") < MENU_SPEC.min_title_score


def test_the_grand_warden_dialog_passes_the_hero_spec_for_elixir_only():
    frame = rig.dialog(lower="dialog_lower_d_warden", title="title_d_warden")
    args = dict(storage=14_000_000, name_id="grand_warden", level=34, list_price=3_700_000)
    verdict = check_dialog(frame, HERO_SPEC, resource="elixir", **args)
    assert (verdict.ok, verdict.price) == (True, 3_700_000)
    assert check_dialog(frame, HERO_SPEC, resource="dark_elixir", **args).reason == "resource"
    short = {**args, "storage": 3_000_000}
    assert check_dialog(frame, HERO_SPEC, resource="elixir", **short).reason == (
        "price_over_storage"
    )


def test_the_chosen_cannon_row_passes_its_dialog_and_no_other_row_does():
    # The decision on the captured list: "Cannon" level 14, 500 000 gold.
    frame = rig.dialog(lower="dialog_lower_d_cannon14", title="title_d_cannon14")
    args = dict(resource="gold", storage=14_000_000, list_price=500_000)
    verdict = check_dialog(frame, MENU_SPEC, name_id="cannon", level=14, **args)
    assert (verdict.ok, verdict.price) == (True, 500_000)
    assert check_dialog(frame, MENU_SPEC, name_id="cannon", level=15, **args).reason == "level"
    for name_id in ("bomb", "spring_trap", "skeleton_trap", "archer_tower"):
        assert check_dialog(frame, MENU_SPEC, name_id=name_id, level=14, **args).reason == "title"
    wrong_price = {**args, "list_price": 600_000}
    reason = check_dialog(frame, MENU_SPEC, name_id="cannon", level=14, **wrong_price).reason
    assert reason == "price_mismatch"
