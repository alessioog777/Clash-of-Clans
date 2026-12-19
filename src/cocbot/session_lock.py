"""Whether the Windows session is locked: the decision, apart from the Win32 queries.

While the session is locked (lock screen) the game window still returns frames through
``PrintWindow``, but the game ignores every posted tap. ``win32.Win32Api.lock_state``
asks Windows; this module decides what the answers mean, so every branch is testable.
"""

from dataclasses import dataclass

USER_DESKTOP = "Default"
# ``SessionFlags`` of ``WTSINFOEX_LEVEL1``.
WTS_SESSIONSTATE_LOCK = 0
WTS_SESSIONSTATE_UNLOCK = 1


@dataclass(frozen=True)
class LockState:
    """Whether the Windows session is locked, and what the answer rests on."""

    locked: bool
    detail: str


def lock_state_from(opened: bool, desktop: str | None, wts_flags: int | None) -> LockState:
    """Decide whether the session is locked from what the two queries returned.

    ``opened``: whether ``OpenInputDesktop`` returned a handle; ``desktop``: the name of
    that desktop (None when it could not be read); ``wts_flags``: ``SessionFlags`` of
    ``WTSSessionInfoEx`` (None when the query failed or gave neither lock state).

    The input desktop is the primary signal: it is the desktop that receives the user's
    input, ``Default`` while the user works and ``Winlogon`` on the lock screen (or the
    secure desktop of a UAC prompt), which a user process cannot even open. Posted input
    reaches the game only while it is ``Default``. The WTS flag is the second opinion,
    used only where the desktop gives no answer: it is a state flag of the session (and
    was inverted on Windows 7), not a statement about where input goes.

    No branch may hold the bot for good on a normal desktop: a desktop that can be
    opened is believed when it names itself, and when its name cannot be read only an
    explicit WTS lock flag counts as locked. A desktop that cannot be opened counts as
    locked unless WTS explicitly reports an unlocked session; on the unlocked desktop of
    an interactive process both queries do not fail together.
    """
    if opened and desktop is not None:
        if desktop.casefold() == USER_DESKTOP.casefold():
            return LockState(False, f"input desktop {desktop!r}")
        return LockState(True, f"input desktop is {desktop!r}, not {USER_DESKTOP!r}")
    names = {WTS_SESSIONSTATE_LOCK: "locked", WTS_SESSIONSTATE_UNLOCK: "unlocked"}
    session = names.get(wts_flags, "state unknown")
    if opened:
        detail = f"input desktop name unreadable; session {session}"
        return LockState(wts_flags == WTS_SESSIONSTATE_LOCK, detail)
    detail = f"input desktop cannot be opened; session {session}"
    return LockState(wts_flags != WTS_SESSIONSTATE_UNLOCK, detail)
