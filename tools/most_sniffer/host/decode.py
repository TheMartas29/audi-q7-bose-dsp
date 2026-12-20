#!/usr/bin/env python3
"""decode.py - dekoder nahravek MOST25 z Pico 2.

    python3 decode.py recordings/2026-12-20_1830/          cela relace (vsechny bursty + udalosti)
    python3 decode.py cap_0003.bin --sps 300000000         jeden soubor
    python3 decode.py SESSION --pre-offset 2 --bit-order msb --block-offset 5   rucni volby
    python3 decode.py SESSION --wav 0                      ulozit synchronni bajty 1..4 jako WAV (16b BE stereo)

Vystup: hodiny kruhu (44,1/48 kHz), kvalita, zvolene volby + skore kandidatu,
log ridicich zprav, souhrn (0x22, dotazy na chybejici uzly, svetlo).
"""

from __future__ import annotations

import argparse
import json
import sys
import wave
from collections import Counter
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Optional

import numpy as np

import mostphy as P
import mostproto as M


@dataclass
class CaptureResult:
    name: str
    sps: float
    clock: P.ClockInfo
    finfo: P.FrameInfo
    frames: List[P.Frame]
    messages: List[M.Message]
    sync_activity: Dict[int, float] = field(default_factory=dict)
    n_samples: int = 0
    n_edges: int = 0


def analyse_capture(raw: bytes, sps: float, name: str = "cap", pre_offset: Optional[int] = None,
                    bit_order: Optional[str] = None, parity_rule: Optional[str] = None,
                    block_offset: Optional[int] = None) -> CaptureResult:
    s = P.unpack_samples(raw)
    edges, lvl0 = P.find_edges(s)
    uidx, clk = P.recover_clock(edges, lvl0, sps)
    frames, finfo = P.extract_frames(uidx, pre_offset, bit_order, parity_rule) if len(uidx) else ([], P.FrameInfo())
    if frames:
        P.assign_blocks(frames, finfo, block_offset, M.plausibility)
        frames, finfo = _break_ties(uidx, frames, finfo, block_offset)
    msgs = [M.parse_block(b, t) for t, b in P.control_blocks(frames)]
    res = CaptureResult(name, sps, clk, finfo, frames, msgs, n_samples=len(s), n_edges=len(edges))
    good = [f for f in frames if f.ok]
    if good:
        arr = np.frombuffer(b"".join(f.data[1:61] for f in good), np.uint8).reshape(-1, 60)
        res.sync_activity = {i + 1: float((arr[:, i] != 0).mean()) for i in range(60)}
    return res


def _msg_score(frames: List[P.Frame]) -> float:
    blocks = [b for _, b in P.control_blocks(frames) if any(b[4:26])]
    return float(np.mean([M.plausibility(b) for b in blocks])) if blocks else 0.0


def _break_ties(uidx, frames, finfo, block_offset):
    """Pri tichem kruhu (same nuly) da parita stejne skore vic posunum/poradim bitu.
    Rozhodne vierohodnost ridicich zprav; kdyz ani ta ne, nahlasi nejednoznacnost."""
    sc = lambda c: c[3] + 0.25 * c[4]
    valid = [c for c in finfo.candidates if c[1] != "-"]
    if not valid:
        return frames, finfo
    top = max(sc(c) for c in valid)
    ties: Dict[tuple, tuple] = {}
    for c in valid:
        if top - sc(c) < 0.005:
            ties.setdefault((c[0], c[1]), c)
    if len(ties) <= 1:
        return frames, finfo
    scored = []
    for (off, order), c in ties.items():
        fr, fi = P.extract_frames(uidx, off, order, c[2])
        P.assign_blocks(fr, fi, block_offset, M.plausibility)
        fi.candidates = finfo.candidates
        scored.append((_msg_score(fr), off == finfo.pre_offset and order == finfo.bit_order, fr, fi))
    scored.sort(key=lambda x: (-x[0], not x[1]))
    best = scored[0]
    fi = best[3]
    if len(scored) > 1 and abs(scored[0][0] - scored[1][0]) < 1e-6:
        fi.note = (fi.note + "; " if fi.note else "") + (
            f"NEJEDNOZNACNE: {len(ties)} kombinaci posun/poradi bitu ma stejnou paritu i vierohodnost "
            "(tichy kruh?). Zprav je malo, overit rucne --pre-offset/--bit-order.")
    else:
        fi.note = (fi.note + "; " if fi.note else "") + (
            f"parita nerozhodla mezi {len(ties)} kombinacemi, rozhodla vierohodnost zprav "
            f"({best[0]:.2f} vs {scored[1][0]:.2f})")
    return best[2], fi


