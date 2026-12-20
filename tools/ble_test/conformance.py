"""Live conformance + stress test of the audi-dsp control server (BLE or debug TCP).

    cd tools/ble_test
    ./run_live.sh conformance.py -v                       # BLE (needs the .app wrapper for TCC)
    .venv/bin/python conformance.py --tcp 127.0.0.1:7878   # TCP (tunnel to the Pi or mock_server.py)
    .venv/bin/python conformance.py --tunnel audi-dsp --ssh audi-dsp [--reboot]
        opens `ssh -N -L 7878:127.0.0.1:7878 audi-dsp` itself, tests TCP, persistence across
        `systemctl --user restart zvukar` and (with --reboot, once, at the end) across a reboot.
Options: --only a,b  --skip a,b  --ble-too (with --tcp: also a BLE client for dual tests)
Exit code 0 = all passed (SKIP does not fail). Everything a check changes is restored;
test presets are named "_ble_test"/"_ble_backup" and deleted. The test tone is started on one
channel and stopped right away (level is fixed by the Pi).
"""
import argparse
import asyncio
import json
import os
import random
import socket
import subprocess
import sys
import time

from audidsp_client import DspClient, TcpLink, find_device, tcp_client
from audidsp_proto import (CHANNEL_IDS, COMMAND_UUID, SERVICE_UUID, chunk, encode_message,
                           validate_state)

CHECKS = []


def check(fn=None, needs=()):
    def deco(f):
        f.needs = set(needs)
        CHECKS.append(f)
        return f
    return deco(fn) if fn else deco


def get_path(state, path):
    parts = path.split(".")
    cur = state
    if parts[0] == "channels":
        cur = next(c for c in state["channels"] if c["id"] == parts[1])
        parts = parts[2:]
    else:
        cur = state["global"]
        parts = parts[1:]
    for p in parts:
        cur = cur[int(p)] if isinstance(cur, list) else cur[p]
    return cur


async def state(c):
    r = await c.request("get_state", timeout=10)
    assert r.get("ok") is True, r
    return r["state"]


async def set_ok(c, path, value):
    r = await c.request("set", path=path, value=value)
    assert r.get("ok") is True, f"set {path}={value}: {r}"
    return r


@check
async def get_state_schema(c, ctx):
    s = await state(c)
    errs = validate_state(s)
    assert not errs, "\n".join(errs)
    assert [ch["id"] for ch in s["channels"]] == CHANNEL_IDS
    ctx["state"] = s


@check(needs=["ble"])
async def state_read_version(c, ctx):
    v = await c.read_version()
    assert v.get("v") == 1 and isinstance(v.get("seq"), int), v


@check
async def set_and_changed_event(c, ctx):
    s = await state(c)
    path = "global.volume_db"
    old = get_path(s, path)
    new = -30 if old != -30 else -31
    c.drain_events()
    seq0 = s["seq"]
    try:
        await set_ok(c, path, new)
        # PROTOKOL: the sender gets no echo of its own set (only with several
        # BLE centrals at once), so an echo is optional but must be right
        try:
            ev = await c.wait_event(lambda e: e.get("event") == "changed"
                                    and e.get("path") == path, 0.3)
            assert ev["value"] == new, ev
        except asyncio.TimeoutError:
            pass
        s2 = await state(c)
        assert get_path(s2, path) == new
        assert s2["seq"] > seq0, f"seq not increased {seq0} -> {s2['seq']}"
    finally:
        await set_ok(c, path, old)


@check
async def set_channel_nested(c, ctx):
    s = await state(c)
    cases = [("channels.dash_l.hpf.freq", 90), ("channels.pillar_r.peq.1.gain_db", -2.5),
             ("channels.sub_center.delay_ms", 1.5), ("channels.front_door_r.invert", None)]
    olds = []
    try:
        for path, val in cases:
            old = get_path(s, path)
            if val is None:
                val = not old
            olds.append((path, old))
            await set_ok(c, path, val)
            assert get_path(await state(c), path) == val, path
    finally:
        for path, old in reversed(olds):
            await set_ok(c, path, old)


