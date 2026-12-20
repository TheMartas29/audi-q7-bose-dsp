import json
import math
import os
import sys
import tempfile
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import dsp_api  # noqa: E402
import dsp_core as core  # noqa: E402
import audidsp_proto as proto  # noqa: E402


def mk(small=True, persist=None, **kw):
    be = dsp_api.FakeBackend(small=small)
    kw.setdefault("event_batch_s", None)        # deliver events synchronously
    api = dsp_api.DspApi(be, persist, **kw)
    api.start()
    ev = []
    api.add_listener(ev.append)
    return api, be, ev


class TestApi(unittest.TestCase):
    def test_get_state(self):
        api, be, ev = mk()
        r = api.handle({"id": 1, "cmd": "get_state"})
        self.assertTrue(r["ok"])
        self.assertEqual(proto.validate_state(r["state"]), [])
        self.assertEqual(len(be.confs), 1)

    def test_bad_messages(self):
        api, be, ev = mk()
        self.assertFalse(api.handle({"cmd": "get_state"})["ok"])
        self.assertFalse(api.handle({"id": True, "cmd": "get_state"})["ok"])
        self.assertEqual(api.handle({"id": 3, "cmd": "nope"}),
                         {"id": 3, "ok": False, "error": "unknown cmd"})
        r = api.handle({"id": 4, "cmd": "set", "path": "global.volume_db", "value": 5})
        self.assertFalse(r["ok"])
        self.assertIn("range", r["error"])
        self.assertFalse(api.handle({"id": 5, "cmd": "set", "path": "global.volume_db"})["ok"])

    def test_set_applies_live_diff_and_events(self):
        api, be, ev = mk()
        r = api.handle({"id": 2, "cmd": "set", "path": "global.volume_db", "value": -10})
        self.assertEqual(r, {"id": 2, "ok": True})
        self.assertEqual(ev, [{"event": "changed", "path": "global.volume_db", "value": -10.0}])
        main_calls = [p for c, p in be.calls if c == "main"]
        self.assertEqual(len(main_calls), 1)
        self.assertTrue(all("_mix:Gain" in k for k in main_calls[0]))
        self.assertEqual(api.state()["seq"], 1)
        be.calls.clear()
        api.handle({"id": 3, "cmd": "set", "path": "channels.dash_l.hpf.freq", "value": 300})
        keys = set(be.calls[0][1])
        self.assertTrue(keys and all(k.startswith("dash_l_hp") for k in keys))
        n = len(be.calls)
        api.handle({"id": 4, "cmd": "set", "path": "channels.dash_l.hpf.freq", "value": 300})
        self.assertEqual(len(be.calls), n)          # no change -> nothing sent

    def test_no_sub_without_small_card(self):
        api, be, ev = mk(small=False)
        api.handle({"id": 1, "cmd": "set", "path": "global.sub_db", "value": 3})
        self.assertFalse([c for c, _ in be.calls if c == "sub"])
        r = api.handle({"id": 2, "cmd": "test_tone", "channel": "sub_center", "kind": "pink"})
        self.assertFalse(r["ok"])
        be.small = True
        self.assertFalse(api.check_hardware())      # sub_center not available yet
        r = api.handle({"id": 3, "cmd": "set", "path": "channels.sub_center.available",
                        "value": True})
        self.assertTrue(r["ok"])
        self.assertIn("audi_dsp_sub_in", be.confs[-1])
        be.small = False
        self.assertTrue(api.check_hardware())
        be.small = True
        self.assertTrue(api.check_hardware())
        self.assertIn("audi_dsp_sub_in", be.confs[-1])

    def test_presets(self):
        api, be, ev = mk()
        api.handle({"id": 1, "cmd": "set", "path": "channels.dash_l.gain_db", "value": -12})
        api.handle({"id": 2, "cmd": "preset_save", "name": "můj"})
        st = api.state()
        self.assertIn("můj", st["presets"])
        self.assertEqual(st["active_preset"], "můj")
        api.handle({"id": 3, "cmd": "set", "path": "channels.dash_l.gain_db", "value": 0})
        self.assertIsNone(api.state()["active_preset"])
        ev.clear()
        api.handle({"id": 4, "cmd": "set", "path": "global.volume_db", "value": -33})
        r = api.handle({"id": 5, "cmd": "preset_load", "name": "můj"})
        self.assertTrue(r["ok"])
        st = api.state()
        self.assertEqual(st["channels"][0]["gain_db"], -12.0)
        self.assertEqual(st["global"]["volume_db"], -33.0)   # presets keep volume
        full = [e for e in ev if e.get("path") == ""]
        self.assertEqual(len(full), 1)
        self.assertEqual(proto.validate_state(full[0]["value"]), [])
        self.assertFalse(api.handle({"id": 6, "cmd": "preset_load", "name": "x"})["ok"])
        self.assertTrue(api.handle({"id": 7, "cmd": "preset_delete", "name": "můj"})["ok"])
        self.assertNotIn("můj", api.state()["presets"])
        self.assertEqual(api.state()["presets"], [])     # old defaults are built-ins now

    def test_reset_defaults(self):
        api, be, ev = mk()
        api.handle({"id": 1, "cmd": "set", "path": "global.bass_db", "value": 6})
        api.handle({"id": 2, "cmd": "reset_defaults"})
        self.assertEqual(api.state()["global"]["bass_db"], 0.0)

    def test_test_tone(self):
        api, be, ev = mk(test_auto_stop=0.2)
        r = api.handle({"id": 1, "cmd": "test_tone", "channel": "dash_r", "kind": "pink"})
        self.assertTrue(r["ok"])
        self.assertTrue(be.noise)
        self.assertEqual(be.applied["main"]["dash_r_mix:Gain 2"], 1.0)
        self.assertEqual(be.applied["main"]["dash_l_mix:Gain 1"], 0.0)
        time.sleep(0.4)
        self.assertFalse(be.noise)
        self.assertLess(be.applied["main"]["dash_r_mix:Gain 2"], 1.0)
        self.assertGreater(be.applied["main"]["dash_l_mix:Gain 1"], 0.0)
        self.assertFalse(be.music_muted)
        self.assertEqual(be.paused, 1)
        api.handle({"id": 11, "cmd": "test_tone", "channel": "dash_l", "kind": "pink"})
        self.assertTrue(be.music_muted)
        self.assertEqual(be.paused, 2)
        api.handle({"id": 12, "cmd": "test_tone", "channel": "dash_r", "kind": "sine"})
        self.assertEqual(be.paused, 2)            # switching channel: no new pause
        self.assertTrue(be.noise)                 # keeps the graph awake
        api.handle({"id": 13, "cmd": "test_tone", "channel": None})
        self.assertFalse(be.music_muted)
        r = api.handle({"id": 2, "cmd": "test_tone", "channel": "dash_r", "kind": "sine",
                        "freq": 30000})
        self.assertFalse(r["ok"])
        api.handle({"id": 3, "cmd": "test_tone", "channel": "dash_r", "kind": "sine",
                    "freq": 440})
        self.assertGreater(be.applied["main"]["tone:Ampl"], 0)
        api.handle({"id": 4, "cmd": "test_tone", "channel": None})
        self.assertEqual(be.applied["main"]["tone:Ampl"], 0.0)

    def test_persistence_roundtrip(self):
        with tempfile.TemporaryDirectory() as d:
            p = dsp_api.Persist(os.path.join(d, "z", "config.json"))
            api, be, ev = mk(persist=p, autosave=False)
            api.handle({"id": 1, "cmd": "set", "path": "global.treble_db", "value": 4})
            api.save_now()
            api.handle({"id": 2, "cmd": "set", "path": "global.treble_db", "value": 5})
            api.save_now()
            api2, _, _ = mk(persist=p)
            self.assertEqual(api2.state()["global"]["treble_db"], 5.0)
            with open(p.path, "w") as f:
                f.write("{broken")
            api3, _, _ = mk(persist=p)
            self.assertEqual(api3.state()["global"]["treble_db"], 4.0)   # from .bak

    def test_ble_allow_tofu(self):
        api, be, ev = mk()
        self.assertTrue(api.ble_allowed("AA"))
        self.assertTrue(api.ble_allowed("AA"))
        self.assertFalse(api.ble_allowed("BB"))
        self.assertNotIn("ble_allow", api.state())
        api.ble_reset_allow()
        self.assertTrue(api.ble_allowed("BB"))

    def test_ble_allow_next_admits_exactly_one_more(self):
        api, be, ev = mk()
        self.assertTrue(api.ble_allowed("PHONE"))
        self.assertFalse(api.ble_allowed("MAC"))
        api.store["ble_allow_next"] = True
        self.assertTrue(api.ble_allowed("MAC"))
        self.assertTrue(api.ble_allowed("PHONE"))
        self.assertFalse(api.ble_allowed("STRANGER"))
        self.assertNotIn("ble_allow_next", api.state())