# ----------------------------------------------------------------- vstup
def load_session(path: Path, sps_arg: Optional[float]):
    """Vrati seznam (jmeno, bajty, sps, meta) a seznam textovych udalosti."""
    caps, events = [], []
    if path.is_dir():
        meta_file = path / "meta.jsonl"
        metas = [json.loads(l) for l in meta_file.read_text().splitlines() if l.strip()] if meta_file.exists() else []
        if metas:
            for m in metas:
                f = path / m["file"]
                if f.exists():
                    caps.append((m["file"], f.read_bytes(), float(sps_arg or m.get("sps", 0)), m))
        else:
            for f in sorted(path.glob("cap_*.bin")):
                caps.append((f.name, f.read_bytes(), float(sps_arg or 0), {}))
        ev = path / "events.log"
        if ev.exists():
            events = ev.read_text(errors="replace").splitlines()
    else:
        meta = {}
        side = path.with_suffix(".json")
        if side.exists():
            meta = json.loads(side.read_text())
        caps.append((path.name, path.read_bytes(), float(sps_arg or meta.get("sps", 0)), meta))
    return caps, events


# ----------------------------------------------------------------- vypis
def fmt_clock(c: P.ClockInfo) -> str:
    hist = " ".join(f"{k}UI:{v}" for k, v in sorted(c.run_hist.items()))
    return (f"  hodiny: UI={c.ui_samples:.3f} vz., ramcova frekvence={c.frame_rate_hz:.1f} Hz ({c.ring}), "
            f"legalni behy={c.legal_fraction:.1%}\n"
            f"          rezidua PLL rms={c.resid_rms_ui:.3f} UI max={c.resid_max_ui:.3f} UI, "
            f"nesymetrie stridy={c.dcd_ui:+.3f} UI\n"
            f"          behy: {hist}" + (f"\n  POZOR: {c.note}" if c.note else ""))


def fmt_frames(fi: P.FrameInfo) -> str:
    bd = ", ".join(f"{k}:{v}" for k, v in sorted(fi.bd_hist.items()))
    pats = ", ".join(f"{k}:{v}" for k, v in sorted(fi.pre_patterns.items(), key=lambda kv: -kv[1])[:4])
    lines = [f"  ramce: {fi.n_frames} (s chybou kodu {fi.n_bad}), preambuli {fi.n_preambles}, skluzu {fi.slips}, "
             f"parita hranic bunek={fi.boundary_parity}",
             f"  volby: pre_offset={fi.pre_offset} bit_order={fi.bit_order} parita={fi.parity_rule} "
             f"({fi.parity_pass:.1%} ramcu sedi)",
             f"  Boundary Descriptor: {bd}  (synchronni oblast = BD*4 B)",
             f"  vzory preambule (x = hrana, 9 UI): {pats}",
             f"  bloky: {fi.block_method}" + (f" vzor {fi.block_pattern}" if fi.block_pattern else "")]
    if fi.block_scores:
        lines.append("    skore posunu bloku: " + " ".join(f"{o}:{s:.2f}" for o, s in fi.block_scores[:5]))
    if fi.note:
        lines.append(f"  POZOR: {fi.note}")
    return "\n".join(lines)


def fmt_candidates(fi: P.FrameInfo) -> str:
    rows = sorted(fi.candidates, key=lambda c: -(c[3] + 0.25 * c[4]))[:8]
    return "\n".join(f"    off={o} order={b} parita={r}: parita {pp:.1%}, BD stabilni {bd:.1%}, ramcu {n}"
                     for o, b, r, pp, bd, n in rows)


