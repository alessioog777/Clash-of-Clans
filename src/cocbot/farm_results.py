"""What the result of an attack means for the farm (``farm.Farm``)."""

from cocbot.attack import AttackResult, AttackStatus
from cocbot.scout_tap import no_effect
from cocbot.state import Screen


def connection_lost(result: AttackResult) -> bool:
    """Whether ``result`` ended by the "Connection lost" window: no fault of farming. It is
    still shown, or the way home has answered it (25.12.: it came with the first troop, the
    game was home again, and farming stopped for the whole run). Nor is the result of an
    attack on the own village that came before the battle."""
    if result.status is not AttackStatus.ABORTED:
        return False
    if result.left_on is Screen.ATTACKED:
        # Also when the game loaded again in a battle, after a lost connection.
        return not result.home and (result.reconnected or no_battle(result))
    return result.reconnected if result.home else result.left_on is Screen.CONNECTION_LOST


def no_battle(result: AttackResult) -> bool:
    """Whether ``result`` was only a search: no village accepted, or it ended (given up,
    connection lost) before the attack was committed to one."""
    if result.status is AttackStatus.NO_TARGET:
        return True
    return (
        result.status is AttackStatus.ABORTED
        and not result.committed
        and not result.report.deployed
    )


def ignored(result: AttackResult) -> bool:
    """Whether the village stayed on screen although the attack button was tapped."""
    return free_abort(result) and result.reason == no_effect("attack")


def free_abort(result: AttackResult) -> bool:
    """Whether ``result`` is an attack given up before anything was deployed, and the
    game is home again."""
    return (
        result.status is AttackStatus.ABORTED
        and result.home
        and not result.committed
        and not result.report.deployed
    )


def no_opponent(result: AttackResult) -> bool:
    """Whether the search was given up because it found nobody. Nothing is lost, also when
    the clouds did not go away: no attack starts anywhere but in the village."""
    return no_battle(result) and result.scout is not None and result.scout.no_enemy
