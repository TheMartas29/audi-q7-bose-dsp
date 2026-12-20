import json
import os
import sys
import threading
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import audidsp_proto as proto  # noqa: E402
import dsp_api  # noqa: E402
from ble_gatt import Link  # noqa: E402

VECTORS = os.path.join(HERE, "..", "PROTOKOL_VEKTORY.json")


class TestVectors(unittest.TestCase):
    def test_golden_vectors(self):
        with open(VECTORS, encoding="utf-8") as f:
            vec = json.load(f)
        self.assertEqual(vec["service_uuid"], proto.SERVICE_UUID)
        self.assertEqual(vec["command_uuid"], proto.COMMAND_UUID)
        self.assertEqual(vec["state_uuid"], proto.STATE_UUID)
        for v in vec["vectors"]:
            data = v["message_json"].encode("utf-8")
            self.assertEqual(proto.encode_message(json.loads(v["message_json"])), data, v["name"])
            for mtu, pk in v["packets_hex"].items():
                self.assertEqual([p.hex() for p in proto.chunk(data, int(mtu))], pk,
                                 "%s mtu %s" % (v["name"], mtu))
                r = proto.Reassembler()
                out = [r.feed(bytes.fromhex(p)) for p in pk]
                self.assertEqual(out[-1], json.loads(v["message_json"]))

    def test_vendored_proto_identical(self):
        ref = os.path.join(HERE, "..", "..", "..", "tools", "ble_test", "audidsp_proto.py")
        if not os.path.exists(ref):
            self.skipTest("reference not in tree")
        with open(ref, "rb") as a, open(os.path.join(HERE, "..", "audidsp_proto.py"), "rb") as b:
            self.assertEqual(a.read(), b.read())


class TestLink(unittest.TestCase):
    def setUp(self):
        self.api = dsp_api.DspApi(dsp_api.FakeBackend(), event_batch_s=None)
        self.api.start()
        self.out = []
        self.lock = threading.Lock()
        self.link = Link(self.api, self._notify, log=lambda m: None)
        self.link.subscribed = True
        self.link.set_mtu(23)

    def _notify(self, packets):
        with self.lock:
            self.out.append(list(packets))

    def messages(self):
        r = proto.Reassembler()
        msgs = []
        for group in self.out:
            for p in group:
                m = r.feed(p)
                if m is not None:
                    msgs.append(m)
        return msgs

    def send(self, obj, mtu=23):
        for p in proto.chunk(proto.encode_message(obj), mtu):
            self.link.feed("/dev1", p)
        while self.link.process_one(timeout=0.01):
            pass

    def test_get_state_over_small_mtu(self):
        self.send({"id": 1, "cmd": "get_state"})
        msgs = self.messages()
        self.assertEqual(msgs[-1]["id"], 1)
        self.assertEqual(proto.validate_state(msgs[-1]["state"]), [])

    def test_set_gives_response_without_own_echo(self):
        self.send({"id": 7, "cmd": "set", "path": "global.volume_db", "value": -30})
        msgs = self.messages()
        self.assertNotIn({"event": "changed", "path": "global.volume_db", "value": -30.0}, msgs)
        self.assertIn({"id": 7, "ok": True}, msgs)

    def test_two_centrals_share_link_get_echo(self):
        self.link.set_mtu(185, "/dev/iphone")
        self.link.set_mtu(185, "/dev/mac")
        self.send({"id": 7, "cmd": "set", "path": "global.volume_db", "value": -31})
        self.assertIn({"event": "changed", "path": "global.volume_db", "value": -31.0},
                      self.messages())

    def test_each_message_is_one_atomic_notify_group(self):
        self.send({"id": 1, "cmd": "get_state"})
        for group in self.out:
            self.assertTrue(group[-1][0] & 0x80)
            self.assertTrue(all(not (p[0] & 0x80) for p in group[:-1]))

    def test_bad_json(self):
        self.link.feed("/dev1", b"\x80{nope")
        self.assertEqual(self.messages()[-1]["error"], "bad json")

    def test_not_subscribed_sends_nothing(self):
        self.link.subscribed = False
        self.send({"id": 1, "cmd": "get_state"})
        self.assertEqual(self.out, [])

    def test_read_value(self):
        self.assertEqual(json.loads(self.link.read_value()), {"v": 1, "seq": 0})


class TestLinkMtu(unittest.TestCase):
    def test_smallest_mtu_wins(self):
        api = dsp_api.DspApi(dsp_api.FakeBackend())
        link = Link(api, lambda p: None, log=lambda m: None)
        link.set_mtu(185, "/dev/iphone")
        link.set_mtu(515, "/dev/mac")
        self.assertEqual(link.mtu, 185)       # last writer must not win
        link.set_mtu(185, "/dev/mac")
        self.assertEqual(link.mtu, 185)
        link.set_mtu(10, "/dev/x")            # out of range is ignored
        self.assertEqual(link.mtu, 185)
        link.forget_mtus()
        self.assertEqual(link.mtu, 23)


if __name__ == "__main__":
    unittest.main()
