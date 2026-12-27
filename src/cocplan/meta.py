"""Town Hall 10-15 meta armies, cookbook recipes, research priorities, and bot TOML export."""

import json
import re
import tomllib
from collections.abc import Mapping
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path
from typing import Any

from cocdata import GameData, display_name, load_game_data
from cocplan.account import AccountProfile

__all__ = [
    "DEFAULT_META_TOML",
    "META_SCHEMA_VERSION",
    "SUPPORTED_META_THS",
    "CookbookRecipe",
    "MetaArmy",
    "ProfileResearchStatus",
    "compare_meta_research",
    "format_meta_de",
    "format_meta_json",
    "format_meta_toml",
    "get_meta_army",
    "load_meta_catalog",
    "normalize_recipe_id",
    "th_capacities",
]

META_SCHEMA_VERSION = "cocplan.meta/1"
SUPPORTED_META_THS: tuple[int, ...] = (10, 11, 12, 13, 14, 15)
DEFAULT_META_TOML = Path(__file__).resolve().parent / "data" / "meta.toml"
_RECIPE_SEP_RE = re.compile(r"[\s-]+")
_RECIPE_ID_RE = re.compile(r"^[a-z0-9]+(?:_[a-z0-9]+)*$")
_SPELL_FACTORY_CAP: dict[int, int] = {
    1: 2,
    2: 4,
    3: 6,
    4: 8,
    5: 10,
    6: 10,
    7: 10,
    8: 10,
    9: 10,
    10: 10,
}


def normalize_recipe_id(title: str) -> str:
    """Convert an English cookbook title (e.g. ``'TH12 - Fire in the Sky 3'``) to a bot ID."""
    if not isinstance(title, str) or not title.strip():
        raise ValueError(f"title must be a non-empty str, got {title!r}")
    slug = _RECIPE_SEP_RE.sub("_", title.strip().lower()).strip("_")
    if not _RECIPE_ID_RE.match(slug):
        raise ValueError(f"recipe title {title!r} produced invalid ID {slug!r}")
    return slug


def _safe_display(entity_id: str) -> str:
    try:
        return display_name(entity_id)
    except ValueError:
        return entity_id


def th_capacities(town_hall: int, game_data: GameData | None = None) -> tuple[int, int]:
    """Return ``(troop_camp_capacity, spell_capacity)`` for ``town_hall`` from ``cocdata``."""
    gd = load_game_data() if game_data is None else game_data
    if town_hall not in gd.town_hall_limits:
        raise ValueError(f"town_hall={town_hall} is not in cocdata")
    limits = gd.town_hall_limits[town_hall]
    ac_lim = limits.buildings["army_camp"]
    camp_hs = gd.buildings["army_camp"].get_level(ac_lim.max_level).housing_space or 0
    troop_cap = ac_lim.max_count * camp_hs
    sf_lim = limits.buildings.get("spell_factory")
    dsf_lim = limits.buildings.get("dark_spell_factory")
    spell_cap = (_SPELL_FACTORY_CAP.get(sf_lim.max_level, 0) if sf_lim else 0) + (
        1 if dsf_lim and dsf_lim.max_level >= 1 else 0
    )
    return troop_cap, spell_cap


@dataclass(frozen=True, slots=True)
class CookbookRecipe:
    """One in-game Army Cookbook recipe reference."""

    id: str
    title: str
    verified: bool

    def to_dict(self) -> dict[str, Any]:
        return {"id": self.id, "title": self.title, "verified": self.verified}


@dataclass(frozen=True, slots=True)
class ProfileResearchStatus:
    """Comparison of one meta research item against an ``AccountProfile``."""

    unit_id: str
    kind: str
    current_level: int | None
    max_level: int
    remaining_levels: int | None

    def to_dict(self) -> dict[str, Any]:
        return {
            "unit_id": self.unit_id,
            "kind": self.kind,
            "current_level": self.current_level,
            "max_level": self.max_level,
            "remaining_levels": self.remaining_levels,
        }


