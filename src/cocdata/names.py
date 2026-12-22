"""Official English in-game display names and unambiguous lookup for cocdata.

Loads ``src/cocdata/data/names_en.json`` covering every Home Village and Builder Base
entity (buildings, traps, heroes, troops, super troops, spells, siege machines, pets,
and hero equipment), including alternate in-game spellings and uppercase character
width metrics for vision/OCR matching.
"""

import re
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

from cocdata._json_utils import read_json

DEFAULT_NAMES_EN_PATH = Path(__file__).resolve().parent / "data" / "names_en.json"

_DASH_RE = re.compile(r"[-–—]+")
_SPACE_RE = re.compile(r"\s+")
_APOSTROPHE_RE = re.compile(r"[’‘`]")


@dataclass(frozen=True, slots=True)
class NameEntry:
    """English display name metadata for one ``cocdata`` entity ID."""

    id: str
    display_name: str
    aliases: tuple[str, ...]
    villages: tuple[str, ...]
    category: str
    uppercase: str
    char_count: int
    letter_count: int
    uppercase_width_units: float
    sources: tuple[str, ...]


def normalize_english_name(name: str) -> str:
    """Normalise an English in-game name for exact, non-fuzzy lookup.

    Tolerates case, leading/trailing/repeated whitespace, hyphen/dash variants,
    and typographic apostrophes, without dropping words or performing substring
    matching.
    """
    if not isinstance(name, str):
        raise ValueError(f"name must be a str, got {type(name).__name__}")
    cleaned = _APOSTROPHE_RE.sub("'", name.strip()).casefold()
    cleaned = _DASH_RE.sub(" ", cleaned)
    return _SPACE_RE.sub(" ", cleaned).strip()


def _parse_entry(raw: object) -> NameEntry:
    if not isinstance(raw, dict):
        raise ValueError("names_en.json entity entry must be a JSON object")
    eid = raw.get("id")
    dname = raw.get("display_name")
    if not isinstance(eid, str) or not eid:
        raise ValueError(f"names_en.json entry.id must be a non-empty str, got {eid!r}")
    if not isinstance(dname, str) or not dname:
        raise ValueError(
            f"names_en.json entry[{eid!r}].display_name must be a non-empty str, got {dname!r}"
        )
    aliases_raw = raw.get("aliases", [])
    if not isinstance(aliases_raw, list) or not all(isinstance(a, str) and a for a in aliases_raw):
        raise ValueError(f"names_en.json entry[{eid!r}].aliases must be a list of non-empty str")
    villages_raw = raw.get("villages", [])
    if not isinstance(villages_raw, list) or not villages_raw:
        raise ValueError(f"names_en.json entry[{eid!r}].villages must be a non-empty list")
    category = raw.get("category")
    if not isinstance(category, str) or not category:
        raise ValueError(f"names_en.json entry[{eid!r}].category must be a non-empty str")
    uppercase = raw.get("uppercase")
    if uppercase != dname.upper():
        raise ValueError(f"names_en.json entry[{eid!r}].uppercase must equal display_name.upper()")
    char_count = raw.get("char_count")
    if type(char_count) is not int or char_count != len(dname):
        raise ValueError(f"names_en.json entry[{eid!r}].char_count mismatch")
    letter_count = raw.get("letter_count")
    if type(letter_count) is not int or letter_count != sum(1 for c in dname if c.isalpha()):
        raise ValueError(f"names_en.json entry[{eid!r}].letter_count mismatch")
    width = raw.get("uppercase_width_units")
    if type(width) not in (int, float) or float(width) <= 0.0:
        raise ValueError(f"names_en.json entry[{eid!r}].uppercase_width_units must be > 0")
    sources_raw = raw.get("sources", [])
    if not isinstance(sources_raw, list) or not all(isinstance(s, str) for s in sources_raw):
        raise ValueError(f"names_en.json entry[{eid!r}].sources must be a list of str")
    return NameEntry(
        id=eid,
        display_name=dname,
        aliases=tuple(aliases_raw),
        villages=tuple(villages_raw),
        category=category,
        uppercase=uppercase,
        char_count=char_count,
        letter_count=letter_count,
        uppercase_width_units=float(width),
        sources=tuple(sources_raw),
    )


def _build_tables(
    path: Path,
) -> tuple[dict[str, NameEntry], dict[str, str]]:
    if not path.is_file():
        raise FileNotFoundError(f"names_en.json not found at {path}")
    raw = read_json(path)
    entities_raw = raw.get("entities")
    if not isinstance(entities_raw, list) or not entities_raw:
        raise ValueError("names_en.json must contain a non-empty 'entities' list")

    by_id: dict[str, NameEntry] = {}
    by_norm: dict[str, str] = {}
    for item in entities_raw:
        entry = _parse_entry(item)
        if entry.id in by_id:
            raise ValueError(f"Duplicate entity id in names_en.json: {entry.id!r}")
        by_id[entry.id] = entry

        variants = (entry.display_name, *entry.aliases)
        for variant in variants:
            norm = normalize_english_name(variant)
            if not norm:
                raise ValueError(f"Empty normalized name for entity {entry.id!r}")
            existing = by_norm.get(norm)
            if existing is not None and existing != entry.id:
                raise ValueError(
                    f"Ambiguous English name {variant!r} (normalized {norm!r}) "
                    f"maps to both {existing!r} and {entry.id!r}"
                )
            by_norm[norm] = entry.id
    return by_id, by_norm


@lru_cache(maxsize=4)
def _cached_tables(path_str: str) -> tuple[dict[str, NameEntry], dict[str, str]]:
    return _build_tables(Path(path_str))


def load_names_en(path: Path | None = None) -> dict[str, NameEntry]:
    """Load and validate all English entity name entries keyed by ``entity_id``."""
    target = DEFAULT_NAMES_EN_PATH if path is None else path
    by_id, _ = _cached_tables(str(target.resolve()))
    return dict(by_id)


def name_entry(entity_id: str, *, path: Path | None = None) -> NameEntry:
    """Return the full ``NameEntry`` for ``entity_id`` or raise ``ValueError``."""
    if not isinstance(entity_id, str) or not entity_id:
        raise ValueError(f"entity_id must be a non-empty str, got {entity_id!r}")
    target = DEFAULT_NAMES_EN_PATH if path is None else path
    by_id, _ = _cached_tables(str(target.resolve()))
    entry = by_id.get(entity_id)
    if entry is None:
        raise ValueError(f"Unknown entity_id: {entity_id!r}")
    return entry


def display_name(entity_id: str, *, path: Path | None = None) -> str:
    """Return the official English in-game display name for ``entity_id``."""
    return name_entry(entity_id, path=path).display_name


def id_for_name(name: str, *, path: Path | None = None) -> str | None:
    """Resolve an English in-game name to its unique ``cocdata`` entity ID, or ``None``.

    Tolerates case, whitespace, and hyphens/dashes via ``normalize_english_name``
    but never performs substring or fuzzy matching.
    """
    if not isinstance(name, str):
        raise ValueError(f"name must be a str, got {type(name).__name__}")
    norm = normalize_english_name(name)
    if not norm:
        return None
    target = DEFAULT_NAMES_EN_PATH if path is None else path
    _, by_norm = _cached_tables(str(target.resolve()))
    return by_norm.get(norm)
