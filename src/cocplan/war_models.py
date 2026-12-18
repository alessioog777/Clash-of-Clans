"""Data models and German table / JSON formatters for the Clan War planner."""

import json
from collections.abc import Mapping
from dataclasses import dataclass
from typing import Any, Literal

__all__ = [
    "ROLE_DE",
    "AttackAssignment",
    "AttackRole",
    "StarProbabilities",
    "WarEnemy",
    "WarMember",
    "WarPlan",
]

AttackRole = Literal["triple", "two_star", "th_snipe", "cleanup"]

ROLE_DE: dict[AttackRole, str] = {
    "triple": "Sicherer 3-Sterne-Angriff",
    "two_star": "Solider 2-Sterne-Angriff",
    "th_snipe": "Rathaus-Snipe (1 Stern)",
    "cleanup": "Aufräum-Angriff (Cleanup)",
}


@dataclass(frozen=True, slots=True)
class WarMember:
    """One clan member participating in a Clan War."""

    name: str
    town_hall: int
    hero_levels: Mapping[str, int] | float
    army_strength: float
    attacks: int = 2

    def __post_init__(self) -> None:
        if not isinstance(self.name, str) or not self.name.strip():
            raise ValueError(f"WarMember.name must be a non-empty str, got {self.name!r}")
        if type(self.town_hall) is not int or self.town_hall < 1:
            raise ValueError(f"WarMember.town_hall must be an int >= 1, got {self.town_hall!r}")
        if type(self.army_strength) not in (int, float) or not (
            0.0 <= float(self.army_strength) <= 100.0
        ):
            raise ValueError(
                f"WarMember.army_strength must be in [0, 100], got {self.army_strength!r}"
            )
        if type(self.attacks) is not int or self.attacks < 1:
            raise ValueError(f"WarMember.attacks must be an int >= 1, got {self.attacks!r}")
        if isinstance(self.hero_levels, (int, float)):
            if not (0.0 <= float(self.hero_levels) <= 1.0):
                raise ValueError(
                    f"WarMember.hero_levels float ratio must be in [0, 1], got {self.hero_levels!r}"
                )
        elif isinstance(self.hero_levels, Mapping):
            for hid, lvl in self.hero_levels.items():
                if not isinstance(hid, str) or type(lvl) is not int or lvl < 0:
                    raise ValueError(
                        f"WarMember.hero_levels[{hid!r}] must be an int >= 0, got {lvl!r}"
                    )
        else:
            raise ValueError(
                "WarMember.hero_levels must be a hero->level mapping or float in [0, 1]"
            )


@dataclass(frozen=True, slots=True)
class WarEnemy:
    """One enemy base on the Clan War map."""

    position: int
    town_hall: int
    layout_score: float | None = None
    name: str | None = None

    def __post_init__(self) -> None:
        if type(self.position) is not int or self.position < 1:
            raise ValueError(f"WarEnemy.position must be an int >= 1, got {self.position!r}")
        if type(self.town_hall) is not int or self.town_hall < 1:
            raise ValueError(f"WarEnemy.town_hall must be an int >= 1, got {self.town_hall!r}")
        if self.layout_score is not None and (
            type(self.layout_score) not in (int, float)
            or not (0.0 <= float(self.layout_score) <= 100.0)
        ):
            raise ValueError(
                f"WarEnemy.layout_score must be in [0, 100] or None, got {self.layout_score!r}"
            )


@dataclass(frozen=True, slots=True)
class StarProbabilities:
    """Discrete 0/1/2/3-star outcome probabilities for one attack."""

    p0: float
    p1: float
    p2: float
    p3: float
    expected_stars: float
    role: AttackRole

    def cdf(self) -> tuple[float, float, float, float]:
        """Return cumulative ``(P<=0, P<=1, P<=2, 1.0)``."""
        c0 = self.p0
        c1 = min(1.0, c0 + self.p1)
        c2 = min(1.0, c1 + self.p2)
        return (c0, c1, c2, 1.0)

    def to_dict(self) -> dict[str, Any]:
        return {
            "p0": round(self.p0, 4),
            "p1": round(self.p1, 4),
            "p2": round(self.p2, 4),
            "p3": round(self.p3, 4),
            "expected_stars": round(self.expected_stars, 4),
            "role": self.role,
        }


