import os
import sys
import threading
import time
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import dsp_api  # noqa: E402
import audidsp_proto as proto  # noqa: E402
from tcp_transport import run_tcp, TcpClient  # noqa: E402


class TestTcp(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.api = dsp_api.DspApi(dsp_api.FakeBackend())
        cls.api.start()
        ready = []
        threading.Thread(target=run_tcp, args=(cls.api,),
                         kwargs={"port": 0, "log": lambda m: None, "ready": ready},
                         daemon=True).start()
        while not ready:
            time.sleep(0.01)
        cls.port = ready[0]

    def test_state_and_events_to_all_clients(self):
        a = TcpClient(port=self.port)
        b = TcpClient(port=self.port)
        st = a.call("get_state")
        self.assertEqual(proto.validate_state(st["state"]), [])
        self.assertTrue(b.call("set", path="global.bass_db", value=3)["ok"])
        time.sleep(0.15)                 # events are batched (50 ms)
        r = a.call("get_state")
        b.call("get_state")              # drains anything queued for b
        self.assertIn({"event": "changed", "path": "global.bass_db", "value": 3.0}, a.events)
        self.assertNotIn({"event": "changed", "path": "global.bass_db", "value": 3.0},
                         b.events)       # the sender gets ok, no echo
        self.assertEqual(r["state"]["global"]["bass_db"], 3.0)
        self.assertFalse(a.call("set", path="global.bass_db", value=99)["ok"])
        a.close()
        b.close()


    def test_set_latency(self):
        c = TcpClient(port=self.port)
        times = []
        for i in range(50):
            t0 = time.monotonic()
            self.assertTrue(c.call("set", path="global.treble_db", value=i % 12)["ok"])
            times.append(time.monotonic() - t0)
        times.sort()
        self.assertLess(times[len(times) // 2], 0.015)      # median set -> ok < 15 ms
        c.close()


if __name__ == "__main__":
    unittest.main()
