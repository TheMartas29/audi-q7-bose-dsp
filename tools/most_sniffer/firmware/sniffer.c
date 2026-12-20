// MOST25 pasivni odposlech pro Raspberry Pi Pico 2 (RP2350).
//
// GP2 = vystup prijimace FOT (pin 8 modulu), prevzorkovany PIO + DMA do RAM.
// GP3 = STATUS prijimace FOT (pin 7 modulu, L = svetlo), hlidany preruesenim.
// Komunikace s Macem pres USB CDC, radkovy textovy protokol + binarni bloky
// (popis v ../README.md, sekce "Protokol").
//
// Neovereno na hardware: zkompilovano, ale na skutecnem Pico 2 a kruhu
// MOST zatim nebezelo. Viz README.

#include <stdio.h>
#include <stdlib.h>
#include <string.h>

#include "hardware/clocks.h"
#include "hardware/dma.h"
#include "hardware/gpio.h"
#include "hardware/pio.h"
#include "hardware/structs/qmi.h"
#include "hardware/sync.h"
#include "hardware/vreg.h"
#include "pico/stdio_usb.h"
#include "pico/stdlib.h"

#include "sampler.pio.h"
#include "testgen.h"

#define FW_VERSION "0.1.0"

#define PIN_RX 2      // FOT pin 8 (data z auta)
#define PIN_STATUS 3  // FOT pin 7 (STATUS, L = svetlo)
#ifndef PICO_DEFAULT_LED_PIN
#define PICO_DEFAULT_LED_PIN 25
#endif

#ifndef SYS_KHZ
#define SYS_KHZ 300000  // 300 MHz: 2x jmenovity takt, bezne stabilni pri 1,20 V
#endif
#ifndef CAP_WORDS
#define CAP_WORDS (104 * 1024)  // 416 KiB = 3,4 Mvzorku = 11,4 ms pri 300 Msps
#endif
#define PROBE_WORDS 256
#define PIN_TESTGEN 4   // samotest: generator MOST signalu, propojit na GP2

static uint32_t capbuf[CAP_WORDS];
static uint32_t probebuf[PROBE_WORDS];
static uint32_t testbuf[TEST_WORDS] __attribute__((aligned(TEST_WORDS * 4)));  // TEST_WORDS z testgen.h

static PIO pio = pio0;
static uint sm;
static uint prog_off;
static int dma_ch;
static uint32_t clkdiv = 1;
static uint32_t cap_seq = 0;

// ---------------------------------------------------------------- udalosti STATUS
#define EV_N 128
typedef struct {
    uint64_t t_us;
    uint8_t level;
} ev_t;
static volatile ev_t evq[EV_N];
static volatile uint32_t ev_head, ev_tail, ev_lost;

static void status_irq(uint gpio, uint32_t events) {
    (void)events;
    if (gpio != PIN_STATUS) return;
    uint32_t h = ev_head;
    uint32_t n = (h + 1) % EV_N;
    if (n == ev_tail) {
        ev_lost++;
        return;
    }
    evq[h].t_us = time_us_64();
    evq[h].level = (uint8_t)gpio_get(PIN_STATUS);
    ev_head = n;
}

static void flush_events(void) {
    while (ev_tail != ev_head) {
        uint32_t t = ev_tail;
        printf("EV t_us=%llu status=%u light=%u\n", (unsigned long long)evq[t].t_us, evq[t].level,
               evq[t].level ? 0u : 1u);
        ev_tail = (t + 1) % EV_N;
    }
    if (ev_lost) {
        printf("EV lost=%lu\n", (unsigned long)ev_lost);
        ev_lost = 0;
    }
}

// ---------------------------------------------------------------- CRC32 (zlib)
static uint32_t crc_table[256];
static void crc_init(void) {
    for (uint32_t i = 0; i < 256; i++) {
        uint32_t c = i;
        for (int k = 0; k < 8; k++) c = (c & 1) ? 0xEDB88320u ^ (c >> 1) : c >> 1;
        crc_table[i] = c;
    }
}
static uint32_t crc32_buf(const uint8_t *p, size_t n) {
    uint32_t c = 0xFFFFFFFFu;
    while (n--) c = crc_table[(c ^ *p++) & 0xFF] ^ (c >> 8);
    return c ^ 0xFFFFFFFFu;
}

