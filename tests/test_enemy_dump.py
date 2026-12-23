"""The picture of every attacked village before the first deployment (off by default)."""

import logging
from dataclasses import replace

import cv2
import frames
import pytest
from attack_rig import AttackSim, quick_classifier, shipped_attack_layout

from cocbot.attack import Attack, AttackStatus
from cocbot.config import parse_config
from cocbot.errors import ConfigError
from cocbot.zoom_dump import ENEMY_SUBDIR, village_dump_for


@pytest.fixture
def logs(caplog, monkeypatch):
    monkeypatch.setattr(logging.getLogger("cocbot"), "propagate", True)
    caplog.set_level(logging.DEBUG, logger="cocbot")
    return caplog


def attack(config, clock, village_dump, **sim_options):
    sim = AttackSim(clock, **sim_options)
    routine = Attack(
        config.scout,
        shipped_attack_layout(),
        frames.shipped_scout_layout(),
        quick_classifier(),
        sim,
        sleep=sim.sleep,
        clock=clock,
        read_bar=sim.read_bar,
        village_dump=village_dump,
    )
    return routine.run(0, lambda _loot: True), sim


def switched_on(config, tmp_path, most: int = 20):
    return replace(
        config,
        capture=replace(config.capture, dir=tmp_path),
        attack=replace(config.attack, save_enemy_villages=True, save_enemy_max=most),
    )


def test_the_picture_is_taken_once_zoomed_out_and_before_the_first_deployment(config, clock, logs):
    dumped: list[tuple[object, int]] = []

    def dump(frame) -> None:
        lines = [r.getMessage() for r in logs.records]
        assert any("event=attack_zoomed_out" in line for line in lines)
        assert not any("event=attack_commit" in line for line in lines)
        dumped.append((frame.shape, len(lines)))

    result, sim = attack(config, clock, dump)
    assert result.status is AttackStatus.DONE
    assert [shape for shape, _ in dumped] == [(750, 1200, 3)]
    assert sim.bad == []


def test_it_is_off_in_the_shipped_configuration(config):
    assert config.attack.save_enemy_villages is False
    assert village_dump_for(config) is None


def test_the_pictures_go_to_captures_enemy_untouched_and_are_capped(config, tmp_path, logs):
    dump = village_dump_for(switched_on(config, tmp_path, most=2))
    picture = frames.texture(1)
    for _ in range(3):
        dump(picture)
    files = sorted((tmp_path / ENEMY_SUBDIR).glob("*_enemy*.png"))
    assert len(files) == 2
    assert (cv2.imread(str(files[0])) == picture).all()


def test_a_folder_that_cannot_be_made_costs_a_warning_only(config, tmp_path, logs):
    (tmp_path / ENEMY_SUBDIR).write_text("a file where the folder should be")
    village_dump_for(switched_on(config, tmp_path))(frames.texture(1))
    assert any("attack_village_frame_failed" in r.getMessage() for r in logs.records)


@pytest.mark.parametrize(
    "key, value",
    [("save_enemy_villages", 1), ("save_enemy_max", 0), ("save_enemy_max", 201)],
)
def test_wrong_settings_are_refused(default_data, key, value):
    default_data["attack"][key] = value
    with pytest.raises(ConfigError, match=f"attack.{key}"):
        parse_config(default_data, frames.REPO_ROOT)
