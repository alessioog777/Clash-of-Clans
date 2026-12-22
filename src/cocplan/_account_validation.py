"""Strict validation of ``AccountProfile`` and ``BuilderBaseProfile`` against ``cocdata``."""

from cocdata import (
    BuilderBaseData,
    GameData,
    load_builder_base_data,
    load_game_data,
)
from cocplan.account import (
    BB_RESOURCES,
    HV_RESOURCES,
    AccountProfile,
    AccountValidationError,
    BuilderBaseProfile,
)

MAX_HOME_BUILDERS = 6
MAX_BB_BUILDERS = 2


def _max_lab_level(th: int, gd: GameData) -> int:
    lim = gd.town_hall_limits[th].buildings.get("laboratory")
    return 0 if lim is None else lim.max_level


def _max_workshop_level(th: int, gd: GameData) -> int:
    lim = gd.town_hall_limits[th].buildings.get("workshop")
    return 0 if lim is None else lim.max_level


def _max_star_lab_level(bh: int, bb: BuilderBaseData) -> int:
    lim = bb.builder_hall_limits[bh].buildings.get("star_laboratory")
    return 0 if lim is None else lim.max_level


def _max_builder_barracks_level(bh: int, bb: BuilderBaseData) -> int:
    lim = bb.builder_hall_limits[bh].buildings.get("builder_barracks")
    return 0 if lim is None else lim.max_level


