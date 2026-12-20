"""bt-car-agent (heredoc in pi/setup_bt_audio.sh) with a fake D-Bus."""
import os
import re
import sys
import types
import unittest

HERE = os.path.dirname(__file__)
sys.path.insert(0, os.path.join(HERE, ".."))
import bt_policy as bp  # noqa: E402

SETUP = os.path.join(HERE, "..", "..", "setup_bt_audio.sh")
A = "/org/bluez/hci0/dev_AA_AA_AA_AA_AA_01"
B = "/org/bluez/hci0/dev_BB_BB_BB_BB_BB_02"


def agent_source():
    with open(SETUP, encoding="utf-8") as f:
        src = f.read()
    m = re.search(r"write_file /usr/local/bin/bt-car-agent 0755 <<'PYEOF'\n(.*?)\nPYEOF\n",
                  src, re.S)
    return m.group(1)


class Bus:
    def __init__(self):
        self.objs = {}
        self.calls = []

    def get_object(self, name, path):
        return path


def fake_modules(bus):
    dbus = types.ModuleType("dbus")

    class DBusException(Exception):
        def get_dbus_name(self):
            return "fake"

    class Interface:
        def __init__(self, path, iface):
            self.path, self.iface = path, iface

        def Get(self, iface, key):
            return bus.objs.get(self.path, {}).get(iface, {}).get(key)

        def Set(self, iface, key, val):
            bus.objs.setdefault(self.path, {}).setdefault(iface, {})[key] = val

        def GetManagedObjects(self):
            return bus.objs

        def Connect(self, reply_handler=None, error_handler=None, timeout=None):
            bus.calls.append(("Connect", self.path))

        def Disconnect(self, reply_handler=None, error_handler=None, timeout=None):
            bus.calls.append(("Disconnect", self.path))

    dbus.DBusException = DBusException
    dbus.Interface = Interface
    dbus.Boolean = bool
    dbus.String = str
    dbus.UInt32 = int
    dbus.SystemBus = lambda: bus
    service = types.ModuleType("dbus.service")

    class Object:
        def __init__(self, *a, **k):
            pass
    service.Object = Object
    service.method = lambda *a, **k: (lambda f: f)
    mainloop = types.ModuleType("dbus.mainloop")
    glib = types.ModuleType("dbus.mainloop.glib")
    glib.DBusGMainLoop = lambda **k: None
    dbus.service, dbus.mainloop = service, mainloop
    mainloop.glib = glib
    gi = types.ModuleType("gi")
    repo = types.ModuleType("gi.repository")

    class GLib:
        timeouts = []

        @staticmethod
        def timeout_add(ms, fn):
            GLib.timeouts.append(fn)

        @staticmethod
        def timeout_add_seconds(s, fn):
            GLib.timeouts.append(fn)
    repo.GLib = GLib
    gi.repository = repo
    return {"dbus": dbus, "dbus.service": service, "dbus.mainloop": mainloop,
            "dbus.mainloop.glib": glib, "gi": gi, "gi.repository": repo}


