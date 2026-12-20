"""audi-dsp core: state model, validation, biquad math, PipeWire filter-chain
config generator and live control values.

Pure Python (stdlib only), no I/O, fully unit tested (tests/test_core.py).

Signal flow (fixed graph, every parameter is a live control):

  BT / calls / test noise -> null sink "audi_dsp" [FL FR]
     monitor -> chain "main" (8 outputs) -> StarTech 7.1 sink
     monitor -> chain "sub"  (1 output)  -> small USB card (mono to both jacks)

Per output channel:
  mixer(In1 = L, In2 = R, In4 = sine)
  -> hp1 hp2 (LR4 high pass) -> lp1 lp2 (LR4 low pass) -> eq0 eq1 eq2 (peaking)
  -> bass (low shelf 100 Hz) -> treb (high shelf 8 kHz) -> pol (polarity) -> delay

Every biquad is `bq_raw`; coefficients are computed here for RATE, so the
PipeWire graph is pinned to 48 kHz (A2DP 44.1 kHz is resampled).
"""
import copy
import math
import re

RATE = 48000
MAX_DELAY_S = 0.025
TEST_LEVEL_DBFS = -30.0          # hard limit for test tones
TEST_AUTO_STOP_S = 30
BASS_FREQ = 100.0
TREBLE_FREQ = 8000.0
SHELF_Q = 0.7071
BUTTER_Q = 0.7071

# (id, name, input source, side, zone, default output position)
CHANNELS = [
    ("dash_l", "palubka l", "l", "l", "front", "FL"),
    ("dash_r", "palubka p", "r", "r", "front", "FR"),
    ("front_door_l", "přední dveře l", "l", "l", "front", "SL"),
    ("front_door_r", "přední dveře p", "r", "r", "front", "SR"),
    ("rear_door_l", "zadní dveře l", "l", "l", "rear", "FC"),
    ("rear_door_r", "zadní dveře p", "r", "r", "rear", "LFE"),
    ("pillar_l", "d sloupek l", "l", "l", "rear", "RL"),
    ("pillar_r", "d sloupek p", "r", "r", "rear", "RR"),
    ("sub_center", "sub a centr", "mono", "c", "center", None),
]
CH_IDS = [c[0] for c in CHANNELS]
CH_INFO = {c[0]: {"name": c[1], "src": c[2], "side": c[3], "zone": c[4], "pos": c[5]}
           for c in CHANNELS}
MAIN_IDS = [c for c in CH_IDS if c != "sub_center"]
SUB_IDS = ["sub_center"]
STARTECH_POSITIONS = ["FL", "FR", "FC", "LFE", "RL", "RR", "SL", "SR"]

DEFAULT_HPF = {"dash_l": 150, "dash_r": 150, "front_door_l": 80, "front_door_r": 80,
               "rear_door_l": 80, "rear_door_r": 80, "pillar_l": 150, "pillar_r": 150,
               "sub_center": 25}
DEFAULT_PEQ = [(100.0, 1.0), (1000.0, 1.0), (8000.0, 1.0)]

# distances (cm) from the driver's head, ODHAD for Q7 4L (same numbers as
# meta.distances_cm_driver in docs/zvukar_profily.json; profiles.json wins)
LISTENING_DIST_CM = {"dash_l": 90, "dash_r": 135, "front_door_l": 85, "front_door_r": 140,
                     "rear_door_l": 95, "rear_door_r": 140, "pillar_l": 215, "pillar_r": 235,
                     "sub_center": 240}
SPEED_OF_SOUND = 343.0
# old default user presets that are now built-in profiles (name -> profile id)
LEGACY_PRESETS = {"všichni": "vsichni", "řidič": "ridic"}
PROFILE_GAIN_MAX_DB = 0.0          # built-in profiles never boost a channel

