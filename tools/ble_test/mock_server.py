"""In-memory reference server of the audi-dsp protocol (no BLE, no audio).

Used to test the conformance suite and client offline; also a readable spec of the expected
server behaviour. FakeBleakClient routes write_gatt_char -> MockServer and back as notifications;
serve_tcp() exposes the same server on the debug TCP transport (2-byte big-endian length prefix
per packet, packets <= 182 B, server MTU 185). Responses go to the requesting connection,
events (changed, status) to every connection.

    python mock_server.py --port 7878     # offline target for: conformance.py --tcp 127.0.0.1:7878
"""
import asyncio
import copy
import json

from audidsp_proto import (CHANNEL_IDS, CHANNEL_RANGES, GLOBAL_RANGES, HPF_FREQ, LPF_FREQ, PEQ_RANGES,
                           Reassembler, chunk, default_state, encode_message)


MAX_TCP_PACKET = 182


class Conn:
    def __init__(self, send):
        self.send = send  # callable(packet bytes)
        self.rx = Reassembler()


class MockServer:
    def __init__(self, mtu=185):
        self.mtu = mtu
        self.state = default_state()
        self.presets = {n: copy.deepcopy(self._snap()) for n in self.state["presets"]}
        self.conns = []
        self.tone = None
        self._pending_events = []
        self.errors = 0

    SKIP = ("volume_db", "mute")  # presets never change loudness (same as the Pi)

    def _snap(self):
        return {"global": {k: v for k, v in self.state["global"].items() if k not in self.SKIP},
                "channels": self.state["channels"]}

    def _send(self, obj, conn=None):
        pk = chunk(encode_message(obj), self.mtu)
        for c in ([conn] if conn else list(self.conns)):
            for p in pk:  # whole message at once, never interleaved
                c.send(p)

    def on_write(self, pkt, conn):
        try:
            msg = conn.rx.feed(pkt)
        except (ValueError, UnicodeDecodeError):
            self._send({"ok": False, "error": "nevalidni json"}, conn)
            return
        if msg is None:
            return
        if not isinstance(msg, dict):
            self._send({"ok": False, "error": "zprava neni objekt"}, conn)
            return
        try:
            resp = self.handle(msg)
        except Exception as e:  # never die
            self.errors += 1
            self._pending_events = []
            resp = {"id": msg.get("id"), "ok": False, "error": "chyba: %r" % e}
        self._send(resp, conn)
        for ev in self._pending_events:
            self._send(ev)
        self._pending_events = []

    def status(self):
        return {"event": "status", "cards": {"startech": True, "small": False},
                "bt_audio": None, "cpu_temp": 45.0, "throttled": False}

    def version(self):
        return {"v": 1, "seq": self.state["seq"]}

    def _resolve(self, path):
        p = path.split(".")
        if p[0] == "global" and len(p) == 2 and p[1] in self.state["global"]:
            k = p[1]
            rng = GLOBAL_RANGES.get(k)
            return self.state["global"], k, rng, (bool if k == "mute" else float)
        if p[0] == "channels" and len(p) >= 3 and p[1] in CHANNEL_IDS:
            ch = self.state["channels"][CHANNEL_IDS.index(p[1])]
            if len(p) == 3 and p[2] in ("gain_db", "delay_ms"):
                return ch, p[2], CHANNEL_RANGES[p[2]], float
            if len(p) == 3 and p[2] in ("mute", "invert"):
                return ch, p[2], None, bool
            if len(p) == 4 and p[2] in ("hpf", "lpf") and p[3] in ("on", "freq"):
                if p[3] == "on":
                    return ch[p[2]], "on", None, bool
                return ch[p[2]], "freq", HPF_FREQ if p[2] == "hpf" else LPF_FREQ, float
            if len(p) == 5 and p[2] == "peq" and p[3] in ("0", "1", "2") and p[4] in PEQ_RANGES:
                return ch["peq"][int(p[3])], p[4], PEQ_RANGES[p[4]], float
        return None

    def handle(self, m):
        self._pending_events = []
        mid = m.get("id")
        cmd = m.get("cmd")

        def err(t):
            return {"id": mid, "ok": False, "error": t}

        if cmd == "get_state":
            return {"id": mid, "ok": True, "state": self.state}
        if cmd == "set":
            r = self._resolve(str(m.get("path")))
            if not r:
                return err("neznama cesta")
            obj, key, rng, typ = r
            v = m.get("value")
            if typ is bool:
                if not isinstance(v, bool):
                    return err("ocekavam true/false")
            else:
                if isinstance(v, bool) or not isinstance(v, (int, float)):
                    return err("ocekavam cislo")
                if not (rng[0] <= v <= rng[1]):
                    return err("mimo rozsah")
            obj[key] = v
            self.state["seq"] += 1
            self._pending_events.append({"event": "changed", "path": m["path"], "value": v})
            if self.state["active_preset"] is not None:
                self.state["active_preset"] = None
                self._pending_events.append({"event": "changed", "path": "active_preset", "value": None})
            return {"id": mid, "ok": True}
        if cmd in ("preset_save", "preset_load", "preset_delete"):
            n = m.get("name")
            if not isinstance(n, str) or not n or len(n) > 32:
                return err("nazev 1 az 32 znaku")
            if cmd == "preset_save":
                self.presets[n] = copy.deepcopy(self._snap())
                if n not in self.state["presets"]:
                    self.state["presets"].append(n)
                self.state["active_preset"] = n
            elif n not in self.presets:
                return err("preset neexistuje")
            elif cmd == "preset_load":
                snap = copy.deepcopy(self.presets[n])
                self.state["global"].update(snap["global"])
                self.state["channels"] = snap["channels"]
                self.state["active_preset"] = n
            else:
                del self.presets[n]
                self.state["presets"].remove(n)
                if self.state["active_preset"] == n:
                    self.state["active_preset"] = None
            self.state["seq"] += 1
            if cmd == "preset_load":
                self._pending_events.append({"event": "changed", "path": "", "value": self.state})
            else:
                self._pending_events += [
                    {"event": "changed", "path": "presets", "value": self.state["presets"]},
                    {"event": "changed", "path": "active_preset", "value": self.state["active_preset"]}]
            return {"id": mid, "ok": True}
        if cmd == "reset_defaults":
            d = default_state()
            self.state["global"], self.state["channels"] = d["global"], d["channels"]  # incl. volume
            self.state["active_preset"] = None
            self.state["seq"] += 1
            self._pending_events.append({"event": "changed", "path": "", "value": self.state})
            return {"id": mid, "ok": True}
        if cmd == "test_tone":
            ch = m.get("channel")
            if ch is not None and ch not in CHANNEL_IDS:
                return err("neznamy kanal")
            if m.get("kind") not in ("pink", "sine"):
                return err("kind pink/sine")
            self.tone = ch
            return {"id": mid, "ok": True}
        return err("neznamy prikaz")


