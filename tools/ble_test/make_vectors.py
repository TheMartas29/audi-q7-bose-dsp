"""Generate golden framing vectors -> vectors.json (+ copy to pi/dsp/PROTOKOL_VEKTORY.json)."""
import json
import os
import sys

from audidsp_proto import (COMMAND_UUID, SERVICE_UUID, STATE_UUID, chunk, default_state,
                           encode_message)

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.abspath(os.path.join(HERE, "..", ".."))
MTUS = [23, 185, 512]

st = default_state()
big = dict(st)
big["presets"] = [f"preset cislo {i} zadni sedadla" for i in range(40)]  # forces >128 packets at MTU 23

MESSAGES = [
    ("get_state", {"id": 1, "cmd": "get_state"}),
    ("set_volume", {"id": 2, "cmd": "set", "path": "global.volume_db", "value": -20}),
    ("set_peq", {"id": 3, "cmd": "set", "path": "channels.dash_l.peq.1.gain_db", "value": -3.5}),
    ("preset_save_utf8", {"id": 4, "cmd": "preset_save", "name": "řidič večer ěščřžýáíé"}),
    ("test_tone_stop", {"id": 5, "cmd": "test_tone", "channel": None, "kind": "pink", "freq": 1000}),
    ("ok", {"id": 2, "ok": True}),
    ("error", {"id": 9, "ok": False, "error": "mimo rozsah"}),
    ("event_changed", {"event": "changed", "path": "global.volume_db", "value": -20}),
    ("event_status", {"event": "status", "cards": {"startech": True, "small": False},
                      "bt_audio": "Owner iPhone", "cpu_temp": 48.3, "throttled": False}),
    ("get_state_reply", {"id": 1, "ok": True, "state": st}),
    ("get_state_reply_big_wrap", {"id": 7, "ok": True, "state": big}),
]


def main():
    out = {
        "description": "audi-dsp BLE framing golden vectors. message_json = exact compact UTF-8 JSON "
                       "(separators ',' ':' no spaces, ensure_ascii false). packets_hex[mtu] = list of "
                       "packets; byte0 header: bit7 last, bits0-6 index mod 128; payload max MTU-4.",
        "service_uuid": SERVICE_UUID, "command_uuid": COMMAND_UUID, "state_uuid": STATE_UUID,
        "vectors": [],
    }
    for name, obj in MESSAGES:
        data = encode_message(obj)
        v = {"name": name, "message_json": data.decode("utf-8"), "length_bytes": len(data),
             "packets_hex": {str(m): [p.hex() for p in chunk(data, m)] for m in MTUS}}
        out["vectors"].append(v)
    txt = json.dumps(out, ensure_ascii=False, indent=1) + "\n"
    paths = [os.path.join(HERE, "vectors.json"), os.path.join(ROOT, "pi", "dsp", "PROTOKOL_VEKTORY.json")]
    for p in paths:
        os.makedirs(os.path.dirname(p), exist_ok=True)
        with open(p, "w", encoding="utf-8") as f:
            f.write(txt)
    for v in out["vectors"]:
        print(v["name"], v["length_bytes"], {m: len(v["packets_hex"][m]) for m in v["packets_hex"]})
    return 0


if __name__ == "__main__":
    sys.exit(main())
