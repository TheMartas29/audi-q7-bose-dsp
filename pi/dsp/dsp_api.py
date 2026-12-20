"""zvukar DSP API: transport independent command handler.

`DspApi.handle(msg)` takes one decoded JSON command (PROTOKOL.md) and returns
the response dict. State changes are broadcast to every registered listener
(BLE notify, tests) as {"event": "changed", ...} messages.

The audio side is behind a backend object (PipeWireBackend on the Pi,
FakeBackend in tests) with: apply(chain, params), rebuild(conf_text),
small_present(), start_noise(), stop_noise().
"""
import copy
import json
import os
import subprocess
import threading
import time

import dsp_core as core

SAVE_DEBOUNCE_S = 2.0


# ------------------------------------------------------------ persistence ---
class Persist:
    """config.json on a read-only FAT /boot/firmware (overlayroot).

    With `helper` set (on the Pi), saving runs `sudo -n <helper> <path>` with
    the JSON on stdin: the root helper remounts rw, writes tmp + fsync, keeps
    the previous file as .bak, renames, syncs and remounts ro. A torn write
    leaves either the old file or .bak. Without helper (tests) it writes
    directly the same way.
    """

    def __init__(self, path, helper=None, log=print):
        self.path = path
        self.helper = helper
        self.log = log

    def load(self):
        for p in (self.path, self.path + ".bak"):
            try:
                with open(p, encoding="utf-8") as f:
                    return json.load(f)
            except (OSError, ValueError):
                continue
        return None

    def save(self, doc):
        data = json.dumps(doc, ensure_ascii=False, indent=1, sort_keys=True).encode("utf-8")
        if self.helper:
            r = subprocess.run(["sudo", "-n", self.helper, self.path], input=data,
                               capture_output=True, timeout=20)
            if r.returncode != 0:
                raise OSError("save helper failed (%d): %s" % (
                    r.returncode, r.stderr.decode("utf-8", "replace").strip()))
            return
        write_atomic(self.path, data)


