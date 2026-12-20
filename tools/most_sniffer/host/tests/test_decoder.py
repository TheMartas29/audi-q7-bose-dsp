"""Synteticky kruh -> biphase -> prevzorkovani s jitterem -> dekoder musi vratit zpravy."""

import numpy as np
import pytest

import decode as D
import mostphy as P
import mostproto as M
import synth as S

MSGS = [
    # NetworkMaster se pta neexistujiciho zesilovace (0x0FFF = neinicializovany)
    dict(target=0x0FFF, source=0x0100, fblock=0x01, inst=0x00, fkt=0x000, op=0x1),
    # MMI nastavuje hlasitost na 0x22
    dict(target=0x0110, source=0x0100, fblock=0x22, inst=0x01, fkt=0x400, op=0x0, data=b"\x40"),
    # Connect sinku 1, kanaly 0..3
    dict(target=0x0110, source=0x0100, fblock=0x22, inst=0x01, fkt=0x111, op=0x2,
         data=bytes([1, 0, 0, 1, 2, 3])),
    # Status od jineho uzlu (odpoved), aby se dalo rozlisit dotazy bez odpovedi
    dict(target=0x0100, source=0x0101, fblock=0x01, inst=0x00, fkt=0x000, op=0xC, data=bytes([0x31, 0x01])),
    # vyrobce Audi 0xC00..0xEFF, plny payload 12 B
    dict(target=0x0110, source=0x0100, fblock=0x22, inst=0x01, fkt=0xC12, op=0x0, data=bytes(range(1, 13))),
]


def blocks():
    return [S.control_block(**m) for m in MSGS]


def pcm_noise(i):
    rng = np.random.default_rng(i)
    return rng.integers(0, 256, 60, dtype=np.uint8).tobytes()


def check(res, cfg=None):
    got = [m for m in res.messages if not m.empty]
    assert len(got) == len(MSGS), [m.describe() for m in got]
    for m, want in zip(got, MSGS):
        assert m.target == want["target"] and m.source == want["source"]
        assert (m.fblock, m.inst, m.fkt, m.op) == (want["fblock"], want["inst"], want["fkt"], want["op"])
        assert m.payload == want.get("data", b"")
    if cfg is not None:
        assert set(res.finfo.bd_hist) == {cfg.bd}


def run(cfg, sps=300e6, n_extra=6, **kw):
    n = cfg.first_block_frame + 16 * len(MSGS) + n_extra
    raw = S.make_capture(blocks(), cfg, n, sps=sps, **kw)
    return D.analyse_capture(raw, sps)


def test_clean_441():
    cfg = S.RingConfig(first_block_frame=3)
    r = run(cfg)
    assert r.clock.ring == "44.1 kHz"
    assert abs(r.clock.frame_rate_hz - 44100) < 5
    assert r.finfo.n_bad == 0 and r.finfo.slips == 0
    check(r, cfg)


@pytest.mark.parametrize("ppm,jitter,dcd", [(100, 0.06, 0.15), (-150, 0.08, -0.2), (40, 0.1, 0.0)])
def test_jitter_ppm_dcd(ppm, jitter, dcd):
    cfg = S.RingConfig(first_block_frame=7)
    r = run(cfg, ppm=ppm, jitter_ui=jitter, dcd_ui=dcd, pcm=pcm_noise)
    assert r.finfo.parity_pass > 0.99
    check(r, cfg)


def test_low_oversampling_div2():
    """div 2 = 150 Msps = 3,3 vzorku na UI: musi stale fungovat bez jitteru navic."""
    cfg = S.RingConfig(first_block_frame=1)
    r = run(cfg, sps=150e6, ppm=50, jitter_ui=0.03, pcm=pcm_noise)
    check(r, cfg)


@pytest.mark.parametrize("parity", list(P.PARITY_RULES))
def test_parity_autodetect(parity):
    cfg = S.RingConfig(parity_rule=parity, first_block_frame=2)
    r = run(cfg, pcm=pcm_noise, jitter_ui=0.05)
    assert r.finfo.parity_pass == 1.0
    # pravidla se lisi jen tam, kde se lisi bity 4..7 (BD): over, ze zvolene sedi na vsech ramcich
    assert all(P.parity_ok(f.bits, r.finfo.parity_rule) for f in r.frames if f.ok)
    check(r, cfg)


def test_lsb_first_bit_order():
    cfg = S.RingConfig(bit_order="lsb", bd=9, first_block_frame=4)
    r = run(cfg, pcm=pcm_noise, jitter_ui=0.05)
    assert r.finfo.bit_order == "lsb"
    check(r, cfg)


def test_spdif_like_preamble_two_violations():
    cfg = S.RingConfig(preamble="spdif", first_block_frame=5)
    r = run(cfg, pcm=pcm_noise, jitter_ui=0.05)
    assert r.finfo.block_method == "preambule bloku"
    check(r, cfg)


def test_block_without_distinct_preamble_uses_plausibility():
    cfg = S.RingConfig(preamble="same", first_block_frame=9)
    r = run(cfg, pcm=pcm_noise, jitter_ui=0.05)
    assert "vierohodnost" in r.finfo.block_method
    check(r, cfg)


def test_quiet_ring_ties_resolved_by_messages():
    """Same nuly v synchronni casti: parita nerozlisi posun, musi rozhodnout zpravy."""
    cfg = S.RingConfig(first_block_frame=1)   # ramec 0 je oriznuty (nahravka zacina uprostred)
    r = run(cfg)
    check(r, cfg)


def test_sync_audio_activity_and_wav(tmp_path):
    def pcm(i):
        v = int(8000 * np.sin(2 * np.pi * 1000 * i / 44100)) & 0xFFFF
        return bytes([v >> 8, v & 0xFF, v >> 8, v & 0xFF])
    cfg = S.RingConfig(first_block_frame=2)
    r = run(cfg, pcm=pcm, jitter_ui=0.05)
    check(r, cfg)
    assert r.sync_activity[1] > 0.5 and r.sync_activity[10] == 0.0
    n = D.write_wav([r], 0, tmp_path / "s.wav")
    assert n == r.finfo.n_frames


def test_no_light_reports_cleanly():
    raw = P.pack_samples(np.zeros(100000, np.uint8))
    r = D.analyse_capture(raw, 300e6)
    assert r.messages == [] and "hran" in r.clock.note


def test_highlights():
    msgs = [M.parse_block(b) for b in blocks()]
    h = M.highlights(msgs)
    assert len(h["amp"]) == 3                      # Volume, Connect, vendor
    assert [m.target for m in h["netblock_unanswered"]] == [0x0FFF]
    assert len(h["vendor"]) == 1
    assert any(m.fkt == 0x111 for m in h["allocate"])


def test_report_runs(capsys):
    cfg = S.RingConfig(first_block_frame=3)
    r = run(cfg, jitter_ui=0.05)
    D.report([r], ["12:00:00.000 EV t_us=1 status=0 light=1"], verbose=True)
    out = capsys.readouterr().out
    assert "AudioAmplifier 0x22" in out and "1x rozsviceno" in out
