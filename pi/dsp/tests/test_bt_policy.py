import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import bt_policy as bp  # noqa: E402
import dsp_api  # noqa: E402

A = "/org/bluez/hci0/dev_AA_AA_AA_AA_AA_01"      # Owner (priority)
B = "/org/bluez/hci0/dev_BB_BB_BB_BB_BB_02"      # passenger
C = "/org/bluez/hci0/dev_CC_CC_CC_CC_CC_03"
MAC_A = "AA:AA:AA:AA:AA:01"


class Clock:
    def __init__(self):
        self.t = 100.0

    def __call__(self):
        return self.t


def objs(adapter=None, devices=(), transports=(), players=()):
    """Fake BlueZ GetManagedObjects()."""
    o = {}
    if adapter is not None:
        o["/org/bluez/hci0"] = {bp.ADP_IF: adapter}
    for path, props in devices:
        o[path] = {bp.DEV_IF: props}
    for i, (dev, state, uuid) in enumerate(transports):
        o["%s/sep1/fd%d" % (dev, i)] = {bp.TRANSPORT_IF: {"Device": dev, "State": state,
                                                         "UUID": uuid}}
    for i, (dev, status) in enumerate(players):
        o["%s/player%d" % (dev, i)] = {bp.PLAYER_IF: {"Status": status}}
    return o


ADAPTER = {"Powered": True, "Discoverable": True,
           "UUIDs": [bp.A2DP_SINK_UUID.upper(), "0000111e-0000-1000-8000-00805f9b34fb"]}


class TestHelpers(unittest.TestCase):
    def test_mac(self):
        self.assertEqual(bp.mac_of(A), MAC_A)
        self.assertEqual(bp.mac_of(A + "/sep1/fd0"), MAC_A)
        self.assertIsNone(bp.mac_of("/org/bluez/hci0"))
        self.assertEqual(bp.normalize_mac("aa-aa-aa-aa-aa-01"), MAC_A)
        self.assertIsNone(bp.normalize_mac("nope"))
        self.assertIsNone(bp.normalize_mac(None))


class TestSummarize(unittest.TestCase):
    def test_ready_needs_power_visibility_and_a2dp_endpoint(self):
        self.assertTrue(bp.summarize(objs(ADAPTER))["ready"])
        self.assertFalse(bp.summarize(objs(dict(ADAPTER, Powered=False)))["ready"])
        self.assertFalse(bp.summarize(objs(dict(ADAPTER, UUIDs=[])))["ready"])
        hidden = dict(ADAPTER, Discoverable=False)
        self.assertFalse(bp.summarize(objs(hidden))["ready"])
        # hidden because a phone is already connected (the agent does that)
        self.assertTrue(bp.summarize(objs(hidden, [(A, {"Connected": True})]))["ready"])
        self.assertFalse(bp.summarize({})["ready"])

    def test_transports_and_playing(self):
        s = bp.summarize(objs(ADAPTER, [(A, {"Connected": True}), (B, {"Connected": False})],
                              [(A, "idle", bp.A2DP_SINK_UUID),
                               (B, "active", "0000111f-0000-1000-8000-00805f9b34fb")]))
        self.assertEqual(list(s["transports"].values()), [A])     # HFP ignored
        self.assertEqual(s["connected"], {A})
        self.assertFalse(s["playing"])
        self.assertEqual(bp.audio_devices(s), [A])
        s = bp.summarize(objs(ADAPTER, transports=[(A, "active", bp.A2DP_SINK_UUID)]))
        self.assertTrue(s["playing"])
        s = bp.summarize(objs(ADAPTER, players=[(A, "playing")]))
        self.assertTrue(s["playing"])


