"""Run the conformance/stress suite offline: in memory (FakeBleakClient) and over the real
debug TCP transport against mock_server.serve_tcp. Proves the suite and the clients work."""
import asyncio
import socket

import pytest

import conformance
from audidsp_client import DspClient
from mock_server import FakeBleakClient, MockServer, serve_tcp

IN_MEMORY = [f for f in conformance.CHECKS if not f.needs and f.__name__ != "reconnect"]


async def _run(srv, fn, mtu):
    def mk():
        return DspClient(None, client=FakeBleakClient(srv, mtu=mtu, status_every=0.3))

    async def second():
        x = mk()
        await x.connect()
        return x

    c = mk()
    await c.connect()
    ctx = {"transport": "ble", "c": c, "second_client": second}
    try:
        await fn(c, ctx)
    finally:
        await ctx["c"].disconnect()


@pytest.mark.parametrize("mtu", [23, 185])
@pytest.mark.parametrize("fn", IN_MEMORY, ids=lambda f: f.__name__)
def test_check_passes_on_mock(fn, mtu):
    asyncio.run(_run(MockServer(mtu=mtu), fn, mtu))


class AcceptsAnything(MockServer):
    def handle(self, m):
        r = super().handle(m)
        return {"id": m.get("id"), "ok": True} if m.get("cmd") == "set" else r


class NoChangedEvent(MockServer):
    def handle(self, m):
        r = super().handle(m)
        self._pending_events = []
        return r


class NoNameLimit(MockServer):
    def handle(self, m):
        if m.get("cmd") == "preset_save" and isinstance(m.get("name"), str):
            self.presets[m["name"]] = self._snap()
            return {"id": m.get("id"), "ok": True}
        return super().handle(m)


@pytest.mark.parametrize("srv,fn", [
    (AcceptsAnything, conformance.out_of_range_rejected),
    (NoChangedEvent, conformance.set_and_changed_event),
    (NoNameLimit, conformance.big_messages),
])
def test_detects_broken_server(srv, fn):
    with pytest.raises((AssertionError, asyncio.TimeoutError)):
        asyncio.run(_run(srv(mtu=185), fn, 185))


def _free_port():
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    p = s.getsockname()[1]
    s.close()
    return p


def test_full_suite_over_tcp(capsys):
    async def go():
        port = _free_port()
        srv, task = await serve_tcp(MockServer(), port=port, status_every=1.0)
        try:
            return await conformance.main(["--tcp", f"127.0.0.1:{port}"])
        finally:
            task.cancel()
            srv.close()
    rc = asyncio.run(go())
    out = capsys.readouterr().out
    assert rc == 0, out
    assert "FAIL" not in out
    assert "PASS stress_slider" in out and "PASS tcp_protocol_violations" in out and "PASS fuzz_packets" in out


def test_tcp_suite_detects_crashing_server(capsys):
    class DiesOnFuzz(MockServer):
        def on_write(self, pkt, conn):
            if pkt[:1] == b"\xff":
                raise SystemExit  # simulates a server that crashes on a bad header
            super().on_write(pkt, conn)

    async def go():
        port = _free_port()
        srv, task = await serve_tcp(DiesOnFuzz(), port=port, status_every=1.0)
        try:
            return await conformance.main(["--tcp", f"127.0.0.1:{port}", "--only", "fuzz_packets"])
        finally:
            task.cancel()
            srv.close()
    try:
        rc = asyncio.run(go())
    except BaseException:
        rc = 1
    assert rc != 0