// ---------------------------------------------------------------- vzorkovani
static uint32_t sample_rate_hz(void) { return clock_get_hz(clk_sys) / clkdiv; }

static void capture_into(uint32_t *dst, uint32_t words) {
    pio_sm_config c = sampler_program_get_default_config(prog_off);
    sm_config_set_in_pins(&c, PIN_RX);
    sm_config_set_in_shift(&c, true, true, 32);  // doprava, autopush 32
    sm_config_set_fifo_join(&c, PIO_FIFO_JOIN_RX);
    sm_config_set_clkdiv_int_frac(&c, (uint16_t)clkdiv, 0);
    pio_sm_set_enabled(pio, sm, false);
    pio_sm_init(pio, sm, prog_off, &c);
    pio_sm_clear_fifos(pio, sm);

    dma_channel_config dc = dma_channel_get_default_config(dma_ch);
    channel_config_set_transfer_data_size(&dc, DMA_SIZE_32);
    channel_config_set_read_increment(&dc, false);
    channel_config_set_write_increment(&dc, true);
    channel_config_set_dreq(&dc, pio_get_dreq(pio, sm, false));
    channel_config_set_high_priority(&dc, true);
    dma_channel_configure(dma_ch, &dc, dst, &pio->rxf[sm], words, true);
    pio_sm_set_enabled(pio, sm, true);
    dma_channel_wait_for_finish_blocking(dma_ch);
    pio_sm_set_enabled(pio, sm, false);
}

static uint32_t count_edges(const uint32_t *b, uint32_t words) {
    uint32_t edges = 0;
    uint32_t prev = b[0] & 1;
    for (uint32_t i = 0; i < words; i++) {
        uint32_t w = b[i];
        uint32_t shifted = (w << 1) | prev;  // bit k = vzorek k-1
        edges += (uint32_t)__builtin_popcount(w ^ shifted);
        prev = w >> 31;
    }
    return edges;
}

// Kratka sonda: ~27 us vzorku, vrati pocet hran a prepocet na Mhran/s.
static void probe(uint32_t *edges, uint32_t *mhz_x100) {
    capture_into(probebuf, PROBE_WORDS);
    uint32_t e = count_edges(probebuf, PROBE_WORDS);
    uint64_t sps = sample_rate_hz();
    *edges = e;
    *mhz_x100 = (uint32_t)((uint64_t)e * sps / (PROBE_WORDS * 32ull) / 10000ull);
}

static void send_capture(uint32_t words, const char *trig, uint64_t t_start, uint32_t st_before) {
    uint32_t st_after = gpio_get(PIN_STATUS);
    uint32_t edges = count_edges(capbuf, words);
    uint32_t crc = crc32_buf((const uint8_t *)capbuf, words * 4u);
    printf("CAP BEGIN seq=%lu words=%lu bytes=%lu sps=%lu clk_hz=%lu div=%lu t_us=%llu status_before=%lu "
           "status_after=%lu edges=%lu trig=%s order=lsb_first_le32\n",
           (unsigned long)cap_seq, (unsigned long)words, (unsigned long)(words * 4u),
           (unsigned long)sample_rate_hz(), (unsigned long)clock_get_hz(clk_sys), (unsigned long)clkdiv,
           (unsigned long long)t_start, (unsigned long)st_before, (unsigned long)st_after,
           (unsigned long)edges, trig);
    stdio_flush();
    const char *p = (const char *)capbuf;
    uint32_t left = words * 4u;
    while (left) {
        uint32_t n = left > 4096 ? 4096 : left;
        stdio_put_string(p, (int)n, false, false);
        p += n;
        left -= n;
    }
    stdio_flush();
    printf("\nCAP END seq=%lu crc32=%08lx\n", (unsigned long)cap_seq, (unsigned long)crc);
    cap_seq++;
}