# ---------------------------------------------------------------- ranges ---
GLOBAL_RANGES = {
    "volume_db": (-60.0, 0.0), "balance": (-1.0, 1.0), "fader": (-1.0, 1.0),
    "sub_db": (-20.0, 10.0), "bass_db": (-12.0, 12.0), "treble_db": (-12.0, 12.0),
}
GLOBAL_BOOLS = ("mute", "loudness")
CH_RANGES = {"gain_db": (-30.0, 6.0), "delay_ms": (0.0, 20.0)}
CH_BOOLS = ("mute", "invert", "available")
HPF_RANGE = (20.0, 2000.0)
LPF_RANGE = (20.0, 20000.0)
PEQ_RANGES = {"freq": (20.0, 20000.0), "gain_db": (-12.0, 12.0), "q": (0.3, 10.0)}
PRESET_NAME_MAX = 32
# device options: not sound, so not part of presets or reset_defaults
OPTION_BOOLS = ("chimes",)
EQ10_FREQS = [31.0, 63.0, 125.0, 250.0, 500.0, 1000.0, 2000.0, 4000.0, 8000.0, 16000.0]
EQ10_RANGE = (-12.0, 12.0)
EQ10_Q = 1.41                      # one octave
LOUD_BASS_FREQ = 100.0
LOUD_TREBLE_FREQ = 10000.0
LOUD_MAX_BASS_DB = 8.0             # at volume -40 dB and below
LOUD_TREBLE_RATIO = 0.375          # treble boost = 3/8 of the bass boost (max 3 dB)
LOUD_FULL_AT_DB = -40.0
LOUD_ZERO_AT_DB = -10.0


class DspError(ValueError):
    """Invalid command / path / value (reported to the client as ok:false)."""


# ----------------------------------------------------------------- state ---
def default_channel(chid):
    return {
        "id": chid,
        "name": CH_INFO[chid]["name"],
        "gain_db": -6.0,
        "mute": False,
        "invert": False,
        "delay_ms": 0.0,
        "hpf": {"on": True, "freq": float(DEFAULT_HPF[chid])},
        "lpf": {"on": False, "freq": 20000.0 if chid != "sub_center" else 120.0},
        "peq": [{"freq": f, "gain_db": 0.0, "q": q} for f, q in DEFAULT_PEQ],
        "available": chid != "sub_center",
    }


def default_sound():
    """global + channels (everything a preset stores)."""
    return {
        "global": {"volume_db": -25.0, "mute": False, "balance": 0.0, "fader": 0.0,
                   "sub_db": 0.0, "bass_db": 0.0, "treble_db": 0.0,
                   "eq10": [0.0] * 10, "loudness": False},
        "channels": [default_channel(c) for c in CH_IDS],
    }


PRESET_KEYS_GLOBAL_SKIP = ("volume_db", "mute")   # presets never change loudness


def preset_from_state(state):
    g = {k: v for k, v in state["global"].items() if k not in PRESET_KEYS_GLOBAL_SKIP}
    return {"global": copy.deepcopy(g), "channels": copy.deepcopy(state["channels"])}


def default_store():
    """Persisted document (config.json)."""
    snd = default_sound()
    return {
        "v": 1,
        "global": snd["global"],
        "channels": snd["channels"],
        "presets": {},
        "active_preset": None,
        "mapping": default_mapping(),
        "ble_allow": [],
        "ble_allow_next": False,
        "options": default_options(),
        "bt": default_bt(),
    }


def default_bt():
    return {"priority_device": None}


_MAC_RE = re.compile(r"^[0-9A-F]{2}(:[0-9A-F]{2}){5}$")


def check_mac(v):
    """Phone MAC 'AA:BB:CC:DD:EE:FF' (any case) or None."""
    if v is None:
        return None
    if isinstance(v, str):
        m = v.strip().upper()
        if _MAC_RE.match(m):
            return m
    raise DspError("value must be a MAC like AA:BB:CC:DD:EE:FF or null")


def default_options():
    return {"chimes": True}


def sanitize_store(doc, builtin_ids=()):
    """Merge a loaded (possibly old / partial / corrupt) document onto defaults.
    Old default presets that now exist as built-in profiles are dropped."""
    base = default_store()
    if not isinstance(doc, dict):
        return base
    out = base
    g = doc.get("global")
    if isinstance(g, dict):
        for k, v in g.items():
            try:
                out["global"][k] = _check_global(k, v)
            except DspError:
                pass
    chans = doc.get("channels")
    if isinstance(chans, list):
        by_id = {c.get("id"): c for c in chans if isinstance(c, dict)}
        for i, chid in enumerate(CH_IDS):
            src = by_id.get(chid)
            if src:
                out["channels"][i] = _merge_channel(chid, src)
    pres = doc.get("presets")
    if isinstance(pres, dict):
        out["presets"] = {}
        for name, p in pres.items():
            if isinstance(name, str) and isinstance(p, dict):
                if LEGACY_PRESETS.get(name) in builtin_ids:
                    continue
                out["presets"][name] = _sanitize_preset(p)
    ap = doc.get("active_preset")
    if isinstance(ap, str) and LEGACY_PRESETS.get(ap) in builtin_ids:
        ap = LEGACY_PRESETS[ap]
    ok = isinstance(ap, str) and (ap in out["presets"] or ap in builtin_ids)
    out["active_preset"] = ap if ok else None
    mp = doc.get("mapping")
    if isinstance(mp, dict):
        cand = dict(out["mapping"])
        for k, v in mp.items():
            if k in cand and v in STARTECH_POSITIONS:
                cand[k] = v
        if len(set(cand.values())) == len(cand):
            out["mapping"] = cand
    allow = doc.get("ble_allow")
    if isinstance(allow, list):
        out["ble_allow"] = [a for a in allow if isinstance(a, str)][:8]
    out["ble_allow_next"] = doc.get("ble_allow_next") is True
    opts = doc.get("options")
    if isinstance(opts, dict):
        for k in OPTION_BOOLS:
            if isinstance(opts.get(k), bool):
                out["options"][k] = opts[k]
    bt = doc.get("bt")
    if isinstance(bt, dict):
        try:
            out["bt"]["priority_device"] = check_mac(bt.get("priority_device"))
        except DspError:
            pass
    return out


