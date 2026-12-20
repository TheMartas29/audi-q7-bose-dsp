"""Interactive mini CLI for manual debugging of audi-dsp over BLE.

    cd tools/ble_test && .venv/bin/python cli.py
commands:
    get                     full state (short summary)
    json                    full state as JSON
    set <path> <value>      e.g. set global.volume_db -25 / set channels.dash_l.hpf.on true
    save|load|del <name>    presets
    tone <chid>|off [sine <hz>]
    reset                   reset_defaults
    raw <json>              send any JSON (id is added)
    events                  print queued events
    q                       quit
"""
import asyncio
import json
import sys

from audidsp_client import DspClient, find_device


def parse_val(s):
    try:
        return json.loads(s)
    except ValueError:
        return s


def summary(s):
    g = s["global"]
    print("global", " ".join(f"{k}={v}" for k, v in g.items()), "| preset", s.get("active_preset"), s.get("presets"))
    for c in s["channels"]:
        hp = f"hpf {c['hpf']['freq']}" if c["hpf"]["on"] else "hpf off"
        lp = f"lpf {c['lpf']['freq']}" if c["lpf"]["on"] else "lpf off"
        peq = " ".join(f"{b['freq']}:{b['gain_db']:+}/{b['q']}" for b in c["peq"])
        print(f"  {c['id']:<13} {c['gain_db']:>5} dB {'MUTE ' if c['mute'] else ''}{'INV ' if c['invert'] else ''}"
              f"dly {c['delay_ms']} {hp} {lp} peq {peq}")


async def ainput(prompt):
    return await asyncio.get_running_loop().run_in_executor(None, lambda: input(prompt))


async def main():
    print("scan ...")
    dev, _ = await find_device(15)
    if not dev:
        print("audi-dsp not found")
        return 1
    c = DspClient(dev)
    await c.connect()
    print(f"connected {dev.address}, mtu {c.mtu}. help: ?")
    while True:
        try:
            line = (await ainput("dsp> ")).strip()
        except EOFError:
            break
        if not line:
            continue
        a = line.split()
        try:
            if a[0] in ("q", "quit", "exit"):
                break
            elif a[0] == "?":
                print(__doc__)
            elif a[0] == "get":
                summary((await c.request("get_state"))["state"])
            elif a[0] == "json":
                print(json.dumps((await c.request("get_state"))["state"], ensure_ascii=False, indent=1))
            elif a[0] == "set" and len(a) == 3:
                print(await c.request("set", path=a[1], value=parse_val(a[2])))
            elif a[0] in ("save", "load", "del") and len(a) >= 2:
                cmd = {"save": "preset_save", "load": "preset_load", "del": "preset_delete"}[a[0]]
                print(await c.request(cmd, name=" ".join(a[1:])))
            elif a[0] == "tone" and len(a) >= 2:
                ch = None if a[1] == "off" else a[1]
                kind = a[2] if len(a) > 2 else "pink"
                freq = float(a[3]) if len(a) > 3 else 1000
                print(await c.request("test_tone", channel=ch, kind=kind, freq=freq))
            elif a[0] == "reset":
                print(await c.request("reset_defaults"))
            elif a[0] == "raw":
                obj = json.loads(line[4:])
                print(await c.request(obj.pop("cmd"), **obj))
            elif a[0] == "events":
                for e in c.drain_events():
                    print(e)
            else:
                print("? for help")
        except Exception as e:
            print("error:", type(e).__name__, e)
            if not c.client.is_connected:
                print("reconnecting ...")
                await c.connect()
    await c.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
