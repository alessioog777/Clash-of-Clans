"""``[gaps]`` in shadow mode: what is logged about a village, and that nothing else is."""

import logging
import threading
from dataclasses import replace

import enemy_frames as ef
import outline_frames as of
import pytest

from cocbot import enemy_gaps, opponent
from cocbot.config import _Section
from cocbot.enemy_buildings import FoundBuilding
from cocbot.enemy_gaps import gap_watch, rate_gaps
from cocbot.enemy_outline import read_outline
from cocbot.enemy_strength import Judgement, Strength
from cocbot.errors import ConfigError
from cocbot.gaps_config import EdgePointsConfig, GapsConfig, parse_edge_points, parse_gaps
from cocbot.loot import Loot
from cocbot.opponent import Choice
from cocbot.opponent_config import OpponentConfig

SHADOW = GapsConfig("shadow", 4.0, 2)
HOLE = {(20, 30), (21, 30)}


def found(kind, tx, ty):
    return FoundBuilding(kind, tx, ty, 1.0)


# Two in the middle for the spells; the third three tiles from the hole.
DEFENSES = (
    found("air_defense", 21.5, 21.5),
    found("air_defense", 24.5, 22.5),
    found("air_defense", 20.5, 33.5),
)


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


@pytest.fixture(scope="module")
def frame():
    return of.village(of.BASE - HOLE)


@pytest.fixture(scope="module")
def outline(frame):
    return read_outline(frame, ef.PLAIN)


def judged(enemy_map=ef.PLAIN, buildings=DEFENSES):
    return Judgement(Strength.GOOD, None, None, 0, True, enemy_map, buildings)


def rate(outline, buildings=DEFENSES, cfg=SHADOW):
    (gap,) = rate_gaps(outline, buildings, cfg)
    return gap


def test_a_gap_beside_an_air_defense_the_spells_leave_is_useful(outline):
    gap = rate(outline)
    assert gap.useful and gap.tile == (20, 30) and gap.size == 2
    # (20.5, 33.5) to the open ground at (20.5, 39.5): 6 tiles.
    assert gap.distance == pytest.approx(3.0) and gap.gain == pytest.approx(3.0)


@pytest.mark.parametrize(
    "buildings, cfg",
    [
        # Another defense is nearer.
        ((*DEFENSES, found("archer_tower", 20.5, 28.5)), SHADOW),
        # The spells take it: only two there are.
        (DEFENSES[1:], SHADOW),
        # Nearly as near from outside.
        ((*DEFENSES[:2], found("air_defense", 20.5, 34.0)), SHADOW),
        (DEFENSES, replace(SHADOW, max_distance=2.9)),
        (DEFENSES, replace(SHADOW, min_tiles=3)),
    ],
)
def test_other_gaps_are_not(outline, buildings, cfg):
    assert not rate(outline, buildings, cfg).useful


def test_a_storage_beside_it_is_no_defense(outline):
    assert rate(outline, (*DEFENSES, found("gold_storage", 20.5, 28.5))).useful


def test_without_an_air_defense_nothing_is_rated(outline):
    assert rate_gaps(outline, (), SHADOW) == []


def test_the_log_line(frame, logs):
    gap_watch(SHADOW, 30.0)(frame, judged())
    assert (
        "event=gap_seen mode=shadow holes=1 tiles=2 useful=1 best=20:30 size=2 "
        "air_defense_distance=3.0 gain=3.0 zapped=False nearest_defense=True took_ms="
    ) in logs.text


def test_a_village_that_cannot_be_read_says_why(frame, logs):
    watch = gap_watch(SHADOW, 30.0)
    watch(frame, judged(enemy_map=None))
    watch(of.village(()), judged())
    assert "gap_seen mode=shadow why=no_map" in logs.text
    assert "gap_seen mode=shadow why=no_outline" in logs.text


def test_off_watches_nothing():
    assert gap_watch(replace(SHADOW, mode="off")) is None


