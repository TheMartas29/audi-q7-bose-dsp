import math
import os
import sys
import tempfile
import threading
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import chime  # noqa: E402
import dsp_api  # noqa: E402

RATE = 8000          # low rate keeps the pure python render fast in tests
PEAK = 0.8 * 10 ** (-14 / 20)


def reference(notes, dur, att, dec, stagger, rate=RATE):
    """The generator Owner approved in the car, written out plainly."""
    n = int(round(dur * rate))
    out = [0.0] * n
    for k, m in enumerate(notes):
        f = 440 * 2 ** ((m - 69) / 12)
        for i in range(n):
            t = i / rate - k * stagger
            if t < 0:
                continue
            env = min(1, t / att) * math.exp(-max(0, t - att) * dec)
            out[i] += env * (math.sin(2 * math.pi * f * t)
                             + 0.2 * math.sin(2 * math.pi * f * 1.003 * t))
    fade = int(round(0.3 * rate))
    for i in range(n):
        out[i] *= min(1.0, (n - 1 - i) / fade)
    top = max(abs(v) for v in out)
    return [v * PEAK / top for v in out]


APPROVED = {
    "ready": ((48, 55, 64, 71, 74), 2.6, 0.6, 1.4, 0.0),
    "connected": ((55, 62, 71, 78), 1.4, 0.25, 2.2, 0.07),
    "disconnected": ((69, 64, 60, 57), 1.5, 0.25, 2.0, 0.09),
}