class TestAgent(unittest.TestCase):
    def setUp(self):
        self.bus = Bus()
        self.saved = {k: sys.modules.get(k) for k in fake_modules(self.bus)}
        sys.modules.update(fake_modules(self.bus))
        self.ns = {"__name__": "bt_car_agent"}
        exec(compile(agent_source(), "bt-car-agent", "exec"), self.ns)
        self.ns["bus"] = self.bus
        self.ns["log"] = lambda m: None
        self.clock = [100.0]
        self.ns["policy"].clock = lambda: self.clock[0]
        self.prio = bp.normalize_mac("AA:AA:AA:AA:AA:01")
        self.ns["prio_reader"].get = lambda: self.prio
        self.ns["time"].monotonic = lambda: self.clock[0]

    def tearDown(self):
        for k, v in self.saved.items():
            if v is None:
                sys.modules.pop(k, None)
            else:
                sys.modules[k] = v
        import time
        self.ns["time"].monotonic = time.monotonic

    def world(self, connected=(), audio=()):
        o = {"/org/bluez/hci0": {bp.ADP_IF: {"Powered": True, "Discoverable": True,
                                             "UUIDs": [bp.A2DP_SINK_UUID]}}}
        for d in (A, B):
            o[d] = {bp.DEV_IF: {"Paired": True, "Trusted": True, "Connected": d in connected}}
        for i, d in enumerate(audio):
            o["%s/sep1/fd%d" % (d, i)] = {bp.TRANSPORT_IF: {
                "Device": d, "State": "idle", "UUID": bp.A2DP_SINK_UUID}}
        self.bus.objs = o

    def test_uses_policy(self):
        self.assertIsNotNone(self.ns["bt_policy"])

    def test_boot_pages_priority_phone_first(self):
        self.world()
        self.ns["reconnect_tick"]()
        self.assertEqual(self.bus.calls, [("Connect", A)])

    def test_priority_phone_kicks_the_other(self):
        self.world(connected=(B,), audio=(B,))
        self.ns["enforce_one_source"]()
        self.clock[0] += 5
        self.world(connected=(A, B), audio=(A, B))
        self.ns["on_ifaces_added"](A + "/sep1/fd9", {"org.bluez.MediaTransport1": {}})
        self.ns["enforce_one_source"]()
        self.assertEqual(self.bus.calls, [("Disconnect", B)])

    def test_manual_disconnect_of_priority_lets_others_in(self):
        self.world()
        self.ns["on_props_changed"](bp.DEV_IF, {"Connected": True}, [], path=A)
        self.ns["on_props_changed"](bp.DEV_IF, {"Connected": False}, [], path=A)
        self.ns["reconnect_tick"]()
        self.assertEqual(self.bus.calls, [("Connect", B)])

    def kick_b(self):
        self.world(connected=(A,), audio=(A,))
        self.ns["on_props_changed"](bp.DEV_IF, {"Connected": True}, [], path=A)
        self.world(connected=(A, B), audio=(A, B))
        self.ns["enforce_one_source"]()
        self.assertEqual(self.bus.calls, [("Disconnect", B)])
        self.world(connected=(A,), audio=(A,))
        self.ns["on_props_changed"](bp.DEV_IF, {"Connected": False}, [], path=B)
        self.bus.calls.clear()

    def test_kicked_phone_reconnecting_is_dropped_at_once(self):
        self.kick_b()
        for _ in range(3):
            self.world(connected=(A, B), audio=(A,))
            self.ns["on_props_changed"](bp.DEV_IF, {"Connected": True}, [], path=B)
            self.world(connected=(A,), audio=(A,))
            self.ns["on_props_changed"](bp.DEV_IF, {"Connected": False}, [], path=B)
        self.assertEqual(self.bus.calls, [("Disconnect", B)] * 3)

    def test_kicked_phone_service_rejected_and_not_trusted_off(self):
        self.kick_b()
        agent = self.ns["Agent"]()
        with self.assertRaises(self.ns["Rejected"]):
            agent.AuthorizeService(B, bp.A2DP_SINK_UUID)
        agent.AuthorizeService(A, bp.A2DP_SINK_UUID)        # priority: fine
        # pairing state untouched
        self.assertTrue(self.bus.objs[B][bp.DEV_IF]["Trusted"])
        self.assertNotIn("Blocked", self.bus.objs[B][bp.DEV_IF])

    def test_guard_released_when_priority_leaves(self):
        self.kick_b()
        self.world(connected=(), audio=())
        self.ns["on_props_changed"](bp.DEV_IF, {"Connected": False}, [], path=A)
        self.world(connected=(B,), audio=())
        self.ns["on_props_changed"](bp.DEV_IF, {"Connected": True}, [], path=B)
        self.ns["Agent"]().AuthorizeService(B, bp.A2DP_SINK_UUID)
        self.assertEqual(self.bus.calls, [])


if __name__ == "__main__":
    unittest.main()