if __name__ == "__main__":
    unittest.main()


class Boom(dsp_api.FakeBackend):
    def start_noise(self):
        raise PermissionError("no write")


class TestRobustness(unittest.TestCase):
    def test_exception_in_command_is_ok_false(self):
        api = dsp_api.DspApi(Boom(), log=lambda m: None)
        api.start()
        r = api.handle({"id": 9, "cmd": "test_tone", "channel": "dash_l", "kind": "pink"})
        self.assertEqual(r["id"], 9)
        self.assertFalse(r["ok"])
        self.assertIn("internal error", r["error"])
        self.assertTrue(api.handle({"id": 10, "cmd": "get_state"})["ok"])

    def test_link_worker_survives(self):
        from ble_gatt import Link
        api = dsp_api.DspApi(Boom(), log=lambda m: None)
        api.start()
        out = []
        link = Link(api, out.append, log=lambda m: None)
        link.subscribed = True
        api.handle = lambda msg: (_ for _ in ()).throw(RuntimeError("x"))
        link.jobs.put({"id": 1, "cmd": "get_state"})
        self.assertTrue(link.process_one(timeout=1))
        r = proto.Reassembler()
        msgs = [r.feed(p) for g in out for p in g]
        self.assertEqual([m for m in msgs if m][-1], {"id": 1, "ok": False,
                                                       "error": "internal error"})

    def test_startup_volume_cap(self):
        with tempfile.TemporaryDirectory() as d:
            p = dsp_api.Persist(os.path.join(d, "c.json"))
            doc = core.default_store()
            doc["global"]["volume_db"] = 0.0
            p.save(doc)
            api = dsp_api.DspApi(dsp_api.FakeBackend(), p, startup_volume_cap=-15)
            self.assertEqual(api.state()["global"]["volume_db"], -15.0)
            doc["global"]["volume_db"] = -30.0
            p.save(doc)
            api = dsp_api.DspApi(dsp_api.FakeBackend(), p, startup_volume_cap=-15)
            self.assertEqual(api.state()["global"]["volume_db"], -30.0)

    def test_save_failure_is_logged(self):
        logs = []
        p = dsp_api.Persist("/nonexistent/x/c.json", helper="/bin/false", log=logs.append)
        api = dsp_api.DspApi(dsp_api.FakeBackend(), p, log=logs.append)
        api.save_now()
        self.assertTrue(any("save FAILED" in m for m in logs))