def _merge_channel(chid, src):
    ch = default_channel(chid)
    for path, val in _leaves(src):
        if path[0] in ("id", "name"):
            continue
        try:
            set_channel_value(ch, path, val)
        except DspError:
            pass
    return ch


def _sanitize_preset(p):
    snd = default_sound()
    g = p.get("global") if isinstance(p.get("global"), dict) else {}
    for k, v in g.items():
        if k in PRESET_KEYS_GLOBAL_SKIP:
            continue
        try:
            snd["global"][k] = _check_global(k, v)
        except DspError:
            pass
    chans = p.get("channels") if isinstance(p.get("channels"), list) else []
    by_id = {c.get("id"): c for c in chans if isinstance(c, dict)}
    snd["channels"] = [_merge_channel(c, by_id[c]) if c in by_id else default_channel(c)
                       for c in CH_IDS]
    return preset_from_state(snd)


def _leaves(obj, prefix=()):
    if isinstance(obj, dict):
        for k, v in obj.items():
            yield from _leaves(v, prefix + (str(k),))
    elif isinstance(obj, list):
        for i, v in enumerate(obj):
            yield from _leaves(v, prefix + (str(i),))
    else:
        yield prefix, obj


def public_state(store, seq, builtin=(), distances=None):
    """State as defined in PROTOKOL.md."""
    return {
        "v": 1,
        "seq": seq,
        "global": copy.deepcopy(store["global"]),
        "channels": [dict(copy.deepcopy(c), output=store["mapping"].get(c["id"], "small"))
                     for c in store["channels"]],
        "presets": sorted(store["presets"].keys()),
        "builtin_presets": [{"id": b["id"], "name": b["name"]} for b in builtin],
        "active_preset": store["active_preset"],
        "preamp_db": round(preamp_db(store["global"]), 2),
        "listening_distances_cm": dict(distances or LISTENING_DIST_CM),
        "options": dict(store.get("options") or default_options()),
        "bt": dict(store.get("bt") or default_bt()),
    }


# ------------------------------------------------------------ validation ---
def _num(v, rng):
    if isinstance(v, bool) or not isinstance(v, (int, float)) or not math.isfinite(v):
        raise DspError("value must be a number")
    lo, hi = rng
    if v < lo or v > hi:
        raise DspError("value out of range %g..%g" % (lo, hi))
    return float(v)


def _bool(v):
    if not isinstance(v, bool):
        raise DspError("value must be true or false")
    return v


def _check_eq10(v):
    if not isinstance(v, list) or len(v) != 10:
        raise DspError("eq10 must be a list of 10 numbers")
    return [_num(x, EQ10_RANGE) for x in v]


def _check_global(key, v):
    if key == "eq10":
        return _check_eq10(v)
    if key in GLOBAL_RANGES:
        return _num(v, GLOBAL_RANGES[key])
    if key in GLOBAL_BOOLS:
        return _bool(v)
    raise DspError("unknown key global.%s" % key)


def set_channel_value(ch, path, v):
    """path = tuple of keys below the channel. Mutates ch, returns stored value."""
    if len(path) == 1:
        k = path[0]
        if k in CH_RANGES:
            ch[k] = _num(v, CH_RANGES[k])
        elif k in CH_BOOLS:
            ch[k] = _bool(v)
        else:
            raise DspError("unknown or read only key %s" % k)
        return ch[k]
    if len(path) == 2 and path[0] in ("hpf", "lpf"):
        f, k = path
        if k == "on":
            ch[f]["on"] = _bool(v)
        elif k == "freq":
            ch[f]["freq"] = _num(v, HPF_RANGE if f == "hpf" else LPF_RANGE)
        else:
            raise DspError("unknown key %s.%s" % (f, k))
        return ch[f][k]
    if len(path) == 3 and path[0] == "peq":
        try:
            idx = int(path[1])
        except ValueError:
            raise DspError("peq index must be 0..2")
        if not 0 <= idx <= 2 or path[1] != str(idx):
            raise DspError("peq index must be 0..2")
        k = path[2]
        if k not in PEQ_RANGES:
            raise DspError("unknown key peq.%s" % k)
        ch["peq"][idx][k] = _num(v, PEQ_RANGES[k])
        return ch["peq"][idx][k]
    raise DspError("unknown path")


