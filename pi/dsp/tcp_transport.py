"""zvukar test transport: the BLE protocol over TCP on 127.0.0.1 only.

Same core and framing as BLE (see PROTOKOL.md): every BLE packet is sent as
2 bytes big-endian length + packet bytes. Server side MTU is fixed at 185
(payload 181 B per packet); the client may send packets up to 182 B.
Every client gets its own responses; events go to all clients (and BLE).
Use from the Mac: ssh -L 7878:127.0.0.1:7878 audi-dsp
"""
import socket
import struct
import threading

from ble_gatt import Link

HOST = "127.0.0.1"
PORT = 7878
MTU = 185
MAX_IN = 182


def _recv_exact(sock, n):
    buf = b""
    while len(buf) < n:
        part = sock.recv(n - len(buf))
        if not part:
            return None
        buf += part
    return buf


def serve_client(api, conn, log=print):
    wlock = threading.Lock()

    def notify(packets):
        data = b"".join(struct.pack(">H", len(p)) + p for p in packets)
        with wlock:                     # one message = one atomic write
            try:
                conn.sendall(data)
            except OSError:
                pass

    link = Link(api, notify, log=log)
    link.set_mtu(MTU)
    link.subscribed = True
    worker = threading.Thread(target=link.worker, daemon=True)
    worker.start()
    try:
        while True:
            hdr = _recv_exact(conn, 2)
            if hdr is None:
                break
            (n,) = struct.unpack(">H", hdr)
            if n == 0 or n > MAX_IN:
                break
            pkt = _recv_exact(conn, n)
            if pkt is None:
                break
            link.feed("tcp", pkt)
    except OSError:
        pass
    finally:
        link.subscribed = False
        link.close()
        try:
            conn.close()
        except OSError:
            pass


def run_tcp(api, host=HOST, port=PORT, log=print, ready=None):
    srv = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    srv.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
    srv.bind((host, port))
    srv.listen(4)
    if ready is not None:
        ready.append(srv.getsockname()[1])
    log("tcp test transport on %s:%d" % srv.getsockname()[:2])
    while True:
        conn, _ = srv.accept()
        conn.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        threading.Thread(target=serve_client, args=(api, conn, log), daemon=True).start()


class TcpClient:
    """Small client (selftest, tests)."""

    def __init__(self, host=HOST, port=PORT, timeout=10):
        import audidsp_proto as proto
        self.proto = proto
        self.sock = socket.create_connection((host, port), timeout=timeout)
        self.r = proto.Reassembler()
        self.next_id = 1
        self.events = []

    def _read_msg(self):
        while True:
            (n,) = struct.unpack(">H", _recv_exact(self.sock, 2))
            m = self.r.feed(_recv_exact(self.sock, n))
            if m is not None:
                return m

    def call(self, cmd, **kw):
        mid = self.next_id
        self.next_id += 1
        msg = {"id": mid, "cmd": cmd}
        msg.update(kw)
        for p in self.proto.chunk(self.proto.encode_message(msg), MTU):
            self.sock.sendall(struct.pack(">H", len(p)) + p)
        while True:
            m = self._read_msg()
            if m.get("id") == mid and "ok" in m:
                return m
            self.events.append(m)

    def close(self):
        self.sock.close()
