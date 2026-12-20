"""synth.py - syntetický kruh MOST25 pro testy dekoderu.

Volne podle Oleg-mk/MOST25-to-AUDIO virtual_most_source (CERN-OHL-S):
ramec 64 B -> biphase-mark s preambuli jako porusenim kodu -> prevzorkovani
s odchylkou kmitoctu, jitterem a nesymetrii stridy -> bity zabalene stejne
jako z Pico 2 (32bit slova LE, prvni vzorek = bit 0).

Neznáme detaily (tvar preambule, parita, poradi bitu) jsou parametry,
abychom overili, ze je dekoder detekuje sam a nespoleha na jednu volbu.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Callable, List, Optional, Sequence

import numpy as np

from mostphy import FRAME_BITS, FRAME_UI, PRE_UI, UI_RATE_441, pack_samples

PREAMBLES = {
    # (bezny ramec, zacatek bloku) v UI, soucet 8; zastupne vzory, ne realne MOST
    "default": ([3, 1, 2, 1, 1], [3, 1, 1, 2, 1]),
    "spdif": ([3, 3, 1, 1], [3, 1, 1, 3]),
    "same": ([3, 1, 2, 1, 1], [3, 1, 2, 1, 1]),   # blok nelze poznat z preambule
}


def control_block(target: int, source: int, fblock: int, inst: int, fkt: int, op: int,
                  data: bytes = b"", msg_type: int = 0, tel_id: int = 0,
                  arbitration: bytes = b"\x00\x00\x00\x00", tx_status: bytes = b"\x00\x00") -> bytes:
    """32 B ridici ramec podle MOST Spec 2V5 tab. 3-6 (CRC = 0, neznamy polynom)."""
    assert len(data) <= 12
    b = bytearray(32)
    b[0:4] = arbitration
    b[4], b[5] = target >> 8, target & 0xFF
    b[6], b[7] = source >> 8, source & 0xFF
    b[8] = msg_type
    b[9] = fblock
    b[10] = inst
    b[11] = (fkt >> 4) & 0xFF
    b[12] = ((fkt & 0xF) << 4) | (op & 0xF)
    b[13] = ((tel_id & 0xF) << 4) | len(data)
    b[14:14 + len(data)] = data
    b[28:30] = tx_status
    return bytes(b)


@dataclass
class RingConfig:
    bd: int = 15
    parity_rule: str = "even_4_510"     # viz mostphy.PARITY_RULES
    bit_order: str = "msb"
    preamble: str = "default"
    frame_ctl: int = 0x00               # 7 bitu 504..510
    first_block_frame: int = 0          # kolikaty ramec nahravky je zacatek bloku


def _bits_of(frame: bytes, order: str) -> np.ndarray:
    return np.unpackbits(np.frombuffer(frame, np.uint8), bitorder="big" if order == "msb" else "little")


def build_frames(blocks: Sequence[bytes], cfg: RingConfig, n_frames: int,
                 pcm: Optional[Callable[[int], bytes]] = None) -> List[np.ndarray]:
    """Vrati seznam 512bitovych ramcu (bity 0..3 = 0). Bloky jdou za sebou, zbytek prazdny."""
    from mostphy import PARITY_RULES
    start, even = PARITY_RULES[cfg.parity_rule]
    out = []
    for i in range(n_frames):
        rel = i - cfg.first_block_frame
        blk_i, pos = divmod(rel, 16)
        ctrl = b"\x00\x00"
        if rel >= 0 and blk_i < len(blocks):
            ctrl = blocks[blk_i][2 * pos:2 * pos + 2]
        f = bytearray(64)
        if pcm is not None:
            p = pcm(i)
            f[1:1 + len(p)] = p
        f[61:63] = ctrl
        bits = _bits_of(bytes(f), cfg.bit_order).copy()
        # BD do bitu 4..7 (v poradi bitu podle cfg), preambule 0..3 = 0
        bdbits = [(cfg.bd >> (3 - k)) & 1 for k in range(4)] if cfg.bit_order == "msb" else \
            [(cfg.bd >> k) & 1 for k in range(4)]
        bits[0:4] = 0
        bits[4:8] = bdbits
        fc = [(cfg.frame_ctl >> (6 - k)) & 1 for k in range(7)]
        bits[504:511] = fc
        par = int(bits[start:511].sum()) & 1
        bits[511] = par if even else par ^ 1
        out.append(bits)
    return out


def bmc_edges(frames: List[np.ndarray], cfg: RingConfig) -> tuple:
    """Biphase-mark: hrana na konci kazde bunky, u '1' i uprostred. Vraci (hrany v UI, celkem UI)."""
    pre_f, pre_b = PREAMBLES[cfg.preamble]
    edges: List[int] = []
    ui = 0
    for i, bits in enumerate(frames):
        runs = pre_b if (i - cfg.first_block_frame) % 16 == 0 else pre_f
        assert sum(runs) == PRE_UI
        for n in runs:
            ui += n
            edges.append(ui)
        for b in bits[4:]:
            if b:
                edges.append(ui + 1)
            ui += 2
            edges.append(ui)
    return np.asarray(edges, dtype=np.float64), ui


def oversample(edges_ui: np.ndarray, total_ui: int, sps: float, ppm: float = 0.0,
               jitter_ui: float = 0.0, dcd_ui: float = 0.0, phase: float = 0.37,
               start_level: int = 0, seed: int = 1) -> bytes:
    """Prevzorkovani linky: vrati bajty jako z Pico 2."""
    rng = np.random.default_rng(seed)
    ui_s = 1.0 / (UI_RATE_441 * (1 + ppm * 1e-6))
    t = edges_ui * ui_s
    if jitter_ui:
        t = t + rng.normal(0, jitter_ui * ui_s, len(t))
    if dcd_ui:
        # vzestupne hrany pozde, sestupne driv (nesymetrie stridy)
        rising = (np.arange(len(t)) % 2 == 0) if start_level == 0 else (np.arange(len(t)) % 2 == 1)
        t = t + np.where(rising, dcd_ui / 2, -dcd_ui / 2) * ui_s
    t = np.sort(t)
    n = int(total_ui * ui_s * sps)
    ts = (np.arange(n) + phase) / sps
    lvl = (np.searchsorted(t, ts, side="right") + start_level) & 1
    return pack_samples(lvl.astype(np.uint8))


def make_capture(blocks: Sequence[bytes], cfg: RingConfig, n_frames: int, sps: float = 300e6,
                 lead_frames: int = 0, **kw) -> bytes:
    """Cela nahravka; lead_frames = kolik ramcu odriznout ze zacatku (zacatek uprostred ramce)."""
    frames = build_frames(blocks, cfg, n_frames, kw.pop("pcm", None))
    edges, total = bmc_edges(frames, cfg)
    cut = lead_frames * FRAME_UI + 333  # zacit uprostred ramce
    edges = edges[edges > cut] - cut
    return oversample(edges, total - cut, sps, **kw)
