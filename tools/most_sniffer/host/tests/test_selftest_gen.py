"""Generator samotestu z firmware (firmware/testgen.h) prelozeny na Macu a dekodovany.

Overuje skutecny C kod, ktery Pico posila na GP4: smycka DMA bez chyby kodu,
zpravy a parita. Preskoci se, kdyz na Macu neni prekladac C.
"""

import shutil
import subprocess
from pathlib import Path

import numpy as np
import pytest

import decode as D
import mostphy as P
import synth as S

FW = Path(__file__).resolve().parents[2] / "firmware"

HARNESS = r'''
#include <stdio.h>
#include "testgen.h"
static uint32_t buf[TEST_WORDS];
int main(void) {
    int end = gen_build(buf);
    fwrite(buf, 4, TEST_WORDS, stdout);
    fprintf(stderr, "%d %u\n", end, gen_ui);
    return 0;
}
'''


@pytest.fixture(scope="module")
def testbuf(tmp_path_factory):
    cc = shutil.which("cc") or shutil.which("clang") or shutil.which("gcc")
    if not cc:
        pytest.skip("chybi prekladac C")
    d = tmp_path_factory.mktemp("gen")
    (d / "h.c").write_text(HARNESS)
    exe = d / "h"
    subprocess.run([cc, "-O1", "-I", str(FW), str(d / "h.c"), "-o", str(exe)], check=True)
    p = subprocess.run([str(exe)], capture_output=True, check=True)
    end, total_ui = map(int, p.stderr.split())
    return p.stdout, end, total_ui


def test_loop_is_seamless(testbuf):
    raw, end, total_ui = testbuf
    assert total_ui == 64 * 1024 and len(raw) == 8192
    assert end == 0, "uroven na konci != zacatek: DMA smycka by vlozila chybu kodu"


def test_decoder_reads_selftest_stream(testbuf):
    raw, _, _ = testbuf
    levels = np.tile(np.unpackbits(np.frombuffer(raw, np.uint8), bitorder="little"), 3)
    edges_ui = np.flatnonzero(np.diff(levels.astype(np.int8))) + 1.0
    # jitter jako zlomkova delicka PIO (+-1 takt 300 MHz = 0,15 UI) + vzorkovani 300 Msps
    rng = np.random.default_rng(3)
    edges_ui = edges_ui + rng.uniform(-0.15, 0.15, len(edges_ui))
    edges_ui = edges_ui[edges_ui > 500] - 500
    cap = S.oversample(edges_ui, len(levels) - 500, 300e6, ppm=30, start_level=int(levels[500]))
    r = D.analyse_capture(cap, 300e6)
    assert r.clock.ring == "44.1 kHz"
    assert r.finfo.n_bad == 0 and r.finfo.parity_pass == 1.0
    assert r.finfo.block_method == "preambule bloku"
    got = {(m.fblock, m.fkt, m.op, m.payload) for m in r.messages if not m.empty}
    assert got == {(0x22, 0x400, 0x0, b"\x40"), (0x01, 0x000, 0x1, b"")}
    assert r.sync_activity[1] > 0.9 and r.sync_activity[2] == 1.0
