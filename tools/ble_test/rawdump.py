"""Ladění BLE rámování: pošle get_state a vypíše každý přijatý notify paket (délka, hlavička).

./run_live.sh rawdump.py [cmd]   (výchozí get_state; výsledek v build/last_run.log)
"""
import asyncio
import sys
import time

from bleak import BleakClient

from audidsp_client import find_device
from audidsp_proto import COMMAND_UUID, STATE_UUID, chunk, encode_message


async def main(argv):
    dev, _ = await find_device(15)
    if not dev:
        print("audi-dsp not found")
        return 1
    t0 = time.monotonic()
    pk = []

    def on(_c, data):
        d = bytes(data)
        pk.append(d)
        print("%7.3f len=%3d hdr=0x%02x idx=%3d last=%d %r" % (
            time.monotonic() - t0, len(d), d[0], d[0] & 0x7F, d[0] >> 7, d[1:24]))

    async with BleakClient(dev) as c:
        print("connected mtu_size", c.mtu_size)
        await c.start_notify(STATE_UUID, on)
        try:
            raw = await c.read_gatt_char(STATE_UUID)
            print("read state char:", bytes(raw))
        except Exception as e:
            print("read failed", e)
        cmd = argv[0] if argv else "get_state"
        for mtu in (23,):
            for p in chunk(encode_message({"id": 1, "cmd": cmd}), mtu):
                await c.write_gatt_char(COMMAND_UUID, p, response=True)
        await asyncio.sleep(12)
        print("packets:", len(pk), "bytes:", sum(len(p) for p in pk),
              "sizes:", sorted(set(len(p) for p in pk)))
    return 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