class TestMapping(unittest.TestCase):
    def test_output_in_state(self):
        api, be, ev = mk()
        st = api.state()
        self.assertEqual(st["channels"][0]["output"], "FL")
        self.assertEqual(st["channels"][8]["output"], "small")
        self.assertEqual(proto.validate_state(st), [])

    def test_swap_keeps_permutation_and_rebuilds(self):
        api, be, ev = mk()
        n = len(be.confs)
        r = api.handle({"id": 1, "cmd": "set", "path": "channels.dash_l.output", "value": "RL"})
        self.assertTrue(r["ok"])
        st = api.state()
        out = {c["id"]: c["output"] for c in st["channels"]}
        self.assertEqual(out["dash_l"], "RL")
        self.assertEqual(out["pillar_l"], "FL")          # had RL, got the old FL
        self.assertEqual(sorted(v for k, v in out.items() if k != "sub_center"),
                         sorted(core.STARTECH_POSITIONS))
        self.assertEqual(len(be.confs), n + 1)
        self.assertEqual(ev[-1]["path"], "")
        self.assertEqual(ev[-1]["value"]["channels"][0]["output"], "RL")
        # same value again: nothing happens
        api.handle({"id": 2, "cmd": "set", "path": "channels.dash_l.output", "value": "RL"})
        self.assertEqual(len(be.confs), n + 1)

    def test_bad_outputs(self):
        api, be, ev = mk()
        for path, v in (("channels.sub_center.output", "FL"), ("channels.dash_l.output", "XX"),
                        ("channels.dash_l.output", 3)):
            self.assertFalse(api.handle({"id": 1, "cmd": "set", "path": path, "value": v})["ok"])

    def test_reset_mapping_and_persist(self):
        with tempfile.TemporaryDirectory() as d:
            p = dsp_api.Persist(os.path.join(d, "c.json"))
            api, be, ev = mk(persist=p, autosave=False)
            api.handle({"id": 1, "cmd": "set", "path": "channels.dash_r.output", "value": "SR"})
            api.save_now()
            api2, _, _ = mk(persist=p)
            self.assertEqual(api2.state()["channels"][1]["output"], "SR")
            self.assertTrue(api2.handle({"id": 2, "cmd": "reset_mapping"})["ok"])
            self.assertEqual(api2.state()["channels"][1]["output"], "FR")

    def test_presets_do_not_carry_mapping(self):
        api, be, ev = mk()
        api.handle({"id": 1, "cmd": "preset_save", "name": "x"})
        api.handle({"id": 2, "cmd": "set", "path": "channels.dash_l.output", "value": "RR"})
        api.handle({"id": 3, "cmd": "preset_load", "name": "x"})
        self.assertEqual(api.state()["channels"][0]["output"], "RR")
        self.assertNotIn("output", api.store["presets"]["x"]["channels"][0])

    # mapování z auta 2026-12-13 (cinche FRONT/SIDE na VEVOR 1 prohozené)
    CAR_MAP = {"dash_l": "SL", "dash_r": "SR", "front_door_l": "FL", "front_door_r": "FR",
               "rear_door_l": "FC", "rear_door_r": "LFE", "pillar_l": "RL", "pillar_r": "RR"}

    def _car_api(self, persist=None):
        here = os.path.dirname(__file__)
        with open(os.path.join(here, "..", "..", "..", "docs", "zvukar_profily.json"),
                  encoding="utf-8") as f:
            profiles = json.load(f)
        api, be, ev = mk(persist=persist, profiles=profiles, autosave=False, log=lambda m: None)
        for chid, pos in self.CAR_MAP.items():
            self.assertTrue(api.handle({"id": 1, "cmd": "set",
                                        "path": "channels.%s.output" % chid, "value": pos})["ok"])
        self.assertEqual(api.store["mapping"], self.CAR_MAP)
        return api, be

    def test_car_mapping_survives_profiles_reset_and_reload(self):
        """Nic kromě set .output a reset_mapping nesmí změnit mapování (hlášení: předek/zadek)."""
        with tempfile.TemporaryDirectory() as d:
            p = dsp_api.Persist(os.path.join(d, "c.json"))
            api, be = self._car_api(p)
            self.assertTrue(api.builtin)
            for b in api.builtin:
                self.assertTrue(api.handle({"id": 2, "cmd": "preset_load", "name": b["id"]})["ok"])
                self.assertEqual(api.store["mapping"], self.CAR_MAP, b["id"])
            api.handle({"id": 3, "cmd": "preset_save", "name": "_ble_backup"})
            self.assertTrue(api.handle({"id": 4, "cmd": "reset_defaults"})["ok"])
            api.handle({"id": 5, "cmd": "preset_load", "name": "_ble_backup"})
            api.handle({"id": 6, "cmd": "preset_delete", "name": "_ble_backup"})
            self.assertEqual(api.store["mapping"], self.CAR_MAP)
            # starý config se starými presety všichni/řidič (migrace v 92117e7)
            doc = dict(api.store, presets={"všichni": {}, "řidič": {}}, active_preset="řidič")
            p.save(doc)
            api2, _ = mk(persist=p, profiles={"profiles": [{"id": "vsichni"}, {"id": "ridic"}]},
                         log=lambda m: None)[:2]
            self.assertEqual(api2.store["mapping"], self.CAR_MAP)
            out = {c["id"]: c["output"] for c in api2.state()["channels"]}
            self.assertEqual({k: out[k] for k in self.CAR_MAP}, self.CAR_MAP)

    def test_fader_front_drives_front_zone_outputs(self):
        """Celá cesta: fader +1 ztlumí jen výstupy zadních kanálů (podle mapování v configu)."""
        api, be = self._car_api()
        api.handle({"id": 1, "cmd": "set", "path": "global.fader", "value": 1.0})
        ctl = core.control_values(api.store)["main"]
        conf = core.generate_conf(api.store, small_present=False)
        pos_line = [ln for ln in conf.splitlines() if "audio.position" in ln and "FC" in ln][0]
        out_line = [ln for ln in conf.splitlines() if ln.strip().startswith("outputs")][0]
        positions = pos_line.split("[")[1].split("]")[0].split()
        outs = [o.strip('"').split("_dly")[0] for o in out_line.split("[")[1].split("]")[0].split()]
        by_pos = dict(zip(positions, outs))
        for chid, pos in self.CAR_MAP.items():
            self.assertEqual(by_pos[pos], chid)
            loud = ctl[chid + "_mix:Gain 1"] + ctl[chid + "_mix:Gain 2"] > 0
            self.assertEqual(loud, core.CH_INFO[chid]["zone"] == "front", chid)


