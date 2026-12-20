import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import dsp_core as core  # noqa: E402
import audidsp_proto as proto  # noqa: E402


class TestState(unittest.TestCase):
    def test_default_state_valid(self):
        s = core.public_state(core.default_store(), 0)
        self.assertEqual(proto.validate_state(s), [])
        self.assertEqual([c["id"] for c in s["channels"]], proto.CHANNEL_IDS)

    def test_ranges_match_protocol(self):
        for k, (lo, hi) in proto.GLOBAL_RANGES.items():
            self.assertEqual(core.GLOBAL_RANGES[k], (lo, hi))
        for k, (lo, hi) in proto.CHANNEL_RANGES.items():
            self.assertEqual(core.CH_RANGES[k], (lo, hi))
        self.assertEqual(core.HPF_RANGE, proto.HPF_FREQ)
        self.assertEqual(core.LPF_RANGE, proto.LPF_FREQ)
        for k, (lo, hi) in proto.PEQ_RANGES.items():
            self.assertEqual(core.PEQ_RANGES[k], (lo, hi))

    def test_apply_set_paths(self):
        st = core.default_store()
        self.assertEqual(core.apply_set(st, "global.volume_db", -10), -10.0)
        self.assertTrue(core.apply_set(st, "global.mute", True))
        core.apply_set(st, "channels.dash_l.hpf.freq", 200)
        core.apply_set(st, "channels.dash_l.lpf.on", True)
        core.apply_set(st, "channels.pillar_r.peq.2.q", 4)
        core.apply_set(st, "channels.sub_center.invert", True)
        self.assertEqual(st["channels"][0]["hpf"]["freq"], 200.0)
        self.assertEqual(st["channels"][7]["peq"][2]["q"], 4.0)

    def test_apply_set_rejects(self):
        st = core.default_store()
        bad = [("global.volume_db", 1), ("global.volume_db", "x"), ("global.mute", 1),
               ("global.nope", 0), ("channels.xx.gain_db", 0), ("channels.dash_l.gain_db", 7),
               ("channels.dash_l.hpf.freq", 2001), ("channels.dash_l.peq.3.freq", 100),
               ("channels.dash_l.peq.01.freq", 100), ("channels.dash_l.id", "x"),
               ("channels.dash_l.name", "x"), ("channels.dash_l.delay_ms", float("nan")),
               ("", 0), ("global", 0), ("channels.dash_l.mute", 0)]
        for path, v in bad:
            with self.assertRaises(core.DspError, msg=path):
                core.apply_set(st, path, v)

    def test_sanitize_corrupt(self):
        self.assertEqual(core.sanitize_store("garbage"), core.default_store())
        doc = core.default_store()
        doc["global"]["volume_db"] = 99
        doc["channels"][0]["gain_db"] = -3
        doc["mapping"]["dash_l"] = "FR"          # duplicate -> rejected
        out = core.sanitize_store(doc)
        self.assertEqual(out["global"]["volume_db"], -25.0)
        self.assertEqual(out["channels"][0]["gain_db"], -3.0)
        self.assertEqual(out["mapping"]["dash_l"], "FL")


class TestBiquads(unittest.TestCase):
    def test_lr4_crossover(self):
        hp = core.bq_highpass(100)
        lp = core.bq_lowpass(100)
        self.assertAlmostEqual(2 * core.bq_response_db(hp, 100), -6.02, places=1)
        self.assertAlmostEqual(2 * core.bq_response_db(lp, 100), -6.02, places=1)
        self.assertLess(2 * core.bq_response_db(hp, 25), -45)
        self.assertAlmostEqual(core.bq_response_db(hp, 5000), 0, places=2)

    def test_peq_and_shelves(self):
        self.assertAlmostEqual(core.bq_response_db(core.bq_peaking(1000, 6, 1), 1000), 6, 2)
        self.assertAlmostEqual(core.bq_response_db(core.bq_lowshelf(100, 6), 20), 6, 0)
        self.assertAlmostEqual(core.bq_response_db(core.bq_highshelf(8000, -6), 20000), -6, 0)
        self.assertEqual(core.bq_peaking(1000, 0, 1), core.IDENTITY)

    def test_coefficients_within_pipewire_range(self):
        for f in (20, 50, 2000, 20000):
            for cf in (core.bq_highpass(f), core.bq_lowpass(f), core.bq_peaking(f, 12, 10),
                       core.bq_peaking(f, -12, 0.3), core.bq_lowshelf(f, 12),
                       core.bq_highshelf(f, 12)):
                for v in cf:
                    self.assertLessEqual(abs(v), 10.0)