@check
async def out_of_range_rejected(c, ctx):
    s0 = await state(c)
    bad = [("global.volume_db", 5), ("global.balance", 1.5), ("channels.dash_l.gain_db", 7),
           ("channels.dash_l.delay_ms", -1), ("channels.dash_l.hpf.freq", 5000),
           ("channels.sub_center.peq.0.q", 0), ("channels.nope.gain_db", 0),
           ("global.nope", 1), ("channels.dash_l.peq.3.freq", 100), ("global.mute", "yes")]
    for path, val in bad:
        r = await c.request("set", path=path, value=val)
        assert r.get("ok") is False and isinstance(r.get("error"), str), f"{path}={val}: {r}"
    s1 = await state(c)
    assert s1["global"] == s0["global"] and s1["channels"] == s0["channels"], "state changed by rejected sets"
    r = await c.request("bogus_cmd")
    assert r.get("ok") is False, r


def _diff(a, b, pre=""):
    """List of (path, a, b) where two states differ (global + channels only at top level)."""
    out = []
    if pre == "":
        a = {"global": a["global"], "channels": {c["id"]: c for c in a["channels"]}}
        b = {"global": b["global"], "channels": {c["id"]: c for c in b["channels"]}}
    if isinstance(a, dict) and isinstance(b, dict):
        for k in sorted(set(a) | set(b), key=str):
            out += _diff(a.get(k), b.get(k), f"{pre}.{k}" if pre else str(k))
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for i, (x, y) in enumerate(zip(a, b)):
            out += _diff(x, y, f"{pre}.{i}")
    elif a != b:
        out.append((pre, a, b))
    return out


def _changed(path):
    return lambda e: e.get("event") == "changed" and e.get("path") == path


@check
async def presets(c, ctx):
    """save -> events presets+active_preset; load -> event path "" with full state;
    set while preset active -> event active_preset null; delete -> presets+active_preset."""
    name = "_ble_test"
    s = await state(c)
    path = "channels.dash_r.gain_db"
    old = get_path(s, path)
    try:
        await set_ok(c, path, -11)
        c.drain_events()
        r = await c.request("preset_save", name=name)
        assert r.get("ok") is True, r
        ev = await c.wait_event(_changed("presets"), 5)
        assert name in ev["value"], ev
        ev = await c.wait_event(_changed("active_preset"), 5)
        assert ev["value"] == name, ev
        assert name in (await state(c))["presets"]

        await set_ok(c, path, -12)
        ev = await c.wait_event(_changed("active_preset"), 5)
        assert ev["value"] is None, f"set with active preset must clear it: {ev}"

        c.drain_events()
        r = await c.request("preset_load", name=name)
        assert r.get("ok") is True, r
        ev = await c.wait_event(_changed(""), 5)
        errs = validate_state(ev["value"])
        assert not errs, "changed \"\" value is not a full state: " + "; ".join(errs[:3])
        assert get_path(ev["value"], path) == -11
        s2 = await state(c)
        assert get_path(s2, path) == -11, "preset_load did not restore value"
        assert s2["active_preset"] == name, s2["active_preset"]
        r = await c.request("preset_load", name="_does_not_exist")
        assert r.get("ok") is False, r
    finally:
        c.drain_events()
        r = await c.request("preset_delete", name=name)
        await set_ok(c, path, old)
    assert r.get("ok") is True, r
    ev = await c.wait_event(_changed("presets"), 5)
    assert name not in ev["value"], ev
    assert name not in (await state(c))["presets"]


