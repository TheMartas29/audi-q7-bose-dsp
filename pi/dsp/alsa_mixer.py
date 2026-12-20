"""ALSA hardware mixer of the USB cards, via `amixer cset/cget` by control
name (the simple-mixer `sget/sset` path sometimes fails on the CM106 with
"Mixer load error: Connection timed out", cset/cget work). Retries included.

Why: a muted 'Speaker Playback Switch' saved into /var/lib/alsa/asound.state
(alsa-restore at boot) silenced the car once. zvukar now forces the output
on at start and on every card (re)connect.
"""
import re
import subprocess
import time

STARTECH_ID = "ICUSBAUDIO7D"
# StarTech: switch on, volume fixed (0 dB = 100 %, level is set in the DSP)
STARTECH_SETTINGS = [("Speaker Playback Switch", "on"), ("Speaker Playback Volume", "100%"),
                     ("PCM Playback Switch", "on")]
# other USB cards (small sub card): only make sure playback is not muted
GENERIC_SWITCHES = ["Speaker Playback Switch", "PCM Playback Switch",
                    "Headphone Playback Switch", "Master Playback Switch"]
PLAYBACK_SWITCHES = GENERIC_SWITCHES


def _run(args, timeout=5):
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout)
    except (OSError, subprocess.TimeoutExpired):
        return None


def cards():
    """{card id: index} of USB cards from /proc/asound/cards."""
    out = {}
    try:
        with open("/proc/asound/cards") as f:
            text = f.read()
    except OSError:
        return out
    for m in re.finditer(r"^\s*(\d+)\s+\[(\S+)\s*\]:\s*(\S+)", text, re.M):
        if m.group(3).startswith("USB"):
            out[m.group(2)] = m.group(1)
    return out


def controls(card):
    r = _run(["amixer", "-c", str(card), "controls"])
    if not r or r.returncode != 0:
        return []
    return re.findall(r"name='([^']+)'", r.stdout)


def cset(card, name, value, retries=4):
    for i in range(retries):
        r = _run(["amixer", "-q", "-c", str(card), "cset", "name=%s" % name, value])
        if r and r.returncode == 0:
            return True
        time.sleep(0.3 * (i + 1))
    return False


def cget(card, name, retries=3):
    """Current value(s) string, e.g. 'on,on,on' or '100,100', or None."""
    for i in range(retries):
        r = _run(["amixer", "-c", str(card), "cget", "name=%s" % name])
        if r and r.returncode == 0:
            m = re.search(r"^\s*: values=(.*)$", r.stdout, re.M)
            if m:
                return m.group(1).strip()
        time.sleep(0.3 * (i + 1))
    return None


def ensure_outputs(log=print):
    """Force every USB card's playback on (StarTech also at fixed volume).
    Returns list of (card, control, ok)."""
    done = []
    for cid, idx in cards().items():
        have = set(controls(idx))
        todo = STARTECH_SETTINGS if cid == STARTECH_ID else \
            [(n, "on") for n in GENERIC_SWITCHES]
        for name, val in todo:
            if name not in have:
                continue
            ok = cset(idx, name, val)
            done.append((cid, name, ok))
            if not ok:
                log("mixer: %s %s=%s FAILED" % (cid, name, val))
    return done


def set_playback_switches(on):
    """Selftest: mute/unmute all playback switches of all USB cards."""
    val = "on" if on else "off"
    res = []
    for cid, idx in cards().items():
        have = set(controls(idx))
        for name in PLAYBACK_SWITCHES:
            if name in have:
                res.append((cid, name, cset(idx, name, val)))
    return res