class TestFaderExtremes(unittest.TestCase):
    def test_full_fader_balance_finite_and_in_range(self):
        import math
        for f in (-1.0, 1.0):
            for b in (-1.0, 1.0):
                st = core.default_store()
                st["global"].update(fader=f, balance=b, volume_db=-60, sub_db=-20)
                for chain in core.control_values(st).values():
                    for k, v in chain.items():
                        self.assertTrue(math.isfinite(v), k)
                        self.assertEqual(core.safe_control(k, v), v, k)

    def test_safe_control_cleans(self):
        self.assertEqual(core.safe_control("x_mix:Gain 1", float("nan")), 0.0)
        self.assertEqual(core.safe_control("x_hp1:b0", float("inf")), 1.0)
        self.assertEqual(core.safe_control("x_hp1:a1", -50), -9.99)
        self.assertEqual(core.safe_control("x_dly:Delay (s)", 1), core.MAX_DELAY_S)
        self.assertNotIn("nan", core.pw_props_arg({"x_mix:Gain 1": float("nan")}))


PROFILES = {"profiles": [
    {"id": "jazz", "name": "jazz", "eq10": [2, 1, 0, 0, 0, 0, 0, 1, 2, 2], "loudness": True,
     "global": {"bass_db": 2, "volume_db": 0, "mute": True},
     "channels": {"dash_l": {"gain_db": -3, "delay_ms": 1.5, "hpf": {"on": True, "freq": 120},
                             "lpf": {"on": False, "freq": 20000}},
                  "nope": {"gain_db": 0}, "pillar_r": {"gain_db": 99}}},
    {"id": "bad", "name": "bad", "eq10": [1, 2]},
    {"name": "no id"}]}