@check
async def reset_defaults(c, ctx):
    """reset_defaults -> event path "" with full state. User settings are backed up in a
    temporary preset and restored afterwards."""
    bak = "_ble_backup"
    s0 = await state(c)
    r = await c.request("preset_save", name=bak)
    assert r.get("ok") is True, r
    try:
        c.drain_events()
        r = await c.request("reset_defaults")
        assert r.get("ok") is True, r
        ev = await c.wait_event(_changed(""), 5)
        assert validate_state(ev["value"]) == []
    finally:
        await c.request("preset_load", name=bak)
        await c.request("preset_delete", name=bak)  # values restored; active_preset ends up null
        for k in ("volume_db", "mute"):  # presets never carry loudness (Pi design)
            await c.request("set", path=f"global.{k}", value=s0["global"][k])
    s1 = await state(c)
    diff = _diff(s0, s1)
    assert not diff, f"settings not restored after reset test: {diff[:6]}"


@check
async def test_tone(c, ctx):
    try:
        r = await c.request("test_tone", channel="dash_l", kind="pink", freq=1000)
        assert r.get("ok") is True, r
        await asyncio.sleep(0.5)
    finally:
        r2 = await c.request("test_tone", channel=None, kind="pink", freq=1000)
    assert r2.get("ok") is True, r2
    r = await c.request("test_tone", channel="nope", kind="pink", freq=1000)
    assert r.get("ok") is False, r


@check
async def status_event(c, ctx):
    ev = await c.wait_event(lambda e: e.get("event") == "status", 12)
    assert isinstance(ev.get("cards"), dict), ev
    assert isinstance(ev["cards"].get("startech"), bool) and isinstance(ev["cards"].get("small"), bool), ev
    assert ev.get("bt_audio") is None or isinstance(ev["bt_audio"], str), ev
    assert isinstance(ev.get("cpu_temp"), (int, float)) and isinstance(ev.get("throttled"), bool), ev
    ctx["status"] = ev


@check
async def big_message_multi_packet(c, ctx):
    # full state is ~2.5 kB -> many notify packets; also send a long command in many write packets
    s = await state(c)
    assert validate_state(s) == []
    name = "_ble_test_" + "x" * 300
    r = await c.request("preset_load", name=name)  # > 15 packets at MTU 23, rejected but must parse
    assert r.get("ok") is False and "id" in r, r
    assert c.rx.dropped == 0, f"reassembler dropped {c.rx.dropped} partial messages"




@check
async def rapid_requests(c, ctx):
    rs = await asyncio.gather(*[c.request("get_state", timeout=20) for _ in range(5)])
    assert all(r.get("ok") for r in rs)


@check
async def write_without_response(c, ctx):
    r = await c.request("get_state", response=False, timeout=10)
    assert r.get("ok") is True


@check
async def unknown_command(c, ctx):
    r = await c.request("nonexistent_command", foo=1)
    assert r.get("ok") is False and isinstance(r.get("error"), str), r
    r = await c.request("set")  # missing path/value
    assert r.get("ok") is False, r
    r = await c.request("preset_save")  # missing name
    assert r.get("ok") is False, r


# ---------------------------------------------------------------- stress / robustness

async def _alive(c, what):
    r = await c.request("get_state", timeout=15)
    assert r.get("ok") is True, f"server not answering after {what}: {r}"
    assert validate_state(r["state"]) == []


@check
async def stress_slider(c, ctx):
    """Slider drag: 1000 (TCP) / 200 (BLE) sets fired back to back without waiting."""
    n = 1000 if ctx["transport"] == "tcp" else 200
    path = "global.volume_db"
    old = get_path(await state(c), path)
    vals = [-60 + (abs((i % 120) - 60)) * 0.5 for i in range(n)]  # sweep -60..-30..-60
    vals[-1] = -33.5
    t0 = time.time()
    try:
        rs = await asyncio.gather(*[c.request("set", path=path, value=v, timeout=180, response=False)
                                    for v in vals])
        dt = time.time() - t0
        bad = [r for r in rs if r.get("ok") is not True]
        assert not bad, f"{len(bad)} sets failed, first {bad[0]}"
        assert get_path(await state(c), path) == -33.5, "final value is not the last one sent"
        ctx.setdefault("notes", []).append(f"stress_slider {n} sets in {dt:.1f}s ({n / dt:.0f}/s)")
    finally:
        c.drain_events()
        await set_ok(c, path, old)