static uint32_t ms_to_words(uint32_t ms) {
    uint64_t w = ((uint64_t)sample_rate_hz() * ms / 1000u + 31u) / 32u;
    if (ms == 0 || w > CAP_WORDS) w = CAP_WORDS;
    if (w < 1) w = 1;
    return (uint32_t)w;
}

static void cmd_cap(uint32_t ms) {
    uint32_t words = ms_to_words(ms);
    uint32_t st = gpio_get(PIN_STATUS);
    uint64_t t0 = time_us_64();
    capture_into(capbuf, words);
    send_capture(words, "now", t0, st);
}

// Ceka na rozsviceni (STATUS -> 0) nebo na aktivitu na RX, pak delay_us, pak zachyti.
static void cmd_arm(uint32_t ms, uint32_t delay_us, const char *src, uint32_t timeout_ms) {
    bool by_status = strcmp(src, "act") != 0;
    uint32_t words = ms_to_words(ms);
    printf("ARMED src=%s delay_us=%lu timeout_ms=%lu words=%lu (libovolny znak = zrusit)\n",
           by_status ? "status" : "act", (unsigned long)delay_us, (unsigned long)timeout_ms,
           (unsigned long)words);
    stdio_flush();
    uint64_t deadline = timeout_ms ? time_us_64() + (uint64_t)timeout_ms * 1000u : 0;
    uint32_t rx0 = gpio_get(PIN_RX);
    uint32_t loops = 0;
    for (;;) {
        if (by_status) {
            if (!gpio_get(PIN_STATUS)) break;
        } else {
            if (gpio_get(PIN_RX) != rx0) break;
        }
        if ((++loops & 0xFFFF) == 0) {
            if (getchar_timeout_us(0) != PICO_ERROR_TIMEOUT) {
                printf("ARM aborted\n");
                return;
            }
            if (deadline && time_us_64() > deadline) {
                printf("ARM timeout\n");
                return;
            }
        }
    }
    uint64_t t_trig = time_us_64();
    if (delay_us) busy_wait_us(delay_us);
    uint32_t st = gpio_get(PIN_STATUS);
    uint64_t t0 = time_us_64();
    capture_into(capbuf, words);
    char trig[48];
    snprintf(trig, sizeof trig, "%s+%luus@%llu", by_status ? "status" : "act", (unsigned long)delay_us,
             (unsigned long long)t_trig);
    send_capture(words, trig, t0, st);
}


// ---------------------------------------------------------------- samotest (generator)
// 64 ramcu MOST25 (4 bloky) se dvema ridicimi zpravami, preambule [3,1,2,1,1] /
// zacatek bloku [3,1,1,2,1] (zastupne, skutecny tvar zname az z auta), suda
// parita bitu 4..510, BD = 15, v bajtech 1..4 synchronni oblasti pila.
static PIO gen_pio = pio1;
static uint gen_sm, gen_off;
static int gen_dma = -1;
static void selftest(bool on) {
    if (gen_dma < 0) {
        gen_off = pio_add_program(gen_pio, &bmcgen_program);
        gen_sm = pio_claim_unused_sm(gen_pio, true);
        gen_dma = dma_claim_unused_channel(true);
        gen_build(testbuf);
    }
    pio_sm_set_enabled(gen_pio, gen_sm, false);
    dma_channel_abort(gen_dma);
    if (!on) {
        gpio_init(PIN_TESTGEN);  // zpet na vstup
        printf("OK selftest=0\n");
        return;
    }
    pio_gpio_init(gen_pio, PIN_TESTGEN);
    pio_sm_set_consecutive_pindirs(gen_pio, gen_sm, PIN_TESTGEN, 1, true);
    pio_sm_config c = bmcgen_program_get_default_config(gen_off);
    sm_config_set_out_pins(&c, PIN_TESTGEN, 1);
    sm_config_set_out_shift(&c, true, true, 32);
    sm_config_set_fifo_join(&c, PIO_FIFO_JOIN_TX);
    float div = (float)clock_get_hz(clk_sys) / (6.0f * 45158400.0f);
    if (div < 1.0f) div = 1.0f;
    sm_config_set_clkdiv(&c, div);
    pio_sm_init(gen_pio, gen_sm, gen_off, &c);
    dma_channel_config dc = dma_channel_get_default_config(gen_dma);
    channel_config_set_transfer_data_size(&dc, DMA_SIZE_32);
    channel_config_set_read_increment(&dc, true);
    channel_config_set_write_increment(&dc, false);
    channel_config_set_ring(&dc, false, 13);  // 8 KiB = TEST_WORDS*4, cteni dokola
    channel_config_set_dreq(&dc, pio_get_dreq(gen_pio, gen_sm, true));
    dma_channel_configure(gen_dma, &dc, &gen_pio->txf[gen_sm], testbuf,
                          DMA_CH0_TRANS_COUNT_MODE_VALUE_ENDLESS << DMA_CH0_TRANS_COUNT_MODE_LSB | 1u, true);
    pio_sm_set_enabled(gen_pio, gen_sm, true);
    printf("OK selftest=1 pin=GP%d -> propoj na GP%d; ui_hz=%lu konec_urovne=%d (0 = smycka bez chyby)\n",
           PIN_TESTGEN, PIN_RX, (unsigned long)(clock_get_hz(clk_sys) / div / 6.0f), gen_lvl);
}

