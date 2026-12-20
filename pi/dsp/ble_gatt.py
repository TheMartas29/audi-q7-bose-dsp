"""zvukar BLE GATT server (BlueZ D-Bus, dbus-python + GLib, no pip).

Service / characteristics / framing: see PROTOKOL.md and audidsp_proto.py.

Security: both characteristics need an encrypted link (encrypt-write,
encrypt-read), so iOS pairs (Just Works, the bt-car-agent accepts it) before
the first write. On top of that only bonded devices on the allowlist may write:
the first bonded device that writes is stored (trust on first use), others get
NotAuthorized. Reset: `zvukar --reset-ble-allow`.
Why not a fixed MAC whitelist: iOS uses random resolvable LE addresses; the
identity address is only known after bonding, so TOFU on the bonded identity
is the reliable equivalent.

Radio: advertising (interval 500-1000 ms) only while no client is subscribed
to `state`; while the app is connected nothing is advertised.
"""
import json
import queue
import threading

import audidsp_proto as proto

ADV_MIN_MS = 500
ADV_MAX_MS = 1000


class Link:
    """Transport-independent part: packets in -> api -> packets out (tested)."""

    def __init__(self, api, notify, log=print):
        self.api = api
        self.notify = notify          # fn(list_of_packets), called in any thread
        self.log = log
        self.mtu = 23
        self.mtus = {}                 # device -> ATT MTU it reported
        self.rx = {}
        self.subscribed = False
        self.jobs = queue.Queue()
        api.add_listener(self.event)

    def set_mtu(self, mtu, device=None):
        """Notifications go to every subscribed central at once (BlueZ fans the
        PropertiesChanged out), so packets must fit the SMALLEST MTU seen, not
        the last writer's: an iPhone (185) and a Mac (515) connected together
        would otherwise get truncated packets on the iPhone."""
        if isinstance(mtu, int) and 23 <= mtu <= 517:
            self.mtus[device] = mtu
            self.mtu = min(self.mtus.values())

    def forget_mtus(self):
        self.mtus.clear()
        self.mtu = 23

    def feed(self, device, packet):
        """Returns decoded message (or None); errors are answered directly."""
        r = self.rx.setdefault(device, proto.Reassembler())
        try:
            msg = r.feed(bytes(packet))
        except (ValueError, UnicodeDecodeError):
            self.send({"id": None, "ok": False, "error": "bad json"})
            return None
        if msg is not None:
            self.jobs.put(msg)
        return msg

    def process_one(self, timeout=None):
        try:
            msg = self.jobs.get(timeout=timeout)
        except queue.Empty:
            return False
        if msg is None:
            return None
        try:
            self.send(self.api.handle(msg, origin=self))
        except Exception as e:          # the worker thread must never die
            self.log("link: %r" % e)
            try:
                self.send({"id": msg.get("id") if isinstance(msg, dict) else None,
                           "ok": False, "error": "internal error"})
            except Exception:
                pass
        return True

    def worker(self):
        while self.process_one() is not None:
            pass

    def send(self, obj):
        if not self.subscribed:
            return
        self.notify(proto.chunk(proto.encode_message(obj), self.mtu))

    def event(self, msg):
        self.send(msg)

    def skip_own_echo(self):
        """changed events caused by our own command are not sent back, unless
        more than one central shares this link (BLE fans notifications out)."""
        return len(self.mtus) <= 1

    def close(self):
        try:
            self.api.listeners.remove(self.event)
        except ValueError:
            pass
        self.jobs.put(None)

    def read_value(self):
        return proto.encode_message({"v": 1, "seq": self.api.state()["seq"]})