class _Svc:
    def __init__(self):
        self.max_write_without_response_size = 182


class FakeBleakClient:
    """Duck-typed subset of BleakClient used by DspClient."""

    def __init__(self, server, mtu=185, status_every=1.0):
        self.server = server
        self.mtu_size = mtu
        self.is_connected = False
        self._cb = None
        self._task = None
        self.status_every = status_every

    async def connect(self):
        self.is_connected = True
        self.conn = Conn(lambda p: self._cb and self._cb(None, bytearray(p)))
        self.server.conns.append(self.conn)
        self._task = asyncio.create_task(self._status_loop())

    async def _status_loop(self):
        while True:
            await asyncio.sleep(self.status_every)
            self.server._send(self.server.status(), self.conn)

    async def disconnect(self):
        self.is_connected = False
        if self._task:
            self._task.cancel()
        if self.conn in self.server.conns:
            self.server.conns.remove(self.conn)

    async def start_notify(self, _uuid, cb):
        self._cb = cb

    async def write_gatt_char(self, _uuid, data, response=True):
        await asyncio.sleep(0)
        self.server.on_write(bytes(data), self.conn)

    async def read_gatt_char(self, _uuid):
        return bytearray(json.dumps(self.server.version()).encode())


async def serve_tcp(server, host="127.0.0.1", port=7878, status_every=10.0):
    async def handle(reader, writer):
        def send(p):
            writer.write(len(p).to_bytes(2, "big") + p)
        conn = Conn(send)
        server.conns.append(conn)
        try:
            while True:
                n = int.from_bytes(await reader.readexactly(2), "big")
                if n == 0 or n > MAX_TCP_PACKET:
                    break  # protocol violation: drop this connection only
                server.on_write(await reader.readexactly(n), conn)
                await writer.drain()
        except (asyncio.IncompleteReadError, ConnectionError):
            pass
        finally:
            if conn in server.conns:
                server.conns.remove(conn)
            writer.close()

    async def status_loop():
        while True:
            await asyncio.sleep(status_every)
            server._send(server.status())

    srv = await asyncio.start_server(handle, host, port)
    task = asyncio.create_task(status_loop())
    return srv, task


if __name__ == "__main__":
    import argparse
    ap = argparse.ArgumentParser()
    ap.add_argument("--port", type=int, default=7878)
    ap.add_argument("--status-every", type=float, default=10.0)
    a = ap.parse_args()

    async def main():
        srv, _ = await serve_tcp(MockServer(), port=a.port, status_every=a.status_every)
        print("mock audi-dsp on 127.0.0.1:%d" % a.port, flush=True)
        await srv.serve_forever()

    asyncio.run(main())
