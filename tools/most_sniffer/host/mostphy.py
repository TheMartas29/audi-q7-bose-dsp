"""mostphy.py - fyzicka vrstva MOST25 z prevzorkovaneho signalu.

Vstup: surove vzorky z Pico 2 (1 bit na vzorek, 32bit slova little-endian,
prvni vzorek = bit 0 slova). Vystup: ramce 64 B.

Postup (vse odvozeno jen z pravidel linkoveho kodu, nic z generatoru):
  1. hrany signalu -> delky behu ve vzorcich
  2. odhad UI (jednotkovy interval) z delek behu, pak PLL, ktera kazde hrane
     priradi cele cislo UI (sleduje i odchylku krystalu Pico vs. kruh)
  3. biphase-mark: na kazde hranici bitove bunky (2 UI) je hrana. Parita
     hranic se zjisti statisticky. Chybejici hrana na hranici = poruseni
     kodu = preambule. Preambule se opakuji po 1024 UI (512 bitu).
  4. Zacatek ramce v okne preambule (0..6 UI pred prvni chybejici hranou),
     poradi bitu (MSB/LSB first) a typ parity se urci automaticky podle
     paritniho bitu 511 a hranice (Boundary Descriptor), s vypisem skore.
  5. Bloky po 16 ramcich: podle odlisne preambule kazdeho 16. ramce, jinak
     podle vierohodnosti ridicich zprav.

Rozvrzeni ramce MOST25 (MOST Specification 2V5, tab. 3-1):
  byte 0: bity 0-3 preambule, 4-7 Boundary Descriptor
  byte 1-60: data (synchronni + paketova)
  byte 61-62: 2 bajty ridiciho kanalu
  byte 63: bity 504-510 rizeni ramce/stav, bit 511 parita
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field
from typing import Dict, List, Optional, Sequence, Tuple

import numpy as np

FRAME_BITS = 512
FRAME_UI = 1024
PRE_UI = 8
UI_RATE_441 = 2 * FRAME_BITS * 44100  # 45 158 400 UI/s
UI_RATE_48 = 2 * FRAME_BITS * 48000


# ----------------------------------------------------------------- vzorky
def unpack_samples(raw: bytes) -> np.ndarray:
    """Bajty z Pico -> pole 0/1 (uint8), v casovem poradi."""
    a = np.frombuffer(raw, dtype=np.uint8)
    return np.unpackbits(a, bitorder="little")


def pack_samples(bits: np.ndarray) -> bytes:
    """Inverze unpack_samples (pro testy), doplni na cela 32bit slova."""
    bits = np.asarray(bits, dtype=np.uint8)
    pad = (-len(bits)) % 32
    if pad:
        bits = np.concatenate([bits, np.full(pad, bits[-1] if len(bits) else 0, np.uint8)])
    return np.packbits(bits, bitorder="little").tobytes()


def find_edges(samples: np.ndarray) -> Tuple[np.ndarray, int]:
    """Indexy vzorku, kde se zmenila uroven (prvni vzorek nove urovne), a uroven na zacatku."""
    s = samples.astype(np.int8)
    idx = np.flatnonzero(np.diff(s)) + 1
    return idx.astype(np.float64), int(samples[0]) if len(samples) else 0


# ----------------------------------------------------------------- UI a PLL
@dataclass
class ClockInfo:
    ui_samples: float = 0.0
    ui_rate_hz: float = 0.0
    frame_rate_hz: float = 0.0
    ring: str = "?"
    legal_fraction: float = 0.0
    run_hist: Dict[int, int] = field(default_factory=dict)
    resid_rms_ui: float = 0.0
    resid_max_ui: float = 0.0
    dcd_ui: float = 0.0
    slips: int = 0
    note: str = ""


def _legal_fraction(runs: np.ndarray, ui: float) -> float:
    k = np.rint(runs / ui)
    r = np.abs(runs / ui - k)
    ok = (k >= 1) & (k <= 3) & (r < 0.35)
    return float(ok.mean()) if len(runs) else 0.0


def estimate_ui(runs: np.ndarray, sps: Optional[float] = None) -> Tuple[float, float]:
    """Odhad UI ve vzorcich. Vraci (ui, podil legalnich behu 1/2/3 UI)."""
    runs = runs[runs > 0]
    if len(runs) < 16:
        return 0.0, 0.0
    cands = []
    if sps:
        cands += [sps / UI_RATE_441, sps / UI_RATE_48]
    vals, cnts = np.unique(np.rint(runs).astype(int), return_counts=True)
    mode = float(vals[np.argmax(cnts)])
    cands += [mode, mode / 2.0, mode / 3.0]
    best = (0.0, -1.0)
    for c in cands:
        if c < 1.2:  # pod 1,2 vzorku na UI se neda nic rozlisit
            continue
        ui = c
        for _ in range(4):  # zpresneni nejmensimi ctverci
            k = np.rint(runs / ui)
            m = (k >= 1) & (k <= 3)
            if m.sum() < 8:
                break
            ui = float(runs[m].sum() / k[m].sum())
        lf = _legal_fraction(runs, ui)
        # mensi UI (nasobky) by mohly sedet taky; pri shode ber vetsi UI
        if lf > best[1] + 0.01 or (abs(lf - best[1]) <= 0.01 and ui > best[0]):
            best = (ui, lf)
    return best


def pll_assign(t: np.ndarray, ui0: float, kp: float = 0.05, ki: float = 0.0005) -> Tuple[np.ndarray, np.ndarray, float]:
    """Kazde hrane (cas ve vzorcich) priradi index UI. Vraci (idx, rezidua v UI, konecne UI)."""
    n = len(t)
    idx = np.zeros(n, dtype=np.int64)
    res = np.zeros(n, dtype=np.float64)
    if n == 0:
        return idx, res, ui0
    tl = t.tolist()
    phase = tl[0]
    ui = ui0
    cur = 0
    out_i = [0] * n
    out_r = [0.0] * n
    for i in range(1, n):
        dt = tl[i] - phase
        k = int(dt / ui + 0.5)
        if k < 1:
            k = 1
        err = dt - k * ui
        phase += k * ui + kp * err
        ui += ki * err / k
        cur += k
        out_i[i] = cur
        out_r[i] = err / ui
    return np.asarray(out_i, dtype=np.int64), np.asarray(out_r), ui


def recover_clock(edges: np.ndarray, first_level: int, sps: Optional[float]) -> Tuple[np.ndarray, ClockInfo]:
    info = ClockInfo()
    if len(edges) < 64:
        info.note = "malo hran (svetlo? zapojeni GP2?)"
        return np.zeros(0, dtype=np.int64), info
    runs = np.diff(edges)
    ui, lf = estimate_ui(runs, sps)
    if ui <= 0:
        info.note = "UI nelze odhadnout"
        return np.zeros(0, dtype=np.int64), info
    uidx, res, ui_end = pll_assign(edges, ui)
    info.ui_samples = float((edges[-1] - edges[0]) / max(1, uidx[-1]))
    info.legal_fraction = lf
    k = np.diff(uidx)
    info.run_hist = {int(a): int(b) for a, b in zip(*np.unique(k, return_counts=True))}
    info.resid_rms_ui = float(np.sqrt(np.mean(res[1:] ** 2)))
    info.resid_max_ui = float(np.max(np.abs(res[1:])))
    # hrana i ma po sobe uroven first_level ^ ((i+1)&1): sude hrany vedou na !first
    rising = np.arange(len(edges)) % 2 == (0 if first_level == 0 else 1)
    if rising[1:].any() and (~rising[1:]).any():
        info.dcd_ui = float(res[1:][rising[1:]].mean() - res[1:][~rising[1:]].mean())
    if sps:
        info.ui_rate_hz = sps / info.ui_samples
        info.frame_rate_hz = info.ui_rate_hz / FRAME_UI
        fr = info.frame_rate_hz
        if abs(fr - 44100) / 44100 < 0.01:
            info.ring = "44.1 kHz"
        elif abs(fr - 48000) / 48000 < 0.01:
            info.ring = "48 kHz"
        else:
            info.ring = f"neobvykly ({fr:.0f} Hz)"
    if info.ui_samples < 2.5:
        info.note = "malo vzorku na UI (<2,5): zvysit takt nebo div 1"
    return uidx, info


# ----------------------------------------------------------------- BMC + ramce
@dataclass
class Frame:
    start_ui: int
    bits: np.ndarray            # 512 bitu (0..3 = 0, preambule)
    pre_pattern: str            # hrany v okne preambule, napr. "x..x.xx."
    ok: bool = True             # vsechny hranice bunek mely hranu
    block_pos: int = -1         # pozice v bloku 0..15 (-1 = nezname)
    data: bytes = b""           # 64 B podle zvoleneho poradi bitu


@dataclass
class FrameInfo:
    boundary_parity: int = 0
    n_preambles: int = 0
    n_frames: int = 0
    n_bad: int = 0
    slips: int = 0
    pre_offset: int = 0          # zacatek ramce = prvni chybejici hrana - pre_offset
    bit_order: str = "msb"
    parity_rule: str = "?"
    parity_pass: float = 0.0
    candidates: List[Tuple] = field(default_factory=list)
    bd_hist: Dict[int, int] = field(default_factory=dict)
    pre_patterns: Dict[str, int] = field(default_factory=dict)
    block_method: str = "?"
    block_pattern: str = ""
    block_scores: List[Tuple[int, float]] = field(default_factory=list)
    note: str = ""


PARITY_RULES = {
    # nazev: (prvni bit, sudá?)  - bit 511 doplnuje paritu bitu [start, 511)
    "even_4_510": (4, True),
    "odd_4_510": (4, False),
    "even_8_510": (8, True),
    "odd_8_510": (8, False),
}


def bits_to_bytes(bits: np.ndarray, order: str = "msb") -> bytes:
    return np.packbits(bits.astype(np.uint8), bitorder="big" if order == "msb" else "little").tobytes()


def boundary_descriptor(data: bytes, order: str = "msb") -> int:
    """Bity 4-7 ramce. Pri MSB-first je to dolni nibble bajtu 0."""
    return data[0] & 0x0F if order == "msb" else data[0] >> 4


def parity_ok(bits: np.ndarray, rule: str) -> bool:
    start, even = PARITY_RULES[rule]
    p = int(bits[start:511].sum() + bits[511]) & 1
    return p == 0 if even else p == 1


def _preamble_groups(missing: np.ndarray, gap: int = 16) -> List[Tuple[int, int]]:
    """Seskupi chybejici hranice do skupin (jedna skupina = jedna preambule)."""
    if len(missing) == 0:
        return []
    br = np.flatnonzero(np.diff(missing) > gap)
    starts = np.concatenate([[0], br + 1])
    ends = np.concatenate([br, [len(missing) - 1]])
    return [(int(missing[s]), int(missing[e])) for s, e in zip(starts, ends)]


def extract_frames(uidx: np.ndarray, pre_offset: Optional[int] = None,
                   bit_order: Optional[str] = None, parity_rule: Optional[str] = None
                   ) -> Tuple[List[Frame], FrameInfo]:
    info = FrameInfo()
    if len(uidx) < 4 * FRAME_UI // 3:
        info.note = "malo hran pro ramce"
        return [], info
    lo, hi = int(uidx[0]), int(uidx[-1])
    E = np.zeros(hi - lo + 2, dtype=bool)
    E[uidx - lo] = True
    # parita hranic bunek: hrany na hranicich jsou vzdy, uprostred jen u '1'
    ev = int(E[0::2].sum())
    od = int(E[1::2].sum())
    p = 0 if ev >= od else 1
    info.boundary_parity = (lo + p) & 1
    boundary = np.arange(p, len(E), 2)
    missing = boundary[~E[boundary]]
    groups = _preamble_groups(missing)
    info.n_preambles = len(groups)
    if len(groups) < 2:
        info.note = "nenalezeny preambule (poruseni biphase kodu)"
        return [], info

    def frames_for(off: int) -> List[Frame]:
        out = []
        prev_start = None
        for g0, g1 in groups:
            s = g0 - off
            if g1 >= s + PRE_UI or s < 0:
                continue
            if s + FRAME_UI + 1 > len(E):
                break
            if prev_start is not None and s - prev_start != FRAME_UI:
                info.slips += 1
            prev_start = s
            cells = s + 2 * np.arange(4, FRAME_BITS)
            ok = bool(E[cells].all())
            bits = np.zeros(FRAME_BITS, dtype=np.uint8)
            bits[4:] = E[cells + 1]
            pat = "".join("x" if E[s + k] else "." for k in range(PRE_UI + 1))
            out.append(Frame(start_ui=s + lo, bits=bits, pre_pattern=pat, ok=ok))
        return out

    # kandidati: posun zacatku ramce pred prvni chybejici hranu (sudy, okno 8 UI)
    offs = [pre_offset] if pre_offset is not None else [2, 4, 6, 0]
    orders = [bit_order] if bit_order else ["msb", "lsb"]
    rules = [parity_rule] if parity_rule else list(PARITY_RULES)
    best = None
    for off in offs:
        info.slips = 0
        fr = frames_for(off)
        good = [f for f in fr if f.ok]
        if not good:
            info.candidates.append((off, "-", "-", 0.0, 0.0, 0))
            continue
        for rule in rules:
            pp = float(np.mean([parity_ok(f.bits, rule) for f in good]))
            for order in orders:
                c = Counter(boundary_descriptor(bits_to_bytes(f.bits, order), order) for f in good)
                bd_val, bd_n = c.most_common(1)[0]
                bd_score = bd_n / len(good) if 6 <= bd_val <= 15 else 0.0
                score = pp + 0.25 * bd_score
                info.candidates.append((off, order, rule, pp, bd_score, len(good)))
                if best is None or score > best[0] + 1e-9:
                    best = (score, off, order, rule, pp, fr, info.slips)
    if best is None:
        info.note = "zadny kandidat nedal platne ramce"
        return [], info
    _, off, order, rule, pp, frames, slips = best
    info.pre_offset, info.bit_order, info.parity_rule, info.parity_pass, info.slips = off, order, rule, pp, slips
    if pp < 0.9 and parity_rule is None:
        info.note = (f"parita nesedi (nejlepsi {rule} {pp:.0%}); zacatek ramce a poradi bitu "
                     "jsou odhad, zkontrolovat --pre-offset / --bit-order")
    for f in frames:
        f.data = bits_to_bytes(f.bits, order)
    info.n_frames = len(frames)
    info.n_bad = sum(1 for f in frames if not f.ok)
    bd_c = Counter(boundary_descriptor(f.data, order) for f in frames if f.ok)
    info.bd_hist = dict(bd_c)
    info.pre_patterns = dict(Counter(f.pre_pattern for f in frames))
    return frames, info


# ----------------------------------------------------------------- bloky
def assign_blocks(frames: List[Frame], info: FrameInfo, block_offset: Optional[int] = None,
                  plausibility=None) -> None:
    """Nastavi Frame.block_pos. Preferuje odlisnou preambuli bloku (kazdy 16. ramec)."""
    if not frames:
        return
    if block_offset is not None:
        info.block_method = f"rucne --block-offset {block_offset}"
        _set_block_pos(frames, block_offset)
        return
    pats = Counter(f.pre_pattern for f in frames)
    if len(pats) >= 2:
        rare, _ = min(pats.items(), key=lambda kv: kv[1])
        s0 = frames[0].start_ui
        pos = [(f.start_ui - s0) // FRAME_UI for f in frames if f.pre_pattern == rare]
        if len(pos) >= 1 and all((b - a) % 16 == 0 for a, b in zip(pos, pos[1:])) and \
                len(pos) <= len(frames) // 16 + 1:
            info.block_method = "preambule bloku"
            info.block_pattern = rare
            _set_block_pos(frames, pos[0] % 16)
            return
    if plausibility is None:
        info.block_method = "nezname (zadny rozlisitelny vzor preambule)"
        _set_block_pos(frames, 0)
        return
    scores = []
    for off in range(16):
        _set_block_pos(frames, off)
        blocks = control_blocks(frames)
        s = float(np.mean([plausibility(b) for _, b in blocks])) if blocks else 0.0
        scores.append((off, s))
    scores.sort(key=lambda x: -x[1])
    info.block_scores = scores
    info.block_method = "vierohodnost zprav (odhad)"
    _set_block_pos(frames, scores[0][0])


def _set_block_pos(frames: List[Frame], first_block_start: int) -> None:
    # pozice podle start_ui, aby skluz neposunul bloky
    s0 = frames[0].start_ui
    for f in frames:
        n = (f.start_ui - s0) // FRAME_UI
        f.block_pos = int((n - first_block_start) % 16)


def control_blocks(frames: List[Frame]) -> List[Tuple[int, bytes]]:
    """Slozi 32B ridici ramce z 16 po sobe jdoucich ramcu (bajty 61, 62). Vraci (start_ui, blok)."""
    out = []
    cur = []
    expect = 0
    for f in frames:
        if f.block_pos == 0:
            cur = [f]
            expect = 1
            continue
        if cur and f.block_pos == expect and f.start_ui == cur[-1].start_ui + FRAME_UI:
            cur.append(f)
            expect += 1
            if expect == 16:
                if all(x.ok for x in cur):
                    out.append((cur[0].start_ui, b"".join(x.data[61:63] for x in cur)))
                cur = []
        else:
            cur = []
    return out
