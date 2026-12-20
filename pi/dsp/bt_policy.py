"""Bluetooth phone policy for audi-dsp (pure logic, no D-Bus here).

Used by zvukar (chimes, default priority phone) and by bt-car-agent (root,
reconnect + kick), which imports it from /opt/zvukar.

Two paired phones in the car, the owner's rule "my phone has priority":
- config.json `bt.priority_device` = MAC of the priority phone (set over the
  API; when empty, the first phone that connects for audio becomes it)
- after boot the agent pages only the priority phone for PRIORITY_WINDOW_S,
  then any trusted phone (round robin, as before)
- only one phone streams (A2DP) at a time: when the priority phone is on
  audio, every other audio phone is disconnected; without the priority phone
  the newest one wins
- when the priority phone disconnects during this boot, the agent stops
  paging it (manual disconnect = let the others play). If it connects again
  by itself it takes over again.
- calm guard: a phone kicked for the priority phone stays kicked while the
  priority phone is connected. iPhones reconnect by themselves every few
  seconds; the agent drops such a phone right at Connected=True (before any
  A2DP transport, so no audio flap and no chime) and rejects its service
  authorizations. Kept only in memory: cleared when the priority phone
  leaves, when the priority setting changes and on agent/Pi restart. No
  Trusted/Blocked change, pairing is never touched.
"""
import json
import os
import re
import time

DEV_IF = "org.bluez.Device1"
ADP_IF = "org.bluez.Adapter1"
TRANSPORT_IF = "org.bluez.MediaTransport1"
PLAYER_IF = "org.bluez.MediaPlayer1"
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"
A2DP_UUIDS = ("0000110a-0000-1000-8000-00805f9b34fb", A2DP_SINK_UUID)
PRIORITY_WINDOW_S = 15.0
CONFIG = "/boot/firmware/zvukar/config.json"

_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def normalize_mac(v):
    """'aa:bb:..' -> 'AA:BB:..'; None for anything that is not a MAC."""
    if not isinstance(v, str):
        return None
    v = v.strip().upper().replace("-", ":")
    return v if _MAC_RE.match(v) else None


def mac_of(path):
    """/org/bluez/hci0/dev_AA_BB_CC_DD_EE_FF[/...] -> AA:BB:CC:DD:EE:FF"""
    for part in str(path).split("/"):
        if part.startswith("dev_"):
            return normalize_mac(part[4:].replace("_", ":"))
    return None


def summarize(objs):
    """BlueZ GetManagedObjects() -> plain dict:
    transports  {transport path: device path} (A2DP only)
    connected   set of connected device paths
    powered     adapter powered
    ready       ready for a phone: powered, discoverable or already connected,
                A2DP sink endpoint registered (PipeWire/WirePlumber up)
    playing     a transport streams or a player says playing
    """
    out = {"transports": {}, "connected": set(), "powered": False, "ready": False,
           "playing": False}
    adapter = None
    for path, ifs in objs.items():
        a = ifs.get(ADP_IF)
        if a is not None and adapter is None:
            adapter = a
        d = ifs.get(DEV_IF)
        if d is not None and d.get("Connected"):
            out["connected"].add(str(path))
        t = ifs.get(TRANSPORT_IF)
        if t is not None and str(t.get("UUID", "")).lower() in A2DP_UUIDS:
            out["transports"][str(path)] = str(t.get("Device", ""))
            if str(t.get("State", "")) == "active":
                out["playing"] = True
        p = ifs.get(PLAYER_IF)
        if p is not None and str(p.get("Status", "")) == "playing":
            out["playing"] = True
    if adapter is not None:
        out["powered"] = bool(adapter.get("Powered"))
        uuids = [str(u).lower() for u in adapter.get("UUIDs", [])]
        visible = bool(adapter.get("Discoverable")) or bool(out["connected"])
        out["ready"] = out["powered"] and visible and A2DP_SINK_UUID in uuids
    return out


def audio_devices(summary):
    """Device paths that have an A2DP transport (phones on audio)."""
    return sorted(set(summary["transports"].values()))


class PriorityReader:
    """bt.priority_device from config.json, re-read only when it changed."""

    def __init__(self, path=CONFIG):
        self.path = path
        self._key = None
        self._val = None

    def get(self):
        try:
            st = os.stat(self.path)
        except OSError:
            return self._val
        key = (st.st_mtime_ns, st.st_size)
        if key != self._key:
            self._key = key
            try:
                with open(self.path, encoding="utf-8") as f:
                    doc = json.load(f)
                bt = doc.get("bt") if isinstance(doc, dict) else None
                self._val = normalize_mac(bt.get("priority_device")) \
                    if isinstance(bt, dict) else None
            except (OSError, ValueError):
                pass                     # keep the last good value
        return self._val


class Policy:
    """Reconnect order and who gets kicked. Time is injected for tests."""

    def __init__(self, window=PRIORITY_WINDOW_S, clock=time.monotonic):
        self.window = window
        self.clock = clock
        self.t0 = None                  # first moment we could page phones
        self.rr = 0
        self.priority_left = False      # priority phone disconnected this boot
        self.audio_since = {}           # device path -> first seen on audio
        self.prio_on = False            # priority phone connected (ACL)
        self.guard_for = None           # priority MAC the guard belongs to
        self.guarded = set()            # kicked for the priority phone

    def pick_reconnect(self, candidates, priority):
        """Nothing connected: which trusted device (path) to page, or None.
        candidates = paths of paired + trusted devices."""
        now = self.clock()
        if self.t0 is None:
            self.t0 = now
        cands = sorted(candidates)
        prio = next((c for c in cands if priority and mac_of(c) == priority), None)
        if prio and self.priority_left:      # left on purpose: let the others in
            cands.remove(prio)
            prio = None
        if prio and now - self.t0 < self.window:
            return prio
        if not cands:
            return None
        target = cands[self.rr % len(cands)]
        self.rr += 1
        return target

    def device_connected(self, path, priority):
        """Returns True when `path` must be dropped at once (calm guard)."""
        if priority and mac_of(path) == priority:
            self.priority_left = False
            self.prio_on = True
            return False
        return self.is_guarded(path, priority)

    def device_disconnected(self, path, priority):
        if priority and mac_of(path) == priority:
            self.priority_left = True
            self.prio_on = False
            self.guarded.clear()

    def is_guarded(self, path, priority):
        """Kicked for the priority phone and that phone is still here."""
        if not priority or priority != self.guard_for or not self.prio_on:
            self.guarded.clear()
            return False
        return str(path) in self.guarded

    def to_disconnect(self, audio, priority):
        """audio = device paths on A2DP now. Returns the ones to drop so that
        only one phone streams: the priority phone if there, else the newest."""
        now = self.clock()
        for p in audio:
            self.audio_since.setdefault(p, now)
        for p in list(self.audio_since):
            if p not in audio:
                del self.audio_since[p]
        if len(audio) < 2:
            return []
        prio = [p for p in audio if priority and mac_of(p) == priority]
        if prio:
            keep = prio[0]
            self.prio_on = True
            if self.guard_for != priority:
                self.guarded.clear()
                self.guard_for = priority
            self.guarded.update(p for p in audio if p != keep)
        else:
            keep = max(audio, key=lambda p: (self.audio_since[p], p))
        return sorted(p for p in audio if p != keep)
