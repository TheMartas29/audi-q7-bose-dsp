"""zvukar: PipeWire side (runs as the PipeWire user `pi`).

- chain process = user unit zvukar-chain.service (`pipewire -c $XDG_RUNTIME_DIR/zvukar/chain.conf`)
- live values   = `pw-cli set-param <capture node id> Props { params = [...] }`
- test noise    = pw-cat playing pink.wav (stereo, L = R) into the audi_dsp sink
- housekeeping  = StarTech in 7.1 profile, audi_dsp is the default sink
"""
import json
import os
import random
import struct
import subprocess
import threading
import time
import wave

import dsp_core as core

STARTECH_CARD = "ICUSBAUDIO7D"
STARTECH_PROFILE = "output:analog-surround-71+input:analog-stereo"
SINK = "audi_dsp"
MIC = "audi_startech_in"
NOISE_LOOP_S = 2.0
UNIT = "zvukar-chain.service"
AEC_ARGS = ["module-echo-cancel", "aec_method=webrtc", "source_name=audi_ec_source",
            "sink_name=audi_ec_sink", "source_master=audi_startech_in", "sink_master=audi_dsp",
            "channels=1",
            "aec_args=webrtc.high_pass_filter=true webrtc.noise_suppression=true "
            "webrtc.gain_control=true webrtc.extended_filter=true "
            "webrtc.delay_agnostic=true webrtc.voice_detection=true"]
AEC_SINK = "audi_ec_sink"
AEC_SOURCE = "audi_ec_source"
AEC_STOP_GRACE_S = 5.0
# "fresh" node checks in one housekeeping pass share one pw-dump: each pw-dump
# is a new PipeWire client (~80 % of a core for a moment on the Pi Zero 2)
FRESH_S = 0.5


def user_env():
    uid = os.getuid()
    env = dict(os.environ)
    env.setdefault("XDG_RUNTIME_DIR", "/run/user/%d" % uid)
    env.setdefault("DBUS_SESSION_BUS_ADDRESS",
                   "unix:path=%s/bus" % env["XDG_RUNTIME_DIR"])
    return env


def write_pink_wav(path, seconds=2.0, rate=core.RATE,
                   peak_dbfs=core.TEST_LEVEL_DBFS, seed=1):
    """Pink noise (Paul Kellet filter), stereo L = R, 16 bit, peak normalised."""
    rnd = random.Random(seed)
    n = int(seconds * rate)
    b = [0.0] * 7
    vals = []
    for _ in range(n):
        w = rnd.uniform(-1.0, 1.0)
        b[0] = 0.99886 * b[0] + w * 0.0555179
        b[1] = 0.99332 * b[1] + w * 0.0750759
        b[2] = 0.96900 * b[2] + w * 0.1538520
        b[3] = 0.86650 * b[3] + w * 0.3104856
        b[4] = 0.55000 * b[4] + w * 0.5329522
        b[5] = -0.7616 * b[5] - w * 0.0168980
        vals.append(b[0] + b[1] + b[2] + b[3] + b[4] + b[5] + b[6] + w * 0.5362)
        b[6] = w * 0.115926
    peak = max(abs(v) for v in vals) or 1.0
    scale = 32767 * (10 ** (peak_dbfs / 20.0)) / peak
    fade = int(0.05 * rate)
    frames = bytearray()
    for i, v in enumerate(vals):
        g = min(1.0, i / fade, (n - 1 - i) / fade)
        s = int(round(v * scale * g))
        frames += struct.pack("<hh", s, s)
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    os.replace(tmp, path)
    return path


APPLY_MIN_INTERVAL_S = 1.0 / 30