@dataclass(frozen=True, slots=True)
class AttackAssignment:
    """One assigned Clan War attack (first wave or cleanup wave)."""

    member_name: str
    attack_number: int
    enemy_position: int
    enemy_town_hall: int
    role: AttackRole
    star_probabilities: StarProbabilities
    expected_new_stars: float
    reason: str

    def to_dict(self) -> dict[str, Any]:
        return {
            "member_name": self.member_name,
            "attack_number": self.attack_number,
            "enemy_position": self.enemy_position,
            "enemy_town_hall": self.enemy_town_hall,
            "role": self.role,
            "expected_new_stars": round(self.expected_new_stars, 4),
            "star_probabilities": self.star_probabilities.to_dict(),
            "reason": self.reason,
        }


def _fmt_target(a: AttackAssignment) -> str:
    tag = {
        "triple": "3*-Ziel",
        "two_star": "2*-Ziel",
        "th_snipe": "TH-Snipe",
        "cleanup": "Cleanup",
    }[a.role]
    return f"#{a.enemy_position} TH{a.enemy_town_hall} ({tag}, +{a.expected_new_stars:.2f}*)"


@dataclass(frozen=True, slots=True)
class WarPlan:
    """Complete deterministic Clan War attack plan with German table and JSON export."""

    members: tuple[WarMember, ...]
    enemies: tuple[WarEnemy, ...]
    assignments: tuple[AttackAssignment, ...]
    expected_total_stars: float
    max_possible_stars: int
    per_enemy_expected_stars: dict[int, float]
    calibrated_with_simulator: bool = False
    calibration_offset: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "expected_total_stars": round(self.expected_total_stars, 2),
            "max_possible_stars": self.max_possible_stars,
            "calibrated_with_simulator": self.calibrated_with_simulator,
            "calibration_offset": round(self.calibration_offset, 4),
            "per_enemy_expected_stars": {
                str(pos): round(val, 4)
                for pos, val in sorted(self.per_enemy_expected_stars.items())
            },
            "assignments": [a.to_dict() for a in self.assignments],
        }

    def to_json(self) -> str:
        """Render the full war plan as formatted JSON."""
        return json.dumps(self.to_dict(), indent=2, ensure_ascii=False)

    def format_table_de(self) -> str:
        """Render a German table: Mitglied | TH | Ziel 1 | Ziel 2 | Erwartete Sterne."""
        by_member: dict[str, list[AttackAssignment]] = {m.name: [] for m in self.members}
        for a in self.assignments:
            by_member.setdefault(a.member_name, []).append(a)

        headers = ("Mitglied", "TH", "Ziel 1", "Ziel 2", "Erwartete Sterne")
        rows_txt: list[tuple[str, str, str, str, str]] = []
        for m in self.members:
            hits = sorted(by_member.get(m.name, ()), key=lambda a: a.attack_number)
            t1 = _fmt_target(hits[0]) if len(hits) >= 1 else "-"
            t2 = _fmt_target(hits[1]) if len(hits) >= 2 else "-"
            gain_sum = sum(h.expected_new_stars for h in hits)
            rows_txt.append((m.name, f"TH{m.town_hall}", t1, t2, f"{gain_sum:.2f}"))

        widths = [
            max(len(headers[i]), *(len(r[i]) for r in rows_txt)) if rows_txt else len(headers[i])
            for i in range(5)
        ]
        sep = "+-" + "-+-".join("-" * w for w in widths) + "-+"

        def _fmt_row(cols: tuple[str, ...]) -> str:
            return "| " + " | ".join(cols[i].ljust(widths[i]) for i in range(5)) + " |"

        lines = [
            f"Clankrieg-Plan ({len(self.members)}v{len(self.enemies)}): "
            f"Erwartete Gesamtsterne {self.expected_total_stars:.2f} / {self.max_possible_stars}",
            sep,
            _fmt_row(headers),
            sep,
            *(_fmt_row(r) for r in rows_txt),
            sep,
        ]
        return "\n".join(lines)
