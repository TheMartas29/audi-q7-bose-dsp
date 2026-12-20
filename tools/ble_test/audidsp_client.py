"""Async BLE client for audi-dsp (bleak, CoreBluetooth on macOS)."""
import asyncio
import itertools
import random

from bleak import BleakClient, BleakScanner

from audidsp_proto import (COMMAND_UUID, LOCAL_NAME, SERVICE_UUID, STATE_UUID, Reassembler, chunk,
                           encode_message)


async def find_device(timeout=10.0):
    """Return (device, adv) advertising LOCAL_NAME and SERVICE_UUID, or (None, None)."""
    found = await BleakScanner.discover(timeout=timeout, return_adv=True,
                                        service_uuids=[SERVICE_UUID])
    for dev, adv in found.values():
        if (adv.local_name or dev.name) == LOCAL_NAME:
            return dev, adv
    # fallback without service filter (some stacks advertise the UUID only in scan response)
    found = await BleakScanner.discover(timeout=timeout, return_adv=True)
    for dev, adv in found.values():
        if (adv.local_name or dev.name) == LOCAL_NAME:
            return dev, adv
    return None, None


class DspClient:
    def __init__(self, device, log=None, client=None):
        self.device = device
        self.client = client or BleakClient(device, disconnected_callback=self._on_disc)
        self.rx = Reassembler()
        self.pending = {}
        self.events = asyncio.Queue()
        # notifications go to EVERY subscribed central (BlueZ fans them out), so
        # this client also sees the iPhone's answers: start ids high and random
        # so they never collide with another client's pending ids
        self.ids = itertools.count(random.randint(100000, 900000))
        self.log = log
        self.disconnected = asyncio.Event()
        self._wlock = asyncio.Lock()  # packets of one message must not interleave with another

    def _on_disc(self, _c):
        self.disconnected.set()
        for f in self.pending.values():
            if not f.done():
                f.set_exception(ConnectionError("disconnected"))

    async def connect(self):
        self.disconnected.clear()
        self.rx = Reassembler()
        await self.client.connect()
        await self.client.start_notify(STATE_UUID, self._on_notify)

    async def disconnect(self):
        if self.client.is_connected:
            await self.client.disconnect()

    @property
    def mtu(self):
        return max(23, self.client.mtu_size or 23)

    def _on_notify(self, _ch, data: bytearray):
        try:
            msg = self.rx.feed(bytes(data))
        except Exception as e:  # bad JSON
            self.events.put_nowait({"event": "_decode_error", "error": repr(e)})
            return
        if msg is None:
            return
        if self.log:
            self.log("<-", msg)
        mid = msg.get("id") if isinstance(msg, dict) else None
        if mid is not None and mid in self.pending and "event" not in msg:
            f = self.pending.pop(mid)
            if not f.done():
                f.set_result(msg)
        else:
            self.events.put_nowait(msg)

    async def send_raw(self, obj, response=True):
        data = encode_message(obj)
        if self.log:
            self.log("->", obj)
        async with self._wlock:
            for p in chunk(data, self.mtu):
                await self.client.write_gatt_char(COMMAND_UUID, p, response=response)

    async def request(self, cmd, timeout=8.0, response=True, **kw):
        mid = next(self.ids)
        obj = {"id": mid, "cmd": cmd, **kw}
        fut = asyncio.get_running_loop().create_future()
        self.pending[mid] = fut
        await self.send_raw(obj, response=response)
        try:
            return await asyncio.wait_for(fut, timeout)
        except asyncio.TimeoutError:
            raise TimeoutError(
                "no answer to %r in %.0f s. Events still arrive? Then the Pi most likely "
                "refused the write (BLE allowlist: only the first bonded device, usually "
                "the iPhone, may write; on the Pi run `zvukar --ble-allow-next` with the "
                "service stopped, then reconnect from this Mac). macOS does not always "
                "report the ATT NotAuthorized error to bleak." % (cmd, timeout)) from None
        finally:
            self.pending.pop(mid, None)

    async def read_version(self):
        import json
        raw = await self.client.read_gatt_char(STATE_UUID)
        return json.loads(bytes(raw).decode("utf-8"))

    async def wait_event(self, pred, timeout):
        """Wait for an event matching pred; non-matching events are kept aside and requeued."""
        aside = []
        loop = asyncio.get_running_loop()
        end = loop.time() + timeout
        try:
            while True:
                left = end - loop.time()
                if left <= 0:
                    raise asyncio.TimeoutError
                ev = await asyncio.wait_for(self.events.get(), left)
                if pred(ev):
                    return ev
                aside.append(ev)
        finally:
            for ev in aside:
                self.events.put_nowait(ev)

    def drain_events(self):
        out = []
        while not self.events.empty():
            out.append(self.events.get_nowait())
        return out


TCP_MTU = 185
TCP_MAX_PACKET = TCP_MTU - 3  # 182


class TcpLink:
    """Debug TCP transport with the BleakClient subset DspClient uses.

    Each packet travels as 2-byte big-endian length + packet (<= 182 B), framing inside the
    packet is identical to BLE. There is no read characteristic: read_gatt_char raises.
    """

    def __init__(self, host, port):
        self.host, self.port = host, int(port)
        self.mtu_size = TCP_MTU
        self.is_connected = False
        self._cb = None
        self._reader = self._writer = self._task = None
        self.on_disconnect = None

    async def connect(self):
        self._reader, self._writer = await asyncio.open_connection(self.host, self.port)
        self.is_connected = True
        self._task = asyncio.create_task(self._read_loop())

    async def _read_loop(self):
        try:
            while True:
                n = int.from_bytes(await self._reader.readexactly(2), "big")
                data = await self._reader.readexactly(n)
                if self._cb:
                    self._cb(None, bytearray(data))
        except (asyncio.IncompleteReadError, ConnectionError, asyncio.CancelledError):
            pass
        finally:
            was = self.is_connected
            self.is_connected = False
            if was and self.on_disconnect:
                self.on_disconnect(self)

    async def disconnect(self):
        if self._writer:
            self.is_connected = False
            self._writer.close()
            try:
                await self._writer.wait_closed()
            except Exception:
                pass
        if self._task:
            self._task.cancel()

    async def start_notify(self, _uuid, cb):
        self._cb = cb

    async def write_gatt_char(self, _uuid, data, response=True):
        data = bytes(data)
        if len(data) > TCP_MAX_PACKET:
            raise ValueError("packet too long for TCP transport")
        self._writer.write(len(data).to_bytes(2, "big") + data)
        await self._writer.drain()

    async def write_raw(self, raw: bytes):
        """Bypass framing checks (fuzz / protocol violation tests)."""
        self._writer.write(raw)
        await self._writer.drain()

    async def read_gatt_char(self, _uuid):
        raise NotImplementedError("no read characteristic over TCP")


def tcp_client(hostport, log=None):
    host, port = hostport.rsplit(":", 1)
    link = TcpLink(host, port)
    c = DspClient(None, log=log, client=link)
    link.on_disconnect = lambda _l: c._on_disc(None)
    return c
