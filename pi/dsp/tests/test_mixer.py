import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import alsa_mixer as m  # noqa: E402

CARDS = """ 0 [ICUSBAUDIO7D   ]: USB-Audio - ICUSBAUDIO7D
                      ICUSBAUDIO7D at usb-3f980000.usb-1, full speed
 1 [Device         ]: USB-Audio - USB Audio Device
                      C-Media USB Audio Device at usb-3f980000.usb-1.2
"""
CONTROLS = "numid=3,iface=MIXER,name='Speaker Playback Switch'\n" \
           "numid=4,iface=MIXER,name='Speaker Playback Volume'\n" \
           "numid=7,iface=MIXER,name='Mic Playback Switch'\n"


class R:
    def __init__(self, out="", rc=0):
        self.stdout, self.returncode = out, rc


class TestMixer(unittest.TestCase):
    def test_cards(self):
        with mock.patch("builtins.open", mock.mock_open(read_data=CARDS)):
            self.assertEqual(m.cards(), {"ICUSBAUDIO7D": "0", "Device": "1"})

    def test_ensure_outputs_sets_switch_on_and_volume(self):
        calls = []

        def fake(args, timeout=5):
            calls.append(args)
            return R(CONTROLS) if args[3] == "controls" else R()
        with mock.patch.object(m, "cards", return_value={"ICUSBAUDIO7D": "0", "Device": "1"}), \
                mock.patch.object(m, "_run", side_effect=fake):
            res = m.ensure_outputs(log=lambda s: None)
        sets = [a for a in calls if "cset" in a]
        self.assertIn(["amixer", "-q", "-c", "0", "cset", "name=Speaker Playback Switch", "on"], sets)
        self.assertIn(["amixer", "-q", "-c", "0", "cset", "name=Speaker Playback Volume", "100%"], sets)
        self.assertIn(["amixer", "-q", "-c", "1", "cset", "name=Speaker Playback Switch", "on"], sets)
        self.assertFalse(any("Mic Playback Switch" in " ".join(a) for a in sets))
        self.assertTrue(all(ok for _, _, ok in res))

    def test_cset_retries_on_timeout(self):
        seq = [R(rc=1), R(rc=1), R()]
        with mock.patch.object(m, "_run", side_effect=lambda *a, **k: seq.pop(0)), \
                mock.patch.object(m.time, "sleep"):
            self.assertTrue(m.cset(0, "Speaker Playback Switch", "on"))

    def test_selftest_restore_switches_on(self):
        with mock.patch.object(m, "cards", return_value={"ICUSBAUDIO7D": "0"}), \
                mock.patch.object(m, "controls", return_value=["Speaker Playback Switch"]), \
                mock.patch.object(m, "cset", return_value=True) as cs:
            m.set_playback_switches(True)
        cs.assert_called_with("0", "Speaker Playback Switch", "on")


if __name__ == "__main__":
    unittest.main()
