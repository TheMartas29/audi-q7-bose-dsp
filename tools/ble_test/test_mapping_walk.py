"""mapping_walk: výpočet opravy mapování a pořadí setů proti skutečnému dsp_core.set_output."""
import itertools
import os
import random
import sys

import pytest

import mapping_walk as mw

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "..", "pi", "dsp"))
import dsp_core as core  # noqa: E402

CAR = {"dash_l": "SL", "dash_r": "SR", "front_door_l": "FL", "front_door_r": "FR",
       "rear_door_l": "FC", "rear_door_r": "LFE", "pillar_l": "RL", "pillar_r": "RR"}


def pi_apply(current, sets):
    store = {"mapping": dict(current)}
    for chid, pos in sets:
        core.set_output(store, chid, pos)
    return store["mapping"]


def test_swap_zones_pairs_amps():
    t = mw.swap_zones_target(CAR)
    assert t == {"dash_l": "FC", "dash_r": "LFE", "front_door_l": "RL", "front_door_r": "RR",
                 "rear_door_l": "SL", "rear_door_r": "SR", "pillar_l": "FL", "pillar_r": "FR"}
    assert pi_apply(CAR, mw.plan_sets(CAR, t)) == t
    assert mw.swap_zones_target(t) == CAR          # same command again = undo


def test_fix_from_heard_front_rear_swapped():
    # tón palubky L hrál ze zadních dveří L atd. (zesilovače prohozené)
    heard = {"dash_l": "rear_door_l", "dash_r": "rear_door_r", "rear_door_l": "dash_l",
             "rear_door_r": "dash_r", "front_door_l": "pillar_l", "front_door_r": "pillar_r",
             "pillar_l": "front_door_l", "pillar_r": "front_door_r"}
    t = mw.fix_from_heard(CAR, heard)
    assert t == mw.swap_zones_target(CAR)
    assert pi_apply(CAR, mw.plan_sets(CAR, t)) == t


def test_fix_all_correct_is_noop():
    assert mw.plan_sets(CAR, mw.fix_from_heard(CAR, {c: c for c in mw.IDS})) == []


def test_fix_rejects_non_permutation():
    heard = {c: "dash_l" for c in mw.IDS}
    with pytest.raises(ValueError):
        mw.fix_from_heard(CAR, heard)


def test_plan_sets_any_permutation():
    rnd = random.Random(7)
    positions = list(CAR.values())
    for _ in range(200):
        a, b = positions[:], positions[:]
        rnd.shuffle(a)
        rnd.shuffle(b)
        cur, tgt = dict(zip(mw.IDS, a)), dict(zip(mw.IDS, b))
        assert pi_apply(cur, mw.plan_sets(cur, tgt)) == tgt


def test_ids_match_pi():
    assert mw.IDS == core.MAIN_IDS
    assert set(itertools.chain(*mw.ZONE_PAIRS)) == set(core.MAIN_IDS)
    for a, b in mw.ZONE_PAIRS:
        assert core.CH_INFO[a]["zone"] == "front" and core.CH_INFO[b]["zone"] == "rear"
        assert core.CH_INFO[a]["side"] == core.CH_INFO[b]["side"]