def write_atomic(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = path + ".new"
    with open(tmp, "wb") as f:
        f.write(data)
        f.flush()
        os.fsync(f.fileno())
    if os.path.exists(path):
        with open(path, "rb") as src, open(path + ".bak", "wb") as dst:
            dst.write(src.read())
            dst.flush()
            os.fsync(dst.fileno())
    os.replace(tmp, path)
    os.sync()


# ---------------------------------------------------------- fake backend ---
class FakeBackend:
    def __init__(self, small=True):
        self.small = small
        self.applied = {"main": {}, "sub": {}}
        self.calls = []
        self.confs = []
        self.noise = False
        self.music_muted = False
        self.paused = 0

    def music_mute(self, on):
        self.music_muted = on

    def pause_player(self):
        self.paused += 1

    def apply(self, chain, params):
        self.calls.append((chain, dict(params)))
        self.applied[chain].update(params)

    def rebuild(self, conf):
        self.confs.append(conf)

    def small_present(self):
        return self.small

    def start_noise(self):
        self.noise = True

    def stop_noise(self):
        self.noise = False


EVENT_BATCH_S = 0.05
PUSH_MIN_INTERVAL_S = 1.0 / 30


def coalesce_events(items):
    """[(origin, event)] -> same, with repeated changed on one path reduced to
    the last value and everything before a full state (path "") dropped."""
    out = {}
    n = 0
    for origin, msg in items:
        if msg.get("event") == "changed":
            path = msg.get("path")
            if path == "":
                out = {k: v for k, v in out.items() if k[0] != "changed"}
            key = ("changed", path)
            out.pop(key, None)                  # keep order of the last change
        else:
            n += 1
            key = ("other", n)
        out[key] = (origin, msg)
    return list(out.values())


# -------------------------------------------------------------------- api ---
class DspApi:
    def __init__(self, backend, persist=None, autosave=True, test_auto_stop=None,
                 log=print, startup_volume_cap=None, profiles=None,
                 event_batch_s=EVENT_BATCH_S, push_async=False):
        self.backend = backend
        self.builtin = core.load_profiles(profiles or {}, log=log)
        self._builtin_ids = {b["id"]: b for b in self.builtin}
        self.distances = core.profile_distances(profiles or {})
        self.log = log
        self.persist = persist
        self.autosave = autosave
        self.test_auto_stop = (core.TEST_AUTO_STOP_S if test_auto_stop is None
                               else test_auto_stop)
        self.lock = threading.RLock()
        self.listeners = []
        self.seq = 0
        self.test = None
        self._test_timer = None
        self._save_timer = None
        self._applied = {"main": {}, "sub": {}}
        # events: None = deliver at once (tests); else batch window in seconds
        self.event_batch_s = event_batch_s
        self._origin = None
        self._evq = []
        self._ev_cv = threading.Condition()
        self._ev_thread = None
        # push_async: set answers ok at once, a thread computes the coefficients
        # (about 7 ms on the Pi Zero 2) and hands them to the backend, max 30/s
        self.push_async = push_async
        self._gen = 0
        self._push_cv = threading.Condition(self.lock)
        self._push_dirty = False
        self._push_thread = None
        self._last_pushed_gen = 0
        loaded = persist.load() if persist else None
        self.store = core.sanitize_store(loaded, self._builtin_ids)
        if startup_volume_cap is not None and \
                self.store["global"]["volume_db"] > startup_volume_cap:
            self.store["global"]["volume_db"] = float(startup_volume_cap)
        self._small = backend.small_present()

    # ---- wiring
    def add_listener(self, fn):
        self.listeners.append(fn)

    def emit(self, msg):
        """Event not caused by a command (status, timers): goes to everybody."""
        self._queue_event(None, msg)

    def _emit(self, msg):
        """Event caused by the command being handled. Only the changed for the
        exact path a client `set` is not echoed back to that client (it got ok);
        side effects (active_preset, preamp_db, full state ...) go to everybody."""
        origin = None
        if self._origin is not None and msg.get("event") == "changed" and \
                msg.get("path") == self._origin[1]:
            origin = self._origin[0]
        self._queue_event(origin, msg)

    def _queue_event(self, origin, msg):
        if not self.event_batch_s:
            self._deliver([(origin, msg)])
            return
        with self._ev_cv:
            self._evq.append((origin, msg, time.monotonic()))
            if self._ev_thread is None or not self._ev_thread.is_alive():
                self._ev_thread = threading.Thread(target=self._event_loop, daemon=True,
                                                   name="events")
                self._ev_thread.start()
            self._ev_cv.notify()

    def _event_loop(self):
        """At most one burst of notifications per batch window; a slider that
        sends 60 sets/s produces one changed per path per window."""
        while True:
            with self._ev_cv:
                while not self._evq:
                    self._ev_cv.wait()
                wait = self._evq[0][2] + self.event_batch_s - time.monotonic()
            if wait > 0:
                time.sleep(wait)
            with self._ev_cv:
                batch, self._evq = self._evq, []
            try:
                self._deliver(coalesce_events([(o, m) for o, m, _ in batch]))
            except Exception as e:      # never let the event thread die
                self.log("events: %r" % e)

    def _deliver(self, items):
        for fn in list(self.listeners):
            owner = getattr(fn, "__self__", None)
            for origin, msg in items:
                if origin is not None and owner is origin and \
                        getattr(origin, "skip_own_echo", lambda: False)():
                    continue
                try:
                    fn(msg)
                except Exception:       # a broken transport must not stop the DSP
                    pass

    def state(self):
        with self.lock:
            return core.public_state(self.store, self.seq, self.builtin, self.distances)

    # ---- audio side
    def _sub_enabled(self):
        """The small card is only used when present AND sub_center.available."""
        return bool(self.store["channels"][core.CH_IDS.index("sub_center")]["available"]) \
            and self.backend.small_present()

    def start(self):
        """Generate the chain config and (re)start it with current values."""
        with self.lock:
            self._small = self._sub_enabled()
            self.backend.rebuild(core.generate_conf(self.store, self._small, self.test))
            ctl = core.control_values(self.store, self.test)
            self._applied = {k: dict(v) for k, v in ctl.items()}
            self._gen += 1                       # a running push snapshot is stale now
            self._last_pushed_gen = self._gen

    def reapply_all(self):
        """Chain process restarted outside our control: push every value."""
        with self.lock:
            ctl = core.control_values(self.store, self.test)
            for chain in ("main", "sub"):
                if chain == "sub" and not self._small:
                    continue
                self.backend.apply(chain, ctl[chain])
            self._applied = {k: dict(v) for k, v in ctl.items()}
            self._gen += 1
            self._last_pushed_gen = self._gen

    def check_hardware(self):
        """Called periodically; rebuild when the small card appears/disappears."""
        small = self._sub_enabled()
        if small != self._small:
            self.start()
            return True
        return False

    def _push(self):
        self._gen += 1
        if self.push_async:
            self._push_dirty = True
            if self._push_thread is None or not self._push_thread.is_alive():
                self._push_thread = threading.Thread(target=self._push_loop, daemon=True,
                                                     name="push")
                self._push_thread.start()
            self._push_cv.notify()
            return
        self._push_now(core.control_values(self.store, self.test))

    def _push_loop(self):
        last = 0.0
        while True:
            gap = last + PUSH_MIN_INTERVAL_S - time.monotonic()
            if gap > 0:
                time.sleep(gap)
            with self.lock:
                while not self._push_dirty:
                    self._push_cv.wait()
                self._push_dirty = False
                gen = self._gen
                snap = {"global": copy.deepcopy(self.store["global"]),
                        "channels": copy.deepcopy(self.store["channels"])}
                test = copy.deepcopy(self.test)
            last = time.monotonic()
            try:
                ctl = core.control_values(snap, test)     # outside the lock
                with self.lock:
                    if gen == self._gen:
                        self._push_now(ctl)
                    else:                                  # newer values: go again
                        self._push_dirty = True
            except Exception as e:      # never let the push thread die
                self.log("push: %r" % e)

    def wait_pushed(self, timeout=2.0):
        """Tests: wait until the push thread has handed everything over."""
        end = time.monotonic() + timeout
        while time.monotonic() < end:
            with self.lock:
                if not self._push_dirty and (self._push_thread is None or
                                             self._last_pushed_gen == self._gen):
                    return True
            time.sleep(0.005)
        return False

    def _push_now(self, ctl):
        self._last_pushed_gen = self._gen
        for chain in ("main", "sub"):
            if chain == "sub" and not self._small:
                continue
            diff = core.params_for_chain(ctl[chain], self._applied[chain])
            if diff:
                self.backend.apply(chain, diff)
                self._applied[chain].update(diff)

    def _changed(self, events, save=True):
        self.seq += 1
        self._push()
        for e in events:
            self._emit(e)
        if save:
            self._schedule_save()

    def _schedule_save(self):
        if not self.persist or not self.autosave:
            return
        if self._save_timer:
            self._save_timer.cancel()
        self._save_timer = threading.Timer(SAVE_DEBOUNCE_S, self.save_now)
        self._save_timer.daemon = True
        self._save_timer.start()

    def save_now(self):
        if not self.persist:
            return
        with self.lock:
            doc = copy.deepcopy(self.store)
        try:
            self.persist.save(doc)
        except (OSError, subprocess.SubprocessError) as e:
            self.log("config save FAILED: %s" % e)

    # ---- commands
    def handle(self, msg, origin=None):
        mid = msg.get("id") if isinstance(msg, dict) else None
        if not isinstance(msg, dict) or not isinstance(mid, int) or isinstance(mid, bool):
            return {"id": mid if isinstance(mid, int) else None, "ok": False,
                    "error": "id must be int"}
        cmd = msg.get("cmd")
        fn = getattr(self, "_cmd_" + cmd, None) if isinstance(cmd, str) else None
        if fn is None:
            return {"id": mid, "ok": False, "error": "unknown cmd"}
        try:
            with self.lock:
                self._origin = (origin, msg.get("path")) \
                    if origin is not None and cmd == "set" else None
                try:
                    extra = fn(msg) or {}
                finally:
                    self._origin = None
        except core.DspError as e:
            return {"id": mid, "ok": False, "error": str(e)}
        except Exception as e:          # never kill a transport worker
            self.log("cmd %s failed: %r" % (cmd, e))
            return {"id": mid, "ok": False, "error": "internal error: %s" % e}
        resp = {"id": mid, "ok": True}
        resp.update(extra)
        return resp

    def _cmd_get_state(self, msg):
        return {"state": core.public_state(self.store, self.seq, self.builtin, self.distances)}

    def _cmd_set(self, msg):
        if "value" not in msg:
            raise core.DspError("value missing")
        path = msg.get("path")
        if isinstance(path, str) and path.endswith(".output") and path.startswith("channels."):
            before = dict(self.store["mapping"])
            core.apply_set(self.store, path, msg["value"])
            if self.store["mapping"] != before:
                self.start()                     # structural: new chain config
                self._changed_full()
            return None
        if isinstance(path, str) and path.startswith(("options.", "bt.")):
            sect = path.split(".")[0]
            before = dict(self.store[sect])
            val = core.apply_set(self.store, path, msg["value"])
            if self.store[sect] != before:      # not sound: no push, preset stays
                self.seq += 1
                self._emit({"event": "changed", "path": path, "value": val})
                self._schedule_save()
            return None
        part = self._part(path)          # copy only what this path can touch (fast)
        before = copy.deepcopy(part)
        before_pre = core.preamp_db(self.store["global"])
        val = core.apply_set(self.store, path, msg["value"])
        changed = self._part(path) != before
        if path == "channels.sub_center.available" and changed:
            self.start()                         # add/remove the small card chain
            self._changed([{"event": "changed", "path": path, "value": val}])
            return None
        if not changed:
            return None
        events = [{"event": "changed", "path": path, "value": val}]
        pre = core.preamp_db(self.store["global"])
        if pre != before_pre:
            events.append({"event": "changed", "path": "preamp_db", "value": round(pre, 2)})
        if self.store["active_preset"] is not None and not path.startswith(
                ("global.volume_db", "global.mute")):
            self.store["active_preset"] = None
            events.append({"event": "changed", "path": "active_preset", "value": None})
        self._changed(events)
        return None

    def _part(self, path):
        """The part of the store a set on `path` can change."""
        bits = path.split(".") if isinstance(path, str) else []
        if len(bits) >= 2 and bits[0] == "channels" and bits[1] in core.CH_IDS:
            return self.store["channels"][core.CH_IDS.index(bits[1])]
        if bits and bits[0] == "global":
            return self.store["global"]
        return {"global": self.store["global"], "channels": self.store["channels"]}

    def _cmd_preset_save(self, msg):
        name = core.check_preset_name(msg.get("name"))
        if name in self._builtin_ids:
            raise core.DspError("built-in preset is read only")
        if name not in self.store["presets"] and len(self.store["presets"]) >= 20:
            raise core.DspError("too many presets")
        self.store["presets"][name] = core.preset_from_state(self.store)
        self.store["active_preset"] = name
        self._changed([
            {"event": "changed", "path": "presets", "value": sorted(self.store["presets"])},
            {"event": "changed", "path": "active_preset", "value": name}])

    def _cmd_preset_load(self, msg):
        name = core.check_preset_name(msg.get("name"))
        keep = {c["id"]: (c["mute"], c["available"]) for c in self.store["channels"]}
        if name in self._builtin_ids:
            for path, v in self._builtin_ids[name]["sets"]:
                core.apply_set(self.store, path, copy.deepcopy(v))
        else:
            p = self.store["presets"].get(name)
            if p is None:
                raise core.DspError("unknown preset")
            for k, v in p["global"].items():
                self.store["global"][k] = copy.deepcopy(v)
            self.store["channels"] = copy.deepcopy(p["channels"])
        for c in self.store["channels"]:      # loading never changes mute/available
            c["mute"], c["available"] = keep[c["id"]]
        self.store["active_preset"] = name
        self._bulk()

    def _cmd_preset_delete(self, msg):
        name = core.check_preset_name(msg.get("name"))
        if name in self._builtin_ids:
            raise core.DspError("built-in preset is read only")
        if name not in self.store["presets"]:
            raise core.DspError("unknown preset")
        del self.store["presets"][name]
        events = [{"event": "changed", "path": "presets",
                   "value": sorted(self.store["presets"])}]
        if self.store["active_preset"] == name:
            self.store["active_preset"] = None
            events.append({"event": "changed", "path": "active_preset", "value": None})
        self._changed(events)

    def _cmd_reset_mapping(self, msg):
        if self.store["mapping"] != core.default_mapping():
            self.store["mapping"] = core.default_mapping()
            self.start()
            self._changed_full()

    def _cmd_reset_defaults(self, msg):
        snd = core.default_sound()
        avail = {c["id"]: c["available"] for c in self.store["channels"]}
        self.store["global"] = snd["global"]
        self.store["channels"] = snd["channels"]
        for c in self.store["channels"]:      # hardware availability stays
            c["available"] = avail[c["id"]]
        self.store["active_preset"] = None
        self._bulk()

    def _bulk(self):
        self._push()
        self._changed_full()

    def _changed_full(self):
        self.seq += 1
        self._emit({"event": "changed", "path": "",
                    "value": core.public_state(self.store, self.seq, self.builtin, self.distances)})
        self._schedule_save()

    def _cmd_test_tone(self, msg):
        if "channel" not in msg:
            raise core.DspError("channel missing (null = stop)")
        ch = msg.get("channel")
        if ch is None:
            self._stop_test()
            return None
        if ch not in core.CH_IDS:
            raise core.DspError("unknown channel")
        if ch == "sub_center" and not self._small:
            raise core.DspError("small card not connected or sub_center not available")
        kind = msg.get("kind", "pink")
        if kind not in ("pink", "sine"):
            raise core.DspError("kind must be pink or sine")
        freq = msg.get("freq", 1000)
        if kind == "sine":
            freq = core._num(freq, (20.0, 20000.0))
        else:
            freq = 1000.0
        fresh = self.test is None
        self.test = {"channel": ch, "kind": kind, "freq": float(freq)}
        if fresh:
            # the tone replaces the music: pause the phone (AVRCP) and mute
            # every other stream into audi_dsp until the test stops
            self.backend.pause_player()
            self.backend.music_mute(True)
        # the noise loop also keeps the (otherwise passive) graph running for
        # the sine; with kind sine nobody listens to the L/R inputs
        self.backend.start_noise()
        self._push()
        if self._test_timer:
            self._test_timer.cancel()
        self._test_timer = threading.Timer(self.test_auto_stop, self._auto_stop)
        self._test_timer.daemon = True
        self._test_timer.start()
        return None

    def _auto_stop(self):
        with self.lock:
            self._stop_test()

    def _stop_test(self):
        if self._test_timer:
            self._test_timer.cancel()
            self._test_timer = None
        was = self.test
        self.test = None
        self.backend.stop_noise()
        if was:
            self._push()
            self.backend.music_mute(False)      # no automatic play

    def chimes_enabled(self):
        with self.lock:
            return bool(self.store["options"]["chimes"])

    def bt_default_priority(self, mac):
        """The first phone on audio becomes the priority phone while none is
        set (the owner's rule: my phone has priority). True when it was set."""
        with self.lock:
            if self.store["bt"]["priority_device"] is not None:
                return False
            val = core.check_mac(mac)
            self.store["bt"]["priority_device"] = val
            self.seq += 1
            self._emit({"event": "changed", "path": "bt.priority_device", "value": val})
            self._schedule_save()
            return True

    def busy(self):
        """A test tone is running (chimes stay quiet)."""
        return self.test is not None

    # ---- BLE allowlist (TOFU), not part of the public state
    def ble_allowed(self, addr):
        with self.lock:
            allow = self.store["ble_allow"]
            if addr in allow:
                return True
            if not allow or self.store.get("ble_allow_next"):
                # first device ever (trust on first use), or one extra device
                # explicitly enabled with `zvukar --ble-allow-next`
                allow.append(addr)
                self.store["ble_allow_next"] = False
                self._schedule_save()
                return True
            return False

    def ble_reset_allow(self):
        with self.lock:
            self.store["ble_allow"] = []
            self._schedule_save()