class TestReconnect(unittest.TestCase):
    def test_priority_first_in_window_then_round_robin(self):
        clk = Clock()
        p = bp.Policy(window=15, clock=clk)
        self.assertEqual(p.pick_reconnect([B, A, C], MAC_A), A)
        clk.t += 10
        self.assertEqual(p.pick_reconnect([B, A, C], MAC_A), A)
        clk.t += 10                          # window over: everybody in turn
        got = [p.pick_reconnect([B, A, C], MAC_A) for _ in range(3)]
        self.assertEqual(sorted(got), sorted([A, B, C]))

    def test_no_priority_set(self):
        p = bp.Policy(clock=Clock())
        self.assertEqual([p.pick_reconnect([B, C], None) for _ in range(3)], [B, C, B])

    def test_priority_not_paired(self):
        p = bp.Policy(clock=Clock())
        self.assertEqual(p.pick_reconnect([B], MAC_A), B)
        self.assertIsNone(p.pick_reconnect([], MAC_A))

    def test_priority_left_on_purpose(self):
        clk = Clock()
        p = bp.Policy(window=15, clock=clk)
        p.pick_reconnect([A, B], MAC_A)
        p.device_connected(A, MAC_A)
        p.device_disconnected(A, MAC_A)      # Owner disconnected his phone
        self.assertEqual({p.pick_reconnect([A, B], MAC_A) for _ in range(4)}, {B})
        self.assertIsNone(p.pick_reconnect([A], MAC_A))
        p.device_connected(A, MAC_A)         # it came back by itself
        self.assertEqual(p.pick_reconnect([A, B], MAC_A), A)

    def test_other_phone_disconnect_does_not_block_priority(self):
        p = bp.Policy(clock=Clock())
        p.device_disconnected(B, MAC_A)
        self.assertEqual(p.pick_reconnect([A, B], MAC_A), A)


class TestOneSource(unittest.TestCase):
    def test_priority_wins(self):
        clk = Clock()
        p = bp.Policy(clock=clk)
        self.assertEqual(p.to_disconnect([B], MAC_A), [])
        clk.t += 5
        self.assertEqual(p.to_disconnect([A, B], MAC_A), [B])

    def test_newest_wins_without_priority(self):
        clk = Clock()
        p = bp.Policy(clock=clk)
        p.to_disconnect([B], MAC_A)
        clk.t += 5
        self.assertEqual(p.to_disconnect([B, C], MAC_A), [B])
        self.assertEqual(p.to_disconnect([C], MAC_A), [])
        clk.t += 5
        self.assertEqual(p.to_disconnect([B, C], MAC_A), [C])      # B came back last

    def test_single_or_none(self):
        p = bp.Policy(clock=Clock())
        self.assertEqual(p.to_disconnect([], MAC_A), [])
        self.assertEqual(p.to_disconnect([A], MAC_A), [])


class TestCalmGuard(unittest.TestCase):
    """A phone kicked for the priority phone stays out while it is here."""

    def kicked(self):
        p = bp.Policy(clock=Clock())
        p.device_connected(A, MAC_A)
        self.assertEqual(p.to_disconnect([A, B], MAC_A), [B])
        p.device_disconnected(B, MAC_A)
        return p

    def test_kicked_phone_dropped_on_reconnect(self):
        p = self.kicked()
        for _ in range(5):                      # iPhone keeps coming back
            self.assertTrue(p.device_connected(B, MAC_A))
            p.device_disconnected(B, MAC_A)
        self.assertTrue(p.is_guarded(B, MAC_A))
        self.assertFalse(p.is_guarded(C, MAC_A))
        self.assertFalse(p.device_connected(C, MAC_A))

    def test_priority_never_guarded(self):
        p = self.kicked()
        self.assertFalse(p.device_connected(A, MAC_A))
        self.assertFalse(p.is_guarded(A, MAC_A))

    def test_released_when_priority_leaves(self):
        p = self.kicked()
        p.device_disconnected(A, MAC_A)
        self.assertFalse(p.device_connected(B, MAC_A))
        p.device_connected(A, MAC_A)            # back: B was not kicked again yet
        self.assertFalse(p.is_guarded(B, MAC_A))

    def test_released_when_priority_setting_changes(self):
        p = self.kicked()
        self.assertFalse(p.is_guarded(B, "CC:CC:CC:CC:CC:03"))
        self.assertFalse(p.is_guarded(B, MAC_A))
        self.assertFalse(p.is_guarded(B, None))

    def test_fresh_policy_has_no_guard(self):
        """Pi/agent restart: nothing is remembered."""
        p = bp.Policy(clock=Clock())
        p.device_connected(A, MAC_A)
        self.assertFalse(p.device_connected(B, MAC_A))

    def test_no_guard_without_priority_phone(self):
        clk = Clock()
        p = bp.Policy(clock=clk)
        p.to_disconnect([B], MAC_A)
        clk.t += 5
        self.assertEqual(p.to_disconnect([B, C], MAC_A), [B])
        self.assertFalse(p.device_connected(B, MAC_A))


