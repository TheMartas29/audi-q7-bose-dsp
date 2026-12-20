import glob
import os
import subprocess
import unittest

HERE = os.path.join(os.path.dirname(__file__), "..")


class TestShellScripts(unittest.TestCase):
    def test_syntax(self):
        for path in glob.glob(os.path.join(HERE, "*.sh")):
            r = subprocess.run(["bash", "-n", path], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, "%s: %s" % (path, r.stderr))

    def test_diag_drops_rtkit_spam(self):
        with open(os.path.join(HERE, "zvukar_diag.sh"), encoding="utf-8") as f:
            src = f.read()
        self.assertIn("grep -v 'rtkit-daemon.*Supervising'", src)
        # the filter must sit in the journal pipe, so the window keeps 400 real lines
        sample = "a rtkit-daemon[1]: Supervising 0 threads\nb python3[2]: ble: advertising\n"
        r = subprocess.run(["bash", "-c", "grep -v 'rtkit-daemon.*Supervising' | tail -400"],
                           input=sample, capture_output=True, text=True)
        self.assertEqual(r.stdout, "b python3[2]: ble: advertising\n")


if __name__ == "__main__":
    unittest.main()