class TestEvents(unittest.TestCase):
    def test_coalesce(self):
        c = lambda p, v: {"event": "changed", "path": p, "value": v}  # noqa: E731
        st = {"event": "status"}
        out = dsp_api.coalesce_events([("a", c("x", 1)), (None, st), ("b", c("y", 1)),
                                       ("a", c("x", 2))])
        self.assertEqual(out, [(None, st), ("b", c("y", 1)), ("a", c("x", 2))])
        out = dsp_api.coalesce_events([("a", c("x", 1)), (None, c("", {})), ("a", c("y", 3))])
        self.assertEqual(out, [(None, c("", {})), ("a", c("y", 3))])

    def test_batched_and_not_echoed(self):
        api = dsp_api.DspApi(dsp_api.FakeBackend(), event_batch_s=0.05)
        api.start()

        class Client:
            def __init__(self):
                self.got = []

            def event(self, m):
                self.got.append(m)

            def skip_own_echo(self):
                return True
        a, b = Client(), Client()
        api.add_listener(a.event)
        api.add_listener(b.event)
        t0 = time.monotonic()
        for v in range(-40, -20):          # a slider: 20 sets
            self.assertTrue(api.handle({"id": 1, "cmd": "set", "path": "global.volume_db",
                                        "value": v}, origin=a)["ok"])
        self.assertLess((time.monotonic() - t0) / 20, 0.015)   # set -> ok < 15 ms
        self.assertEqual(a.got + b.got, [])                      # nothing sent yet
        time.sleep(0.2)
        self.assertEqual(a.got, [])                              # no echo to the sender
        self.assertEqual(b.got, [{"event": "changed", "path": "global.volume_db",
                                  "value": -21.0}])              # one, last value
        api.handle({"id": 2, "cmd": "preset_save", "name": "p"}, origin=a)
        api.handle({"id": 3, "cmd": "preset_load", "name": "p"}, origin=a)
        time.sleep(0.2)
        full = [m for m in a.got if m.get("path") == ""]
        self.assertEqual(len(full), 1)                           # full state once, to all
        self.assertEqual(len([m for m in b.got if m.get("path") == ""]), 1)
        a.got.clear()
        api.handle({"id": 4, "cmd": "set", "path": "global.bass_db", "value": 2}, origin=a)
        time.sleep(0.2)                  # side effects of own set still reach the sender
        self.assertEqual(a.got, [{"event": "changed", "path": "active_preset", "value": None}])