def apply_set(store, path, value):
    """Validate + apply `path` = value on store. Returns normalised value."""
    if not isinstance(path, str) or not path:
        raise DspError("path missing")
    parts = path.split(".")
    if parts[0] == "global" and len(parts) == 3 and parts[1] == "eq10":
        try:
            idx = int(parts[2])
        except ValueError:
            raise DspError("eq10 index must be 0..9")
        if not 0 <= idx <= 9 or parts[2] != str(idx):
            raise DspError("eq10 index must be 0..9")
        store["global"]["eq10"][idx] = _num(value, EQ10_RANGE)
        return store["global"]["eq10"][idx]
    if parts[0] == "global" and len(parts) == 2:
        val = _check_global(parts[1], value)
        store["global"][parts[1]] = val
        return val
    if parts[0] == "options" and len(parts) == 2:
        if parts[1] not in OPTION_BOOLS:
            raise DspError("unknown key options.%s" % parts[1])
        store.setdefault("options", default_options())[parts[1]] = _bool(value)
        return store["options"][parts[1]]
    if parts[0] == "bt" and len(parts) == 2:
        if parts[1] != "priority_device":
            raise DspError("unknown key bt.%s" % parts[1])
        store.setdefault("bt", default_bt())["priority_device"] = check_mac(value)
        return store["bt"]["priority_device"]
    if parts[0] == "channels" and len(parts) >= 3:
        chid = parts[1]
        if chid not in CH_IDS:
            raise DspError("unknown channel %s" % chid)
        if parts[2:] == ["output"]:
            return set_output(store, chid, value)
        ch = store["channels"][CH_IDS.index(chid)]
        return set_channel_value(ch, tuple(parts[2:]), value)
    raise DspError("unknown path %s" % path)


def set_output(store, chid, value):
    """Assign card output `value` to `chid` by SWAPPING with the channel that
    had it, so the mapping always stays a permutation of the 8 outputs."""
    if chid not in MAIN_IDS:
        raise DspError("sub_center output is fixed (small card)")
    if value not in STARTECH_POSITIONS:
        raise DspError("output must be one of %s" % " ".join(STARTECH_POSITIONS))
    mp = store["mapping"]
    old = mp[chid]
    if old != value:
        other = [c for c, pos in mp.items() if pos == value][0]
        mp[other] = old
        mp[chid] = value
    return value


def default_mapping():
    return {c: CH_INFO[c]["pos"] for c in MAIN_IDS}


PROFILE_CH_KEYS = ("gain_db", "delay_ms", "hpf.on", "hpf.freq", "lpf.on", "lpf.freq")


def load_profiles(doc, log=print):
    """Built-in profiles from profiles.json -> list of {"id","name","sets":[(path, value)]}.
    Invalid entries are skipped (logged), so a bad file never breaks the Pi."""
    out = []
    profs = doc.get("profiles") if isinstance(doc, dict) else None
    if not isinstance(profs, list):
        return out
    for p in profs:
        if not isinstance(p, dict) or not isinstance(p.get("id"), str) or not p["id"]:
            continue
        sets = []
        if "eq10" in p:
            sets.append(("global.eq10", p["eq10"]))
        if "loudness" in p:
            sets.append(("global.loudness", p["loudness"]))
        for k, v in (p.get("global") or {}).items():
            if k not in ("volume_db", "mute"):
                sets.append(("global." + k, v))
        for chid, c in (p.get("channels") or {}).items():
            if not isinstance(c, dict):
                continue
            for key in PROFILE_CH_KEYS:
                a, _, b = key.partition(".")
                v = c.get(a)
                if b:
                    v = v.get(b) if isinstance(v, dict) else None
                if key == "gain_db" and isinstance(v, (int, float)) and v > PROFILE_GAIN_MAX_DB:
                    log("profile %s: %s gain %s clamped to %s"
                        % (p["id"], chid, v, PROFILE_GAIN_MAX_DB))
                    v = PROFILE_GAIN_MAX_DB
                if v is not None:
                    sets.append(("channels.%s.%s" % (chid, key), v))
        # validate every value against a scratch store
        scratch = default_store()
        good = []
        for path, v in sets:
            try:
                apply_set(scratch, path, v)
                good.append((path, v))
            except DspError as e:
                log("profile %s: skip %s (%s)" % (p["id"], path, e))
        pa = p.get("preamp_db")
        if isinstance(pa, (int, float)) and abs(pa - preamp_db(scratch["global"])) > 0.01:
            log("profile %s: preamp_db %s ignored, automatic headroom is %s"
                % (p["id"], pa, preamp_db(scratch["global"])))
        out.append({"id": p["id"], "name": str(p.get("name") or p["id"]), "sets": good})
    return out


