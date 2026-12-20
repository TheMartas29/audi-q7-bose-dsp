"""audi-dsp BLE protocol: constants, framing (chunker/reassembler), state validation.

Pure stdlib, shared reference implementation for the Pi server, the iOS app and the
Mac test client. Golden vectors: vectors.json (copy in pi/dsp/PROTOKOL_VEKTORY.json).

Framing: one message = UTF-8 JSON (compact, no spaces, keys in insertion order).
It is split into packets; each packet = 1 header byte + payload.
  header bit7    = 1 on the last packet of the message
  header bits0-6 = packet index within the message, modulo 128 (0, 1, ..., 127, 0, ...)
  payload max    = ATT MTU - 3 (ATT header) - 1 (our header)
A message always has at least one packet. The receiver appends payloads until bit7,
then decodes UTF-8 + JSON. An index that does not match the expected one (mod 128)
drops the partial message (resync on next packet with index 0).
"""
import json

SERVICE_UUID = "6A7D0001-3C2B-4E8A-9F11-2B5C0A1D7E01"
COMMAND_UUID = "6A7D0002-3C2B-4E8A-9F11-2B5C0A1D7E01"
STATE_UUID = "6A7D0003-3C2B-4E8A-9F11-2B5C0A1D7E01"
LOCAL_NAME = "audi-dsp"

LAST = 0x80
SEQ_MASK = 0x7F

CHANNEL_IDS = [
    "dash_l", "dash_r", "front_door_l", "front_door_r",
    "rear_door_l", "rear_door_r", "pillar_l", "pillar_r", "sub_center",
]

GLOBAL_RANGES = {
    "volume_db": (-60, 0),
    "balance": (-1, 1),
    "fader": (-1, 1),
    "sub_db": (-20, 10),
    "bass_db": (-12, 12),
    "treble_db": (-12, 12),
}
CHANNEL_RANGES = {"gain_db": (-30, 6), "delay_ms": (0, 20)}
HPF_FREQ = (20, 2000)
LPF_FREQ = (20, 20000)
PEQ_RANGES = {"freq": (20, 20000), "gain_db": (-12, 12), "q": (0.3, 10)}


def encode_message(obj) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def payload_size(mtu: int) -> int:
    n = mtu - 3 - 1
    if n < 1:
        raise ValueError("MTU too small")
    return n


def chunk(data: bytes, mtu: int) -> list:
    n = payload_size(mtu)
    parts = [data[i:i + n] for i in range(0, len(data), n)] or [b""]
    out = []
    for i, p in enumerate(parts):
        h = i & SEQ_MASK
        if i == len(parts) - 1:
            h |= LAST
        out.append(bytes([h]) + p)
    return out


class Reassembler:
    """Feed packets; returns decoded JSON object when a message completes, else None."""

    def __init__(self):
        self.buf = bytearray()
        self.expect = 0
        self.dropped = 0

    def feed(self, pkt: bytes):
        if not pkt:
            return None
        h, payload = pkt[0], pkt[1:]
        idx = h & SEQ_MASK
        if idx != self.expect:
            # out of order: drop partial; a packet with index 0 starts fresh
            if self.buf or self.expect:
                self.dropped += 1
            self.buf.clear()
            self.expect = 0
            if idx != 0:
                return None
        self.buf += payload
        self.expect = (idx + 1) & SEQ_MASK
        if h & LAST:
            data = bytes(self.buf)
            self.buf.clear()
            self.expect = 0
            return json.loads(data.decode("utf-8"))
        return None


def _num(x):
    return isinstance(x, (int, float)) and not isinstance(x, bool)


def _rng(errs, where, val, lo, hi):
    if not _num(val):
        errs.append(f"{where}: not a number ({val!r})")
    elif not (lo <= val <= hi):
        errs.append(f"{where}: {val} out of {lo}..{hi}")


def _bool(errs, where, val):
    if not isinstance(val, bool):
        errs.append(f"{where}: not bool ({val!r})")


def validate_state(s) -> list:
    """Return list of schema errors (empty = valid)."""
    e = []
    if not isinstance(s, dict):
        return ["state: not an object"]
    if s.get("v") != 1:
        e.append(f"v: expected 1, got {s.get('v')!r}")
    if not isinstance(s.get("seq"), int) or isinstance(s.get("seq"), bool):
        e.append("seq: not int")
    g = s.get("global")
    if not isinstance(g, dict):
        e.append("global: missing")
    else:
        for k, (lo, hi) in GLOBAL_RANGES.items():
            _rng(e, f"global.{k}", g.get(k), lo, hi)
        _bool(e, "global.mute", g.get("mute"))
    ch = s.get("channels")
    if not isinstance(ch, list) or len(ch) != 9:
        e.append("channels: expected list of 9")
    else:
        ids = [c.get("id") if isinstance(c, dict) else None for c in ch]
        if ids != CHANNEL_IDS:
            e.append(f"channels: order {ids} != {CHANNEL_IDS}")
        for c in ch:
            if not isinstance(c, dict):
                continue
            w = f"channels.{c.get('id')}"
            if not isinstance(c.get("name"), str) or not c.get("name"):
                e.append(f"{w}.name: missing")
            for k, (lo, hi) in CHANNEL_RANGES.items():
                _rng(e, f"{w}.{k}", c.get(k), lo, hi)
            _bool(e, f"{w}.mute", c.get("mute"))
            _bool(e, f"{w}.invert", c.get("invert"))
            for f, (lo, hi) in (("hpf", HPF_FREQ), ("lpf", LPF_FREQ)):
                fl = c.get(f)
                if not isinstance(fl, dict):
                    e.append(f"{w}.{f}: missing")
                    continue
                _bool(e, f"{w}.{f}.on", fl.get("on"))
                _rng(e, f"{w}.{f}.freq", fl.get("freq"), lo, hi)
            peq = c.get("peq")
            if not isinstance(peq, list) or len(peq) != 3:
                e.append(f"{w}.peq: expected 3 bands")
            else:
                for i, b in enumerate(peq):
                    if not isinstance(b, dict):
                        e.append(f"{w}.peq.{i}: not object")
                        continue
                    for k, (lo, hi) in PEQ_RANGES.items():
                        _rng(e, f"{w}.peq.{i}.{k}", b.get(k), lo, hi)
    p = s.get("presets")
    if not isinstance(p, list) or not all(isinstance(x, str) for x in p):
        e.append("presets: expected list of str")
    ap = s.get("active_preset")
    if ap is not None and not isinstance(ap, str):
        e.append("active_preset: expected str or null")
    return e


def default_state():
    """Example state (used for golden vectors / mocks), not the Pi's actual defaults."""
    names = ["palubka l", "palubka p", "predni dvere l", "predni dvere p",
             "zadni dvere l", "zadni dvere p", "sloupek l", "sloupek p", "sub a centr"]
    chans = []
    for cid, nm in zip(CHANNEL_IDS, names):
        sub = cid == "sub_center"
        chans.append({
            "id": cid, "name": nm, "gain_db": -6, "mute": False, "invert": False,
            "delay_ms": 0,
            "hpf": {"on": not sub, "freq": 80},
            "lpf": {"on": sub, "freq": 120 if sub else 20000},
            "peq": [{"freq": f, "gain_db": 0, "q": 1.0} for f in (100, 1000, 8000)],
        })
    return {"v": 1, "seq": 0,
            "global": {"volume_db": -20, "mute": False, "balance": 0, "fader": 0,
                       "sub_db": 0, "bass_db": 0, "treble_db": 0},
            "channels": chans, "presets": ["ridic", "vsichni"], "active_preset": None}
