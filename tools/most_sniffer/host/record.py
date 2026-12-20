#!/usr/bin/env python3
"""record.py - nahravani z Pico 2 MOST snifferu pres USB (bez rootu, jen stdlib).

    python3 record.py info                       stav Pico, takt, sonda aktivity RX
    python3 record.py cap --ms 10                jeden burst
    python3 record.py arm --ms 10 --delay-us 0   burst hned po rozsviceni (studeny start)
    python3 record.py session                    nahravani relace: tep + bursty kazdych N s
                                                 + znacky z klavesnice (napis text + Enter)
    python3 record.py raw "div 2"                poslat libovolny prikaz

Vystup: recordings/YYYY-MM-DD_HHMMSS/ s cap_NNNN.bin, meta.jsonl, events.log.
Port se najde sam (/dev/cu.usbmodem*), jinak --port.
"""

from __future__ import annotations

import argparse
import glob
import json
import os
import select
import sys
import termios
import time
import tty
import zlib
from pathlib import Path
from typing import Callable, Dict, Optional, Tuple

HERE = Path(__file__).resolve().parent
DEFAULT_OUT = HERE.parent / "recordings"


class ProtocolError(Exception):
    pass


class Link:
    """Radkovy protokol + binarni bloky. `rd(n)` vraci az n bajtu (b"" = nic v timeoutu)."""

    def __init__(self, rd: Callable[[int, float], bytes], wr: Callable[[bytes], None]):
        self._rd = rd
        self._wr = wr
        self.buf = bytearray()

    def send(self, cmd: str) -> None:
        self._wr(cmd.encode() + b"\n")

    def _fill(self, timeout: float) -> bool:
        d = self._rd(65536, timeout)
        if d:
            self.buf += d
            return True
        return False

    def readline(self, timeout: float = 1.0) -> Optional[str]:
        end = time.monotonic() + timeout
        while True:
            i = self.buf.find(b"\n")
            if i >= 0:
                line = bytes(self.buf[:i]).decode(errors="replace").rstrip("\r")
                del self.buf[:i + 1]
                return line
            left = end - time.monotonic()
            if left <= 0:
                return None
            self._fill(min(left, 0.2))

    def readexact(self, n: int, timeout: float) -> bytes:
        end = time.monotonic() + timeout
        while len(self.buf) < n:
            if time.monotonic() > end:
                raise ProtocolError(f"timeout: prislo {len(self.buf)} z {n} B")
            self._fill(0.2)
        out = bytes(self.buf[:n])
        del self.buf[:n]
        return out

    def read_capture(self, on_line: Callable[[str], None], timeout: float = 30.0) -> Tuple[Dict, bytes]:
        """Ceka na CAP BEGIN (ostatni radky preda on_line), nacte data, overi CRC."""
        end = time.monotonic() + timeout
        while True:
            line = self.readline(max(0.1, end - time.monotonic()))
            if line is None:
                if time.monotonic() > end:
                    raise ProtocolError("timeout: neprislo CAP BEGIN")
                continue
            if line.startswith("CAP BEGIN"):
                break
            on_line(line)
            if line.startswith(("ARM timeout", "ARM aborted", "ERR")):
                raise ProtocolError(line)
        hdr = parse_kv(line[len("CAP BEGIN"):])
        n = int(hdr["bytes"])
        data = self.readexact(n, timeout=max(10.0, n / 100e3))
        tail = self.readline(5.0)
        if tail == "":
            tail = self.readline(5.0)
        if not tail or not tail.startswith("CAP END"):
            raise ProtocolError(f"chybi CAP END (prislo {tail!r})")
        crc = int(parse_kv(tail[len("CAP END"):])["crc32"], 16)
        got = zlib.crc32(data) & 0xFFFFFFFF
        hdr["crc_ok"] = got == crc
        if got != crc:
            raise ProtocolError(f"CRC nesedi {got:08x} != {crc:08x}")
        return hdr, data


def parse_kv(s: str) -> Dict[str, str]:
    out = {}
    for tok in s.split():
        if "=" in tok:
            k, v = tok.split("=", 1)
            out[k] = v
    return out


# ----------------------------------------------------------------- seriovy port (termios)
def find_port() -> str:
    ports = sorted(glob.glob("/dev/cu.usbmodem*"))
    if not ports:
        sys.exit("Pico nenalezeno (/dev/cu.usbmodem*). Je pripojene a nahrany firmware?")
    if len(ports) > 1:
        print(f"vic portu {ports}, beru {ports[0]} (jinak --port)", file=sys.stderr)
    return ports[0]


def open_serial(port: str) -> Link:
    fd = os.open(port, os.O_RDWR | os.O_NOCTTY | os.O_NONBLOCK)
    tty.setraw(fd)
    attrs = termios.tcgetattr(fd)
    attrs[2] |= termios.CLOCAL | termios.CREAD
    termios.tcsetattr(fd, termios.TCSANOW, attrs)
    termios.tcflush(fd, termios.TCIOFLUSH)

    def rd(n: int, timeout: float) -> bytes:
        r, _, _ = select.select([fd], [], [], timeout)
        if not r:
            return b""
        try:
            return os.read(fd, n)
        except BlockingIOError:
            return b""

    def wr(b: bytes) -> None:
        while b:
            try:
                k = os.write(fd, b)
                b = b[k:]
            except BlockingIOError:
                time.sleep(0.001)

    return Link(rd, wr)