def report(results: List[CaptureResult], events: List[str], verbose: bool, out=None) -> None:
    out = out or sys.stdout
    w = lambda s="": print(s, file=out)
    all_msgs: List[M.Message] = []
    for r in results:
        w(f"== {r.name}: {r.n_samples} vzorku @ {r.sps / 1e6:.1f} Msps, hran {r.n_edges}")
        w(fmt_clock(r.clock))
        if r.finfo.n_frames or r.finfo.note:
            w(fmt_frames(r.finfo))
        if verbose and r.finfo.candidates:
            w("  kandidati (nejlepsi nahore):")
            w(fmt_candidates(r.finfo))
        real = [m for m in r.messages if not m.empty]
        w(f"  ridici bloky: {len(r.messages)}, z toho neprazdnych {len(real)}")
        for m, n in M.collapse(real):
            w(f"    {m.describe()}" + (f"  x{n}" if n > 1 else ""))
        act = {k: v for k, v in r.sync_activity.items() if v > 0.05}
        if act:
            w("  synchronni data nenulova v bajtech: " + " ".join(f"{k}:{v:.0%}" for k, v in sorted(act.items())))
        elif r.sync_activity:
            w("  synchronni data: vsude nuly (zadny zvuk na kruhu)")
        all_msgs += real

    w()
    w("==== SOUHRN")
    light = [e for e in events if " EV " in f" {e} " or e.split(" ", 1)[-1].startswith("EV ")]
    if events:
        on = sum(1 for e in light if "light=1" in e)
        off = sum(1 for e in light if "light=0" in e)
        w(f"svetlo (STATUS): {on}x rozsviceno, {off}x zhasnuto")
        for e in light[:40]:
            w(f"  {e}")
        marks = [e for e in events if "MARK" in e]
        for e in marks:
            w(f"  {e}")
    rates = [r.clock.frame_rate_hz for r in results if r.clock.frame_rate_hz]
    if rates:
        w(f"ramcova frekvence: {np.median(rates):.1f} Hz (median z {len(rates)} burstu)")
    rules = Counter(r.finfo.parity_rule for r in results if r.finfo.n_frames)
    if rules:
        w(f"zvolena parita: {dict(rules)}; poradi bitu: "
          f"{dict(Counter(r.finfo.bit_order for r in results if r.finfo.n_frames))}")
    w(f"neprazdnych zprav celkem: {len(all_msgs)}, unikatnich {len({m.key for m in all_msgs})}")
    if all_msgs:
        srcs = Counter(m.source for m in all_msgs)
        w("odesilatele: " + ", ".join(f"{a:04X}:{n}" for a, n in srcs.most_common()))
        fbs = Counter(m.fblock for m in all_msgs)
        w("FBlocky: " + ", ".join(f"{a:02X} {M.FBLOCKS.get(a, '?')}:{n}" for a, n in fbs.most_common()))
    h = M.highlights(all_msgs)
    titles = {"amp": "!!! AudioAmplifier 0x22 (zesilovac)", "netblock_unanswered":
              "!!! NetBlock dotazy bez odpovedi (chybejici uzel?)", "allocate": "alokace / Connect",
              "config": "NetworkMaster Configuration", "shutdown": "ShutDown", "vendor": "FktID 0xC00-0xEFF (vyrobce)"}
    for k, t in titles.items():
        lst = h[k]
        w(f"{t}: {len(lst)}")
        for m, n in M.collapse(lst)[:30]:
            w(f"    {m.describe()}" + (f"  x{n}" if n > 1 else ""))
    if not any(r.finfo.n_frames for r in results):
        w("ZADNE RAMCE: zkontrolovat svetlo (STATUS), zapojeni GP2, takt (info), napajeni FOT.")


def write_wav(results: List[CaptureResult], offset: int, path: Path) -> int:
    """Bajty offset..offset+3 synchronni oblasti jako 16b stereo big-endian -> WAV."""
    pcm = bytearray()
    for r in results:
        for f in r.frames:
            if f.ok:
                b = f.data[1 + offset:1 + offset + 4]
                pcm += bytes([b[1], b[0], b[3], b[2]])  # BE -> LE
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(2)
        wf.setsampwidth(2)
        rate = int(round(np.median([r.clock.frame_rate_hz for r in results if r.clock.frame_rate_hz] or [44100])))
        wf.setframerate(rate)
        wf.writeframes(bytes(pcm))
    return len(pcm) // 4


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("path", type=Path, help="adresar relace z record.py nebo jeden .bin")
    ap.add_argument("--sps", type=float, help="vzorkovaci frekvence (jinak z meta.jsonl)")
    ap.add_argument("--pre-offset", type=int, choices=[0, 2, 4, 6], help="zacatek ramce pred 1. porusenim (UI)")
    ap.add_argument("--bit-order", choices=["msb", "lsb"])
    ap.add_argument("--parity", choices=list(P.PARITY_RULES))
    ap.add_argument("--block-offset", type=int, help="kolikaty ramec burstu zacina blok (0..15)")
    ap.add_argument("--wav", type=int, metavar="OFFSET", help="ulozit synchronni bajty OFFSET..+3 do sync.wav")
    ap.add_argument("--json", type=Path, help="zpravy do JSON")
    ap.add_argument("-v", "--verbose", action="store_true", help="vypsat skore kandidatu")
    a = ap.parse_args(argv)

    caps, events = load_session(a.path, a.sps)
    if not caps:
        print("zadne nahravky", file=sys.stderr)
        return 1
    results = []
    for name, raw, sps, meta in caps:
        if not sps:
            print(f"{name}: chybi --sps", file=sys.stderr)
            return 1
        results.append(analyse_capture(raw, sps, name, a.pre_offset, a.bit_order, a.parity, a.block_offset))
    report(results, events, a.verbose)
    if a.wav is not None:
        out = (a.path if a.path.is_dir() else a.path.parent) / "sync.wav"
        n = write_wav(results, a.wav, out)
        print(f"WAV: {out} ({n} vzorku, jen spojene bursty)")
    if a.json:
        rows = [dict(capture=r.name, t_ui=m.t_ui, raw=m.raw.hex(), desc=m.describe()) for r in results
                for m in r.messages if not m.empty]
        a.json.write_text(json.dumps(rows, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