@dataclass(frozen=True, slots=True)
class MetaArmy:
    """Meta army configuration for one Town Hall level."""

    town_hall: int
    archetype: str
    cookbook: tuple[CookbookRecipe, ...]
    troops: dict[str, int]
    spells: dict[str, int]
    siege: tuple[str, ...]
    battle_heroes: tuple[str, ...]
    research: tuple[str, ...]
    hero_upgrade_order: tuple[str, ...]
    hero_equipment: dict[str, tuple[str, ...]]
    plan_hint: str
    troop_space: int
    troop_space_max: int
    spell_space: int
    spell_space_max: int

    def to_dict(self) -> dict[str, Any]:
        return {
            "town_hall": self.town_hall,
            "archetype": self.archetype,
            "cookbook": [r.to_dict() for r in self.cookbook],
            "units": {
                "troops": dict(self.troops),
                "spells": dict(self.spells),
                "siege": list(self.siege),
                "heroes": list(self.battle_heroes),
            },
            "housing_space": {
                "troops": self.troop_space,
                "troops_max": self.troop_space_max,
                "spells": self.spell_space,
                "spells_max": self.spell_space_max,
            },
            "research": list(self.research),
            "heroes": {
                "upgrade_order": list(self.hero_upgrade_order),
                "equipment": {h: list(eqs) for h, eqs in self.hero_equipment.items()},
            },
            "plan_hint": self.plan_hint,
        }


def _validate_and_build_entry(th: int, raw: Mapping[str, Any], gd: GameData) -> MetaArmy:
    limits = gd.town_hall_limits[th]
    troop_cap, spell_cap = th_capacities(th, gd)
    ws_lim = limits.buildings.get("workshop")
    max_ws = 0 if ws_lim is None else ws_lim.max_level
    bs_lim = limits.buildings.get("blacksmith")
    max_bs = 0 if bs_lim is None else bs_lim.max_level

    archetype = str(raw["archetype"]).strip()
    if not archetype:
        raise ValueError(f"th.{th}.archetype must be non-empty")

    recipes: list[CookbookRecipe] = []
    for r in raw["cookbook"]:
        title = str(r["title"])
        rid = str(r["id"]) if "id" in r else normalize_recipe_id(title)
        if not _RECIPE_ID_RE.match(rid):
            raise ValueError(f"th.{th}.cookbook has invalid id {rid!r}")
        recipes.append(CookbookRecipe(id=rid, title=title, verified=bool(r.get("verified", False))))

    units = raw["units"]
    troops = {str(k): int(v) for k, v in units["troops"].items()}
    spells = {str(k): int(v) for k, v in units["spells"].items()}
    siege = tuple(str(s) for s in units.get("siege", ()))
    battle_heroes = tuple(str(h) for h in units.get("heroes", ()))

    troop_space = 0
    for tid, cnt in troops.items():
        if tid not in gd.troops:
            raise ValueError(f"th.{th}.units.troops: unknown troop {tid!r}")
        if cnt < 1:
            raise ValueError(f"th.{th}.units.troops[{tid!r}] must be >= 1")
        tdef = gd.troops[tid]
        if (tdef.unlock_town_hall or 1) > th:
            raise ValueError(f"th.{th}.units.troops[{tid!r}] requires TH{tdef.unlock_town_hall}")
        troop_space += tdef.housing_space * cnt
    if troop_space != troop_cap:
        raise ValueError(f"th.{th}: troop space {troop_space} != TH{th} camp capacity {troop_cap}")

    spell_space = 0
    for sid, cnt in spells.items():
        if sid not in gd.spells:
            raise ValueError(f"th.{th}.units.spells: unknown spell {sid!r}")
        if cnt < 1:
            raise ValueError(f"th.{th}.units.spells[{sid!r}] must be >= 1")
        sdef = gd.spells[sid]
        if (sdef.unlock_town_hall or 1) > th:
            raise ValueError(f"th.{th}.units.spells[{sid!r}] requires TH{sdef.unlock_town_hall}")
        spell_space += sdef.housing_space * cnt
    if spell_space != spell_cap:
        raise ValueError(f"th.{th}: spell space {spell_space} != TH{th} spell capacity {spell_cap}")

    for smid in siege:
        if smid not in gd.siege_machines:
            raise ValueError(f"th.{th}.units.siege: unknown siege machine {smid!r}")
        if gd.siege_machines[smid].workshop_required > max_ws:
            raise ValueError(f"th.{th}.units.siege[{smid!r}] exceeds TH{th} Workshop L{max_ws}")

    research = tuple(str(u) for u in raw["research"])
    for uid in research:
        if uid in gd.troops:
            if (gd.troops[uid].unlock_town_hall or 1) > th:
                raise ValueError(f"th.{th}.research[{uid!r}] not unlocked at TH{th}")
        elif uid in gd.spells:
            if (gd.spells[uid].unlock_town_hall or 1) > th:
                raise ValueError(f"th.{th}.research[{uid!r}] not unlocked at TH{th}")
        elif uid in gd.siege_machines:
            if gd.siege_machines[uid].workshop_required > max_ws:
                raise ValueError(f"th.{th}.research[{uid!r}] exceeds TH{th} Workshop")
        else:
            raise ValueError(f"th.{th}.research: unknown cocdata unit {uid!r}")

    heroes_sec = raw["heroes"]
    upgrade_order = tuple(str(h) for h in heroes_sec["upgrade_order"])
    for hid in (*battle_heroes, *upgrade_order):
        hlim = limits.heroes.get(hid)
        if hid not in gd.heroes or hlim is None or hlim.max_count == 0:
            raise ValueError(f"th.{th}.heroes: {hid!r} not unlocked at TH{th}")

    equipment: dict[str, tuple[str, ...]] = {}
    for hid, eqs in heroes_sec["equipment"].items():
        if hid not in gd.heroes:
            raise ValueError(f"th.{th}.heroes.equipment: unknown hero {hid!r}")
        eq_tuple = tuple(str(e) for e in eqs)
        for eqid in eq_tuple:
            if eqid not in gd.hero_equipment:
                raise ValueError(f"th.{th}.heroes.equipment: unknown equipment {eqid!r}")
            eqdef = gd.hero_equipment[eqid]
            if eqdef.hero_id != hid:
                raise ValueError(f"th.{th}.heroes.equipment: {eqid!r} belongs to {eqdef.hero_id!r}")
            if eqdef.blacksmith_required > max_bs:
                raise ValueError(
                    f"th.{th}.heroes.equipment: {eqid!r} requires "
                    f"Blacksmith L{eqdef.blacksmith_required}"
                )
        equipment[hid] = eq_tuple

    return MetaArmy(
        town_hall=th,
        archetype=archetype,
        cookbook=tuple(recipes),
        troops=troops,
        spells=spells,
        siege=siege,
        battle_heroes=battle_heroes,
        research=research,
        hero_upgrade_order=upgrade_order,
        hero_equipment=equipment,
        plan_hint=str(raw["plan_hint"]).strip(),
        troop_space=troop_space,
        troop_space_max=troop_cap,
        spell_space=spell_space,
        spell_space_max=spell_cap,
    )


