"""Which stop in ``cocbot run --upgrade`` ends the wall path and the builder menu alike.

The wall path (``upgrade_run.Upgrader.stopped``) and the menu
(``upgrade_menu_run.MenuScheduler.stopped``) stop apart: a stuck wall call does not
switch off menu purchases, nor a stopped menu the walls (live 19.12.: a wall call that
met the "Anyone there?" dialog stopped both for the run). Each path's own start check
refuses a screen it does not know, so the other one stays safe.

Shared (``danger``, checked by the common gates) is only a refused input of the routine
itself, an ``UpgradeError``: a budget used up or a point in a forbidden area means a
plan or a layout is wrong, whichever path met it. So is a screen other than the village
after the menu sent input: a purchase may have left a placement open.
"""

from cocbot.errors import UpgradeError


def shared_danger(exc: BaseException) -> str | None:
    """Why ``exc`` stops both paths; None when it stops only the path that raised it."""
    if isinstance(exc, UpgradeError):
        return f"an input was refused: {' '.join(str(exc).split())}"
    return None
