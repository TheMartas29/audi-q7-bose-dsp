import os
import sys
import tempfile
import unittest
import wave

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
import pw_backend  # noqa: E402


class TestBackend(unittest.TestCase):
    def test_construct_default_run_dir(self):
        os.environ.setdefault("XDG_RUNTIME_DIR", "/tmp")
        be = pw_backend.PipeWireBackend(log=lambda m: None)
        self.assertTrue(be.conf_path.endswith("zvukar/chain.conf"))

    def test_pink_wav_quiet(self):
        with tempfile.TemporaryDirectory() as d:
            p = pw_backend.write_pink_wav(os.path.join(d, "p.wav"), seconds=1)
            with wave.open(p) as w:
                self.assertEqual((w.getnchannels(), w.getframerate()), (2, 48000))
                data = w.readframes(w.getnframes())
            peak = max(abs(int.from_bytes(data[i:i + 2], "little", signed=True))
                       for i in range(0, len(data), 2))
            self.assertLessEqual(peak, 32767 * 10 ** (-30 / 20) + 1)


if __name__ == "__main__":
    unittest.main()


class TestCoalesce(unittest.TestCase):
    def test_apply_merges_queued_values(self):
        os.environ.setdefault("XDG_RUNTIME_DIR", "/tmp")
        be = pw_backend.PipeWireBackend(log=lambda m: None)
        sent = []
        import threading
        gate = threading.Event()

        def fake(chain, params):
            gate.wait(2)
            sent.append((chain, dict(params)))
        be._apply_now = fake
        be.apply("main", {"a": 1.0})
        for i in range(50):
            be.apply("main", {"b": float(i)})
        gate.set()
        be.flush()
        self.assertLessEqual(len(sent), 2)
        merged = {}
        for _, p in sent:
            merged.update(p)
        self.assertEqual(merged, {"a": 1.0, "b": 49.0})


class TestDumpSharing(unittest.TestCase):
    """One housekeeping pass (small_present + chain_id) = one pw-dump."""

    def _backend(self, clock):
        os.environ.setdefault("XDG_RUNTIME_DIR", "/tmp")
        be = pw_backend.PipeWireBackend(log=lambda m: None)
        calls = []

        class R:
            returncode = 0
            stdout = ('[{"id": 7, "type": "PipeWire:Interface:Node", "info": {"props": '
                      '{"node.name": "audi_dsp_main_in"}}}]')

        def fake_run(args, timeout=8):
            calls.append(args[0])
            return R()
        be._run = fake_run
        return be, calls

    def test_small_and_chain_share_one_dump(self):
        from unittest import mock
        t = [100.0]
        with mock.patch.object(pw_backend.time, "monotonic", lambda: t[0]):
            be, calls = self._backend(t)
            be.small_present()
            self.assertEqual(be.chain_id(), 7)
            self.assertEqual(calls.count("pw-dump"), 1)
            t[0] += pw_backend.FRESH_S + 0.1      # next pass: fresh dump again
            be.chain_id()
            self.assertEqual(calls.count("pw-dump"), 2)

    def test_restart_forces_new_dump(self):
        from unittest import mock
        t = [100.0]
        with mock.patch.object(pw_backend.time, "monotonic", lambda: t[0]):
            be, calls = self._backend(t)
            be.chain_id()
            be._dump_cache = (0.0, [])           # what a chain restart does
            be.chain_id()
            self.assertEqual(calls.count("pw-dump"), 2)
