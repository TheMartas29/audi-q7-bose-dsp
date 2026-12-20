"""Protokol Pico <-> Mac bez hardware: falesny proud bajtu."""

import json
import zlib

import numpy as np
import pytest

import decode as D
import record as R
import synth as S


def fake_link(stream: bytes):
    state = {"pos": 0, "sent": []}

    def rd(n, timeout):
        p = state["pos"]
        chunk = stream[p:p + min(n, 777)]   # po kouscich jako USB
        state["pos"] = p + len(chunk)
        return chunk

    return R.Link(rd, state["sent"].append), state


def pico_capture(data: bytes, seq=0, sps=300000000):
    hdr = (f"CAP BEGIN seq={seq} words={len(data) // 4} bytes={len(data)} sps={sps} clk_hz=300000000 div=1 "
           f"t_us=123 status_before=0 status_after=0 edges=99 trig=now order=lsb_first_le32\n").encode()
    tail = f"\nCAP END seq={seq} crc32={zlib.crc32(data) & 0xFFFFFFFF:08x}\n".encode()
    return hdr + data + tail


def test_read_capture_with_interleaved_events():
    data = bytes(range(256)) * 64 + b"\n\nCAP END fake\n"   # binarni data smi obsahovat cokoli
    data += bytes((-len(data)) % 4)
    stream = b"EV t_us=5 status=0 light=1\nHB t_us=6 status=0\n" + pico_capture(data)
    link, _ = fake_link(stream)
    lines = []
    hdr, got = link.read_capture(lines.append, timeout=2)
    assert got == data and hdr["crc_ok"] and int(hdr["sps"]) == 300000000
    assert lines[0].startswith("EV")


def test_crc_mismatch_raises():
    data = bytes(64)
    s = bytearray(pico_capture(data))
    s[s.index(b"CAP END") - 5] ^= 1  # poskodit posledni bajt dat
    link, _ = fake_link(bytes(s))
    with pytest.raises(R.ProtocolError):
        link.read_capture(lambda l: None, timeout=2)


def test_session_files_roundtrip_to_decoder(tmp_path):
    blocks = [S.control_block(0x0110, 0x0100, 0x22, 0x01, 0x400, 0x0, b"\x33")]
    cfg = S.RingConfig(first_block_frame=2)
    raw = S.make_capture(blocks, cfg, 2 + 16 + 4, sps=300e6, jitter_ui=0.05)
    link, _ = fake_link(pico_capture(raw))
    ses = R.Session(tmp_path)
    hdr, data = link.read_capture(ses.log, timeout=2)
    ses.save(hdr, data, "test")
    ses.log("EV t_us=1 status=0 light=1", echo=False)
    caps, events = D.load_session(ses.dir, None)
    assert len(caps) == 1 and caps[0][2] == 300e6
    r = D.analyse_capture(caps[0][1], caps[0][2])
    msgs = [m for m in r.messages if not m.empty]
    assert len(msgs) == 1 and msgs[0].fkt == 0x400 and msgs[0].payload == b"\x33"
    assert json.loads((ses.dir / "meta.jsonl").read_text())["label"] == "test"
