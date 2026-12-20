"""Unit tests for the cmdline.txt editing in pi/usb_hub_test.sh.

Runs the real script functions against temp files (no root, no remount):
    python3 -m unittest discover -s pi/tests
"""
import os
import subprocess
import tempfile
import unittest

SCRIPT = os.path.join(os.path.dirname(__file__), "..", "usb_hub_test.sh")
ORIG = ("console=serial0,115200 console=tty1 root=PARTUUID=1234abcd-02 "
        "rootfstype=ext4 fsck.repair=yes rootwait quiet loglevel=3 overlayroot=tmpfs\n")


class CmdlineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.cmd = os.path.join(self.tmp.name, "cmdline.txt")
        self.bak = os.path.join(self.tmp.name, "cmdline.txt.orig-usbtest")
        self.write(ORIG)

    def tearDown(self):
        self.tmp.cleanup()

    def write(self, text, path=None):
        with open(path or self.cmd, "w") as f:
            f.write(text)

    def read(self, path=None):
        with open(path or self.cmd) as f:
            return f.read()

    def run_fn(self, *args, check=True):
        env = dict(os.environ, USBTEST_CMDLINE=self.cmd, USBTEST_BACKUP=self.bak,
                   USBTEST_NO_REMOUNT="1")
        code = 'source "$1"; shift; "$@"'
        r = subprocess.run(["bash", "-c", code, "test", SCRIPT, *args], env=env,
                           capture_output=True, text=True)
        if check:
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r

    def test_apply_speed1_adds_param_one_line_and_backup(self):
        out = self.run_fn("cmd_apply", "speed1").stdout
        self.assertEqual(self.read(), ORIG.rstrip("\n") + " dwc_otg.speed=1\n")
        self.assertEqual(self.read(self.bak), ORIG)
        self.assertIn("reboot needed", out)
        self.assertIn("> dwc_otg.speed=1", out)

    def test_apply_is_idempotent(self):
        self.run_fn("cmd_apply", "speed1+nofiq")
        first = self.read()
        out = self.run_fn("cmd_apply", "speed1+nofiq").stdout
        self.assertEqual(self.read(), first)
        self.assertIn("already applied", out)
        self.assertEqual(first.count("dwc_otg.speed=1"), 1)
        self.assertEqual(first.count("\n"), 1)

    def test_switching_variant_replaces_previous_params(self):
        self.run_fn("cmd_apply", "speed1+nofiq")
        self.run_fn("cmd_apply", "mask7")
        line = self.read()
        self.assertNotIn("dwc_otg.speed", line)
        self.assertNotIn("fiq_enable", line)
        self.assertTrue(line.endswith(" dwc_otg.fiq_fsm_mask=0x7\n"))
        self.assertIn("overlayroot=tmpfs", line)

    def test_backup_never_overwritten(self):
        self.run_fn("cmd_apply", "speed1")
        self.run_fn("cmd_apply", "nofiq")
        self.assertEqual(self.read(self.bak), ORIG)
        self.write("old backup root=X keep-me-please\n", self.bak)
        self.run_fn("cmd_apply", "mask1")
        self.assertEqual(self.read(self.bak), "old backup root=X keep-me-please\n")

    def test_revert_restores_backup(self):
        self.run_fn("cmd_apply", "speed1+nofiq")
        out = self.run_fn("cmd_revert").stdout
        self.assertEqual(self.read(), ORIG)
        self.assertIn("< dwc_otg.speed=1", out)
        self.assertIn("nothing to revert", self.run_fn("cmd_revert").stdout)

    def test_revert_keeps_other_changes_made_since_backup(self):
        self.run_fn("cmd_apply", "speed1")
        line = self.read().replace(" overlayroot=tmpfs", "")   # overlay turned off meanwhile
        self.write(line)
        r = self.run_fn("cmd_revert")
        self.assertEqual(self.read(), ORIG.replace(" overlayroot=tmpfs", ""))
        self.assertIn("warning", r.stderr)

    def test_revert_without_backup_strips_params(self):
        self.write(ORIG.rstrip("\n") + " dwc_otg.fiq_fsm_mask=0x1\n")
        self.run_fn("cmd_revert")
        self.assertEqual(self.read(), ORIG)

    def test_unknown_dwc_params_are_kept(self):
        self.write(ORIG.rstrip("\n") + " dwc_otg.lpm_enable=0\n")
        self.run_fn("cmd_apply", "speed1")
        self.assertIn("dwc_otg.lpm_enable=0 dwc_otg.speed=1", self.read())

    def test_refuses_multiline_and_missing_root(self):
        self.write(ORIG + "second line\n")
        r = self.run_fn("cmd_apply", "speed1", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.read(), ORIG + "second line\n")
        self.assertFalse(os.path.exists(self.bak))
        self.write("console=tty1 rootwait quiet loglevel=3\n")
        r = self.run_fn("cmd_apply", "speed1", check=False)
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("no root=", r.stderr)

    def test_unknown_variant(self):
        r = self.run_fn("cmd_apply", "speed2", check=False)
        self.assertEqual(r.returncode, 2)
        self.assertEqual(self.read(), ORIG)

    def test_crlf_normalised(self):
        self.write(ORIG.rstrip("\n") + "\r\n")
        self.run_fn("cmd_apply", "speed1")
        self.assertEqual(self.read(), ORIG.rstrip("\n") + " dwc_otg.speed=1\n")


if __name__ == "__main__":
    unittest.main()