class TestControls(unittest.TestCase):
    def test_gains(self):
        st = core.default_store()
        st["global"]["volume_db"] = 0
        for ch in st["channels"]:
            ch["gain_db"] = 0
            ch["available"] = True
        ctl = core.control_values(st)
        self.assertEqual(ctl["main"]["dash_l_mix:Gain 1"], 1.0)
        self.assertEqual(ctl["main"]["dash_l_mix:Gain 2"], 0.0)
        self.assertEqual(ctl["main"]["dash_r_mix:Gain 2"], 1.0)
        self.assertEqual(ctl["sub"]["sub_center_mix:Gain 1"], 0.5)
        st["global"]["balance"] = 1
        st["global"]["fader"] = 1
        ctl = core.control_values(st)
        self.assertEqual(ctl["main"]["dash_l_mix:Gain 1"], 0.0)
        self.assertEqual(ctl["main"]["pillar_r_mix:Gain 2"], 0.0)
        self.assertEqual(ctl["main"]["dash_r_mix:Gain 2"], 1.0)

    def test_mute_and_invert(self):
        st = core.default_store()
        st["global"]["mute"] = True
        st["channels"][1]["invert"] = True
        ctl = core.control_values(st)
        self.assertTrue(all(v == 0 for k, v in ctl["main"].items() if "_mix:Gain" in k))
        self.assertEqual(ctl["main"]["dash_r_pol:b0"], -1.0)

    def test_test_tone_isolated_and_quiet(self):
        st = core.default_store()
        ctl = core.control_values(st, {"channel": "pillar_l", "kind": "sine", "freq": 440})
        self.assertEqual(ctl["main"]["pillar_l_mix:Gain 4"], 1.0)
        self.assertEqual(ctl["main"]["dash_l_mix:Gain 4"], 0.0)
        self.assertEqual(ctl["main"]["dash_l_mix:Gain 1"], 0.0)
        self.assertLessEqual(ctl["main"]["tone:Ampl"], 10 ** (-30 / 20) + 1e-9)
        self.assertEqual(ctl["main"]["tone:Freq"], 440.0)
        ctl = core.control_values(st, {"channel": "dash_l", "kind": "pink"})
        self.assertEqual(ctl["main"]["dash_l_mix:Gain 1"], 1.0)
        self.assertEqual(ctl["main"]["dash_r_mix:Gain 2"], 0.0)
        self.assertEqual(ctl["main"]["tone:Ampl"], 0.0)
        ctl = core.control_values(st, {"channel": "sub_center", "kind": "pink"})
        self.assertEqual(ctl["sub"]["sub_center_mix:Gain 1"], 0.5)


class TestConf(unittest.TestCase):
    def test_conf_structure(self):
        st = core.default_store()
        c = core.generate_conf(st, small_present=False)
        self.assertIn('node.name          = "audi_dsp_main_in"', c)
        self.assertNotIn("audi_dsp_sub_in", c)
        self.assertEqual(c.count("label = bq_raw"), 8 * len(core.BQ_STAGES) + 2 * len(core.IN_STAGES))
        self.assertIn("audio.position     = [ FL FR FC LFE RL RR SL SR ]", c)
        self.assertEqual(c.count("{"), c.count("}"))
        self.assertEqual(c.count("["), c.count("]"))
        c2 = core.generate_conf(st, small_present=True)
        self.assertIn("audi_dsp_sub_in", c2)
        self.assertIn("[ MONO ]", c2)

    def test_mapping_orders_outputs(self):
        st = core.default_store()
        st["mapping"]["dash_l"], st["mapping"]["pillar_l"] = "RL", "FL"
        c = core.generate_conf(st, False)
        outs = c[c.index("outputs = ["):].split("]")[0]
        self.assertTrue(outs.index("pillar_l_dly") < outs.index("dash_r_dly"))

    def test_props_arg(self):
        a = core.pw_props_arg({"x:Gain 1": 0.5, "y:b0": -1})
        self.assertEqual(a, '{ params = [ "x:Gain 1" 0.5 "y:b0" -1.0 ] }')


if __name__ == "__main__":
    unittest.main()
