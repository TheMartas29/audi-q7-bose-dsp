"""Scan for audi-dsp and print what it advertises."""
import asyncio

from bleak import BleakScanner

from audidsp_proto import LOCAL_NAME, SERVICE_UUID


async def main():
    found = await BleakScanner.discover(timeout=10, return_adv=True)
    print(f"{len(found)} BLE devices")
    hit = 0
    for dev, adv in found.values():
        name = adv.local_name or dev.name
        if name == LOCAL_NAME or SERVICE_UUID.lower() in [u.lower() for u in adv.service_uuids]:
            hit = 1
            print(f"audi-dsp {dev.address} rssi {adv.rssi} name {name!r} uuids {adv.service_uuids}")
    if not hit:
        print("audi-dsp not found")
    return 0 if hit else 1


raise SystemExit(asyncio.run(main()))