@lru_cache(maxsize=4)
def _load_default_catalog() -> dict[int, MetaArmy]:
    return load_meta_catalog(DEFAULT_META_TOML)


def load_meta_catalog(
    path: str | Path = DEFAULT_META_TOML,
    *,
    game_data: GameData | None = None,
) -> dict[int, MetaArmy]:
    """Load and validate all TH10-15 meta entries from ``meta.toml``."""
    gd = load_game_data() if game_data is None else game_data
    raw = tomllib.loads(Path(path).read_text(encoding="utf-8"))
    th_table = raw.get("th")
    if not isinstance(th_table, Mapping):
        raise ValueError("meta.toml missing [th] table")
    catalog: dict[int, MetaArmy] = {}
    for th_key, entry in sorted(th_table.items(), key=lambda kv: int(kv[0])):
        th = int(th_key)
        catalog[th] = _validate_and_build_entry(th, entry, gd)
    return catalog


def get_meta_army(town_hall: int, *, game_data: GameData | None = None) -> MetaArmy:
    """Return the validated ``MetaArmy`` for ``town_hall`` (TH10-15)."""
    catalog = (
        _load_default_catalog() if game_data is None else load_meta_catalog(game_data=game_data)
    )
    if town_hall not in catalog:
        avail = ", ".join(str(t) for t in sorted(catalog))
        raise ValueError(f"town_hall={town_hall!r} not in meta catalog (supported: {avail})")
    return catalog[town_hall]


def compare_meta_research(
    army: MetaArmy,
    profile: AccountProfile,
    *,
    game_data: GameData | None = None,
) -> tuple[tuple[ProfileResearchStatus, ...], bool]:
    """Compare ``army.research`` against ``profile``; returns ``(pending_items, has_lab_data)``."""
    gd = load_game_data() if game_data is None else game_data
    lab_lim = gd.town_hall_limits[army.town_hall].buildings.get("laboratory")
    max_lab = 0 if lab_lim is None else lab_lim.max_level
    has_lab = bool(profile.troops or profile.spells or profile.siege_machines)

    out: list[ProfileResearchStatus] = []
    for uid in army.research:
        if uid in gd.troops:
            kind, udef, cur_map = "troop", gd.troops[uid], profile.troops
        elif uid in gd.spells:
            kind, udef, cur_map = "spell", gd.spells[uid], profile.spells
        else:
            kind, udef, cur_map = "siege_machine", gd.siege_machines[uid], profile.siege_machines
        allowed = [lv.level for lv in udef.levels if lv.laboratory_required <= max_lab]
        u_max = max(allowed) if allowed else 1
        if not has_lab:
            out.append(ProfileResearchStatus(uid, kind, None, u_max, None))
            continue
        cur = cur_map.get(uid, 0)
        if cur < u_max:
            out.append(ProfileResearchStatus(uid, kind, cur, u_max, u_max - cur))
    return tuple(out), has_lab