def profile_distances(doc):
    """meta.distances_cm_driver from profiles.json merged onto the core estimate."""
    out = dict(LISTENING_DIST_CM)
    meta = doc.get("meta") if isinstance(doc, dict) else None
    d = meta.get("distances_cm_driver") if isinstance(meta, dict) else None
    if isinstance(d, dict):
        for k, v in d.items():
            if k in out and isinstance(v, (int, float)) and not isinstance(v, bool) \
                    and math.isfinite(v) and 0 < v < 1000:
                out[k] = v
    return out


def check_preset_name(name):
    if not isinstance(name, str) or not name.strip():
        raise DspError("name missing")
    name = name.strip()
    if len(name) > PRESET_NAME_MAX:
        raise DspError("name too long")
    return name


# ----------------------------------------------------------- biquad math ---
IDENTITY = (1.0, 0.0, 0.0, 1.0, 0.0, 0.0)


def _norm(b0, b1, b2, a0, a1, a2):
    return (b0 / a0, b1 / a0, b2 / a0, 1.0, a1 / a0, a2 / a0)


def _w(f, rate):
    f = min(max(f, 1.0), rate * 0.49)
    w0 = 2.0 * math.pi * f / rate
    return math.cos(w0), math.sin(w0)


def bq_lowpass(f, q=BUTTER_Q, rate=RATE):
    c, s = _w(f, rate)
    al = s / (2 * q)
    return _norm((1 - c) / 2, 1 - c, (1 - c) / 2, 1 + al, -2 * c, 1 - al)


def bq_highpass(f, q=BUTTER_Q, rate=RATE):
    c, s = _w(f, rate)
    al = s / (2 * q)
    return _norm((1 + c) / 2, -(1 + c), (1 + c) / 2, 1 + al, -2 * c, 1 - al)


def bq_peaking(f, gain_db, q, rate=RATE):
    if abs(gain_db) < 1e-6:
        return IDENTITY
    a = 10 ** (gain_db / 40.0)
    c, s = _w(f, rate)
    al = s / (2 * q)
    return _norm(1 + al * a, -2 * c, 1 - al * a, 1 + al / a, -2 * c, 1 - al / a)


def bq_lowshelf(f, gain_db, q=SHELF_Q, rate=RATE):
    if abs(gain_db) < 1e-6:
        return IDENTITY
    a = 10 ** (gain_db / 40.0)
    c, s = _w(f, rate)
    al = s / (2 * q)
    sa = 2 * math.sqrt(a) * al
    return _norm(a * ((a + 1) - (a - 1) * c + sa), 2 * a * ((a - 1) - (a + 1) * c),
                 a * ((a + 1) - (a - 1) * c - sa), (a + 1) + (a - 1) * c + sa,
                 -2 * ((a - 1) + (a + 1) * c), (a + 1) + (a - 1) * c - sa)


def bq_highshelf(f, gain_db, q=SHELF_Q, rate=RATE):
    if abs(gain_db) < 1e-6:
        return IDENTITY
    a = 10 ** (gain_db / 40.0)
    c, s = _w(f, rate)
    al = s / (2 * q)
    sa = 2 * math.sqrt(a) * al
    return _norm(a * ((a + 1) + (a - 1) * c + sa), -2 * a * ((a - 1) + (a + 1) * c),
                 a * ((a + 1) + (a - 1) * c - sa), (a + 1) - (a - 1) * c + sa,
                 2 * ((a - 1) - (a + 1) * c), (a + 1) - (a - 1) * c - sa)


def bq_response_db(coefs, f, rate=RATE):
    """Magnitude response of one biquad at f (for tests and sanity checks)."""
    b0, b1, b2, a0, a1, a2 = coefs
    w = 2 * math.pi * f / rate
    z1 = complex(math.cos(-w), math.sin(-w))
    z2 = z1 * z1
    h = (b0 + b1 * z1 + b2 * z2) / (a0 + a1 * z1 + a2 * z2)
    return 20 * math.log10(max(abs(h), 1e-12))


