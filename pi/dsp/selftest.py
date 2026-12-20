#!/usr/bin/python3
"""zvukar selftest: measures the real DSP on the Pi (run over ssh as pi).

  python3 /opt/zvukar/selftest.py [--force] [--quick]

Drives the running zvukar service through the TCP test transport (same
protocol as BLE), plays quiet test signals (-30 dBFS) into the audi_dsp sink
and records what the chain sends to the cards from the sink monitors
(audi_startech_out, audi_small_out). The cards' hardware outputs are muted
with amixer for the whole run, so nothing comes out of the car speakers.
Settings are backed up first and restored at the end (even on error).
Prints a PASS/FAIL table, exit code 0 = all passed.
"""
import argparse
import json
import math
import os
import re
import struct
import subprocess
import sys
import tempfile
import time
import wave

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import dsp_api  # noqa: E402
import dsp_core as core  # noqa: E402
from tcp_transport import TcpClient  # noqa: E402

RATE = core.RATE
LEVEL = 10 ** (-30 / 20.0)
ENV = dict(os.environ, XDG_RUNTIME_DIR=os.environ.get(
    "XDG_RUNTIME_DIR", "/run/user/%d" % os.getuid()))
TMP = tempfile.mkdtemp(prefix="zvukar-selftest-")
RESULTS = []


# ----------------------------------------------------------------- utils ---
def run(args, **kw):
    return subprocess.run(args, env=ENV, capture_output=True, text=True, **kw)


