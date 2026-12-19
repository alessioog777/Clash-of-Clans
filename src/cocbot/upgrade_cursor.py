"""Which wall point ``cocbot upgrade`` taps next, kept for a whole run."""

from dataclasses import dataclass, field

# A point whose wall tap selected nothing this often in a run is dead for the run.
MISSES_DEAD = 2
# A point whose selected wall showed no button of any configured resource this often in
# a run is dead for the run (a wall at its maximum level; once may be a bar not read).
NO_BUTTON_DEAD = 2


@dataclass
class WallCursor:
    """Which wall point comes next. One instance lives for a whole run."""

    names: tuple[str, ...]
    last: str | None = None
    # Points that showed no button of any configured resource (NO_BUTTON_DEAD times),
    # or a wall at the last level its town hall allows: skipped for the rest of the run.
    dead: set[str] = field(default_factory=set)
    # Wall taps that selected nothing at all, per point (live 17.12.: w5 once).
    misses: dict[str, int] = field(default_factory=dict)
    # Selected walls that showed no button of any configured resource, per point.
    no_buttons: dict[str, int] = field(default_factory=dict)

    def order(self) -> list[str]:
        start = self.names.index(self.last) + 1 if self.last in self.names else 0
        rotated = self.names[start:] + self.names[:start]
        return [name for name in rotated if name not in self.dead]

    def miss(self, name: str) -> bool:
        """Counts a tap on ``name`` that selected nothing; True once the point is dead."""
        self.misses[name] = self.misses.get(name, 0) + 1
        if self.misses[name] >= MISSES_DEAD:
            self.dead.add(name)
        return name in self.dead

    def no_button(self, name: str) -> bool:
        """Counts a bar of ``name`` without a button; True once the point is dead."""
        self.no_buttons[name] = self.no_buttons.get(name, 0) + 1
        if self.no_buttons[name] >= NO_BUTTON_DEAD:
            self.dead.add(name)
        return name in self.dead