# ---------------------------------------------------------------- BlueZ ---
def run_server(api, log=print, stop_event=None):
    import dbus
    import dbus.exceptions
    import dbus.mainloop.glib
    import dbus.service
    from gi.repository import GLib

    BLUEZ = "org.bluez"
    OM = "org.freedesktop.DBus.ObjectManager"
    PROPS = "org.freedesktop.DBus.Properties"
    SVC_IF = "org.bluez.GattService1"
    CHR_IF = "org.bluez.GattCharacteristic1"
    ADV_IF = "org.bluez.LEAdvertisement1"
    BASE = "/org/zvukar"

    class NotAuthorized(dbus.exceptions.DBusException):
        _dbus_error_name = "org.bluez.Error.NotAuthorized"

    class Failed(dbus.exceptions.DBusException):
        _dbus_error_name = "org.bluez.Error.Failed"

    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()

    def find_adapter():
        om = dbus.Interface(bus.get_object(BLUEZ, "/"), OM)
        for path, ifs in om.GetManagedObjects().items():
            if "org.bluez.GattManager1" in ifs and "org.bluez.LEAdvertisingManager1" in ifs:
                return path
        return None

    class Obj(dbus.service.Object):
        IFACE = None

        def props(self):
            return {}

        @dbus.service.method(PROPS, in_signature="s", out_signature="a{sv}")
        def GetAll(self, iface):
            if iface != self.IFACE:
                raise Failed("bad interface")
            return self.props()

    class Service(Obj):
        IFACE = SVC_IF

        def __init__(self):
            self.path = BASE + "/service0"
            self.chars = []
            super().__init__(bus, self.path)

        def props(self):
            return {"UUID": proto.SERVICE_UUID.lower(), "Primary": dbus.Boolean(True)}

    class Char(Obj):
        IFACE = CHR_IF

        def __init__(self, svc, idx, uuid, flags):
            self.path = svc.path + "/char%d" % idx
            self.svc = svc
            self.uuid = uuid
            self.flags = flags
            super().__init__(bus, self.path)

        def props(self):
            return {"Service": dbus.ObjectPath(self.svc.path), "UUID": self.uuid.lower(),
                    "Flags": dbus.Array(self.flags, signature="s")}

        @dbus.service.signal(PROPS, signature="sa{sv}as")
        def PropertiesChanged(self, iface, changed, invalidated):
            pass

    state = {"adv": False, "allowed_paths": set()}
    link = None

    def device_ok(dev_path):
        if dev_path in state["allowed_paths"]:
            return True
        try:
            p = dbus.Interface(bus.get_object(BLUEZ, dev_path), PROPS)
            d = p.GetAll("org.bluez.Device1")
        except dbus.exceptions.DBusException:
            return False
        if not (bool(d.get("Paired", False)) or bool(d.get("Bonded", False))):
            return False
        if api.ble_allowed(str(d.get("Address", ""))):
            state["allowed_paths"].add(dev_path)
            return True
        log("ble: write from %s refused (not on allowlist)" % d.get("Address"))
        return False

    class CommandChar(Char):
        @dbus.service.method(CHR_IF, in_signature="aya{sv}")
        def WriteValue(self, value, options):
            dev = str(options.get("device", ""))
            if not device_ok(dev):
                raise NotAuthorized("not allowed")
            if "mtu" in options:
                link.set_mtu(int(options["mtu"]), dev)
            link.feed(dev, bytes(value))

    class StateChar(Char):
        @dbus.service.method(CHR_IF, in_signature="a{sv}", out_signature="ay")
        def ReadValue(self, options):
            if "mtu" in options:
                link.set_mtu(int(options["mtu"]), str(options.get("device", "")))
            off = int(options.get("offset", 0))
            return dbus.Array(link.read_value()[off:], signature="y")

        @dbus.service.method(CHR_IF)
        def StartNotify(self):
            link.subscribed = True
            log("ble: client subscribed")
            set_adv(False)

        @dbus.service.method(CHR_IF)
        def StopNotify(self):
            link.subscribed = False
            link.forget_mtus()
            log("ble: client unsubscribed")
            set_adv(True)

        def notify_packets(self, packets):
            for p in packets:
                self.PropertiesChanged(CHR_IF, {"Value": dbus.Array(p, signature="y")}, [])
            return False

    class App(dbus.service.Object):
        def __init__(self, svc):
            self.svc = svc
            super().__init__(bus, BASE)

        @dbus.service.method(OM, out_signature="a{oa{sa{sv}}}")
        def GetManagedObjects(self):
            out = {dbus.ObjectPath(self.svc.path): {SVC_IF: self.svc.props()}}
            for c in self.svc.chars:
                out[dbus.ObjectPath(c.path)] = {CHR_IF: c.props()}
            return out

    class Adv(Obj):
        IFACE = ADV_IF

        def __init__(self, with_interval=True):
            self.path = BASE + "/adv0"
            self.with_interval = with_interval
            super().__init__(bus, self.path)

        def props(self):
            p = {"Type": "peripheral",
                 "ServiceUUIDs": dbus.Array([proto.SERVICE_UUID.lower()], signature="s"),
                 "LocalName": proto.LOCAL_NAME}
            if self.with_interval:
                p["MinInterval"] = dbus.UInt32(ADV_MIN_MS)
                p["MaxInterval"] = dbus.UInt32(ADV_MAX_MS)
            return p

        @dbus.service.method(ADV_IF)
        def Release(self):
            state["adv"] = False

    adapter = find_adapter()
    if not adapter:
        raise RuntimeError("no BLE capable adapter (ControllerMode = bredr?)")
    svc = Service()
    cmd = CommandChar(svc, 0, proto.COMMAND_UUID, ["encrypt-write", "write-without-response"])
    st = StateChar(svc, 1, proto.STATE_UUID, ["encrypt-read", "notify"])
    svc.chars = [cmd, st]
    app = App(svc)
    adv = Adv()

    link = Link(api, lambda pk: GLib.idle_add(st.notify_packets, pk), log=log)
    threading.Thread(target=link.worker, daemon=True, name="ble-worker").start()

    gatt_mgr = dbus.Interface(bus.get_object(BLUEZ, adapter), "org.bluez.GattManager1")
    adv_mgr = dbus.Interface(bus.get_object(BLUEZ, adapter), "org.bluez.LEAdvertisingManager1")

    def set_adv(on):
        if on and not state["adv"]:
            def ok():
                state["adv"] = True
                log("ble: advertising")

            def err(e):
                log("ble: advertising failed: %s" % e)
                if adv.with_interval:
                    adv.with_interval = False      # older BlueZ: no interval props
                    GLib.timeout_add_seconds(1, lambda: set_adv(True) and False)
            adv_mgr.RegisterAdvertisement(dbus.ObjectPath(adv.path), {},
                                          reply_handler=ok, error_handler=err)
        elif not on and state["adv"]:
            try:
                adv_mgr.UnregisterAdvertisement(dbus.ObjectPath(adv.path))
            except dbus.exceptions.DBusException:
                pass
            state["adv"] = False

    loop = GLib.MainLoop()

    def gatt_ok():
        log("ble: gatt registered on %s" % adapter)
        set_adv(True)

    def gatt_err(e):
        log("ble: gatt register failed: %s" % e)
        loop.quit()

    gatt_mgr.RegisterApplication(dbus.ObjectPath(app.__dbus_object_path__), {},
                                 reply_handler=gatt_ok, error_handler=gatt_err)

    # BlueZ restart -> re-register
    def owner_changed(new_owner):
        if new_owner == "":
            log("ble: bluetoothd gone")
            loop.quit()
    bus.watch_name_owner(BLUEZ, owner_changed)

    if stop_event is not None:
        def check_stop():
            if stop_event.is_set():
                loop.quit()
                return False
            return True
        GLib.timeout_add(500, check_stop)

    loop.run()
    link.close()
    for o in (cmd, st, svc, app, adv):
        try:
            o.remove_from_connection()
        except Exception:
            pass
    return json.dumps({"stopped": True})