class TestAsyncPush(unittest.TestCase):
    def test_ok_before_apply_and_coalesced(self):
        be = dsp_api.FakeBackend()
        api = dsp_api.DspApi(be, event_batch_s=None, push_async=True)
        api.start()
        be.calls.clear()
        t0 = time.monotonic()
        for v in range(-40, -10):          # 30 sets as fast as possible
            api.handle({"id": 1, "cmd": "set", "path": "global.volume_db", "value": v})
        per_set = (time.monotonic() - t0) / 30
        self.assertLess(per_set, 0.005)    # no coefficient maths in the handler
        self.assertTrue(api.wait_pushed())
        self.assertLess(len(be.calls), 10)                       # merged, max 30/s
        want = core.control_values(api.store)["main"]
        self.assertEqual(api._applied["main"], want)                    # last value wins
        for k, v in be.applied["main"].items():
            self.assertAlmostEqual(v, want[k], places=6)

    def test_start_during_push_keeps_newest(self):
        be = dsp_api.FakeBackend()
        api = dsp_api.DspApi(be, event_batch_s=None, push_async=True)
        api.start()
        api.handle({"id": 1, "cmd": "set", "path": "channels.dash_l.gain_db", "value": -20})
        api.start()
        api.handle({"id": 2, "cmd": "set", "path": "channels.dash_l.gain_db", "value": -10})
        self.assertTrue(api.wait_pushed())
        self.assertEqual(api._applied["main"], core.control_values(api.store)["main"])