@check
async def dual_clients_events(c, ctx):
    """Second client (other transport or a second TCP connection): events reach both."""
    other = await ctx["second_client"]()
    if other is None:
        raise SkipCheck("no second client available")
    path = "channels.pillar_l.gain_db"
    old = get_path(await state(c), path)
    try:
        c.drain_events()
        other.drain_events()
        await set_ok(c, path, -17)
        ev = await other.wait_event(lambda e: e.get("event") == "changed" and e.get("path") == path, 5)
        assert ev["value"] == -17, ev
        await set_ok(other, path, -18)
        await c.wait_event(lambda e: e.get("event") == "changed" and e.get("path") == path
                           and e.get("value") == -18, 5)
        assert get_path(await state(c), path) == -18
        await other.wait_event(lambda e: e.get("event") == "status", 35)
        # concurrent load from both
        rs = await asyncio.gather(*[x.request("set", path=path, value=-20 + (i % 5), timeout=60)
                                    for i in range(40) for x in (c, other)])
        assert all(r.get("ok") for r in rs), [r for r in rs if not r.get("ok")][:2]
    finally:
        await set_ok(c, path, old)
        await other.disconnect()


@check
async def big_messages(c, ctx):
    n = 20000 if ctx["transport"] == "tcp" else 3000
    r = await c.request("nonexistent_big", blob="x" * n, timeout=60)
    assert r.get("ok") is False and "id" in r, r
    r = await c.request("set", path="global.volume_db", value="ř" * (n // 2), timeout=60)
    assert r.get("ok") is False, r
    r = await c.request("preset_save", name="y" * n, timeout=60)
    assert r.get("ok") is False, f"preset name of {n} chars accepted (should have a length limit): {r}"
    await _alive(c, "big messages")


async def _write_packet(c, pkt):
    await c.client.write_gatt_char(COMMAND_UUID, pkt, response=True)


@check
async def partial_message_then_resync(c, ctx):
    """A started message that never finishes must not block the next one (index 0 restarts)."""
    async with c._wlock:
        await _write_packet(c, bytes([0x00]) + b'{"id":424242,"cmd":"get_')
        await _write_packet(c, bytes([0x01]) + b'state"')  # still no LAST
    await _alive(c, "abandoned partial message")


@check
async def invalid_json(c, ctx):
    bad = [b"{not json", b"\xff\xfe\xfd", b"[1,2,3]", b'"string"', b"{}", b'{"cmd":"get_state"}',
           b'{"id":"x","cmd":"get_state"}', b'{"id":1.5,"cmd":5}', b"null"]
    c.drain_events()
    for b in bad:
        async with c._wlock:
            for p in chunk(b, c.mtu):
                await _write_packet(c, p)
        await _alive(c, f"invalid message {b[:20]!r}")
    await asyncio.sleep(0.5)
    junk = [e for e in c.drain_events() if e.get("event") not in ("status", "changed")]
    ctx.setdefault("notes", []).append(f"invalid_json: server answered {len(junk)} of {len(bad)} bad messages "
                                       f"(e.g. {str(junk[:1])[:80]})")


@check
async def fuzz_packets(c, ctx):
    """Random packets (random header bits, lengths, bytes). Server must survive and answer."""
    rnd = random.Random(1234)
    n = 2000 if ctx["transport"] == "tcp" else 300
    maxlen = 182 if ctx["transport"] == "tcp" else c.mtu - 3
    async with c._wlock:
        for i in range(n):
            ln = rnd.choice([1, 2, rnd.randint(1, maxlen), maxlen])
            pkt = bytes(rnd.getrandbits(8) for _ in range(ln))
            if i % 7 == 0:  # plausible looking JSON fragments
                frag = rnd.choice([b'{"id":', b'"cmd":"set"', b'"path":"channels.', b"}", b'{"id":1,"cmd":"get_state"}'])
                pkt = bytes([rnd.choice([0x00, 0x80, 0x01, 0x81, 0x7f, 0xff])]) + frag[:maxlen - 1]
            await _write_packet(c, pkt)
            if i % 200 == 0:
                await asyncio.sleep(0)  # let notifications flow
    await asyncio.sleep(1)
    c.drain_events()
    c.rx.buf.clear()
    c.rx.expect = 0
    for p in list(c.pending):
        c.pending.pop(p).cancel()
    await _alive(c, "fuzz")
    s = await state(c)
    assert validate_state(s) == [], "state corrupted by fuzz"


@check(needs=["tcp"])
async def tcp_protocol_violations(c, ctx):
    """Throwaway TCP connections that break the length framing; the server must drop only
    them and keep serving the main client and new connections."""
    host, port = ctx["tcp"].rsplit(":", 1)
    cases = {
        "zero_length": b"\x00\x00",
        "oversize_length": b"\xff\xff" + b"A" * 100,
        "length_183": (183).to_bytes(2, "big") + b"\x80" + b"x" * 182,
        "truncated_frame": b"\x00\x50" + b"\x80{\"id\":1",
        "half_message_then_close": (25).to_bytes(2, "big") + b'\x00{"id":77,"cmd":"get_state',
        "random_stream": bytes(random.Random(7).getrandbits(8) for _ in range(5000)),
    }
    for name, raw in cases.items():
        r, w = await asyncio.open_connection(host, int(port))
        try:
            w.write(raw)
            await w.drain()
            await asyncio.sleep(0.3)
        except ConnectionError:
            pass
        finally:
            w.close()
        await _alive(c, f"tcp {name}")
    fresh = tcp_client(ctx["tcp"])
    await fresh.connect()
    try:
        await _alive(fresh, "protocol violations (new connection)")
    finally:
        await fresh.disconnect()


@check(needs=["tcp"])
async def many_connections(c, ctx):
    cl = [tcp_client(ctx["tcp"]) for _ in range(8)]
    for x in cl:
        await x.connect()
    try:
        rs = await asyncio.gather(*[x.request("get_state", timeout=30) for x in cl])
        assert all(r.get("ok") for r in rs)
    finally:
        for x in cl:
            await x.disconnect()
    await _alive(c, "8 parallel connections")


# ---------------------------------------------------------------- reconnect / persistence

@check
async def reconnect(c, ctx):
    await c.disconnect()
    await asyncio.sleep(2)
    nc = await ctx["new_client"](30)
    ctx["c"] = nc
    s = await state(nc)
    assert validate_state(s) == []


PERSIST_VALUES = [("channels.pillar_l.peq.2.freq", 7777), ("channels.rear_door_r.delay_ms", 3.25),
                  ("global.treble_db", -1.5)]


async def _set_persist_values(c):
    s = await state(c)
    olds = [(p, get_path(s, p)) for p, _ in PERSIST_VALUES]
    for p, v in PERSIST_VALUES:
        await set_ok(c, p, v)
    await asyncio.sleep(4)  # debounce 2 s + write
    return olds


async def _verify_and_restore(c, olds, what):
    s = await state(c)
    wrong = [(p, v, get_path(s, p)) for p, v in PERSIST_VALUES if get_path(s, p) != v]
    try:
        assert not wrong, f"values lost after {what}: {wrong}"
    finally:
        for p, v in olds:
            await set_ok(c, p, v)
        await asyncio.sleep(4)


SSH_EXTRA = []  # e.g. ["-o", "HostName=192.0.2.10"] when mDNS is unreliable


async def ssh(host, cmd, timeout=60):
    p = await asyncio.create_subprocess_exec("ssh", *SSH_EXTRA, "-o", "ConnectTimeout=10", "-o", "BatchMode=yes", host, cmd,
                                             stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.STDOUT)
    out, _ = await asyncio.wait_for(p.communicate(), timeout)
    return p.returncode, out.decode(errors="replace")


@check(needs=["ssh"])
async def persistence_service_restart(c, ctx):
    olds = await _set_persist_values(c)
    rc, out = await ssh(ctx["ssh"], f"systemctl --user restart {ctx['service']}")
    assert rc == 0, f"restart failed: {out}"
    await c.disconnect()
    await asyncio.sleep(3)
    nc = await ctx["new_client"](60)
    ctx["c"] = nc
    await _verify_and_restore(nc, olds, "service restart")


@check(needs=["ssh", "reboot"])
async def persistence_reboot(c, ctx):
    rc, out = await ssh(ctx["ssh"], "pgrep -fa 'apt|dpkg|setup_dsp|setup_bt|setup_car' | grep -v pgrep; "
                                    "cat /proc/cmdline | grep -o overlayroot=[a-z]*")
    busy = [l for l in out.splitlines() if l.strip() and "overlayroot" not in l]
    if busy:
        raise SkipCheck(f"Pi is busy, no reboot: {busy[:2]}")
    olds = await _set_persist_values(c)
    await c.disconnect()
    await ssh(ctx["ssh"], "sudo systemctl reboot", timeout=20)
    await asyncio.sleep(20)
    t0 = time.time()
    while time.time() - t0 < 300:
        try:
            rc, out = await ssh(ctx["ssh"], "uptime", timeout=15)
            if rc == 0:
                break
        except asyncio.TimeoutError:
            pass
        await asyncio.sleep(5)
    else:
        raise AssertionError("Pi did not come back over ssh within 5 min after reboot")
    if ctx.get("tunnel"):
        ctx["tunnel"].restart()
    nc = await ctx["new_client"](120)
    ctx["c"] = nc
    rc, out = await ssh(ctx["ssh"], "cat /proc/cmdline | grep -o 'overlayroot=[a-z]*'; uptime")
    ctx.setdefault("notes", []).append("after reboot: " + " ".join(out.split()))
    await _verify_and_restore(nc, olds, "reboot")


# ---------------------------------------------------------------- runner

class SkipCheck(Exception):
    pass


class Tunnel:
    def __init__(self, host, lport=7878, rport=7878):
        self.host, self.lport, self.rport = host, lport, rport
        self.p = None

    def start(self):
        self.p = subprocess.Popen(["ssh", *SSH_EXTRA, "-N", "-o", "ExitOnForwardFailure=yes", "-o", "ServerAliveInterval=5",
                                   "-o", "ServerAliveCountMax=3", "-L",
                                   f"{self.lport}:127.0.0.1:{self.rport}", self.host],
                                  stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        for _ in range(50):
            try:
                socket.create_connection(("127.0.0.1", self.lport), 0.5).close()
                return
            except OSError:
                time.sleep(0.2)

    def stop(self):
        if self.p and self.p.poll() is None:
            self.p.terminate()
            try:
                self.p.wait(5)
            except subprocess.TimeoutExpired:
                self.p.kill()

    def restart(self):
        self.stop()
        self.start()


async def make_ble_client(log, timeout=20):
    dev, adv = await find_device(timeout)
    if dev is None:
        return None, None
    c = DspClient(dev, log=log)
    await c.connect()
    return c, adv


async def connect_retry(factory, timeout):
    t0 = time.time()
    last = None
    while time.time() - t0 < timeout:
        try:
            c = await factory()
            if c is not None:
                r = await c.request("get_state", timeout=10)
                if r.get("ok"):
                    return c
                await c.disconnect()
        except Exception as e:
            last = e
        await asyncio.sleep(2)
    raise ConnectionError(f"could not reconnect within {timeout}s: {last!r}")


async def main(argv=None):
    ap = argparse.ArgumentParser()
    ap.add_argument("-v", action="store_true", help="log all messages")
    ap.add_argument("--tcp", help="host:port of the debug TCP transport")
    ap.add_argument("--tunnel", help="ssh host: open ssh -L 7878:127.0.0.1:7878 <host> and use --tcp 127.0.0.1:7878")
    ap.add_argument("--ssh", help="ssh host for persistence checks (service restart)")
    ap.add_argument("--service", default="zvukar")
    ap.add_argument("--ssh-hostname", help="override HostName for ssh/tunnel (Pi IP when mDNS fails)")
    ap.add_argument("--reboot", action="store_true", help="also reboot the Pi once at the end")
    ap.add_argument("--ble-too", action="store_true", help="with --tcp: BLE as second client")
    ap.add_argument("--only", default="")
    ap.add_argument("--skip", default="")
    a = ap.parse_args(argv)
    only = set(filter(None, a.only.split(",")))
    skip = set(filter(None, a.skip.split(",")))
    log = (lambda d, m: print("   ", d, str(m)[:160], flush=True)) if a.v else None

    SSH_EXTRA[:] = ["-o", f"HostName={a.ssh_hostname}"] if a.ssh_hostname else []
    tunnel = None
    if a.tunnel:
        tunnel = Tunnel(a.tunnel)
        tunnel.start()
        a.tcp = a.tcp or "127.0.0.1:7878"
    results = []
    ctx = {"transport": "tcp" if a.tcp else "ble", "tcp": a.tcp, "ssh": a.ssh, "service": a.service,
           "tunnel": tunnel}
    has = {ctx["transport"]} | ({"ssh"} if a.ssh else set()) | ({"reboot"} if a.reboot else set())

    try:
        if a.tcp:
            async def new_client(timeout=30):
                async def f():
                    c = tcp_client(a.tcp, log=log)
                    await c.connect()
                    return c
                return await connect_retry(f, timeout)

            async def second_client():
                if a.ble_too:
                    c, _ = await make_ble_client(None)
                    if c:
                        return c
                c = tcp_client(a.tcp)
                await c.connect()
                return c
            c = await new_client(15)
            print(f"connected tcp {a.tcp}", flush=True)
        else:
            t = time.time()
            c, adv = await make_ble_client(log, 15)
            if c is None:
                print("FAIL scan: audi-dsp not found (BLE range? GATT server running? Bluetooth permission?)")
                return 2
            uuids = [u.upper() for u in (adv.service_uuids or [])]
            results.append(("scan_name_and_uuid", SERVICE_UUID in uuids,
                            "" if SERVICE_UUID in uuids else "service UUID not in advertisement"))
            print(f"connected ble in {time.time() - t:.1f}s, mtu {c.mtu}", flush=True)

            async def new_client(timeout=30):
                async def f():
                    x, _ = await make_ble_client(log, 15)
                    return x
                return await connect_retry(f, timeout)

            async def second_client():
                return None
        ctx.update(c=c, new_client=new_client, second_client=second_client)

        order = [f for f in CHECKS if f.__name__ != "persistence_reboot"] + \
                [f for f in CHECKS if f.__name__ == "persistence_reboot"]
        for fn in order:
            name = fn.__name__
            if (only and name not in only) or name in skip:
                continue
            if not fn.needs <= has:
                results.append((name, None, "needs " + ",".join(sorted(fn.needs - has))))
                continue
            t0 = time.time()
            try:
                cur = ctx["c"]
                if not cur.client.is_connected:
                    ctx["c"] = cur = await new_client(30)
                await fn(cur, ctx)
                results.append((name, True, f"{time.time() - t0:.1f}s"))
            except SkipCheck as e:
                results.append((name, None, str(e)))
            except Exception as e:
                results.append((name, False, f"{type(e).__name__}: {e}"[:400]))
            print(f"  {name}: {results[-1][1]}", flush=True)
        await ctx["c"].disconnect()
    finally:
        if tunnel:
            tunnel.stop()
    for n, ok, msg in results:
        print(f"{'PASS' if ok else ('SKIP' if ok is None else 'FAIL')} {n} {msg}")
    for note in ctx.get("notes", []):
        print("note:", note)
    bad = sum(1 for _, ok, _ in results if ok is False)
    print(f"{sum(1 for _, ok, _ in results if ok)} passed, {bad} failed, "
          f"{sum(1 for _, ok, _ in results if ok is None)} skipped")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
