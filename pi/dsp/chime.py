"""zvukar: short chimes through the car speakers (Owner picked them by ear).

- "ready":        Cmaj9 swell, 2.6 s, once per boot when the Pi is ready to
                  connect (bluetoothd, adapter, A2DP endpoint, DSP chain, card)
- "connected":    rising sibling, 1.4 s, a phone connected for audio
- "disconnected": falling minor sibling, 1.5 s, the last phone went away

swell(notes, dur, att, dec, stagger): note k starts at k*stagger s, sample =
env*(sin(2 pi f t) + 0.2 sin(2 pi 1.003 f t)), env = min(1, t/att) *
exp(-max(0, t-att)*dec) (t from the note start); sum, linear fade out over the
last 0.3 s, peak = 0.8 * 10**(-14/20) (about -15.9 dBFS). Starts and ends at 0.

The sound is generated in pure python (no numpy on the Pi) into the runtime
dir (RAM) and played with pw-cat into the audi_dsp sink, so volume, mute,
mapping and EQ apply. Nothing here may block or kill the service.
"""
import math
import os
import struct
import threading
import time
import wave

RATE = 48000
PEAK = 0.8 * 10 ** (-14 / 20.0)
DETUNE = 1.003               # slow beating = soft chorus
DETUNE_LEVEL = 0.2
FADE_S = 0.3

CHIMES = {
    "ready": {"notes": (48, 55, 64, 71, 74), "length": 2.6, "attack": 0.6,
              "decay": 1.4, "stagger": 0.0},
    "connected": {"notes": (55, 62, 71, 78), "length": 1.4, "attack": 0.25,
                  "decay": 2.2, "stagger": 0.07},
    "disconnected": {"notes": (69, 64, 60, 57), "length": 1.5, "attack": 0.25,
                     "decay": 2.0, "stagger": 0.09},
}


def hz(m):
    return 440.0 * 2 ** ((m - 69) / 12.0)


def render(kind, rate=RATE, peak=PEAK):
    """Mono samples (floats, max |x| = peak) of chime `kind`."""
    spec = CHIMES[kind]
    n = int(round(spec["length"] * rate))
    att, dec = spec["attack"], spec["decay"]
    out = [0.0] * n
    for k, m in enumerate(spec["notes"]):
        f = hz(m)
        w1 = 2 * math.pi * f / rate
        w2 = 2 * math.pi * f * DETUNE / rate
        s0 = int(round(k * spec["stagger"] * rate))
        for i in range(n - s0):
            t = i / rate
            env = min(1.0, t / att) * math.exp(-max(0.0, t - att) * dec)
            out[s0 + i] += env * (math.sin(w1 * i) + DETUNE_LEVEL * math.sin(w2 * i))
    fade = max(1, int(round(FADE_S * rate)))
    for i in range(fade):          # linear, last sample exactly 0
        out[n - 1 - i] *= i / fade
    top = max(abs(v) for v in out) or 1.0
    return [v * peak / top for v in out]


def write_wav(path, kind, rate=RATE, peak=PEAK):
    """Stereo (L = R) 16 bit WAV, written atomically."""
    frames = bytearray()
    for v in render(kind, rate, peak):
        s = max(-32767, min(32767, int(round(v * 32767))))
        frames += struct.pack("<hh", s, s)
    tmp = path + ".tmp"
    with wave.open(tmp, "wb") as w:
        w.setnchannels(2)
        w.setsampwidth(2)
        w.setframerate(rate)
        w.writeframes(bytes(frames))
    os.replace(tmp, path)
    return path


# ------------------------------------------------------------- triggers ---
BOOT_TIMEOUT_S = 45.0        # bluetooth + chain normally ready well before
BOOT_POLL_S = 2.0
PLAY_TIMEOUT_S = 10.0
BT_POLL_S = 2.0
BT_SETTLE_S = 1.5            # let the link settle before deciding
GONE_GIVE_UP_S = 10.0        # transport gone but device still connected
BT_COOLDOWN_S = 20.0         # one chime per phone and kind per 20 s
BOOT_MARKER = "chime_boot_done"   # in the runtime dir (tmpfs = once per boot)


