"""Event troops that a war does not allow: their grey card must not cost the attack."""

from dataclasses import replace

from test_war_attack import desk  # noqa: F401  (a fixture)
from war_attack_game import WarAttackGame

from cocbot.geometry import Region
from cocbot.troop_bar import CardState, SlotKind
from cocbot.war_files import TargetCode


def test_a_grey_event_card_never_keeps_the_army_at_home(desk):  # noqa: F811
    game = WarAttackGame()
    read_bar = game.battle.read_bar

    def with_event(frame):
        bar = read_bar(frame)
        if bar is None:
            return None
        first = bar.slots[0]
        card = replace(
            first,
            kind=SlotKind.TROOP,
            unit="cardboard_pekka",
            count=None,
            state=CardState.EMPTY,
            rect=Region(1010, first.rect.y, first.rect.w, first.rect.h),
        )
        return replace(bar, slots=(*bar.slots, card))

    game.battle.read_bar = with_event
    assert desk.attack(game) is TargetCode.ATTACKED
    assert game.battle.deployed