class TestRender(unittest.TestCase):
    def test_exactly_the_approved_sounds(self):
        self.assertEqual(set(chime.CHIMES), set(APPROVED))
        for kind, args in APPROVED.items():
            s = chime.render(kind, rate=RATE)
            ref = reference(*args)
            self.assertEqual(len(s), len(ref), kind)
            # stagger rounds to whole samples, so compare to 1e-3 of full scale
            self.assertLess(max(abs(a - b) for a, b in zip(s, ref)), 1e-3, kind)

    def test_length_peak_and_no_clicks(self):
        for kind, spec in chime.CHIMES.items():
            s = chime.render(kind, rate=RATE)
            self.assertEqual(len(s), int(round(spec["length"] * RATE)), kind)
            peak = max(abs(v) for v in s)
            self.assertAlmostEqual(peak, PEAK, places=9)
            self.assertAlmostEqual(20 * math.log10(peak), -15.94, places=2)
            self.assertEqual(s[0], 0.0, kind)                  # starts silent
            self.assertEqual(s[-1], 0.0, kind)                 # ends silent
            k = int(0.005 * RATE)                              # soft edges
            self.assertLess(max(abs(v) for v in s[:k]), 0.05 * peak, kind)
            self.assertLess(max(abs(v) for v in s[-k:]), 0.05 * peak, kind)
            jump = max(abs(a - b) for a, b in zip(s, s[1:]))
            self.assertLess(jump, 0.9 * peak, kind)

    def test_wav(self):
        with tempfile.TemporaryDirectory() as d:
            p = chime.write_wav(os.path.join(d, "c.wav"), "connected", rate=RATE)
            with wave.open(p) as w:
                self.assertEqual((w.getnchannels(), w.getsampwidth(), w.getframerate()),
                                 (2, 2, RATE))
                self.assertEqual(w.getnframes(), int(round(1.4 * RATE)))
                data = w.readframes(w.getnframes())
            self.assertFalse(os.path.exists(p + ".tmp"))
            import struct
            vals = struct.unpack("<%dh" % (len(data) // 2), data)
            self.assertEqual(vals[0::2], vals[1::2])          # L = R
            self.assertLessEqual(max(abs(v) for v in vals), round(PEAK * 32767))


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t

    def sleep(self, s):
        self.t += s


def mk(enabled=True, ready=True, music=False, busy=False, play_ok=True, marker=None,
       down=False):
    st = {"enabled": enabled, "ready": ready, "music": music, "busy": busy,
          "down": down, "played": []}
    clk = Clock()

    def play(kind):
        st["played"].append(kind)
        return play_ok

    def is_ready():
        r = st["ready"]
        return r(clk.t) if callable(r) else r

    ch = chime.Chimes(lambda: st["enabled"], play, is_ready, lambda: st["music"],
                      busy=lambda: st["busy"], shutting_down=lambda: st["down"],
                      marker=marker, log=lambda m: None, clock=clk, sleep=clk.sleep)
    return ch, st, clk


class TestBoot(unittest.TestCase):
    def test_once_per_boot(self):
        with tempfile.TemporaryDirectory() as d:
            marker = os.path.join(d, chime.BOOT_MARKER)
            ch, st, _ = mk(marker=marker)
            self.assertEqual(ch.boot(), "played")
            self.assertEqual(ch.boot(), "already")
            # service restarted in the same boot: the marker in tmpfs stays
            ch2, st2, _ = mk(marker=marker)
            self.assertEqual(ch2.boot(), "already")
            self.assertEqual(st["played"] + st2["played"], ["ready"])

    def test_waits_until_ready_to_connect(self):
        ch, st, clk = mk(ready=lambda t: t >= 6)
        self.assertEqual(ch.boot(timeout=45, poll=2), "played")
        self.assertEqual(st["played"], ["ready"])
        self.assertGreaterEqual(clk.t, 6)

    def test_gives_up_after_timeout(self):
        ch, st, clk = mk(ready=False)
        self.assertEqual(ch.boot(timeout=30, poll=2), "timeout")
        self.assertEqual(st["played"], [])
        self.assertLessEqual(clk.t, 30)

    def test_retries_failed_play_then_gives_up(self):
        ch, st, _ = mk(play_ok=False)
        self.assertEqual(ch.boot(timeout=10, poll=2), "timeout")
        self.assertGreater(len(st["played"]), 1)

    def test_flag_off(self):
        ch, st, _ = mk(enabled=False)
        self.assertEqual(ch.boot(), "disabled")
        self.assertEqual(st["played"], [])

    def test_quiet_when_music_plays(self):
        ch, st, _ = mk(music=True)
        self.assertEqual(ch.boot(), "music")
        self.assertEqual(ch.boot(), "already")
        self.assertEqual(st["played"], [])

    def test_not_during_test_tone(self):
        ch, st, _ = mk(busy=True)
        self.assertEqual(ch.boot(timeout=4, poll=2), "timeout")
        self.assertEqual(st["played"], [])

    def test_probe_errors_never_raise(self):
        def bad():
            raise RuntimeError("pipewire gone")
        ch = chime.Chimes(lambda: True, lambda k: True, bad, bad, log=lambda m: None,
                          clock=Clock(), sleep=lambda s: None)
        self.assertEqual(ch.boot(timeout=0), "timeout")


class TestPhone(unittest.TestCase):
    def test_connected(self):
        ch, st, _ = mk()
        self.assertEqual(ch.phone_connected("/org/bluez/hci0/dev_A"), "played")
        self.assertEqual(st["played"], ["connected"])

    def test_connected_skipped_when_music_or_test_tone(self):
        ch, st, _ = mk(music=True)
        self.assertEqual(ch.phone_connected("d"), "music")
        st["music"], st["busy"] = False, True
        self.assertEqual(ch.phone_connected("d"), "music")
        self.assertEqual(st["played"], [])

    def test_disconnected(self):
        ch, st, _ = mk()
        self.assertEqual(ch.phone_disconnected("d"), "played")
        self.assertEqual(st["played"], ["disconnected"])

    def test_no_disconnect_chime_on_shutdown(self):
        ch, st, _ = mk(down=True)
        self.assertEqual(ch.phone_disconnected("d"), "shutdown")
        self.assertEqual(st["played"], [])

    def test_flag_off(self):
        ch, st, _ = mk(enabled=False)
        self.assertEqual(ch.phone_connected("d"), "disabled")
        self.assertEqual(ch.phone_disconnected("d"), "disabled")
        self.assertEqual(st["played"], [])

    def test_cooldown_per_device_and_kind(self):
        ch, st, clk = mk()
        ch.phone_connected("a")
        clk.t += 5
        self.assertEqual(ch.phone_connected("a"), "cooldown")
        self.assertEqual(ch.phone_connected("b"), "played")
        self.assertEqual(ch.phone_disconnected("a"), "played")
        clk.t += chime.BT_COOLDOWN_S
        self.assertEqual(ch.phone_connected("a"), "played")


def summ(transports, connected=None, powered=True):
    return {"transports": dict(transports), "powered": powered, "ready": powered,
            "playing": False,
            "connected": set(transports.values()) if connected is None else set(connected)}


class TestBtWatcher(unittest.TestCase):
    def setUp(self):
        self.clk = Clock()
        self.w = chime.BtWatcher(settle=1.5, clock=self.clk)

    def step(self, s, dt=2):
        self.clk.t += dt
        return self.w.update(s)

    def test_existing_phone_at_start_is_quiet(self):
        self.assertEqual(self.w.update(summ({"/t0": "/d0"})), [])
        self.assertEqual(self.step(summ({"/t0": "/d0"})), [])

    def test_connect_after_settle(self):
        self.w.update(summ({}))
        self.assertEqual(self.step(summ({"/t1": "/da"})), [])
        self.assertEqual(self.step(summ({"/t1": "/da"})), [("connected", "/da")])
        self.assertEqual(self.step(summ({"/t1": "/da"})), [])

    def test_flap_before_settle_is_quiet(self):
        self.w.update(summ({}))
        self.step(summ({"/t1": "/da"}))
        self.assertEqual(self.step(summ({})), [])
        self.assertEqual(self.step(summ({})), [])

    def test_disconnect(self):
        self.w.update(summ({"/t1": "/da"}))
        # transport goes first, the ACL a moment later
        self.assertEqual(self.step(summ({}, connected={"/da"})), [])
        self.assertEqual(self.step(summ({}, connected=set())), [("disconnected", "/da")])

    def test_disconnect_while_other_phone_on_audio_is_quiet(self):
        """Priority phone took over and the other one got kicked."""
        self.w.update(summ({"/tb": "/db"}))
        self.step(summ({"/tb": "/db", "/ta": "/da"}))
        out = self.step(summ({"/ta": "/da"}, connected={"/da"}))
        out += self.step(summ({"/ta": "/da"}, connected={"/da"}))
        self.assertEqual(out, [("connected", "/da")])

    def test_kicked_phone_flapping_is_quiet(self):
        """Priority phone plays, the kicked phone keeps reconnecting: the
        agent drops it at Connected=True (no transport) or at worst 0.5 s
        after its transport shows up. Never a chime."""
        self.w.update(summ({"/ta": "/da"}))
        out = []
        for _ in range(5):
            out += self.step(summ({"/ta": "/da"}, connected={"/da", "/db"}), dt=1)
            out += self.step(summ({"/ta": "/da", "/tb": "/db"},
                                  connected={"/da", "/db"}), dt=0.5)
            out += self.step(summ({"/ta": "/da"}, connected={"/da"}), dt=0.5)
            out += self.step(summ({"/ta": "/da"}, connected={"/da"}), dt=2)
        self.assertEqual(out, [])

    def test_shutdown_adapter_off_is_quiet(self):
        self.w.update(summ({"/t1": "/da"}))
        self.assertEqual(self.step(summ({}, connected=set(), powered=False)), [])
        self.assertEqual(self.step(summ({}, connected=set())), [])

    def test_bluez_gone_is_quiet(self):
        self.w.update(summ({"/t1": "/da"}))
        self.assertEqual(self.step(None), [])

    def test_a2dp_off_but_phone_still_connected_gives_up(self):
        self.w.update(summ({"/t1": "/da"}))
        for _ in range(8):
            self.assertEqual(self.step(summ({}, connected={"/da"})), [])
        self.assertEqual(self.step(summ({}, connected=set())), [])

    def test_watch_bt_loop(self):
        snaps = [summ({}), summ({"/t1": "/da"}), summ({"/t1": "/da"}), "boom",
                 summ({}, connected=set())]
        stop = threading.Event()
        got = []

        class Ch:
            def phone_connected(self, dev):
                got.append(("c", dev))

            def phone_disconnected(self, dev):
                got.append(("d", dev))

        def source():
            if not snaps:
                stop.set()
                return None
            s = snaps.pop(0)
            if s == "boom":
                raise RuntimeError("bluez restarted")
            return s
        first = []
        chime.watch_bt(Ch(), source, stop, poll=0.8, log=lambda m: None,
                       on_connected=first.append)
        self.assertEqual(got, [("c", "/da"), ("d", "/da")])
        self.assertEqual(first, ["/da"])


class TestOptionFlag(unittest.TestCase):
    def mk(self, persist=None):
        api = dsp_api.DspApi(dsp_api.FakeBackend(), persist, event_batch_s=None)
        api.start()
        ev = []
        api.add_listener(ev.append)
        return api, ev

    def test_default_on_and_in_state(self):
        api, _ = self.mk()
        self.assertTrue(api.chimes_enabled())
        self.assertEqual(api.state()["options"], {"chimes": True})

    def test_set_flag(self):
        api, ev = self.mk()
        seq = api.state()["seq"]
        r = api.handle({"id": 2, "cmd": "set", "path": "options.chimes", "value": False})
        self.assertEqual(r, {"id": 2, "ok": True})
        self.assertFalse(api.chimes_enabled())
        self.assertEqual(ev, [{"event": "changed", "path": "options.chimes", "value": False}])
        self.assertEqual(api.state()["seq"], seq + 1)
        ev.clear()
        api.handle({"id": 3, "cmd": "set", "path": "options.chimes", "value": False})
        self.assertEqual(ev, [])                    # no change, no event

    def test_bad_values(self):
        api, _ = self.mk()
        for path, v in (("options.chimes", 1), ("options.nope", True)):
            self.assertFalse(api.handle({"id": 1, "cmd": "set", "path": path,
                                         "value": v})["ok"])

    def test_not_touched_by_presets_and_reset(self):
        api, _ = self.mk()
        api.handle({"id": 1, "cmd": "preset_save", "name": "x"})
        api.handle({"id": 2, "cmd": "set", "path": "options.chimes", "value": False})
        self.assertEqual(api.state()["active_preset"], "x")   # not a sound change
        api.handle({"id": 3, "cmd": "preset_load", "name": "x"})
        api.handle({"id": 4, "cmd": "reset_defaults"})
        self.assertFalse(api.chimes_enabled())

    def test_persisted(self):
        with tempfile.TemporaryDirectory() as d:
            p = dsp_api.Persist(os.path.join(d, "config.json"))
            api, _ = self.mk(p)
            api.handle({"id": 1, "cmd": "set", "path": "options.chimes", "value": False})
            api.save_now()
            self.assertFalse(self.mk(p)[0].chimes_enabled())
            p.save({"v": 1})                         # old config: default on
            self.assertTrue(self.mk(p)[0].chimes_enabled())

    def test_busy_during_test_tone(self):
        api, _ = self.mk()
        self.assertFalse(api.busy())
        api.handle({"id": 1, "cmd": "test_tone", "channel": "dash_l"})
        self.assertTrue(api.busy())
        api.handle({"id": 2, "cmd": "test_tone", "channel": None})
        self.assertFalse(api.busy())


if __name__ == "__main__":
    unittest.main()