def validate_builder_base_profile(
    bb_profile: BuilderBaseProfile,
    builder_base_data: BuilderBaseData | None = None,
) -> list[str]:
    """Validate a ``BuilderBaseProfile`` against ``cocdata`` and return all error strings."""
    bb = load_builder_base_data() if builder_base_data is None else builder_base_data
    errors: list[str] = []

    bh = bb_profile.builder_hall_level
    if bh not in bb.builder_hall_limits:
        errors.append(
            f"builder_base.builder_hall_level={bh} is not in cocdata "
            f"(supported: {min(bb.builder_hall_limits)}..{max(bb.builder_hall_limits)})"
        )
        return errors

    limits = bb.builder_hall_limits[bh]

    # Buildings
    for bid, levels in sorted(bb_profile.buildings.items()):
        if bid in ("builder_hall", "wall"):
            errors.append(
                f"builder_base.buildings[{bid!r}] must not appear in buildings "
                f"(tracked separately via builder_hall_level / walls)"
            )
            continue
        if bid not in bb.buildings:
            errors.append(f"builder_base.buildings[{bid!r}]: unknown Builder Base building ID")
            continue
        lim = limits.buildings.get(bid)
        max_cnt = 0 if lim is None else lim.max_count
        max_lvl = 0 if lim is None else lim.max_level
        if len(levels) > max_cnt:
            errors.append(
                f"builder_base.buildings[{bid!r}]: count {len(levels)} exceeds BH{bh} limit "
                f"of {max_cnt}"
            )
        for idx, lvl in enumerate(levels):
            if lvl > max_lvl:
                errors.append(
                    f"builder_base.buildings[{bid!r}][{idx}]: level {lvl} exceeds BH{bh} max "
                    f"level {max_lvl}"
                )

    # Traps
    for tid, levels in sorted(bb_profile.traps.items()):
        if tid not in bb.traps:
            errors.append(f"builder_base.traps[{tid!r}]: unknown Builder Base trap ID")
            continue
        lim = limits.traps.get(tid)
        max_cnt = 0 if lim is None else lim.max_count
        max_lvl = 0 if lim is None else lim.max_level
        if len(levels) > max_cnt:
            errors.append(
                f"builder_base.traps[{tid!r}]: count {len(levels)} exceeds BH{bh} limit "
                f"of {max_cnt}"
            )
        for idx, lvl in enumerate(levels):
            if lvl > max_lvl:
                errors.append(
                    f"builder_base.traps[{tid!r}][{idx}]: level {lvl} exceeds BH{bh} max "
                    f"level {max_lvl}"
                )

    # Walls
    wall_lim = limits.buildings.get("wall")
    max_walls = 0 if wall_lim is None else wall_lim.max_count
    max_wall_lvl = 0 if wall_lim is None else wall_lim.max_level
    total_walls = sum(bb_profile.walls.values())
    if total_walls > max_walls:
        errors.append(
            f"builder_base.walls: total count {total_walls} exceeds BH{bh} limit of {max_walls}"
        )
    for wlvl in sorted(bb_profile.walls):
        if wlvl > max_wall_lvl:
            errors.append(
                f"builder_base.walls[{wlvl}]: wall level {wlvl} exceeds BH{bh} max "
                f"level {max_wall_lvl}"
            )

    # Heroes
    upgrading_heroes = 0
    for hid, hstate in sorted(bb_profile.heroes.items()):
        if hid not in bb.heroes:
            errors.append(f"builder_base.heroes[{hid!r}]: unknown Builder Base hero ID")
            continue
        lim = limits.heroes.get(hid)
        if lim is None or lim.max_count == 0:
            errors.append(f"builder_base.heroes[{hid!r}]: not unlocked at BH{bh}")
            continue
        if hstate.level > lim.max_level:
            errors.append(
                f"builder_base.heroes[{hid!r}]: level {hstate.level} exceeds BH{bh} max "
                f"level {lim.max_level}"
            )
        if hstate.status == "upgrading":
            upgrading_heroes += 1

    # Troops
    max_star_lab = _max_star_lab_level(bh, bb)
    max_bar = _max_builder_barracks_level(bh, bb)
    for tid, lvl in sorted(bb_profile.troops.items()):
        if tid not in bb.troops:
            errors.append(f"builder_base.troops[{tid!r}]: unknown Builder Base troop ID")
            continue
        troop = bb.troops[tid]
        if troop.builder_barracks_required > max_bar:
            errors.append(
                f"builder_base.troops[{tid!r}]: requires Builder Barracks "
                f"{troop.builder_barracks_required}, BH{bh} max is {max_bar}"
            )
            continue
        allowed = [lv.level for lv in troop.levels if lv.star_laboratory_required <= max_star_lab]
        max_troop_lvl = max(allowed) if allowed else troop.unlock_level
        if lvl < troop.unlock_level:
            errors.append(
                f"builder_base.troops[{tid!r}]: level {lvl} is below unlock level "
                f"{troop.unlock_level}"
            )
        elif lvl > max_troop_lvl:
            errors.append(
                f"builder_base.troops[{tid!r}]: level {lvl} exceeds BH{bh} max "
                f"level {max_troop_lvl}"
            )

    # Storages
    for res in BB_RESOURCES:
        if res not in bb_profile.storages:
            errors.append(f"builder_base.storages: missing required resource {res!r}")
        else:
            st = bb_profile.storages[res]
            if st.amount > st.capacity:
                errors.append(
                    f"builder_base.storages[{res!r}]: amount {st.amount} exceeds capacity "
                    f"{st.capacity}"
                )
    for res in sorted(bb_profile.storages):
        if res not in BB_RESOURCES:
            errors.append(f"builder_base.storages[{res!r}]: unknown Builder Base resource")

    # Builders (1 until BH5, up to 2 from BH6 with O.T.T.O's Outpost)
    max_bb_builders = 1 if bh < 6 else MAX_BB_BUILDERS
    if bb_profile.builders.total > max_bb_builders:
        errors.append(
            f"builder_base.builders.total={bb_profile.builders.total} exceeds BH{bh} max "
            f"of {max_bb_builders}"
        )
    if upgrading_heroes > bb_profile.builders.busy:
        errors.append(
            f"builder_base.heroes: {upgrading_heroes} hero(es) upgrading exceeds busy builders "
            f"({bb_profile.builders.busy})"
        )

    return errors


