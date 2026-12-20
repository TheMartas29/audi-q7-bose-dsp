"""Checks pi/setup_fast_boot.sh on copies of the real audi-dsp boot files.

Run: python3 -m unittest discover -s pi/tests   (Mac or Pi, no root needed)
"""
import gzip
import os
import shutil
import subprocess
import tempfile
import unittest

HERE = os.path.dirname(os.path.abspath(__file__))
SCRIPT = os.path.join(HERE, "..", "setup_fast_boot.sh")

# /boot/firmware/config.txt from audi-dsp, 2026-12-20 (setup_car_mode.sh applied)
CONFIG_TXT = """\
# For more options and information see
# http://rptl.io/configtxt
# Some settings may impact device functionality. See link above for details

# Uncomment some or all of these to enable the optional hardware interfaces
#dtparam=i2c_arm=on
#dtparam=i2s=on
#dtparam=spi=on

# Enable audio (loads snd_bcm2835)
dtparam=audio=off

# Additional overlays and parameters are documented
# /boot/firmware/overlays/README

# Automatically load overlays for detected cameras
camera_auto_detect=1

# Automatically load overlays for detected DSI displays
display_auto_detect=1

# Automatically load initramfs files, if found
auto_initramfs=1

# Enable DRM VC4 V3D driver
dtoverlay=vc4-kms-v3d,noaudio
max_framebuffers=2

# Don't have the firmware create an initial video= setting in cmdline.txt.
# Use the kernel's default instead.
disable_fw_kms_setup=1

# Run in 64-bit mode
arm_64bit=1

# Disable compensation for displays with overscan
disable_overscan=1

# Run as fast as firmware / board allows
arm_boost=1

[cm4]
# Enable host mode on the 2711 built-in XHCI USB controller.
# This line should be removed if the legacy DWC2 controller is required
# (e.g. for USB device mode) or if USB support is not required.
otg_mode=1

[cm5]
dtoverlay=dwc2,dr_mode=host

[pi5]
dtoverlay=nospi10

[all]

# audi-dsp fastboot
[all]
disable_splash=1
boot_delay=0
initial_turbo=30
"""

CMDLINE_TXT = (
    "overlayroot=tmpfs console=serial0,115200 console=tty1 "
    "root=PARTUUID=1c5d281f-02 rootfstype=ext4 fsck.repair=yes rootwait "
    "cfg80211.ieee80211_regdom=CZ quiet loglevel=3\n"
)

KERNEL_PAYLOAD = b"ARM64 Image test payload\n" * 4000


def effective(config):
    """Last value wins per key in the [all] sections (firmware semantics)."""
    vals, section = {}, "all"
    for line in config.splitlines():
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("["):
            section = line.strip("[]")
            continue
        if section == "all" and "=" in line:
            k, v = line.split("=", 1)
            if k == "dtoverlay":
                vals.setdefault("dtoverlay", []).append(v)
            else:
                vals[k] = v
    return vals


