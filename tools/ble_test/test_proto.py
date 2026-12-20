"""Unit tests for framing + state schema (no BLE needed): .venv/bin/pytest -q test_proto.py"""
import json
import os
import random

import pytest

from audidsp_proto import (CHANNEL_IDS, Reassembler, chunk, default_state, encode_message,
                           payload_size, validate_state)

HERE = os.path.dirname(os.path.abspath(__file__))
VEC = json.load(open(os.path.join(HERE, "vectors.json"), encoding="utf-8"))
PI_COPY = os.path.join(HERE, "..", "..", "pi", "dsp", "PROTOKOL_VEKTORY.json")


@pytest.mark.parametrize("v", VEC["vectors"], ids=lambda v: v["name"])
def test_golden_vectors(v):
    data = v["message_json"].encode("utf-8")
    assert len(data) == v["length_bytes"]
    assert encode_message(json.loads(v["message_json"])) == data
    for mtu, pk in v["packets_hex"].items():
        pk = [bytes.fromhex(p) for p in pk]
        assert chunk(data, int(mtu)) == pk
        r = Reassembler()
        got = [r.feed(p) for p in pk]
        assert all(g is None for g in got[:-1])
        assert got[-1] == json.loads(v["message_json"])
        for i, p in enumerate(pk):
            assert len(p) <= int(mtu) - 3
            assert p[0] & 0x7F == i % 128
            assert bool(p[0] & 0x80) == (i == len(pk) - 1)


def test_pi_copy_identical():
    assert open(PI_COPY, encoding="utf-8").read() == open(os.path.join(HERE, "vectors.json"), encoding="utf-8").read()


def test_payload_size():
    assert payload_size(23) == 19
    with pytest.raises(ValueError):
        payload_size(4)


def test_exact_multiple_and_single_byte():
    data = b"x" * 38  # exactly 2 payloads at MTU 23
    pk = chunk(data, 23)
    assert [p[0] for p in pk] == [0x00, 0x81]
    assert chunk(b"{}", 23) == [b"\x80{}"]


def test_wraparound_index():
    data = encode_message({"a": "y" * 19 * 300})
    pk = chunk(data, 23)
    assert len(pk) > 256
    assert pk[128][0] == 0 and pk[129][0] == 1
    r = Reassembler()
    res = [r.feed(p) for p in pk]
    assert res[-1] == {"a": "y" * 19 * 300}


def test_resync_after_lost_packet():
    a = chunk(encode_message({"n": 1, "pad": "z" * 60}), 23)
    b = chunk(encode_message({"n": 2}), 23)
    r = Reassembler()
    for p in a[:1] + a[2:]:  # packet 1 lost
        assert r.feed(p) is None
    assert r.dropped == 1
    out = [r.feed(p) for p in b]
    assert out[-1] == {"n": 2}


def test_back_to_back_messages():
    r = Reassembler()
    msgs = [{"id": i, "cmd": "get_state", "x": "ř" * random.randint(0, 50)} for i in range(20)]
    got = []
    for m in msgs:
        for p in chunk(encode_message(m), 185):
            o = r.feed(p)
            if o is not None:
                got.append(o)
    assert got == msgs


def test_utf8_split_across_packets():
    m = {"name": "č" * 30}
    pk = chunk(encode_message(m), 23)
    assert any(not _valid_utf8(p[1:]) for p in pk)  # a char really is split
    r = Reassembler()
    assert [r.feed(p) for p in pk][-1] == m


def _valid_utf8(b):
    try:
        b.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def test_default_state_valid():
    s = default_state()
    assert validate_state(s) == []
    assert [c["id"] for c in s["channels"]] == CHANNEL_IDS


@pytest.mark.parametrize("mut,frag", [
    (lambda s: s["global"].__setitem__("volume_db", 3), "global.volume_db"),
    (lambda s: s["global"].__setitem__("mute", 0), "global.mute"),
    (lambda s: s["channels"][0].__setitem__("delay_ms", 25), "dash_l.delay_ms"),
    (lambda s: s["channels"][8]["lpf"].__setitem__("freq", 10), "sub_center.lpf.freq"),
    (lambda s: s["channels"][2]["peq"][2].__setitem__("q", 0.1), "peq.2.q"),
    (lambda s: s["channels"].reverse(), "order"),
    (lambda s: s["channels"].pop(), "list of 9"),
    (lambda s: s.__setitem__("active_preset", 5), "active_preset"),
    (lambda s: s.__setitem__("v", 2), "v:"),
])
def test_validate_catches(mut, frag):
    s = default_state()
    mut(s)
    errs = validate_state(s)
    assert errs and any(frag in e for e in errs), errs