def validate_account_profile(
    profile: AccountProfile,
    game_data: GameData | None = None,
    builder_base_data: BuilderBaseData | None = None,
) -> list[str]:
    """Validate ``profile`` against ``cocdata`` and return a list of all errors (empty if valid)."""
    gd = load_game_data() if game_data is None else game_data
    errors: list[str] = []

    th = profile.town_hall_level
    if th not in gd.town_hall_limits:
        errors.append(
            f"town_hall_level={th} is not in cocdata "
            f"(supported: {min(gd.town_hall_limits)}..{max(gd.town_hall_limits)})"
        )
        return errors

    limits = gd.town_hall_limits[th]

    # Buildings (plus optional multi-level Town Hall weapon for the current TH)
    th_weapon = next(
        (w for w in gd.buildings["town_hall"].weapons if w.town_hall_level == th),
        None,
    )
    for bid, levels in sorted(profile.buildings.items()):
        if bid in ("town_hall", "wall"):
            errors.append(
                f"buildings[{bid!r}] must not appear in buildings "
                f"(tracked separately via town_hall_level / walls)"
            )
            continue
        if th_weapon is not None and bid == th_weapon.id:
            if len(levels) > 1:
                errors.append(f"buildings[{bid!r}]: count {len(levels)} exceeds TH{th} limit of 1")
            for idx, lvl in enumerate(levels):
                if lvl > len(th_weapon.levels):
                    errors.append(
                        f"buildings[{bid!r}][{idx}]: level {lvl} exceeds TH{th} max level "
                        f"{len(th_weapon.levels)}"
                    )
            continue
        if bid not in gd.buildings:
            errors.append(f"buildings[{bid!r}]: unknown Home Village building ID")
            continue
        lim = limits.buildings.get(bid)
        max_cnt = 0 if lim is None else lim.max_count
        max_lvl = 0 if lim is None else lim.max_level
        if len(levels) > max_cnt:
            errors.append(
                f"buildings[{bid!r}]: count {len(levels)} exceeds TH{th} limit of {max_cnt}"
            )
        for idx, lvl in enumerate(levels):
            if lvl > max_lvl:
                errors.append(
                    f"buildings[{bid!r}][{idx}]: level {lvl} exceeds TH{th} max level {max_lvl}"
                )

    # Traps
    for tid, levels in sorted(profile.traps.items()):
        if tid not in gd.traps:
            errors.append(f"traps[{tid!r}]: unknown Home Village trap ID")
            continue
        lim = limits.traps.get(tid)
        max_cnt = 0 if lim is None else lim.max_count
        max_lvl = 0 if lim is None else lim.max_level
        if len(levels) > max_cnt:
            errors.append(f"traps[{tid!r}]: count {len(levels)} exceeds TH{th} limit of {max_cnt}")
        for idx, lvl in enumerate(levels):
            if lvl > max_lvl:
                errors.append(
                    f"traps[{tid!r}][{idx}]: level {lvl} exceeds TH{th} max level {max_lvl}"
                )

    # Walls
    wall_lim = limits.buildings.get("wall")
    max_walls = 0 if wall_lim is None else wall_lim.max_count
    max_wall_lvl = 0 if wall_lim is None else wall_lim.max_level
    total_walls = sum(profile.walls.values())
    if total_walls > max_walls:
        errors.append(f"walls: total count {total_walls} exceeds TH{th} limit of {max_walls}")
    for wlvl in sorted(profile.walls):
        if wlvl > max_wall_lvl:
            errors.append(
                f"walls[{wlvl}]: wall level {wlvl} exceeds TH{th} max level {max_wall_lvl}"
            )

    # Heroes
    upgrading_heroes = 0
    for hid, hstate in sorted(profile.heroes.items()):
        if hid not in gd.heroes:
            errors.append(f"heroes[{hid!r}]: unknown Home Village hero ID")
            continue
        lim = limits.heroes.get(hid)
        if lim is None or lim.max_count == 0:
            errors.append(f"heroes[{hid!r}]: not unlocked at TH{th}")
            continue
        if hstate.level > lim.max_level:
            errors.append(
                f"heroes[{hid!r}]: level {hstate.level} exceeds TH{th} max level {lim.max_level}"
            )
        if hstate.status == "upgrading":
            upgrading_heroes += 1

    # Troops
    max_lab = _max_lab_level(th, gd)
    for tid, lvl in sorted(profile.troops.items()):
        if tid not in gd.troops:
            errors.append(f"troops[{tid!r}]: unknown troop ID")
            continue
        troop = gd.troops[tid]
        if troop.is_super:
            errors.append(
                f"troops[{tid!r}]: super troop levels derive from base troop {troop.base_troop!r}"
            )
            continue
        unlock_th = troop.unlock_town_hall or 1
        if unlock_th > th:
            errors.append(f"troops[{tid!r}]: requires TH{unlock_th}, profile is TH{th}")
            continue
        allowed = [lv.level for lv in troop.levels if lv.laboratory_required <= max_lab]
        max_troop_lvl = max(allowed) if allowed else troop.levels[0].level
        if lvl > max_troop_lvl:
            errors.append(f"troops[{tid!r}]: level {lvl} exceeds TH{th} max level {max_troop_lvl}")

    # Spells
    for sid, lvl in sorted(profile.spells.items()):
        if sid not in gd.spells:
            errors.append(f"spells[{sid!r}]: unknown spell ID")
            continue
        spell = gd.spells[sid]
        unlock_th = spell.unlock_town_hall or 1
        if unlock_th > th:
            errors.append(f"spells[{sid!r}]: requires TH{unlock_th}, profile is TH{th}")
            continue
        allowed = [lv.level for lv in spell.levels if lv.laboratory_required <= max_lab]
        max_spell_lvl = max(allowed) if allowed else 1
        if lvl > max_spell_lvl:
            errors.append(f"spells[{sid!r}]: level {lvl} exceeds TH{th} max level {max_spell_lvl}")

    # Siege machines
    max_ws = _max_workshop_level(th, gd)
    for smid, lvl in sorted(profile.siege_machines.items()):
        if smid not in gd.siege_machines:
            errors.append(f"siege_machines[{smid!r}]: unknown siege machine ID")
            continue
        sm = gd.siege_machines[smid]
        if sm.workshop_required > max_ws:
            errors.append(
                f"siege_machines[{smid!r}]: requires Workshop {sm.workshop_required}, "
                f"TH{th} max is {max_ws}"
            )
            continue
        allowed = [lv.level for lv in sm.levels if lv.laboratory_required <= max_lab]
        max_sm_lvl = max(allowed) if allowed else 1
        if lvl > max_sm_lvl:
            errors.append(
                f"siege_machines[{smid!r}]: level {lvl} exceeds TH{th} max level {max_sm_lvl}"
            )

    # Equipment
    for eqid, lvl in sorted(profile.equipment.items()):
        if eqid not in gd.hero_equipment:
            errors.append(f"equipment[{eqid!r}]: unknown hero equipment ID")
            continue
        eq = gd.hero_equipment[eqid]
        max_eq_lvl = max(lv.level for lv in eq.levels)
        if lvl > max_eq_lvl:
            errors.append(f"equipment[{eqid!r}]: level {lvl} exceeds max level {max_eq_lvl}")

    # Pets
    ph_lim = limits.buildings.get("pet_house")
    max_ph = 0 if ph_lim is None else ph_lim.max_level
    for pid, lvl in sorted(profile.pets.items()):
        if pid not in gd.pets:
            errors.append(f"pets[{pid!r}]: unknown pet ID")
            continue
        pet = gd.pets[pid]
        if pet.pet_house_required > max_ph:
            errors.append(
                f"pets[{pid!r}]: requires Pet House {pet.pet_house_required}, "
                f"TH{th} max is {max_ph}"
            )
            continue
        allowed = [lv.level for lv in pet.levels if lv.pet_house_required <= max_ph]
        max_pet_lvl = max(allowed) if allowed else 1
        if lvl > max_pet_lvl:
            errors.append(f"pets[{pid!r}]: level {lvl} exceeds TH{th} max level {max_pet_lvl}")

    # Storages
    for res in HV_RESOURCES:
        if res not in profile.storages:
            errors.append(f"storages: missing required resource {res!r}")
        else:
            st = profile.storages[res]
            if st.amount > st.capacity:
                errors.append(
                    f"storages[{res!r}]: amount {st.amount} exceeds capacity {st.capacity}"
                )
    for res in sorted(profile.storages):
        if res not in HV_RESOURCES:
            errors.append(f"storages[{res!r}]: unknown Home Village resource")

    # Builders
    if profile.builders.total > MAX_HOME_BUILDERS:
        errors.append(
            f"builders.total={profile.builders.total} exceeds maximum of {MAX_HOME_BUILDERS}"
        )
    if upgrading_heroes > profile.builders.busy:
        errors.append(
            f"heroes: {upgrading_heroes} hero(es) upgrading exceeds busy builders "
            f"({profile.builders.busy})"
        )

    # Optional Builder Base
    if profile.builder_base is not None:
        errors.extend(validate_builder_base_profile(profile.builder_base, builder_base_data))

    return errors


def assert_valid_account_profile(
    profile: AccountProfile,
    game_data: GameData | None = None,
    builder_base_data: BuilderBaseData | None = None,
) -> None:
    """Raise ``AccountValidationError`` if ``profile`` fails validation."""
    errors = validate_account_profile(profile, game_data, builder_base_data)
    if errors:
        raise AccountValidationError(errors)