class PipeWireBackend:
    def __init__(self, run_dir=None, log=print):
        self.env = user_env()
        self.run_dir = run_dir or os.path.join(self.env["XDG_RUNTIME_DIR"], "zvukar")
        self.conf_path = os.path.join(self.run_dir, "chain.conf")
        self.noise_path = os.path.join(self.run_dir, "pink.wav")
        self.log = log
        self.ids = {}
        self._dump_cache = (0.0, [])
        self._noise = None
        self._noise_stop = None
        self._muted = []
        self._aec_on = False
        self._aec_mod = None
        self._call_seen = 0.0
        self._lock = threading.Lock()
        self._pending = {}
        self._sending = False
        self._applier = None
        self._pend_lock = threading.Lock()
        self._pend_cv = threading.Condition(self._pend_lock)

    # ---- helpers
    def _run(self, args, timeout=8):
        try:
            return subprocess.run(args, env=self.env, capture_output=True, text=True,
                                  timeout=timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            self.log("cmd failed %s: %s" % (args[0], e))
            return None

    def dump(self, max_age=1.0):
        t, data = self._dump_cache
        if time.monotonic() - t < max_age:
            return data
        r = self._run(["pw-dump", "--no-colors"])
        data = []
        if r and r.returncode == 0:
            try:
                data = json.loads(r.stdout)
            except ValueError:
                data = []
        self._dump_cache = (time.monotonic(), data)
        return data

    def nodes(self, max_age=1.0):
        out = {}
        for o in self.dump(max_age):
            if o.get("type") == "PipeWire:Interface:Node":
                p = (o.get("info") or {}).get("props") or {}
                if "node.name" in p:
                    out[p["node.name"]] = o["id"]
        return out

    def pipewire_ready(self):
        r = self._run(["pw-cli", "info", "0"], timeout=4)
        return bool(r and r.returncode == 0)

    # ---- backend interface
    def apply(self, chain, params):
        """Queue values; the applier thread merges everything queued since its
        last pw-cli call into one call (fast sliders, set returns at once)."""
        if not params:
            return
        with self._pend_lock:
            self._pending.setdefault(chain, {}).update(params)
            if self._applier is None or not self._applier.is_alive():
                self._applier = threading.Thread(target=self._apply_loop, daemon=True,
                                                 name="pw-apply")
                self._applier.start()
            self._pend_cv.notify()

    def flush(self, timeout=5.0):
        """Wait until everything queued has been sent (tests, selftest)."""
        end = time.monotonic() + timeout
        with self._pend_lock:
            while (self._pending or self._sending) and time.monotonic() < end:
                self._pend_cv.wait(0.05)

    def _apply_loop(self):
        last = 0.0
        while True:
            gap = last + APPLY_MIN_INTERVAL_S - time.monotonic()
            if gap > 0:                  # max ~30 pw-cli calls/s, values merge meanwhile
                time.sleep(gap)
            last = time.monotonic()
            with self._pend_lock:
                while not self._pending:
                    self._pend_cv.wait()
                batch, self._pending = self._pending, {}
                self._sending = True
            try:
                for chain, params in batch.items():
                    self._apply_now(chain, params)
            finally:
                with self._pend_lock:
                    self._sending = False
                    self._pend_cv.notify_all()

    def _apply_now(self, chain, params):
        name = "audi_dsp_%s_in" % chain
        for attempt in (0, 1):
            nid = self.nodes(max_age=0 if attempt else 30).get(name)
            if nid is None:
                continue
            r = self._run(["pw-cli", "set-param", str(nid), "Props", core.pw_props_arg(params)])
            if r and r.returncode == 0 and "rror" not in (r.stderr or ""):
                return
        self.log("apply %s: node not ready" % chain)

    def rebuild(self, conf):
        os.makedirs(self.run_dir, exist_ok=True)
        tmp = self.conf_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            f.write(conf)
        os.replace(tmp, self.conf_path)
        self._run(["systemctl", "--user", "restart", UNIT], timeout=20)
        self._dump_cache = (0.0, [])

    def small_present(self):
        return core.SMALL_NODE in self.nodes(max_age=FRESH_S)

    def startech_present(self):
        return core.STARTECH_NODE in self.nodes()

    def prepare_noise(self):
        """Generate the 2 s pink loop in the runtime dir (RAM) if missing."""
        if not os.path.exists(self.noise_path):
            os.makedirs(self.run_dir, exist_ok=True)
            write_pink_wav(self.noise_path, seconds=NOISE_LOOP_S)

    def start_noise(self):
        """Loop the pink noise file until stop_noise()."""
        with self._lock:
            self._stop_noise_locked()
            self.prepare_noise()
            stop = threading.Event()
            self._noise_stop = stop
            threading.Thread(target=self._noise_loop, args=(stop,), daemon=True).start()

    def _noise_loop(self, stop):
        while not stop.is_set():
            try:
                p = subprocess.Popen(
                    ["pw-cat", "--playback", "--target", SINK, "--volume", "1.0",
                     "-P", "{ node.name = zvukar_test_noise }", self.noise_path],
                    env=self.env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            except OSError as e:
                self.log("noise: %s" % e)
                return
            with self._lock:
                self._noise = p
            while p.poll() is None:
                if stop.wait(0.1):
                    p.terminate()
                    try:
                        p.wait(2)
                    except subprocess.TimeoutExpired:
                        p.kill()
                    return

    def _stop_noise_locked(self):
        if self._noise_stop is not None:
            self._noise_stop.set()
            self._noise_stop = None
        if self._noise and self._noise.poll() is None:
            self._noise.terminate()
        self._noise = None

    def stop_noise(self):
        with self._lock:
            self._stop_noise_locked()

    # ---- music during test tones
    def _streams(self, kind):
        r = self._run(["pactl", "--format=json", "list", kind])
        if not r or r.returncode != 0:
            return []
        try:
            return json.loads(r.stdout)
        except ValueError:
            return []

    def _sink_index(self, name):
        for s in self._streams("sinks"):
            if s.get("name") == name:
                return s.get("index")
        return None

    def music_mute(self, on):
        """Mute (or restore) every stream into audi_dsp except our test noise."""
        if on:
            sink = self._sink_index(SINK)
            self._muted = []
            for si in self._streams("sink-inputs"):
                props = si.get("properties", {})
                if si.get("sink") != sink or props.get("node.name") in (
                        "zvukar_test_noise", "zvukar_chime"):
                    continue
                if not si.get("mute"):
                    self._run(["pactl", "set-sink-input-mute", str(si["index"]), "1"])
                    self._muted.append(si["index"])
        else:
            for idx in getattr(self, "_muted", []):
                self._run(["pactl", "set-sink-input-mute", str(idx), "0"])
            self._muted = []

    def pause_player(self):
        """AVRCP pause on the phone(s) that are playing (BlueZ MediaPlayer1)."""
        try:
            import dbus
            bus = dbus.SystemBus()
            om = dbus.Interface(bus.get_object("org.bluez", "/"),
                                "org.freedesktop.DBus.ObjectManager")
            for path, ifs in om.GetManagedObjects().items():
                mp = ifs.get("org.bluez.MediaPlayer1")
                if mp is not None and str(mp.get("Status", "")) == "playing":
                    dbus.Interface(bus.get_object("org.bluez", path),
                                   "org.bluez.MediaPlayer1").Pause()
                    self.log("avrcp pause %s" % path)
        except Exception as e:
            self.log("avrcp pause failed: %r" % e)

    # ---- chimes (chime.py) and phones (bt_policy.py)
    def _bluez_objects(self):
        """BlueZ managed objects on a private bus connection (this runs in its
        own threads, the BLE server owns the shared one). None = no bluez."""
        try:
            import dbus
            with self._lock:
                if getattr(self, "_chime_bus", None) is None:
                    self._chime_bus = dbus.SystemBus(private=True)
                bus = self._chime_bus
            om = dbus.Interface(bus.get_object("org.bluez", "/"),
                                "org.freedesktop.DBus.ObjectManager")
            objs = om.GetManagedObjects()
            self._bluez_warned = False
            return objs
        except Exception as e:
            self._chime_bus = None
            if not getattr(self, "_bluez_warned", False):
                self.log("bluez not reachable (%r)" % e)
                self._bluez_warned = True
            return None

    def bluez_summary(self):
        """bt_policy.summarize() of BlueZ, None when bluez is not there."""
        import bt_policy
        objs = self._bluez_objects()
        return None if objs is None else bt_policy.summarize(objs)

    def music_playing(self):
        s = self.bluez_summary()
        return bool(s and s["playing"])

    def chime_ready(self):
        """Ready to connect: DSP chain, StarTech and audi_dsp up, bluetooth
        adapter powered + visible with the A2DP sink endpoint registered."""
        names = self.nodes(max_age=FRESH_S)
        if not ("audi_dsp_main_in" in names and core.STARTECH_NODE in names
                and SINK in names):
            return False
        s = self.bluez_summary()
        return bool(s and s["ready"])

    def shutting_down(self):
        r = self._run(["systemctl", "is-system-running"], timeout=3)
        return bool(r and r.stdout.strip() == "stopping")

    def play_chime(self, kind):
        """Play one chime into audi_dsp (blocks for its length, max 10 s)."""
        import chime
        path = os.path.join(self.run_dir, "chime_%s.wav" % kind)
        if not os.path.exists(path):
            os.makedirs(self.run_dir, exist_ok=True)
            chime.write_wav(path, kind)
        r = self._run(["pw-cat", "--playback", "--target", SINK, "--volume", "1.0",
                       "-P", "{ node.name = zvukar_chime media.role = Notification }", path],
                      timeout=chime.PLAY_TIMEOUT_S)
        return bool(r and r.returncode == 0)

    def prepare_chimes(self, kinds=None):
        """Render the chime files ahead (pure python, a few s on the Pi)."""
        import chime
        os.makedirs(self.run_dir, exist_ok=True)
        for kind in kinds or chime.CHIMES:
            path = os.path.join(self.run_dir, "chime_%s.wav" % kind)
            if not os.path.exists(path):
                chime.write_wav(path, kind)

    # ---- echo cancel only during calls
    def call_streams(self):
        """(sink-inputs, source-outputs) of Bluetooth HFP/HSP (SCO) audio."""
        def is_sco(s):
            p = s.get("properties", {})
            prof = str(p.get("api.bluez5.profile", ""))
            fac = str(p.get("factory.name", ""))
            return "sco" in fac or (p.get("device.api") == "bluez5" and prof
                                    and not prof.startswith("a2dp")) or \
                p.get("zvukar.fake-call") == "true"
        return ([s for s in self._streams("sink-inputs") if is_sco(s)],
                [s for s in self._streams("source-outputs") if is_sco(s)])

    def update_aec(self):
        """Start the echo canceller for a call, route the call through it,
        stop it a few seconds after the call. Returns True while in a call."""
        ins, outs = self.call_streams()
        now = time.monotonic()
        if ins or outs:
            self._call_seen = now
            if not self._aec_on:
                self.log("call: starting echo cancel")
                r = self._run(["pactl", "load-module"] + AEC_ARGS, timeout=20)
                self._aec_mod = r.stdout.strip() if r and r.returncode == 0 else None
                if not self._aec_mod:
                    self.log("echo cancel load failed: %s" % (r.stderr.strip() if r else "?"))
                self._aec_on = True
                for _ in range(30):
                    if AEC_SINK in self.nodes(max_age=0):
                        break
                    time.sleep(0.1)
            nodes = self.nodes(max_age=0)
            if AEC_SINK in nodes:
                aec_sink = self._sink_index(AEC_SINK)
                for s in ins:
                    if s.get("sink") != aec_sink:
                        self._run(["pactl", "move-sink-input", str(s["index"]), AEC_SINK])
                src_idx = None
                for s in self._streams("sources"):
                    if s.get("name") == AEC_SOURCE:
                        src_idx = s.get("index")
                for s in outs:
                    if s.get("source") != src_idx:
                        self._run(["pactl", "move-source-output", str(s["index"]), AEC_SOURCE])
            return True
        if self._aec_on and now - self._call_seen > AEC_STOP_GRACE_S:
            self.log("call ended: stopping echo cancel")
            if self._aec_mod:
                self._run(["pactl", "unload-module", self._aec_mod], timeout=20)
            self._aec_mod = None
            self._aec_on = False
        return False

    def watch_streams(self, on_event, stop):
        """Run `pactl subscribe` and call on_event() on stream/card changes."""
        while not stop.is_set():
            try:
                p = subprocess.Popen(["pactl", "subscribe"], env=self.env,
                                     stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                     text=True)
            except OSError:
                stop.wait(5)
                continue
            for line in p.stdout:
                if stop.is_set():
                    break
                if ("'new'" in line or "'remove'" in line) and any(
                        k in line for k in ("sink-input", "source-output", "card")):
                    on_event()
            p.kill()
            stop.wait(2)

    # ---- housekeeping
    def housekeeping(self):
        """Keep the StarTech in 7.1 and audi_dsp as default sink."""
        r = self._run(["pactl", "--format=json", "list", "cards"])
        if r and r.returncode == 0:
            try:
                cards = json.loads(r.stdout)
            except ValueError:
                cards = []
            for c in cards:
                props = c.get("properties", {})
                if props.get("api.alsa.card.name") == STARTECH_CARD or \
                        props.get("alsa.card_name") == STARTECH_CARD:
                    if c.get("active_profile") != STARTECH_PROFILE:
                        self.log("startech profile -> 7.1")
                        self._run(["pactl", "set-card-profile", c["name"], STARTECH_PROFILE])
        r = self._run(["pactl", "get-default-source"])
        if r and r.returncode == 0 and r.stdout.strip() != MIC and MIC in self.nodes():
            self.log("default source -> %s" % MIC)
            self._run(["pactl", "set-default-source", MIC])
        r = self._run(["pactl", "get-default-sink"])
        if r and r.returncode == 0 and r.stdout.strip() != SINK and SINK in self.nodes():
            self._run(["pactl", "set-default-sink", SINK])

    def status(self):
        names = self.nodes()
        phone = None
        for o in self.dump():
            p = (o.get("info") or {}).get("props") or {}
            if o.get("type") == "PipeWire:Interface:Device" and p.get("device.api") == "bluez5":
                phone = p.get("device.description") or p.get("device.alias") or phone
        temp = None
        try:
            with open("/sys/class/thermal/thermal_zone0/temp") as f:
                temp = round(int(f.read().strip()) / 1000.0, 1)
        except (OSError, ValueError):
            pass
        throttled = False
        r = self._run(["vcgencmd", "get_throttled"], timeout=3)
        if r and r.returncode == 0 and "=" in r.stdout:
            try:
                throttled = (int(r.stdout.strip().split("=")[1], 16) & 0xF) != 0
            except ValueError:
                pass
        return {"event": "status",
                "cards": {"startech": core.STARTECH_NODE in names,
                          "small": core.SMALL_NODE in names},
                "bt_audio": phone,
                "cpu_temp": temp if temp is not None else 0.0,
                "throttled": throttled}

    def chain_id(self):
        return self.nodes(max_age=FRESH_S).get("audi_dsp_main_in")