class Chimes:
    """When to play. Everything audio/bluez/time is injected (tests use fakes).

    enabled()        -> bool   options.chimes
    play(kind)       -> bool   play one chime (blocking, short), True = played
    ready()          -> bool   ready to connect: bluetooth + chain + card up
    music_playing()  -> bool   a phone streams / is playing
    busy()           -> bool   test tone running
    shutting_down()  -> bool   the Pi is going down (no disconnect chime)
    marker           path of the once-per-boot file (None = in memory only)
    """

    def __init__(self, enabled, play, ready, music_playing, busy=lambda: False,
                 shutting_down=lambda: False, marker=None, log=print,
                 clock=time.monotonic, sleep=time.sleep):
        self.enabled = enabled
        self.play = play
        self.ready = ready
        self.music_playing = music_playing
        self.busy = busy
        self.shutting_down = shutting_down
        self.marker = marker
        self.log = log
        self.clock = clock
        self.sleep = sleep
        self._booted = False
        self._last = {}
        self._lock = threading.Lock()

    def _boot_done(self):
        return self._booted or bool(self.marker and os.path.exists(self.marker))

    def _mark_boot(self):
        self._booted = True
        if self.marker:
            try:
                with open(self.marker, "w") as f:
                    f.write("1\n")
            except OSError as e:
                self.log("chime: marker %s" % e)

    def _safe(self, fn, default):
        try:
            return fn()
        except Exception as e:      # a broken probe must not stop the service
            self.log("chime: %r" % e)
            return default

    def _play(self, kind):
        with self._lock:            # never two chimes on top of each other
            return self._safe(lambda: self.play(kind), False)

    def boot(self, timeout=BOOT_TIMEOUT_S, poll=BOOT_POLL_S):
        """Play "ready" once per boot as soon as the Pi is ready to connect;
        give up after `timeout`. Returns what happened (logs, tests)."""
        if self._boot_done():
            return "already"
        end = self.clock() + timeout
        while True:
            if not self._safe(self.enabled, False):
                return "disabled"
            if self._safe(self.ready, False) and not self._safe(self.busy, True):
                if self._safe(self.music_playing, False):
                    self._mark_boot()        # music is already on, stay quiet
                    return "music"
                if self._play("ready"):
                    self._mark_boot()
                    self.log("chime: ready")
                    return "played"
            if self.clock() >= end:
                self.log("chime: not ready after %.0f s, skipped" % timeout)
                return "timeout"
            self.sleep(poll)

    def _cooldown(self, kind, device):
        now = self.clock()
        last = self._last.get((kind, device))
        if last is not None and now - last < BT_COOLDOWN_S:
            return True
        self._last[(kind, device)] = now
        return False

    def phone_connected(self, device):
        """A phone connected for audio. Skipped while music already plays
        (it is then obvious that the phone is there)."""
        if not self._safe(self.enabled, False):
            return "disabled"
        if self._safe(self.busy, True) or self._safe(self.music_playing, True):
            return "music"
        if self._cooldown("connected", device):
            return "cooldown"
        if self._play("connected"):
            self.log("chime: connected %s" % device)
            return "played"
        return "failed"

    def phone_disconnected(self, device):
        """The last audio phone went away (not on shutdown)."""
        if not self._safe(self.enabled, False):
            return "disabled"
        if self._safe(self.shutting_down, True):
            return "shutdown"
        if self._safe(self.busy, True):
            return "busy"
        if self._cooldown("disconnected", device):
            return "cooldown"
        if self._play("disconnected"):
            self.log("chime: disconnected %s" % device)
            return "played"
        return "failed"


class BtWatcher:
    """Turns periodic BlueZ summaries (bt_policy.summarize) into events
    [("connected"|"disconnected", device path)].

    - transports present at the first summary (service restarted with a phone
      on) never give events
    - a new A2DP transport gives "connected" once it is still there `settle`
      s later
    - a transport that is gone gives "disconnected" once its device is not
      connected any more, but only when no other phone is on audio (a phone
      that replaced another one, e.g. the priority phone, stays calm) and the
      adapter is still powered (bluetoothd stopping = shutdown)
    - bluez gone (summary None) gives nothing
    """

    def __init__(self, settle=BT_SETTLE_S, clock=time.monotonic):
        self.settle = settle
        self.clock = clock
        self.known = None
        self.new = {}
        self.gone = {}

    def update(self, summ):
        if summ is None:
            return []
        now = self.clock()
        cur = dict(summ["transports"])
        if self.known is None:
            self.known = cur
            return []
        for path, dev in cur.items():
            if path not in self.known:
                self.new[path] = (dev, now)
        for path, dev in self.known.items():
            if path not in cur:
                if path in self.new:               # never announced: stay quiet
                    del self.new[path]
                else:
                    self.gone[path] = (dev, now)
        self.known = cur
        on_audio = set(cur.values())
        out = []
        for path, (dev, t0) in list(self.new.items()):
            if now - t0 >= self.settle:
                del self.new[path]
                if ("connected", dev) not in out:
                    out.append(("connected", dev))
        for path, (dev, t0) in list(self.gone.items()):
            if dev in on_audio:                    # transport came back
                del self.gone[path]
            elif not summ["powered"]:
                del self.gone[path]
            elif dev not in summ["connected"]:
                del self.gone[path]
                if not on_audio and ("disconnected", dev) not in out:
                    out.append(("disconnected", dev))
            elif now - t0 >= GONE_GIVE_UP_S:
                del self.gone[path]                # A2DP off, phone still on (call)
        return out


def watch_bt(chimes, summary, stop, poll=BT_POLL_S, log=print, on_connected=None):
    """Thread: poll BlueZ, chime for phones that came or went.
    `summary()` -> bt_policy.summarize(...) or None (bluez not there).
    `on_connected(device)` is called for every new audio phone (default
    priority phone)."""
    w = BtWatcher(settle=min(BT_SETTLE_S, poll))
    while not stop.is_set():
        try:
            for kind, dev in w.update(summary()):
                if stop.is_set():
                    return
                if kind == "connected":
                    if on_connected:
                        on_connected(dev)
                    chimes.phone_connected(dev)
                else:
                    chimes.phone_disconnected(dev)
        except Exception as e:
            log("chime bt: %r" % e)
        stop.wait(poll)