// ---------------------------------------------------------------- takt
static bool set_clock(uint32_t khz) {
    // Flash (QMI) delicku zvednout pred pretaktovanim; kod bezi z RAM (copy_to_ram),
    // ale at flash zustane v mezich, kdyby na ni nekdo sahl.
    hw_write_masked(&qmi_hw->m[0].timing, 4u << QMI_M0_TIMING_CLKDIV_LSB, QMI_M0_TIMING_CLKDIV_BITS);
    if (khz > 200000) {
        vreg_set_voltage(khz > 320000 ? VREG_VOLTAGE_1_30 : VREG_VOLTAGE_1_20);
        busy_wait_us(2000);
    }
    return set_sys_clock_khz(khz, false);
}

static void print_info(void) {
    uint32_t e, m;
    probe(&e, &m);
    printf("INFO fw=%s clk_hz=%lu div=%lu sps=%lu buf_words=%lu max_ms=%lu rx_pin=%d status_pin=%d "
           "status=%u light=%u rx=%u probe_edges=%lu edge_rate_mhz=%lu.%02lu vreg=%u\n",
           FW_VERSION, (unsigned long)clock_get_hz(clk_sys), (unsigned long)clkdiv,
           (unsigned long)sample_rate_hz(), (unsigned long)CAP_WORDS,
           (unsigned long)((uint64_t)CAP_WORDS * 32u * 1000u / sample_rate_hz()), PIN_RX, PIN_STATUS,
           gpio_get(PIN_STATUS), gpio_get(PIN_STATUS) ? 0u : 1u, gpio_get(PIN_RX), (unsigned long)e,
           (unsigned long)(m / 100), (unsigned long)(m % 100), (unsigned)vreg_get_voltage());
}

static void print_help(void) {
    printf("HELP prikazy (radek, \\n):\n"
           "HELP   ping                      -> PONG\n"
           "HELP   info                      stav, takt, sonda aktivity RX\n"
           "HELP   cap [ms]                  zachytit hned (0/bez = cely buffer)\n"
           "HELP   arm ms delay_us [status|act] [timeout_ms]  zachytit po rozsviceni / aktivite\n"
           "HELP   mon 0|1 [perioda_ms]      tep HB (STATUS + sonda RX), EV chodi vzdy\n"
           "HELP   div n                     delicka PIO (1..16), vzorkovani = clk/n\n"
           "HELP   clk khz                   zmenit takt (pokus), napr. clk 250000\n"
           "HELP   selftest 0|1              generator MOST signalu na GP4 (drat GP4->GP2)\n");
}