class TestNewFeatures(unittest.TestCase):
    def test_eq10_paths_and_state(self):
        api, be, ev = mk()
        st = api.state()
        self.assertEqual(st["global"]["eq10"], [0.0] * 10)
        self.assertFalse(st["global"]["loudness"])
        self.assertTrue(api.handle({"id": 1, "cmd": "set", "path": "global.eq10.3",
                                    "value": 4})["ok"])
        self.assertEqual(api.state()["global"]["eq10"][3], 4.0)
        self.assertIn({"event": "changed", "path": "global.eq10.3", "value": 4.0}, ev)
        self.assertIn({"event": "changed", "path": "preamp_db", "value": -4.0}, ev)
        self.assertEqual(api.state()["preamp_db"], -4.0)
        for path, v in (("global.eq10.10", 1), ("global.eq10.3", 13), ("global.eq10", [1]),
                        ("global.eq10.x", 1)):
            self.assertFalse(api.handle({"id": 2, "cmd": "set", "path": path, "value": v})["ok"])
        self.assertTrue(api.handle({"id": 3, "cmd": "set", "path": "global.eq10",
                                    "value": [1] * 10})["ok"])
        keys = set(be.calls[-1][1])
        self.assertTrue(all(k.startswith(("inL_eq", "inR_eq")) for k in keys))

    def test_loudness_curve(self):
        g = core.default_store()["global"]
        g["loudness"] = True
        for vol, exp in ((-60, 8.0), (-40, 8.0), (-25, 4.0), (-10, 0.0), (0, 0.0)):
            g["volume_db"] = vol
            self.assertAlmostEqual(core.loudness_boost(g)[0], exp, places=6)
        g["volume_db"] = -40
        self.assertAlmostEqual(core.loudness_boost(g)[1], 3.0)
        g["loudness"] = False
        self.assertEqual(core.loudness_boost(g), (0.0, 0.0))

    def test_loudness_follows_volume_live(self):
        api, be, ev = mk()
        api.handle({"id": 1, "cmd": "set", "path": "global.loudness", "value": True})
        be.calls.clear()
        api.handle({"id": 2, "cmd": "set", "path": "global.volume_db", "value": -50})
        keys = set(be.calls[0][1])
        self.assertTrue(any(k.startswith("inL_ldb") for k in keys))

    def test_builtin_presets(self):
        be = dsp_api.FakeBackend()
        api = dsp_api.DspApi(be, profiles=PROFILES, log=lambda m: None, event_batch_s=None)
        api.start()
        st = api.state()
        self.assertEqual(st["builtin_presets"], [{"id": "jazz", "name": "jazz"},
                                                 {"id": "bad", "name": "bad"}])
        api.handle({"id": 1, "cmd": "set", "path": "channels.dash_l.mute", "value": True})
        api.handle({"id": 2, "cmd": "set", "path": "global.volume_db", "value": -33})
        self.assertTrue(api.handle({"id": 3, "cmd": "preset_load", "name": "jazz"})["ok"])
        st = api.state()
        self.assertEqual(st["global"]["eq10"][0], 2.0)
        self.assertTrue(st["global"]["loudness"])
        self.assertEqual(st["global"]["bass_db"], 2.0)
        self.assertEqual(st["global"]["volume_db"], -33.0)    # volume untouched
        self.assertFalse(st["global"]["mute"])
        d = st["channels"][0]
        self.assertEqual((d["gain_db"], d["delay_ms"], d["hpf"]["freq"]), (-3.0, 1.5, 120.0))
        self.assertTrue(d["mute"])                             # channel mute kept
        self.assertEqual(st["channels"][7]["gain_db"], 0.0)    # profile gain capped at 0 dB
        self.assertEqual(st["active_preset"], "jazz")
        self.assertFalse(api.handle({"id": 4, "cmd": "preset_save", "name": "jazz"})["ok"])
        self.assertFalse(api.handle({"id": 5, "cmd": "preset_delete", "name": "jazz"})["ok"])
        self.assertTrue(api.handle({"id": 6, "cmd": "preset_load", "name": "bad"})["ok"])

    def test_available_mutes_and_survives(self):
        api, be, ev = mk()
        st = api.state()
        self.assertFalse(st["channels"][8]["available"])
        self.assertTrue(st["channels"][0]["available"])
        self.assertEqual(core.control_values(api.store)["sub"]["sub_center_mix:Gain 1"], 0.0)
        api.handle({"id": 1, "cmd": "set", "path": "channels.dash_l.available", "value": False})
        self.assertEqual(be.applied["main"]["dash_l_mix:Gain 1"], 0.0)
        api.handle({"id": 2, "cmd": "reset_defaults"})
        self.assertFalse(api.state()["channels"][0]["available"])
        api.handle({"id": 3, "cmd": "preset_save", "name": "p"})
        api.handle({"id": 4, "cmd": "set", "path": "channels.dash_l.available", "value": True})
        api.handle({"id": 5, "cmd": "preset_load", "name": "p"})
        self.assertTrue(api.state()["channels"][0]["available"])  # load keeps available

    def test_preamp_headroom(self):
        g = core.default_sound()["global"]
        self.assertEqual(str(core.preamp_db(g)), "0.0")          # not -0.0 in JSON
        g["eq10"] = [-6, 2, 5, 1, 0, 0, 0, 0, 0, -3]
        self.assertEqual(core.preamp_db(g), -5.0)
        # gain at 1 kHz (flat bands) drops by exactly the preamp
        b0, b1, b2, a0, a1, a2 = core.input_coefs(g)["eq0"]
        self.assertAlmostEqual((b0 + b1 + b2) / (1 + a1 + a2),
                               core.db(-5.0) * core.db(-6.0), places=4)

    def test_legacy_presets_become_builtin(self):
        doc = core.default_store()
        snd = core.preset_from_state(doc)
        doc["presets"] = {"všichni": snd, "řidič": snd, "můj": snd}
        doc["active_preset"] = "řidič"
        out = core.sanitize_store(doc, {"ridic": 1, "vsichni": 1})
        self.assertEqual(list(out["presets"]), ["můj"])
        self.assertEqual(out["active_preset"], "ridic")
        out = core.sanitize_store(doc)              # no profiles file: keep them
        self.assertEqual(sorted(out["presets"]), ["můj", "všichni", "řidič"])

    def test_real_profiles_file(self):
        path = os.path.join(os.path.dirname(__file__), "..", "..", "..", "docs",
                            "zvukar_profily.json")
        if not os.path.exists(path):
            self.skipTest("docs/zvukar_profily.json missing")
        with open(path, encoding="utf-8") as f:
            doc = json.load(f)
        logs = []
        be = dsp_api.FakeBackend()
        api = dsp_api.DspApi(be, profiles=doc, log=logs.append)
        api.start()
        st = api.state()
        ids = [b["id"] for b in st["builtin_presets"]]
        self.assertEqual(ids, ["bose", "neutralni", "basy", "hlas", "ridic", "vsichni"])
        self.assertEqual(logs, [])                  # every value valid, preamp matches
        self.assertEqual(st["listening_distances_cm"]["pillar_r"],
                         doc["meta"]["distances_cm_driver"]["pillar_r"])
        for p in doc["profiles"]:
            api.handle({"id": 1, "cmd": "set", "path": "channels.dash_l.mute", "value": True})
            self.assertTrue(api.handle({"id": 2, "cmd": "preset_load", "name": p["id"]})["ok"])
            st = api.state()
            self.assertEqual(st["preamp_db"], p["preamp_db"])
            self.assertTrue(st["channels"][0]["mute"])          # profile mute ignored
            self.assertFalse(st["channels"][8]["available"])    # sub stays off
            self.assertTrue(all(c["gain_db"] <= 0 for c in st["channels"]))
            vals = core.control_values(api.store)
            self.assertTrue(all(math.isfinite(v) for t in vals.values() for v in t.values()))

    def test_old_config_without_new_keys(self):
        doc = core.default_store()
        del doc["global"]["eq10"]
        for c in doc["channels"]:
            c.pop("available")
        out = core.sanitize_store(doc)
        self.assertEqual(out["global"]["eq10"], [0.0] * 10)
        self.assertFalse(out["channels"][8]["available"])
        self.assertTrue(out["channels"][0]["available"])