# ----------------------------------------------------------------- relace
class Session:
    def __init__(self, root: Path):
        self.dir = root / time.strftime("%Y-%m-%d_%H%M%S")
        self.dir.mkdir(parents=True, exist_ok=True)
        self.n = 0
        self.ev = open(self.dir / "events.log", "a", buffering=1)
        print(f"relace: {self.dir}")

    def log(self, line: str, echo: bool = True) -> None:
        stamp = time.strftime("%H:%M:%S") + f".{int(time.time() * 1000) % 1000:03d}"
        self.ev.write(f"{stamp} {line}\n")
        if echo:
            print(f"{stamp} {line}")

    def save(self, hdr: Dict, data: bytes, label: str = "") -> Path:
        name = f"cap_{self.n:04d}.bin"
        (self.dir / name).write_bytes(data)
        meta = dict(hdr, file=name, host_time=time.time(), label=label)
        for k in ("sps", "clk_hz", "words", "bytes", "seq", "edges", "div"):
            if k in meta:
                meta[k] = int(meta[k])
        with open(self.dir / "meta.jsonl", "a") as f:
            f.write(json.dumps(meta) + "\n")
        self.n += 1
        self.log(f"CAP {name} edges={hdr.get('edges')} status={hdr.get('status_before')} "
                 f"trig={hdr.get('trig')} {label}")
        return self.dir / name


def cmd_query(link: Link, cmd: str, wait: float = 2.0) -> None:
    link.send(cmd)
    end = time.monotonic() + wait
    while time.monotonic() < end:
        line = link.readline(0.3)
        if line:
            print(line)


def do_capture(link: Link, ses: Session, cmd: str, label: str = "", timeout: float = 30.0) -> bool:
    link.send(cmd)
    try:
        hdr, data = link.read_capture(lambda l: ses.log(l), timeout=timeout)
    except ProtocolError as e:
        ses.log(f"CHYBA {e}")
        return False
    ses.save(hdr, data, label)
    return True


def run_session(link: Link, ses: Session, ms: int, every: float, hb_ms: int) -> None:
    link.send(f"mon 1 {hb_ms}")
    link.send("info")
    print("relace bezi. Napis znacku (napr. 'odemceno', 'mmi zap', 'hlasitost +') a Enter;"
          " 'c' + Enter = burst hned; 'q' + Enter = konec.")
    next_cap = time.monotonic() + 1.0
    try:
        while True:
            r, _, _ = select.select([sys.stdin], [], [], 0.05)
            if r:
                txt = sys.stdin.readline().strip()
                if txt == "q":
                    break
                if txt == "c":
                    do_capture(link, ses, f"cap {ms}", "rucne")
                elif txt:
                    ses.log(f"MARK {txt}")
                    do_capture(link, ses, f"cap {ms}", f"po znacce: {txt}")
            line = link.readline(0.05)
            while line is not None:
                if line:
                    ses.log(line, echo=not line.startswith("HB") or "light=1" in line)
                line = link.readline(0.0)
            if every > 0 and time.monotonic() >= next_cap:
                do_capture(link, ses, f"cap {ms}", "periodicky")
                next_cap = time.monotonic() + every
    except KeyboardInterrupt:
        pass
    finally:
        link.send("mon 0")
        print(f"konec, {ses.n} burstu v {ses.dir}\n  python3 {HERE / 'decode.py'} {ses.dir}")


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--port")
    ap.add_argument("--out", type=Path, default=DEFAULT_OUT)
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("info")
    c = sub.add_parser("cap")
    c.add_argument("--ms", type=int, default=0, help="0 = cely buffer (~11 ms pri 300 Msps)")
    c.add_argument("--count", type=int, default=1)
    c.add_argument("--interval", type=float, default=0.5)
    a_ = sub.add_parser("arm")
    a_.add_argument("--ms", type=int, default=0)
    a_.add_argument("--delay-us", type=int, default=0)
    a_.add_argument("--src", choices=["status", "act"], default="status")
    a_.add_argument("--timeout-ms", type=int, default=0, help="0 = cekat do zruseni (Ctrl+C)")
    s = sub.add_parser("session")
    s.add_argument("--ms", type=int, default=0)
    s.add_argument("--every", type=float, default=5.0, help="periodicky burst kazdych N s (0 = vypnuto)")
    s.add_argument("--hb-ms", type=int, default=1000)
    r = sub.add_parser("raw")
    r.add_argument("command")
    a = ap.parse_args(argv)

    link = open_serial(a.port or find_port())
    if a.cmd == "info":
        cmd_query(link, "info")
        return 0
    if a.cmd == "raw":
        cmd_query(link, a.command, 3.0)
        return 0
    ses = Session(a.out)
    if a.cmd == "cap":
        for i in range(a.count):
            do_capture(link, ses, f"cap {a.ms}")
            if i + 1 < a.count:
                time.sleep(a.interval)
    elif a.cmd == "arm":
        try:
            do_capture(link, ses, f"arm {a.ms} {a.delay_us} {a.src} {a.timeout_ms}", "arm",
                       timeout=(a.timeout_ms / 1000 + 30) if a.timeout_ms else 10 ** 6)
        except KeyboardInterrupt:
            link.send("x")
    elif a.cmd == "session":
        run_session(link, ses, a.ms, a.every, a.hb_ms)
    print(f"dekodovat: python3 {HERE / 'decode.py'} {ses.dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