// ---------------------------------------------------------------- hlavni smycka
int main(void) {
    set_clock(SYS_KHZ);
    stdio_usb_init();
    stdio_set_translate_crlf(&stdio_usb, false);
    crc_init();

    gpio_init(PICO_DEFAULT_LED_PIN);
    gpio_set_dir(PICO_DEFAULT_LED_PIN, GPIO_OUT);

    gpio_init(PIN_STATUS);
    gpio_set_dir(PIN_STATUS, GPIO_IN);
    gpio_pull_up(PIN_STATUS);  // STATUS je otevreny kolektor / slaby vystup, L = svetlo
    gpio_set_irq_enabled_with_callback(PIN_STATUS, GPIO_IRQ_EDGE_RISE | GPIO_IRQ_EDGE_FALL, true,
                                       status_irq);

    pio_gpio_init(pio, PIN_RX);
    gpio_set_dir(PIN_RX, GPIO_IN);
    gpio_disable_pulls(PIN_RX);
    gpio_set_input_enabled(PIN_RX, true);

    prog_off = pio_add_program(pio, &sampler_program);
    sm = pio_claim_unused_sm(pio, true);
    dma_ch = dma_claim_unused_channel(true);

    bool mon = false;
    uint32_t mon_period_ms = 1000;
    uint64_t next_hb = 0;
    char line[96];
    size_t len = 0;

    for (;;) {
        gpio_put(PICO_DEFAULT_LED_PIN, !gpio_get(PIN_STATUS));  // LED = svetlo
        flush_events();

        if (mon && time_us_64() >= next_hb) {
            uint32_t e, m;
            probe(&e, &m);
            printf("HB t_us=%llu status=%u light=%u probe_edges=%lu edge_rate_mhz=%lu.%02lu\n",
                   (unsigned long long)time_us_64(), gpio_get(PIN_STATUS), gpio_get(PIN_STATUS) ? 0u : 1u,
                   (unsigned long)e, (unsigned long)(m / 100), (unsigned long)(m % 100));
            next_hb = time_us_64() + (uint64_t)mon_period_ms * 1000u;
        }

        int ch = getchar_timeout_us(1000);
        if (ch == PICO_ERROR_TIMEOUT) continue;
        if (ch == '\r') continue;
        if (ch != '\n') {
            if (len < sizeof line - 1) line[len++] = (char)ch;
            continue;
        }
        line[len] = 0;
        len = 0;

        char *argv[6] = {0};
        int argc = 0;
        for (char *tok = strtok(line, " \t"); tok && argc < 6; tok = strtok(NULL, " \t")) argv[argc++] = tok;
        if (!argc) continue;
        const char *c = argv[0];
        uint32_t a1 = argc > 1 ? strtoul(argv[1], NULL, 0) : 0;
        uint32_t a2 = argc > 2 ? strtoul(argv[2], NULL, 0) : 0;

        if (!strcmp(c, "ping")) {
            printf("PONG\n");
        } else if (!strcmp(c, "info")) {
            print_info();
        } else if (!strcmp(c, "help") || !strcmp(c, "?")) {
            print_help();
        } else if (!strcmp(c, "cap")) {
            cmd_cap(a1);
        } else if (!strcmp(c, "arm")) {
            cmd_arm(a1, a2, argc > 3 ? argv[3] : "status", argc > 4 ? strtoul(argv[4], NULL, 0) : 0);
        } else if (!strcmp(c, "mon")) {
            mon = a1 != 0;
            if (a2) mon_period_ms = a2;
            next_hb = 0;
            printf("OK mon=%d period_ms=%lu\n", mon, (unsigned long)mon_period_ms);
        } else if (!strcmp(c, "div")) {
            if (a1 >= 1 && a1 <= 16) clkdiv = a1;
            printf("OK div=%lu sps=%lu\n", (unsigned long)clkdiv, (unsigned long)sample_rate_hz());
        } else if (!strcmp(c, "selftest")) {
            selftest(a1 != 0);
        } else if (!strcmp(c, "clk")) {
            bool ok = a1 >= 48000 && a1 <= 400000 && set_clock(a1);
            printf("%s clk_hz=%lu\n", ok ? "OK" : "ERR", (unsigned long)clock_get_hz(clk_sys));
        } else {
            printf("ERR neznamy prikaz '%s' (help)\n", c);
        }
    }
}