class FastBootScript(unittest.TestCase):
    def setUp(self):
        self.d = tempfile.mkdtemp(prefix="fastboot-test-")
        self.cfg = os.path.join(self.d, "config.txt")
        self.cmd = os.path.join(self.d, "cmdline.txt")
        self.kernel = os.path.join(self.d, "kernel8.img")
        with open(self.cfg, "w") as f:
            f.write(CONFIG_TXT)
        with open(self.cmd, "w") as f:
            f.write(CMDLINE_TXT)
        with open(self.kernel, "wb") as f:
            f.write(gzip.compress(KERNEL_PAYLOAD, 9))

    def tearDown(self):
        shutil.rmtree(self.d, ignore_errors=True)

    def run_script(self, action, **env_extra):
        env = dict(os.environ, ONLY_BOOT="1", CFG=self.cfg, CMD=self.cmd,
                   KERNEL=self.kernel, STATE_DIR=os.path.join(self.d, "state"))
        env.update(env_extra)
        r = subprocess.run(["bash", SCRIPT, action], env=env,
                           capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def read(self, path, mode="r"):
        with open(path, mode) as f:
            return f.read()

    def snapshot(self):
        return (self.read(self.cfg), self.read(self.cmd), self.read(self.kernel, "rb"))

    # ---------------------------------------------------------------- lint
    def test_syntax(self):
        r = subprocess.run(["bash", "-n", SCRIPT], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)

    @unittest.skipUnless(shutil.which("shellcheck"), "shellcheck not installed")
    def test_shellcheck(self):
        r = subprocess.run(["shellcheck", SCRIPT], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout)

    # ---------------------------------------------------------- config.txt
    def test_config_values(self):
        self.run_script("apply")
        cfg = self.read(self.cfg)
        eff = effective(cfg)
        self.assertEqual(eff["camera_auto_detect"], "0")
        self.assertEqual(eff["display_auto_detect"], "0")
        self.assertEqual(eff["max_framebuffers"], "0")
        self.assertEqual(eff["force_eeprom_read"], "0")
        self.assertEqual(eff["boot_delay"], "0")
        self.assertEqual(eff["disable_splash"], "1")
        self.assertNotIn("dtoverlay", eff)  # vc4-kms-v3d off
        # untouched settings stay
        self.assertEqual(eff["dtparam"], "audio=off")
        self.assertEqual(eff["auto_initramfs"], "1")
        self.assertEqual(eff["arm_64bit"], "1")
        self.assertEqual(eff["initial_turbo"], "30")
        self.assertIn("#audi-dsp-fastboot# dtoverlay=vc4-kms-v3d,noaudio", cfg)
        self.assertEqual(cfg.count("# >>> audi-dsp fastboot"), 1)
        # setup_bt_audio.sh looks for active vc4 lines only: must find none
        self.assertFalse([l for l in cfg.splitlines() if l.startswith("dtoverlay=vc4")])

    def test_idempotent(self):
        self.run_script("apply")
        first = self.snapshot()
        self.run_script("apply")
        self.run_script("apply")
        self.assertEqual(self.snapshot(), first)

    def test_undo_restores_config(self):
        self.run_script("apply")
        self.run_script("apply")
        self.run_script("undo")
        self.assertEqual(self.read(self.cfg), CONFIG_TXT)
        self.run_script("undo")  # undo twice is harmless
        self.assertEqual(self.read(self.cfg), CONFIG_TXT)

    # --------------------------------------------------------- cmdline.txt
    def test_cmdline(self):
        self.run_script("apply")
        cmd = self.read(self.cmd)
        self.assertEqual(cmd.count("\n"), 1)
        self.assertTrue(cmd.endswith("\n"))
        toks = cmd.split()
        self.assertNotIn("console=serial0,115200", toks)
        for t in ("fsck.mode=skip", "logo.nologo", "console=tty1", "overlayroot=tmpfs",
                  "root=PARTUUID=1c5d281f-02", "rootwait", "quiet", "loglevel=3"):
            self.assertIn(t, toks)
        self.assertEqual(len(toks), len(set(toks)))

    def test_cmdline_undo(self):
        self.run_script("apply")
        self.run_script("apply")
        self.run_script("undo")
        self.assertEqual(sorted(self.read(self.cmd).split()), sorted(CMDLINE_TXT.split()))
        self.assertFalse(os.path.exists(self.cmd + ".fastboot-state"))

    def test_cmdline_undo_keeps_own_tokens(self):
        # a token that was there before the script must survive undo
        with open(self.cmd, "w") as f:
            f.write("root=PARTUUID=x-02 rootwait fsck.mode=skip quiet\n")
        self.run_script("apply")
        self.run_script("undo")
        self.assertEqual(self.read(self.cmd).split(),
                         ["root=PARTUUID=x-02", "rootwait", "fsck.mode=skip", "quiet"])

    def test_cmdline_survives_overlay_toggle(self):
        # raspi-config overlay-off removes overlayroot=tmpfs between apply and undo
        self.run_script("apply")
        toks = [t for t in self.read(self.cmd).split() if t != "overlayroot=tmpfs"]
        with open(self.cmd, "w") as f:
            f.write(" ".join(toks) + "\n")
        self.run_script("undo")
        want = sorted(t for t in CMDLINE_TXT.split() if t != "overlayroot=tmpfs")
        self.assertEqual(sorted(self.read(self.cmd).split()), want)

    # --------------------------------------------------------- kernel8.img
    def test_kernel_unpacked_and_back(self):
        self.run_script("apply")
        self.assertEqual(self.read(self.kernel, "rb"), KERNEL_PAYLOAD)
        self.run_script("apply")
        self.assertEqual(self.read(self.kernel, "rb"), KERNEL_PAYLOAD)
        self.run_script("undo")
        packed = self.read(self.kernel, "rb")
        self.assertEqual(packed[:2], b"\x1f\x8b")
        self.assertEqual(gzip.decompress(packed), KERNEL_PAYLOAD)

    def test_kernel_knob_off(self):
        before = self.read(self.kernel, "rb")
        self.run_script("apply", UNCOMPRESSED_KERNEL="0")
        self.assertEqual(self.read(self.kernel, "rb"), before)

    def test_status(self):
        self.run_script("apply")
        out = self.run_script("status")
        self.assertIn("kernel8.img: uncompressed", out)
        self.assertIn("fsck.mode=skip", out)


if __name__ == "__main__":
    unittest.main()
