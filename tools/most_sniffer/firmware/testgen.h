// testgen.h - generator syntetickeho signalu MOST25 pro samotest (GP4 -> GP2).
// Ciste C bez SDK, aby sel prelozit i na Macu a overit dekoderem (tests/test_selftest_gen.py).
#pragma once
#include <stdint.h>
#include <string.h>

#define TEST_WORDS 2048  // 64 ramcu x 1024 UI / 32 bitu

// 64 ramcu MOST25 (4 bloky) se dvema ridicimi zpravami, preambule [3,1,2,1,1] /
// zacatek bloku [3,1,1,2,1] (zastupne, skutecny tvar zname az z auta), suda
// parita bitu 4..510, BD = 15, v bajtech 1..4 synchronni oblasti pila.
// Bit k slova w = uroven linky v UI cislo 32*w+k. Vraci uroven na konci (0 = smycka bez chyby).
static uint32_t gen_ui;
static uint32_t *gen_buf;
static int gen_lvl;

static void gen_run(int n) {
    for (int i = 0; i < n; i++, gen_ui++)
        if (gen_lvl) gen_buf[gen_ui >> 5] |= 1u << (gen_ui & 31);
    gen_lvl ^= 1;
}

static void gen_ctrl_block(uint8_t *b, uint16_t tgt, uint16_t src, uint8_t fb, uint8_t inst, uint16_t fkt,
                           uint8_t op, const uint8_t *data, uint8_t len) {
    memset(b, 0, 32);
    b[4] = tgt >> 8; b[5] = tgt & 0xFF; b[6] = src >> 8; b[7] = src & 0xFF;
    b[9] = fb; b[10] = inst; b[11] = (fkt >> 4) & 0xFF; b[12] = (uint8_t)(((fkt & 0xF) << 4) | (op & 0xF));
    b[13] = len;
    memcpy(&b[14], data, len);
}

static int gen_build(uint32_t *buf) {
    gen_buf = buf;
    static const uint8_t vol[1] = {0x40};
    uint8_t blk[2][32];
    gen_ctrl_block(blk[0], 0x0110, 0x0100, 0x22, 0x01, 0x400, 0x0, vol, 1);   // Volume.Set 0x40
    gen_ctrl_block(blk[1], 0x0FFF, 0x0100, 0x01, 0x00, 0x000, 0x1, NULL, 0);  // FBlockIDs.Get
    memset(buf, 0, TEST_WORDS * 4);
    gen_ui = 0;
    gen_lvl = 0;
    for (int f = 0; f < 64; f++) {
        uint8_t fr[64] = {0};
        fr[0] = 0x0F;  // BD = 15
        fr[1] = (uint8_t)(f * 4); fr[2] = 0x55; fr[3] = (uint8_t)(255 - f * 4); fr[4] = 0xAA;
        const uint8_t *cb = blk[(f / 16) & 1];
        fr[61] = cb[2 * (f % 16)];
        fr[62] = cb[2 * (f % 16) + 1];
        int ones = 0;
        for (int k = 4; k < 511; k++) ones += (fr[k >> 3] >> (7 - (k & 7))) & 1;
        if (ones & 1) fr[63] |= 1;  // suda parita
        static const int pre_f[5] = {3, 1, 2, 1, 1}, pre_b[5] = {3, 1, 1, 2, 1};
        const int *pre = (f % 16 == 0) ? pre_b : pre_f;
        for (int i = 0; i < 5; i++) gen_run(pre[i]);
        for (int k = 4; k < 512; k++) {
            if ((fr[k >> 3] >> (7 - (k & 7))) & 1) { gen_run(1); gen_run(1); }
            else gen_run(2);
        }
    }
    // Uroven na konci musi navazat na zacatek (gen_lvl == 0), jinak by smycka
    // DMA vlozila chybu kodu. Overeno testem tests/test_selftest_gen.py.
    return gen_lvl;
}

