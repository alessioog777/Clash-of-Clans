"""The order of an attack in words, only with what the player really has.

A step of ``config/war_plan.toml`` is a sentence or a list of them. A sentence may begin with a
condition: ``grand_warden:`` is only said when he comes along, ``!siege:`` only without a siege
machine, ``archer_queen+!barbarian_king:`` needs both to be true. ``others`` are the heroes that
no other sentence names, ``{others}`` their names. ``check_steps`` refuses a file in which a
sentence names a hero, a siege machine or a filler troop without that condition. Pure.
"""

import re
from collections.abc import Collection, Iterable, Sequence
from dataclasses import dataclass

NAMES = {"pekka": "P.E.K.K.A"}
SIEGE, OTHERS = "siege", "others"
SIEGE_WORDS = "siege machine"
_CONDITION = re.compile(r"(!?[a-z_]+(?:\+!?[a-z_]+)*): ")


def unit_name(name: str) -> str:
    return NAMES.get(name) or " ".join(word.capitalize() for word in name.split("_"))


@dataclass(frozen=True)
class Sentence:
    text: str
    given: tuple[str, ...] = ()  # all of these must come along
    missing: tuple[str, ...] = ()  # and none of these

    def holds(self, have: Collection[str]) -> bool:
        return all(n in have for n in self.given) and not any(n in have for n in self.missing)


Step = tuple[Sentence, ...]


def _sentence(text: str) -> Sentence:
    found = _CONDITION.match(text)
    if found is None:
        return Sentence(text)
    words = found[1].split("+")
    return Sentence(
        text[found.end() :],
        tuple(word for word in words if word[0] != "!"),
        tuple(word[1:] for word in words if word[0] == "!"),
    )


def parse_steps(steps: Iterable[str | Sequence[str]]) -> tuple[Step, ...]:
    return tuple(tuple(map(_sentence, [step] if isinstance(step, str) else step)) for step in steps)


def named(text: str, names: Iterable[str]) -> set[str]:
    """Which of ``names`` the text speaks of; "Archer Queen" is no Archer."""
    found = set()
    for name in sorted(names, key=lambda n: -len(unit_name(n))):
        word = SIEGE_WORDS if name == SIEGE else unit_name(name)
        if word in text:
            found.add(name)
            text = text.replace(word, "")
    return found


def check_steps(
    steps: tuple[Step, ...], always: Collection[str], maybe: Collection[str], units: Iterable[str]
) -> None:
    """``ValueError`` unless every unit named is in the army for certain or is a condition."""
    known = {*units, *always, *maybe, SIEGE}
    for sentence in (sentence for step in steps for sentence in step):
        for name in (*sentence.given, *sentence.missing):
            if name not in {*maybe, SIEGE, OTHERS}:
                raise ValueError(f"unknown condition {name!r} in {sentence.text!r}")
        if ("{others}" in sentence.text) != (OTHERS in sentence.given):
            raise ValueError(f"{{others}} and its condition belong together: {sentence.text!r}")
        for name in named(sentence.text, known):
            if name not in always and name not in sentence.given:
                raise ValueError(f"{sentence.text!r} names {name} without asking for it")


def _joined(names: Sequence[str]) -> str:
    words = [f"the {unit_name(name)}" for name in names]
    return words[0] if len(words) == 1 else f"{', '.join(words[:-1])} and {words[-1]}"


def tell(
    steps: tuple[Step, ...], units: Iterable[str], heroes: Sequence[str], siege: bool
) -> tuple[str, ...]:
    """The steps for one player. A step of which nothing is left is dropped."""
    have = {*units, *heroes, *([SIEGE] if siege else [])}
    plain = [s for step in steps for s in step if OTHERS not in (*s.given, *s.missing)]
    spoken = named(" ".join(s.text for s in plain if s.holds(have)), have)
    others = [name for name in heroes if name not in spoken]
    if others:
        have.add(OTHERS)
    told = (" ".join(s.text for s in step if s.holds(have)) for step in steps)
    names = _joined(others) if others else ""
    return tuple(text.replace("{others}", names) for text in told if text)