def write_wav(path, frames_lr):
    with wave.open(path, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(b"".join(struct.pack("<hh", int(l * 32767), int(r * 32767))
                               for l, r in frames_lr))


def sine(f, secs=1.2, left=True, right=False):
    n = int(secs * RATE)
    out = []
    for i in range(n):
        v = LEVEL * math.sin(2 * math.pi * f * i / RATE)
        out.append((v if left else 0.0, v if right else 0.0))
    return out


def noise(secs=1.2, left=True, right=False, seed=3):
    import random
    rnd = random.Random(seed)
    out = []
    for _ in range(int(secs * RATE)):
        v = LEVEL * rnd.uniform(-1, 1)
        out.append((v if left else 0.0, v if right else 0.0))
    return out


def read_wav(path):
    with wave.open(path) as w:
        ch, sw, n = w.getnchannels(), w.getsampwidth(), w.getnframes()
        raw = w.readframes(n)
    fmt = {2: "h", 4: "i"}[sw]
    full = float(2 ** (8 * sw - 1))
    vals = struct.unpack("<%d%s" % (len(raw) // sw, fmt), raw)
    return [[v / full for v in vals[c::ch]] for c in range(ch)]


def rms_db(x):
    if not x:
        return -200.0
    s = sum(v * v for v in x) / len(x)
    return 10 * math.log10(s) if s > 0 else -200.0


# ------------------------------------------------------------- recording ---
class Recorder:
    def __init__(self, mapping, small):
        self.mapping = mapping           # chid -> position
        self.small = small

    def capture(self, play_frames=None, secs=1.6):
        """Record main (8 ch) and small (1 ch) monitors while playing."""
        procs = []
        main_wav = os.path.join(TMP, "main.wav")
        procs.append(subprocess.Popen(
            ["pw-record", "--target", core.STARTECH_NODE, "-P",
             "{ stream.capture.sink = true node.name = zvukar_selftest_rec }",
             "--rate", str(RATE), "--channels", "8",
             "--channel-map", ",".join(core.STARTECH_POSITIONS),
             "--format", "s32", main_wav],
            env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        small_wav = os.path.join(TMP, "small.wav")
        if self.small:
            procs.append(subprocess.Popen(
                ["pw-record", "--target", core.SMALL_NODE, "-P",
                 "{ stream.capture.sink = true node.name = zvukar_selftest_rec2 }",
                 "--rate", str(RATE), "--channels", "2", "--format", "s32", small_wav],
                env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL))
        time.sleep(0.5)
        if play_frames is not None:
            src = os.path.join(TMP, "in.wav")
            write_wav(src, play_frames)
            run(["pw-cat", "--playback", "--target", "audi_dsp", src], timeout=20)
        else:
            time.sleep(secs - 0.5)
        time.sleep(0.3)
        for p in procs:
            p.terminate()
        for p in procs:
            p.wait(5)
        data = read_wav(main_wav)
        out = {}
        for chid, pos in self.mapping.items():
            out[chid] = data[core.STARTECH_POSITIONS.index(pos)]
        if self.small and os.path.exists(small_wav):
            out["sub_center"] = read_wav(small_wav)[0]
        return self._window(out)

    @staticmethod
    def _window(chans):
        """Keep the steady part: where the loudest channel is within 10 dB of max."""
        loud = max(chans.values(), key=rms_db)
        blk = 480
        env = [rms_db(loud[i:i + blk]) for i in range(0, len(loud) - blk, blk)]
        if not env:
            return chans
        top = max(env)
        idx = [i for i, e in enumerate(env) if e > top - 10]
        a, b = idx[0], idx[-1]
        span = b - a
        a, b = a + span // 5, b - span // 5
        s, e = a * blk, max(a + 1, b) * blk
        return {k: v[s:e] for k, v in chans.items()}


def corr_at(x, y, k, m, n):
    xs = x[m:m + n]
    ys = y[m + k:m + k + n]
    den = math.sqrt(sum(v * v for v in xs) * sum(v * v for v in ys)) or 1e-12
    return sum(p * q for p, q in zip(xs, ys)) / den


def frac_lag(x, y, k, max_lag, n=4800):
    """Sub-sample lag around integer lag k (the delay plugin interpolates)."""
    n = min(n, len(x) - 2 * max_lag, len(y) - 2 * max_lag)
    r = [abs(corr_at(x, y, k + d, max_lag, n)) for d in (-1, 0, 1)]
    return k + (r[2] - r[0]) / (sum(r) or 1e-12)


def xcorr_lag(x, y, max_lag, n=4800):
    """Lag k (samples) maximising |corr(x[i], y[i + k])| and that corr."""
    m = max_lag
    n = min(n, len(x) - 2 * m, len(y) - 2 * m)
    xs = x[m:m + n]
    ex = math.sqrt(sum(v * v for v in xs)) or 1e-12
    best, best_k = 0.0, 0
    for k in range(-max_lag, max_lag + 1):
        ys = y[m + k:m + k + n]
        ey = math.sqrt(sum(v * v for v in ys)) or 1e-12
        r = sum(p * q for p, q in zip(xs, ys)) / (ex * ey)
        if abs(r) > abs(best):
            best, best_k = r, k
    return best_k, best


# ----------------------------------------------------------------- checks ---
def check(name, ok, detail):
    RESULTS.append((name, "PASS" if ok else "FAIL", detail))
    print("%-34s %s  %s" % (name, "PASS" if ok else "FAIL", detail), flush=True)


def skip(name, why):
    RESULTS.append((name, "SKIP", why))
    print("%-34s SKIP  %s" % (name, why), flush=True)


class Tester:
    def __init__(self, cli, rec, small):
        self.c = cli
        self.rec = rec
        self.small = small

    def refresh_map(self):
        st = self.c.call("get_state")["state"]
        self.rec.mapping = {c["id"]: c["output"] for c in st["channels"]
                            if c.get("output") in core.STARTECH_POSITIONS}

    def set(self, path, value):
        r = self.c.call("set", path=path, value=value)
        if not r["ok"]:
            raise RuntimeError("set %s: %s" % (path, r))

    def baseline(self):
        assert self.c.call("reset_defaults")["ok"]
        self.set("global.volume_db", 0)
        for ch in core.CH_IDS:
            self.set("channels.%s.gain_db" % ch, 0)
            self.set("channels.%s.hpf.on" % ch, False)
        time.sleep(0.2)

    def run_all(self, quick=False):
        main = core.MAIN_IDS
        lefts = [c for c in main if core.CH_INFO[c]["side"] == "l"]
        rights = [c for c in main if core.CH_INFO[c]["side"] == "r"]
        self.baseline()

        # 1) test tone isolation per channel (also proves the jack mapping in config)
        chans = main if not quick else ["dash_l", "pillar_r"]
        for ch in chans + (["sub_center"] if self.small else []):
            assert self.c.call("test_tone", channel=ch, kind="sine", freq=1000)["ok"]
            time.sleep(0.2)
            m = self.rec.capture(None)
            own = rms_db(m[ch])
            worst = max(rms_db(v) for k, v in m.items() if k != ch)
            check("test tone only on %s" % ch, own > -45 and worst < own - 60,
                  "own %.1f dBFS, others max %.1f" % (own, worst))
        assert self.c.call("test_tone", channel=None)["ok"]
        assert self.c.call("test_tone", channel="dash_r", kind="pink")["ok"]
        time.sleep(0.3)
        m = self.rec.capture(None)
        own = rms_db(m["dash_r"])
        worst = max(rms_db(v) for k, v in m.items() if k != "dash_r")
        check("pink noise only on dash_r", own > -60 and worst < own - 60,
              "own %.1f dBFS, others max %.1f" % (own, worst))
        assert self.c.call("test_tone", channel=None)["ok"]
        time.sleep(0.2)

        # 1b) the tone replaces music: a "music" stream (sine on L) is muted
        # during the test and comes back after it (no auto play needed here)
        src = os.path.join(TMP, "music.wav")
        write_wav(src, sine(1000, secs=7))
        music = subprocess.Popen(["pw-cat", "--playback", "--target", "audi_dsp", "-P",
                                  "{ node.name = zvukar_selftest_music }", src],
                                 env=ENV, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        try:
            time.sleep(0.8)
            before = rms_db(self.rec.capture(None, secs=1.2)["dash_l"])
            assert self.c.call("test_tone", channel="dash_r", kind="pink")["ok"]
            time.sleep(0.5)
            m = self.rec.capture(None, secs=1.2)
            during = rms_db(m["dash_l"])
            tone = rms_db(m["dash_r"])
            assert self.c.call("test_tone", channel=None)["ok"]
            time.sleep(0.5)
            after = rms_db(self.rec.capture(None, secs=1.2)["dash_l"])
        finally:
            music.terminate()
            music.wait(5)
        check("music muted during test tone", before > -40 and during < before - 60
              and tone > -60, "music %.1f, during %.1f, tone %.1f" % (before, during, tone))
        check("music back after test tone", abs(after - before) <= 0.5,
              "%.1f vs %.1f" % (after, before))

        # 2) routing: L input only reaches left speakers
        m = self.rec.capture(sine(1000))
        lv = min(rms_db(m[c]) for c in lefts)
        rv = max(rms_db(m[c]) for c in rights)
        check("routing L -> left only", lv > -40 and rv < lv - 60,
              "left min %.1f, right max %.1f" % (lv, rv))
        ref = rms_db(m["dash_l"])
        check("unity gain at 1 kHz", abs(ref - 20 * math.log10(LEVEL / math.sqrt(2))) < 0.5,
              "dash_l %.2f dBFS (in -33.01)" % ref)

        def level(ch, f=1000, left=None):
            left = core.CH_INFO[ch]["side"] != "r" if left is None else left
            mm = self.rec.capture(sine(f, left=left, right=not left))
            return rms_db(mm[ch]), mm

        # 3) gain -6 dB
        self.set("channels.dash_l.gain_db", -6)
        g, _ = level("dash_l")
        check("gain -6 dB", abs((g - ref) + 6) <= 0.5, "%.2f dB" % (g - ref))
        self.set("channels.dash_l.gain_db", 0)

        # 4) mute
        self.set("channels.dash_l.mute", True)
        g, mm = level("dash_l")
        other = rms_db(mm["front_door_l"])
        check("channel mute", g < other - 60, "%.1f vs %.1f" % (g, other))
        self.set("channels.dash_l.mute", False)

        # 5) global volume -10
        self.set("global.volume_db", -10)
        g, _ = level("dash_l")
        check("volume -10 dB", abs((g - ref) + 10) <= 0.5, "%.2f dB" % (g - ref))
        self.set("global.volume_db", 0)

        # 6) invert (phase) and 7) delay via cross correlation with a twin channel
        self.set("channels.dash_l.invert", True)
        mm = self.rec.capture(noise())
        lag, r = xcorr_lag(mm["front_door_l"], mm["dash_l"], 20)
        check("invert polarity", r < -0.95 and lag == 0, "corr %.3f lag %d" % (r, lag))
        self.set("channels.dash_l.invert", False)
        self.set("channels.dash_l.delay_ms", 5)
        mm = self.rec.capture(noise())
        lag, r = xcorr_lag(mm["front_door_l"], mm["dash_l"], 300)
        ms = frac_lag(mm["front_door_l"], mm["dash_l"], lag, 300) * 1000.0 / RATE
        # white noise + fractional (interpolated) delay lowers the peak corr
        check("delay 5 ms", abs(ms - 5) <= 0.1 and r > 0.7, "%.3f ms corr %.3f" % (ms, r))
        self.set("channels.dash_l.delay_ms", 0)

        # 8) HPF 100 Hz: 30 Hz down >= 20 dB
        off30, _ = level("dash_l", 30)
        self.set("channels.dash_l.hpf.freq", 100)
        self.set("channels.dash_l.hpf.on", True)
        on30, _ = level("dash_l", 30)
        on1k, _ = level("dash_l", 1000)
        check("hpf 100 Hz at 30 Hz", off30 - on30 >= 20, "-%.1f dB" % (off30 - on30))
        check("hpf 100 Hz passband 1 kHz", abs(on1k - ref) <= 0.5, "%.2f dB" % (on1k - ref))
        self.set("channels.dash_l.hpf.on", False)

        # 9) LPF 1 kHz: 4 kHz down >= 20 dB
        off4, _ = level("dash_l", 4000)
        self.set("channels.dash_l.lpf.freq", 1000)
        self.set("channels.dash_l.lpf.on", True)
        on4, _ = level("dash_l", 4000)
        check("lpf 1 kHz at 4 kHz", off4 - on4 >= 20, "-%.1f dB" % (off4 - on4))
        self.set("channels.dash_l.lpf.on", False)

        # 10) PEQ +6 dB at 1 kHz
        self.set("channels.dash_l.peq.1.freq", 1000)
        self.set("channels.dash_l.peq.1.q", 1)
        self.set("channels.dash_l.peq.1.gain_db", 6)
        g, _ = level("dash_l")
        check("peq +6 dB at 1 kHz", abs((g - ref) - 6) <= 0.5, "%.2f dB" % (g - ref))
        self.set("channels.dash_l.peq.1.gain_db", 0)

        # 10b) global 10 band EQ: band 5 (1 kHz) +6 dB
        self.set("global.eq10.5", 6)
        g, _ = level("dash_l")
        check("eq10 band 1 kHz +6 dB", abs((g - ref) - 6) <= 0.7, "%.2f dB" % (g - ref))
        self.set("global.eq10.5", 0)

        # 10c) loudness: at -40 dB volume the bass at 50 Hz rises by > 5 dB
        self.set("global.volume_db", -40)
        off50, _ = level("dash_l", 50)
        self.set("global.loudness", True)
        on50, _ = level("dash_l", 50)
        on1k, _ = level("dash_l", 1000)
        self.set("global.loudness", False)
        off1k, _ = level("dash_l", 1000)
        self.set("global.volume_db", 0)
        check("loudness bass boost at -40 dB", on50 - off50 > 5, "+%.1f dB at 50 Hz" % (on50 - off50))
        check("loudness keeps 1 kHz", abs(on1k - off1k) <= 1.0, "%.2f dB" % (on1k - off1k))

        # 10d) available=false silences the channel
        self.set("channels.dash_l.available", False)
        g, mm = level("dash_l")
        other = rms_db(mm["front_door_l"])
        check("available false = silent", g < other - 60, "%.1f vs %.1f" % (g, other))
        self.set("channels.dash_l.available", True)

        # 11) balance and fader
        self.set("global.balance", 1)
        mm = self.rec.capture(sine(1000, left=True, right=True))
        lv = max(rms_db(mm[c]) for c in lefts)
        rv = rms_db(mm["dash_r"])
        check("balance full right", lv < rv - 60 and abs(rv - ref) <= 0.5,
              "left max %.1f, dash_r %.2f" % (lv, rv))
        self.set("global.balance", 0)
        self.set("global.fader", 1)
        mm = self.rec.capture(sine(1000, left=True, right=True))
        rear = [c for c in main if core.CH_INFO[c]["zone"] == "rear"]
        rv = max(rms_db(mm[c]) for c in rear)
        fv = rms_db(mm["dash_l"])
        check("fader full front", rv < fv - 60 and abs(fv - ref) <= 0.5,
              "rear max %.1f, dash_l %.2f" % (rv, fv))
        self.set("global.fader", 0)

        # 12b) output mapping swap (from the app): dash_l -> RL, pillar_l gets FL
        r = self.c.call("set", path="channels.dash_l.output", value="RL")
        time.sleep(2.5)                      # chain process restarts
        self.refresh_map()
        ok_map = r["ok"] and self.rec.mapping["dash_l"] == "RL" and \
            self.rec.mapping["pillar_l"] == "FL"
        assert self.c.call("test_tone", channel="dash_l", kind="sine", freq=1000)["ok"]
        time.sleep(0.3)
        raw = self.rec.capture(None)
        assert self.c.call("test_tone", channel=None)["ok"]
        # raw is keyed by the NEW mapping: dash_l's data is the RL jack
        own = rms_db(raw["dash_l"])
        worst = max(rms_db(v) for k, v in raw.items() if k != "dash_l")
        check("mapping swap dash_l -> RL", ok_map and own > -45 and worst < own - 60,
              "RL %.1f dBFS, others max %.1f" % (own, worst))
        assert self.c.call("reset_mapping")["ok"]
        time.sleep(2.5)
        self.refresh_map()
        check("reset_mapping", self.rec.mapping["dash_l"] == "FL", str(self.rec.mapping["dash_l"]))

        # 12) sub_center = mono sum (+ its LPF)
        if not self.small:
            skip("sub_center mono sum", "small card not connected")
            skip("sub_center lpf", "small card not connected")
        else:
            mm = self.rec.capture(sine(1000, left=True, right=False))
            g = rms_db(mm["sub_center"])
            check("sub_center mono sum (L only)", abs((g - ref) + 6.02) <= 0.5,
                  "%.2f dB vs L channel" % (g - ref))
            self.set("channels.sub_center.lpf.freq", 120)
            self.set("channels.sub_center.lpf.on", True)
            mm = self.rec.capture(sine(1000, left=True, right=True))
            g2 = rms_db(mm["sub_center"])
            check("sub_center lpf 120 Hz at 1 kHz", g2 < ref - 40,
                  "%.1f dB vs ref" % (g2 - ref))


# -------------------------------------------------------------- hw mute ---
def hw_mute(on):
    """Mute (on=True) or force back on (on=False) every playback switch of the
    USB cards. Restoring always switches ON (the production state), it never
    restores a saved 'off' and never runs `alsactl store`."""
    import alsa_mixer
    res = alsa_mixer.set_playback_switches(not on)
    bad = [r for r in res if not r[2]]
    if bad:
        print("WARNING mixer: %r" % bad, flush=True)
    return res


def music_playing():
    r = run(["pw-dump", "--no-colors"])
    try:
        objs = json.loads(r.stdout)
    except ValueError:
        return False
    for o in objs:
        p = (o.get("info") or {}).get("props") or {}
        if (p.get("media.class") == "Stream/Output/Audio"
                and str(p.get("node.name", "")).startswith("bluez")
                and (o.get("info") or {}).get("state") == "running"):
            return True
    return False


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--force", action="store_true", help="run even if music is playing")
    ap.add_argument("--quick", action="store_true", help="tone isolation on 2 channels only")
    a = ap.parse_args()
    if music_playing() and not a.force:
        print("music is playing over bluetooth, pause it (or --force)")
        return 2
    store = core.sanitize_store(dsp_api.Persist("/boot/firmware/zvukar/config.json").load())
    cli = TcpClient()
    st = cli.call("get_state")["state"]
    small = core.SMALL_NODE in run(["pw-cli", "ls", "Node"]).stdout
    backup = "_selftest_backup"
    cli.call("preset_save", name=backup)
    t0 = time.time()
    try:
        n = len(hw_mute(True))
        print("hw outputs muted (%d switches), small card: %s" % (n, small))
        if n == 0:
            raise RuntimeError("could not mute the card outputs, refusing to play")
        tester = Tester(cli, Recorder(store["mapping"], small), small)
        tester.refresh_map()
        tester.run_all(a.quick)
    except Exception as e:
        check("selftest crashed", False, repr(e))
    finally:
        # 1) speakers back on FIRST, whatever else fails afterwards
        for _ in range(3):
            if all(r[2] for r in hw_mute(False)):
                break
            time.sleep(1)
        # 2) DSP settings back (fresh connection if the old one broke)
        steps = [("test_tone", {"channel": None}), ("preset_load", {"name": backup}),
                 ("preset_delete", {"name": backup}),
                 ("set", {"path": "global.volume_db", "value": st["global"]["volume_db"]}),
                 ("set", {"path": "global.mute", "value": st["global"]["mute"]})]
        if st["active_preset"]:
            steps.append(("preset_load", {"name": st["active_preset"]}))
        for c in st["channels"]:              # original speaker -> jack mapping
            if c.get("output") in core.STARTECH_POSITIONS:
                steps.append(("set", {"path": "channels.%s.output" % c["id"],
                                      "value": c["output"]}))
        for cmd, kw in steps:
            try:
                cli.call(cmd, **kw)
            except Exception:
                try:
                    cli.close()
                except Exception:
                    pass
                try:
                    cli = TcpClient()
                    cli.call(cmd, **kw)
                except Exception as e:
                    print("WARNING restore %s failed: %r" % (cmd, e), flush=True)
        try:
            cli.close()
        except Exception:
            pass
        for f in os.listdir(TMP):
            os.remove(os.path.join(TMP, f))
        os.rmdir(TMP)
    n_fail = sum(1 for r in RESULTS if r[1] == "FAIL")
    print("\n%-34s %-5s %s" % ("test", "stav", "detail"))
    for r in RESULTS:
        print("%-34s %-5s %s" % r)
    print("\n%d PASS, %d FAIL, %d SKIP (%.0f s)" % (
        sum(1 for r in RESULTS if r[1] == "PASS"), n_fail,
        sum(1 for r in RESULTS if r[1] == "SKIP"), time.time() - t0))
    return 1 if n_fail else 0


if __name__ == "__main__":
    sys.exit(main())
