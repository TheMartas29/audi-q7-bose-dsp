"""Neinteraktivní BLE příkazy pro audi-dsp (pro run_live.sh, kde nejde stdin).

./run_live.sh oneshot.py state            stav: global, kanály, výstupy
./run_live.sh oneshot.py status           počká na event status (karty, teplota, napájení)
./run_live.sh oneshot.py tone <chid> [s]  růžový šum do kanálu na s sekund (výchozí 6), pak stop
./run_live.sh oneshot.py set <path> <v>   nastaví hodnotu (číslo, true/false, text)
"""
import asyncio
import json
import sys

from audidsp_client import DspClient, find_device


def val(s):
    if s in ("true", "false"):
        return s == "true"
    try:
        return float(s)
    except ValueError:
        return s


async def main(argv):
    dev, _ = await find_device(15)
    if not dev:
        print("audi-dsp not found")
        return 1
    c = DspClient(dev)
    await c.connect()
    try:
        cmd = argv[0] if argv else "state"
        if cmd == "state":
            s = (await c.request("get_state"))["state"]
            print("global", json.dumps(s["global"], ensure_ascii=False))
            for ch in s["channels"]:
                print(ch["id"], ch.get("output", "-"), "gain", ch["gain_db"], "mute", ch["mute"],
                      "hpf", ch["hpf"], "lpf", ch["lpf"])
            print("presets", s.get("presets"), "active", s.get("active_preset"))
        elif cmd == "status":
            ev = await c.wait_event(lambda e: e.get("event") == "status", 15)
            print(json.dumps(ev, ensure_ascii=False))
        elif cmd == "tone":
            secs = float(argv[2]) if len(argv) > 2 else 6.0
            print(await c.request("test_tone", channel=argv[1], kind="pink", freq=1000))
            await asyncio.sleep(secs)
            print(await c.request("test_tone", channel=None, kind="pink", freq=1000))
        elif cmd == "set":
            print(await c.request("set", path=argv[1], value=val(argv[2])))
        else:
            print(__doc__)
    finally:
        await c.disconnect()
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