class TestPriorityReader(unittest.TestCase):
    def test_reads_and_follows_changes(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.json")
            r = bp.PriorityReader(path)
            self.assertIsNone(r.get())                   # no file
            with open(path, "w") as f:
                json.dump({"bt": {"priority_device": "aa:aa:aa:aa:aa:01"}}, f)
            self.assertEqual(r.get(), MAC_A)
            with open(path, "w") as f:
                f.write("{broken")                       # torn write: keep last
            self.assertEqual(r.get(), MAC_A)
            with open(path, "w") as f:
                json.dump({"bt": {"priority_device": None}, "x": 1}, f)
            self.assertIsNone(r.get())


class TestApiSetting(unittest.TestCase):
    def mk(self, persist=None):
        api = dsp_api.DspApi(dsp_api.FakeBackend(), persist, event_batch_s=None)
        api.start()
        ev = []
        api.add_listener(ev.append)
        return api, ev

    def test_set_and_validate(self):
        api, ev = self.mk()
        self.assertEqual(api.state()["bt"], {"priority_device": None})
        r = api.handle({"id": 1, "cmd": "set", "path": "bt.priority_device",
                        "value": "aa:aa:aa:aa:aa:01"})
        self.assertTrue(r["ok"])
        self.assertEqual(api.state()["bt"]["priority_device"], MAC_A)
        self.assertEqual(ev, [{"event": "changed", "path": "bt.priority_device",
                               "value": MAC_A}])
        for bad in ("nope", 5, True, "AA:AA:AA:AA:AA"):
            self.assertFalse(api.handle({"id": 2, "cmd": "set", "path": "bt.priority_device",
                                         "value": bad})["ok"], bad)
        self.assertFalse(api.handle({"id": 3, "cmd": "set", "path": "bt.nope",
                                     "value": None})["ok"])
        self.assertTrue(api.handle({"id": 4, "cmd": "set", "path": "bt.priority_device",
                                    "value": None})["ok"])
        self.assertIsNone(api.state()["bt"]["priority_device"])

    def test_first_audio_phone_becomes_default(self):
        api, ev = self.mk()
        self.assertTrue(api.bt_default_priority(MAC_A))
        self.assertFalse(api.bt_default_priority("BB:BB:BB:BB:BB:02"))
        self.assertEqual(api.state()["bt"]["priority_device"], MAC_A)
        self.assertEqual(len(ev), 1)

    def test_saved_where_the_agent_reads_it(self):
        with tempfile.TemporaryDirectory() as d:
            path = os.path.join(d, "config.json")
            api, _ = self.mk(dsp_api.Persist(path))
            api.handle({"id": 1, "cmd": "set", "path": "bt.priority_device", "value": MAC_A})
            api.save_now()
            self.assertEqual(bp.PriorityReader(path).get(), MAC_A)
            api.handle({"id": 2, "cmd": "reset_defaults"})     # not a sound setting
            self.assertEqual(api.state()["bt"]["priority_device"], MAC_A)


if __name__ == "__main__":
    unittest.main()