def format_meta_toml(armies: Mapping[int, MetaArmy], *, town_hall: int | None = None) -> str:
    """Render valid TOML bot-config snippet ``[recipes]`` + ``[research]``."""
    if town_hall is not None:
        if town_hall not in armies:
            raise ValueError(f"town_hall={town_hall!r} not in meta catalog")
        selected = {town_hall: armies[town_hall]}
    else:
        selected = dict(sorted(armies.items()))

    lines: list[str] = ["[recipes]"]
    for th, army in selected.items():
        r_list = ", ".join(json.dumps(r.id) for r in army.cookbook)
        lines.append(f"th{th} = [{r_list}]")

    if len(selected) == 1:
        only = next(iter(selected.values()))
        p_list = ", ".join(json.dumps(u) for u in only.research)
        lines.extend(["", "[research]", f"priority = [{p_list}]"])
    else:
        lines.extend(["", "[research]"])
        for th, army in selected.items():
            p_list = ", ".join(json.dumps(u) for u in army.research)
            lines.append(f"th{th}_priority = [{p_list}]")
    return "\n".join(lines)


def format_meta_json(
    armies: Mapping[int, MetaArmy],
    *,
    profile_research: tuple[ProfileResearchStatus, ...] | None = None,
    has_lab_data: bool | None = None,
) -> str:
    """Serialize meta armies to JSON matching schema ``cocplan.meta/1``."""
    payload: dict[str, Any] = {
        "schema": META_SCHEMA_VERSION,
        "town_halls": {str(th): army.to_dict() for th, army in sorted(armies.items())},
    }
    if profile_research is not None:
        payload["profile_research"] = {
            "has_lab_data": bool(has_lab_data),
            "pending": [s.to_dict() for s in profile_research],
        }
    return json.dumps(payload, indent=2, ensure_ascii=False)


def format_meta_de(
    army: MetaArmy,
    *,
    profile_research: tuple[ProfileResearchStatus, ...] | None = None,
    has_lab_data: bool | None = None,
) -> str:
    """Render a German text summary for one ``MetaArmy`` (with optional profile lab check)."""
    lines: list[str] = [
        f"=== Meta-Armee Rathaus {army.town_hall} ({army.archetype}) ===",
        "Cookbook-Rezepte:",
    ]
    for rec in army.cookbook:
        tag = "verifiziert" if rec.verified else "unverifiziert (verified=false)"
        lines.append(f"  - {rec.id}  ({rec.title}) [{tag}]")

    troop_txt = ", ".join(f"{cnt}× {_safe_display(u)}" for u, cnt in army.troops.items())
    spell_txt = ", ".join(f"{cnt}× {_safe_display(u)}" for u, cnt in army.spells.items())
    siege_txt = (
        ", ".join(_safe_display(s) for s in army.siege) if army.siege else "keine eigene (CC)"
    )
    hero_txt = ", ".join(_safe_display(h) for h in army.battle_heroes)

    lines.extend(
        [
            f"Truppen ({army.troop_space}/{army.troop_space_max} Platz): {troop_txt}",
            f"Zauber ({army.spell_space}/{army.spell_space_max} Platz): {spell_txt}",
            f"Belagerung: {siege_txt}",
            f"Angriffs-Helden: {hero_txt}",
            f"Forschung (Priorität): {', '.join(army.research)}",
            f"Helden-Ausbau: {', '.join(_safe_display(h) for h in army.hero_upgrade_order)}",
            "Ausrüstung je Held:",
        ]
    )
    for hid, eqs in army.hero_equipment.items():
        eq_txt = ", ".join(_safe_display(e) for e in eqs)
        lines.append(f"  - {_safe_display(hid)}: {eq_txt}")
    lines.append(f"Angriffs-Hinweis: {army.plan_hint}")

    if profile_research is not None:
        lines.extend(["", "--- Offene Forschung laut Profil ---"])
        if not has_lab_data:
            lines.append(
                "  Hinweis: Das Profil enthält keine Labor-Level (z. B. reiner Menü-Scan; "
                "für Abgleich --base-profile angeben). TH-Ziele in Prioritätsreihenfolge:"
            )
            for st in profile_research:
                lines.append(
                    f"  - {st.unit_id}: unbekannt / TH{army.town_hall}-Max L{st.max_level}"
                )
        elif not profile_research:
            lines.append(f"  Alle Meta-Einheiten sind auf TH{army.town_hall}-Maximum.")
        else:
            for st in profile_research:
                lines.append(
                    f"  - {st.unit_id}: L{st.current_level} -> L{st.max_level} "
                    f"(+{st.remaining_levels})"
                )
    return "\n".join(lines)