def db(x):
    return 10 ** (x / 20.0)


# ------------------------------------------------------ live control map ---
BQ_STAGES = ("hp1", "hp2", "lp1", "lp2", "eq0", "eq1", "eq2", "bass", "treb", "pol")
COEF_PORTS = ("b0", "b1", "b2", "a0", "a1", "a2")


def loudness_boost(glob):
    """(bass_db, treble_db) of the loudness compensation for the current volume."""
    if not glob.get("loudness"):
        return 0.0, 0.0
    v = glob["volume_db"]
    if v >= LOUD_ZERO_AT_DB:
        return 0.0, 0.0
    k = min(1.0, (LOUD_ZERO_AT_DB - v) / (LOUD_ZERO_AT_DB - LOUD_FULL_AT_DB))
    b = LOUD_MAX_BASS_DB * k
    return b, b * LOUD_TREBLE_RATIO


IN_STAGES = ["eq%d" % i for i in range(10)] + ["ldb", "ldt"]


def preamp_db(glob):
    """Automatic headroom: minus the largest positive eq10 band (0 if none)."""
    return 0.0 - max([0.0] + [float(g) for g in glob["eq10"]])   # never -0.0


def input_coefs(glob):
    """Stereo input stage (before the split): 10 band EQ + loudness."""
    out = {}
    for i, (f, g) in enumerate(zip(EQ10_FREQS, glob["eq10"])):
        if i == 0:
            out["eq0"] = bq_lowshelf(f, g)
        elif i == 9:
            out["eq9"] = bq_highshelf(f, g)
        else:
            out["eq%d" % i] = bq_peaking(f, g, EQ10_Q)
    pre = db(preamp_db(glob))
    if pre != 1.0:                       # headroom folded into the first biquad
        b0, b1, b2, a0, a1, a2 = out["eq0"]
        out["eq0"] = (b0 * pre, b1 * pre, b2 * pre, a0, a1, a2)
    lb, lt = loudness_boost(glob)
    out["ldb"] = bq_lowshelf(LOUD_BASS_FREQ, lb)
    out["ldt"] = bq_highshelf(LOUD_TREBLE_FREQ, lt)
    return out


def channel_coefs(ch, glob):
    """dict stage -> 6 coefficients for one channel."""
    hp = bq_highpass(ch["hpf"]["freq"]) if ch["hpf"]["on"] else IDENTITY
    lp = bq_lowpass(ch["lpf"]["freq"]) if ch["lpf"]["on"] else IDENTITY
    out = {"hp1": hp, "hp2": hp, "lp1": lp, "lp2": lp}
    for i, p in enumerate(ch["peq"]):
        out["eq%d" % i] = bq_peaking(p["freq"], p["gain_db"], p["q"])
    out["bass"] = bq_lowshelf(BASS_FREQ, glob["bass_db"])
    out["treb"] = bq_highshelf(TREBLE_FREQ, glob["treble_db"])
    sign = -1.0 if ch["invert"] else 1.0
    out["pol"] = (sign, 0.0, 0.0, 1.0, 0.0, 0.0)
    return out


def channel_gain(ch, glob):
    """Linear music gain of one channel (volume, trim, balance, fader, sub, mutes)."""
    if glob["mute"] or ch["mute"] or not ch.get("available", True):
        return 0.0
    g = db(glob["volume_db"]) * db(ch["gain_db"])
    info = CH_INFO[ch["id"]]
    b = glob["balance"]
    if info["side"] == "l" and b > 0:
        g *= 1.0 - b
    elif info["side"] == "r" and b < 0:
        g *= 1.0 + b
    f = glob["fader"]
    if info["zone"] == "front" and f < 0:
        g *= 1.0 + f
    elif info["zone"] == "rear" and f > 0:
        g *= 1.0 - f
    if ch["id"] == "sub_center":
        g *= db(glob["sub_db"])
    return min(g, 9.99)


def _r(x):
    return round(float(x), 9)


