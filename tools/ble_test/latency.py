"""Measure set -> ok latency and event traffic over BLE (or TCP).

./run_live.sh latency.py              BLE, 50 sets of global.treble_db
.venv/bin/python latency.py --tcp 127.0.0.1:7878   (with ssh -L 7878:127.0.0.1:7878 audi-dsp)
Goal (PROTOKOL): median set -> ok < 15 ms on the Pi side; BLE adds the
connection interval (iPhone 15-30 ms, macOS similar), so BLE median is reported, not failed.
"""
import argparse
import asyncio
import statistics
import time

from audidsp_client import DspClient, find_device, tcp_client


async def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tcp")
    ap.add_argument("-n", type=int, default=50)
    a = ap.parse_args()
    if a.tcp:
        c = tcp_client(a.tcp)
    else:
        dev, _ = await find_device(15)
        if not dev:
            print("audi-dsp not found")
            return 1
        c = DspClient(dev)
    await c.connect()
    try:
        path = "global.treble_db"
        orig = (await c.request("get_state"))["state"]["global"]["treble_db"]
        while not c.events.empty():
            c.events.get_nowait()
        ts = []
        for i in range(a.n):
            t0 = time.monotonic()
            r = await c.request("set", path=path, value=float(i % 6))
            assert r["ok"], r
            ts.append((time.monotonic() - t0) * 1000)
        await c.request("set", path=path, value=orig)
        await asyncio.sleep(0.5)
        echoes = 0
        while not c.events.empty():
            e = c.events.get_nowait()
            echoes += e.get("event") == "changed" and e.get("path") == path
        ts.sort()
        print("%s set->ok ms: median %.1f p90 %.1f max %.1f (n=%d)"
              % ("TCP" if a.tcp else "BLE", statistics.median(ts), ts[int(len(ts) * 0.9)],
                 ts[-1], len(ts)))
        print("own echoes received: %d (0 expected with one client)" % echoes)
    finally:
        await c.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