USE = OpponentConfig("use", good_first=8, rich_loot=0)
RICH = Loot(2_000_000, 2_000_000, 0)


def decision(watch, strength=Strength.GOOD, cfg=USE):
    judgement = replace(judged(), strength=strength)
    return Choice(cfg, 0, ef.grass, lambda _frame: judgement, watch)(RICH)


def test_only_an_accepted_village_is_looked_at():
    seen = []

    def watch(frame, judgement):
        seen.append(judgement.strength)

    assert decision(watch) is True and seen == [Strength.GOOD]
    assert decision(watch, Strength.BAD) is False and seen == [Strength.GOOD]
    # In shadow mode of [opponent] every village with the loot is attacked.
    assert decision(watch, Strength.BAD, replace(USE, mode="shadow")) is True
    assert seen == [Strength.GOOD, Strength.BAD]


def test_a_village_without_a_judgement_is_attacked_as_before():
    seen = []
    late = Choice(
        replace(USE, good_first=0), 0, ef.grass, lambda _f: None, lambda *a: seen.append(a)
    )
    assert late(RICH) is True and seen == []


def test_a_search_that_hangs_or_fails_leaves_the_decision_alone(monkeypatch, logs):
    release = threading.Event()
    monkeypatch.setattr(enemy_gaps, "read_outline", lambda *_: release.wait(30))
    assert decision(gap_watch(SHADOW, 0.05)) is True
    assert "gap_read status=too_late" in logs.text and "why=not_read" in logs.text
    release.set()

    def broken(*_):
        raise MemoryError("no")

    monkeypatch.setattr(enemy_gaps, "read_outline", broken)
    assert decision(gap_watch(SHADOW, 30.0)) is True
    assert "gap_read status=error" in logs.text

    def no_thread(_case):
        raise RuntimeError("can't start new thread")

    monkeypatch.setattr(enemy_gaps, "limited", lambda *_: no_thread)
    assert decision(gap_watch(SHADOW)) is True
    assert "error=RuntimeError" in logs.text


def test_the_search_for_an_opponent_uses_the_settings(window_config, monkeypatch, logs):
    seen, watch = [], object()
    monkeypatch.setattr(opponent, "enemy_judge", lambda: None)
    monkeypatch.setattr(opponent, "gap_watch", lambda cfg: seen.append(cfg) or watch)
    monkeypatch.setattr(opponent, "zoomed_out_view", lambda *_: None)
    config = replace(window_config, gaps=SHADOW)
    assert opponent.choice_for(config, None, None)(None)(RICH) is True
    assert seen == [] and "event=gaps_idle why=opponent_mode_is_off" in logs.text
    choice = opponent.choice_for(replace(config, opponent=USE), None, None)(None)
    assert seen == [SHADOW] and choice._gaps is watch


def section(name, cls, root, **values):
    return _Section(name, values, cls, root)


def test_the_shipped_settings_are_off(window_config):
    assert window_config.gaps == GapsConfig("off", 4, 2)
    assert window_config.edge_points == EdgePointsConfig("off")


def test_the_modes(tmp_path):
    def gaps(mode, **more):
        values = {"mode": mode, "max_distance": 4, "min_tiles": 2, **more}
        return parse_gaps(section("gaps", GapsConfig, tmp_path, **values))

    assert gaps("shadow") == SHADOW
    with pytest.raises(ConfigError, match='gaps.mode: "use" does not exist yet'):
        gaps("use")
    for bad in ({"mode": "on"}, {"max_distance": 0}, {"min_tiles": 0}):
        with pytest.raises(ConfigError, match=next(iter(bad))):
            gaps(**{"mode": "shadow", **bad})

    def edge(mode):
        values = {"mode": mode, "anchor": "off", "step_out": "off"}
        return parse_edge_points(section("edge_points", EdgePointsConfig, tmp_path, **values))

    for mode in ("off", "shadow", "use"):
        assert edge(mode).mode == mode
    with pytest.raises(ConfigError, match="edge_points.mode"):
        edge("on")