def control_values(store, test=None):
    """Return {"main": {param: value}, "sub": {...}} for pw-cli set-param.

    test = None or {"channel": chid, "kind": "pink"|"sine", "freq": Hz}.
    While a test runs, music is muted everywhere and only the selected
    channel gets the test signal (through its own filters and polarity).
    """
    glob = store["global"]
    res = {"main": {}, "sub": {}}
    for ch in store["channels"]:
        chid = ch["id"]
        tgt = res["sub"] if chid in SUB_IDS else res["main"]
        src = CH_INFO[chid]["src"]
        mine = bool(test) and test.get("channel") == chid
        if test:
            # pink noise is played into the L/R inputs (same signal on both),
            # so only the tested channel listens to them
            g = 1.0 if mine and test.get("kind") == "pink" else 0.0
        else:
            g = channel_gain(ch, glob)
        gl = g if src == "l" else (g * 0.5 if src == "mono" else 0.0)
        gr = g if src == "r" else (g * 0.5 if src == "mono" else 0.0)
        tgt[chid + "_mix:Gain 1"] = _r(gl)
        tgt[chid + "_mix:Gain 2"] = _r(gr)
        tgt[chid + "_mix:Gain 4"] = 1.0 if mine and test.get("kind") == "sine" else 0.0
        for stage, cf in channel_coefs(ch, glob).items():
            for port, val in zip(COEF_PORTS, cf):
                tgt["%s_%s:%s" % (chid, stage, port)] = _r(val)
        tgt[chid + "_dly:Delay (s)"] = _r(ch["delay_ms"] / 1000.0)
    inc = input_coefs(glob)
    for key in ("main", "sub"):
        for side in ("L", "R"):
            for st, cf in inc.items():
                for port, val in zip(COEF_PORTS, cf):
                    res[key]["in%s_%s:%s" % (side, st, port)] = _r(val)
    amp = db(TEST_LEVEL_DBFS)
    freq = float(test.get("freq", 1000.0)) if test else 1000.0
    for key in ("main", "sub"):
        res[key]["tone:Freq"] = _r(freq)
        res[key]["tone:Ampl"] = _r(amp if test and test.get("kind") == "sine" else 0.0)
    return res


# -------------------------------------------------------- conf generator ---
def _fmt(v):
    if isinstance(v, bool):
        return "true" if v else "false"
    if isinstance(v, (int, float)):
        return repr(float(v))
    return '"%s"' % v


def _graph(ids, controls):
    nodes = ['{ type = builtin name = inL label = copy }',
             '{ type = builtin name = inR label = copy }',
             '{ type = builtin name = tone label = sine control = { "Freq" = %s "Ampl" = %s } }'
             % (_fmt(controls["tone:Freq"]), _fmt(controls["tone:Ampl"]))]
    links = []
    outputs = []
    last = {}
    for side in ("L", "R"):
        prev = "in" + side
        for st in IN_STAGES:
            name = "in%s_%s" % (side, st)
            cf = [controls["%s:%s" % (name, p)] for p in COEF_PORTS]
            coef = " ".join("%s = %s" % (p, _fmt(v)) for p, v in zip(COEF_PORTS, cf))
            ctl = " ".join('"%s" = %s' % (p, _fmt(v)) for p, v in zip(COEF_PORTS, cf))
            nodes.append('{ type = builtin name = %s label = bq_raw config = { coefficients = '
                         '[ { rate = %d %s } ] } control = { %s } }' % (name, RATE, coef, ctl))
            links.append('{ output = "%s:Out" input = "%s:In" }' % (prev, name))
            prev = name
        last[side] = prev
    for chid in ids:
        mix_ctl = " ".join('"Gain %d" = %s' % (i, _fmt(controls["%s_mix:Gain %d" % (chid, i)]))
                           for i in (1, 2, 4))
        nodes.append('{ type = builtin name = %s_mix label = mixer control = { %s } }'
                     % (chid, mix_ctl))
        prev = chid + "_mix"
        for st in BQ_STAGES:
            cf = [controls["%s_%s:%s" % (chid, st, p)] for p in COEF_PORTS]
            coef = " ".join("%s = %s" % (p, _fmt(v)) for p, v in zip(COEF_PORTS, cf))
            ctl = " ".join('"%s" = %s' % (p, _fmt(v)) for p, v in zip(COEF_PORTS, cf))
            nodes.append('{ type = builtin name = %s_%s label = bq_raw config = { coefficients = '
                         '[ { rate = %d %s } ] } control = { %s } }'
                         % (chid, st, RATE, coef, ctl))
            links.append('{ output = "%s:Out" input = "%s_%s:In" }' % (prev, chid, st))
            prev = "%s_%s" % (chid, st)
        nodes.append('{ type = builtin name = %s_dly label = delay config = { "max-delay" = %s } '
                     'control = { "Delay (s)" = %s } }'
                     % (chid, _fmt(MAX_DELAY_S), _fmt(controls[chid + "_dly:Delay (s)"])))
        links.append('{ output = "%s:Out" input = "%s_dly:In" }' % (prev, chid))
        links.append('{ output = "%s:Out" input = "%s_mix:In 1" }' % (last["L"], chid))
        links.append('{ output = "%s:Out" input = "%s_mix:In 2" }' % (last["R"], chid))
        links.append('{ output = "tone:Out" input = "%s_mix:In 4" }' % chid)
        outputs.append('"%s_dly:Out"' % chid)
    return nodes, links, outputs


