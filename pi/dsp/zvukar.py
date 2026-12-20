#!/usr/bin/python3
"""zvukar: DSP for the Audi Q7 (PipeWire filter-chain) controlled over BLE.

Runs as the PipeWire user (pi) from zvukar.service.
  zvukar                    run the service
  zvukar --reset-ble-allow  forget the paired control phone (service stopped)
  zvukar --ble-allow-next   let ONE more bonded device control it, e.g. a Mac
                            for testing next to the iPhone (service stopped)
  zvukar --print-conf       print the generated chain config
"""
import argparse
import json
import os
import sys
import threading
import time

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import alsa_mixer  # noqa: E402
import dsp_api  # noqa: E402
import dsp_core as core  # noqa: E402

CONFIG = "/boot/firmware/zvukar/config.json"
SAVE_HELPER = "/usr/local/sbin/zvukar-save"
PROFILES = "/opt/zvukar/profiles.json"
STARTUP_VOLUME_CAP_DB = -15.0      # never boot louder than this
HOUSEKEEP_S = 3
STATUS_S = 30
MIXER_EVERY_S = 60


def log(msg):
    print(msg, flush=True)


def housekeeping_loop(api, backend, stop):
    last_status = None
    last_sent = 0.0
    chain_id = None
    startech = None
    cards_seen = None
    mixer_due = 0.0
    while not stop.is_set():
        try:
            backend.housekeeping()
            if api.check_hardware():
                log("small card changed, chain rebuilt")
                chain_id = None
            st_now = backend.startech_present()
            if st_now != startech:
                log("startech %s" % ("connected" if st_now else "disconnected (waiting)"))
                if st_now and startech is not None:
                    api.start()             # relink the chain to the new card
                    chain_id = None
                startech = st_now
                mixer_due = 0.0
            cards_now = tuple(sorted(alsa_mixer.cards()))
            if cards_now != cards_seen or time.monotonic() >= mixer_due:
                # outputs ON at start, on any card (re)connect and every 60 s
                res = alsa_mixer.ensure_outputs(log=log)
                if cards_now != cards_seen:
                    log("mixer: cards %s, set %d controls" % (list(cards_now), len(res)))
                cards_seen = cards_now
                mixer_due = time.monotonic() + MIXER_EVERY_S
            cid = backend.chain_id()
            if cid is not None and cid != chain_id:
                if chain_id is not None:
                    log("chain node changed (%s -> %s), reapplying" % (chain_id, cid))
                api.reapply_all()
                chain_id = cid
            st = backend.status()
            now = time.monotonic()
            # cpu_temp alone is not a change (it moves by 0.1 all the time)
            key = {k: v for k, v in st.items() if k != "cpu_temp"}
            if key != last_status or now - last_sent >= STATUS_S:
                api.emit(st)
                last_status, last_sent = key, now
        except Exception as e:      # never die, the car has no screen
            log("housekeeping error: %r" % e)
        stop.wait(HOUSEKEEP_S)


def start_chimes(api, backend, stop):
    """Ready chime once per boot + chimes when a phone comes or goes
    (chime.py). Daemon threads; any failure only logs."""
    try:
        import chime
        import bt_policy
        ch = chime.Chimes(api.chimes_enabled, backend.play_chime, backend.chime_ready,
                          backend.music_playing, busy=api.busy,
                          shutting_down=backend.shutting_down,
                          marker=os.path.join(backend.run_dir, chime.BOOT_MARKER), log=log)

        def boot():
            try:
                backend.prepare_chimes(["ready"])
            except Exception as e:
                log("chime: render failed %r" % e)
            log("chime boot: %s" % ch.boot())
            try:
                backend.prepare_chimes()
            except Exception as e:
                log("chime: render failed %r" % e)

        def first_phone(dev):
            mac = bt_policy.mac_of(dev)
            if mac and api.bt_default_priority(mac):
                log("bt: priority phone %s (first audio phone)" % mac)
        threading.Thread(target=boot, daemon=True, name="chime-boot").start()
        threading.Thread(target=chime.watch_bt, args=(ch, backend.bluez_summary, stop),
                         kwargs={"log": log, "on_connected": first_phone},
                         daemon=True, name="chime-bt").start()
    except Exception as e:
        log("chime: not started %r" % e)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--config", default=CONFIG)
    ap.add_argument("--no-ble", action="store_true")
    ap.add_argument("--reset-ble-allow", action="store_true")
    ap.add_argument("--ble-allow-next", action="store_true")
    ap.add_argument("--print-conf", action="store_true")
    ap.add_argument("--make-pink", metavar="PATH")
    a = ap.parse_args()

    helper = SAVE_HELPER if a.config.startswith("/boot/firmware/") else None
    persist = dsp_api.Persist(a.config, helper=helper, log=log)

    if a.reset_ble_allow:
        doc = core.sanitize_store(persist.load())
        doc["ble_allow"] = []
        persist.save(doc)
        log("ble allowlist cleared")
        return
    if a.ble_allow_next:
        doc = core.sanitize_store(persist.load())
        doc["ble_allow_next"] = True
        persist.save(doc)
        log("next new bonded device will be allowed")
        return
    if a.make_pink:
        from pw_backend import write_pink_wav
        write_pink_wav(a.make_pink)
        return
    if a.print_conf:
        print(core.generate_conf(core.sanitize_store(persist.load()), True))
        return

    from pw_backend import PipeWireBackend
    backend = PipeWireBackend(log=log)
    while not backend.pipewire_ready():
        log("waiting for pipewire")
        time.sleep(2)
    os.makedirs(backend.run_dir, exist_ok=True)
    threading.Thread(target=backend.prepare_noise, daemon=True, name="pink").start()
    backend.housekeeping()

    profiles = None
    try:
        with open(PROFILES, encoding="utf-8") as f:
            profiles = json.load(f)
    except (OSError, ValueError) as e:
        log("no built-in profiles (%s)" % e)
    api = dsp_api.DspApi(backend, persist, log=log, startup_volume_cap=STARTUP_VOLUME_CAP_DB,
                         push_async=True,
                         profiles=profiles)
    if persist.load() is None:
        api.save_now()                        # first boot: write defaults
    api.start()
    log("chain started (small card: %s)" % api._small)

    stop = threading.Event()
    threading.Thread(target=housekeeping_loop, args=(api, backend, stop),
                     daemon=True, name="housekeeping").start()

    # echo cancel only during calls: react to stream changes immediately,
    # the housekeeping loop is the slow fallback
    kick = threading.Event()

    def aec_loop():
        while not stop.is_set():
            kick.wait(HOUSEKEEP_S)
            kick.clear()
            time.sleep(0.2)
            try:
                backend.update_aec()
            except Exception as e:
                log("aec error: %r" % e)
    threading.Thread(target=aec_loop, daemon=True, name="aec").start()
    threading.Thread(target=backend.watch_streams, args=(kick.set, stop),
                     daemon=True, name="pactl-subscribe").start()

    start_chimes(api, backend, stop)

    from tcp_transport import run_tcp
    threading.Thread(target=run_tcp, args=(api,), kwargs={"log": log},
                     daemon=True, name="tcp").start()

    if a.no_ble:
        stop.wait()
        return
    from ble_gatt import run_server
    while True:
        try:
            run_server(api, log=log)
        except Exception as e:
            log("ble error: %r" % e)
        time.sleep(5)


if __name__ == "__main__":
    main()