def _chain_module(name, ids, controls, positions, target):
    nodes, links, outputs = _graph(ids, controls)
    ind = "\n                "
    return """    {   name = libpipewire-module-filter-chain
        args = {
            node.description = "audi-dsp %(name)s"
            media.name       = "audi-dsp %(name)s"
            filter.graph = {
                nodes = [%(nodes)s
                ]
                links = [%(links)s
                ]
                inputs  = [ "inL:In" "inR:In" ]
                outputs = [ %(outputs)s ]
            }
            capture.props = {
                node.name          = "audi_dsp_%(name)s_in"
                audio.position     = [ FL FR ]
                stream.capture.sink = true
                target.object      = "audi_dsp"
                node.passive       = true
                node.dont-fallback = true
                stream.dont-remix  = true
                audio.rate         = %(rate)d
            }
            playback.props = {
                node.name          = "audi_dsp_%(name)s_out"
                audio.position     = [ %(pos)s ]
                target.object      = "%(target)s"
                node.passive       = true
                node.dont-fallback = true
                stream.dont-remix  = %(dont_remix)s
                audio.rate         = %(rate)d
            }
        }
    }""" % {
        "name": name,
        "nodes": ind + ind.join(nodes),
        "links": ind + ind.join(links),
        "outputs": " ".join(outputs),
        "pos": " ".join(positions),
        "target": target,
        "dont_remix": "true" if len(positions) > 1 else "false",
        "rate": RATE,
    }


STARTECH_NODE = "audi_startech_out"
SMALL_NODE = "audi_small_out"


def generate_conf(store, small_present, test=None):
    """Full config for the standalone `pipewire -c` chain process."""
    ctl = control_values(store, test)
    mapping = store["mapping"]
    main_ids = sorted(MAIN_IDS, key=lambda c: STARTECH_POSITIONS.index(mapping[c]))
    positions = [mapping[c] for c in main_ids]
    mods = [_chain_module("main", main_ids, ctl["main"], positions, STARTECH_NODE)]
    if small_present:
        mods.append(_chain_module("sub", SUB_IDS, ctl["sub"], ["MONO"], SMALL_NODE))
    return """# audi-dsp: generated by dsp_core.generate_conf, do not edit
context.properties = {
    log.level = 0
}
context.spa-libs = {
    audio.convert.* = audioconvert/libspa-audioconvert
    support.*       = support/libspa-support
}
context.modules = [
    { name = libpipewire-module-rt args = { } flags = [ ifexists nofail ] }
    { name = libpipewire-module-protocol-native }
    { name = libpipewire-module-client-node }
    { name = libpipewire-module-adapter }
%s
]
""" % "\n".join(mods)


def params_for_chain(ctl_chain, changed_only_from=None):
    """Filter a control dict to entries that differ from a previous one."""
    if changed_only_from is None:
        return dict(ctl_chain)
    return {k: v for k, v in ctl_chain.items() if changed_only_from.get(k) != v}


def safe_control(name, v):
    """Never hand PipeWire a NaN/inf or a value outside the plugin's control
    range (mixer gain 0..10, bq_raw coefficients -10..10, delay 0..100 s)."""
    try:
        v = float(v)
    except (TypeError, ValueError):
        v = 0.0
    if not math.isfinite(v):
        v = 1.0 if name.endswith((":b0", ":a0")) else 0.0
    if ":Gain " in name:
        return min(max(v, 0.0), 9.99)
    if name.endswith(COEF_PORTS):
        return min(max(v, -9.99), 9.99)
    if name.endswith(":Delay (s)"):
        return min(max(v, 0.0), MAX_DELAY_S)
    if name.endswith(":Ampl"):
        return min(max(v, 0.0), db(TEST_LEVEL_DBFS))
    if name.endswith(":Freq"):
        return min(max(v, 20.0), 20000.0)
    return v


def pw_props_arg(params):
    """Build the SPA-JSON Props argument for `pw-cli set-param <id> Props`."""
    items = " ".join('"%s" %s' % (k, _fmt(safe_control(k, v)))
                     for k, v in sorted(params.items()))
    return "{ params = [ %s ] }" % items
