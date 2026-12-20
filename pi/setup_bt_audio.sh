#!/usr/bin/env bash
# =============================================================================
# setup_bt_audio.sh - audi-dsp proof of concept
#
# Raspberry Pi Zero 2 W, Raspberry Pi OS Lite 64-bit (Debian 13 "trixie"),
# headless. Turns the Pi into a Bluetooth speaker (A2DP sink) + hands-free car
# kit (HFP HF) for an iPhone, playing through a USB class-compliant sound card.
#
# Run:   sudo bash setup_bt_audio.sh
# Safe to re-run (idempotent): every file is (re)written with fixed content,
# packages are installed only when missing, config.txt edits are guarded.
#
# ---------------------------------------------------------------------------
# DESIGN CHOICES (why it is built this way)
# ---------------------------------------------------------------------------
# * Audio stack: PipeWire 1.4 + WirePlumber 0.5 as *user* services of `pi`,
#   kept alive without any login via `loginctl enable-linger pi`.
#   - This is the layout Debian/upstream support and test. A system-wide
#     PipeWire is possible (WirePlumber has a "mixin.systemwide-session"
#     profile) but Debian ships no units for it, BlueZ endpoint registration,
#     pipewire-pulse, wpctl etc. all assume the user instance, and every
#     upstream answer for "headless PipeWire" is "user service + linger".
#   - WirePlumber 0.5 normally enables Bluetooth only while the user has an
#     *active logind seat* (it pauses BT for inactive/remote sessions). A
#     lingering user without a seat would never get BT audio, so we set
#     `monitor.bluez.seat-monitoring = disabled` (documented in the WP 0.5
#     Bluetooth config reference exactly for "headless / always-on user").
#   - pi is added to groups audio + bluetooth: without a logind seat there
#     are no device ACLs, so ALSA access comes only from the `audio` group.
#
# * Bluetooth profiles: PipeWire's *native* HFP/HSP backend (no oFono). Since
#   PipeWire 1.4 the native backend implements the HFP Hands-Free role
#   (incl. mSBC wideband) and even a telephony D-Bus API. Roles enabled:
#   a2dp_sink + hfp_hf only. hsp_hs is not enabled: iPhones do not offer
#   HSP AG, and fewer profiles = fewer iOS profile negotiation surprises.
#   Source/AG roles are disabled so the Pi never looks like a phone/speaker
#   source to the iPhone.
#
# * Call audio routing: when the phone is the Audio Gateway, PipeWire exposes
#   the SCO (call) nodes as *streams*: phone->Pi is "Stream/Output/Audio" and
#   Pi->phone is "Stream/Input/Audio" (spa/plugins/bluez5/sco-source.c,
#   sco-sink.c). WirePlumber links streams to the default sink/source
#   automatically, so calls work with zero extra glue. For echo
#   cancellation we load libpipewire-module-echo-cancel (WebRTC) and point
#   only the call streams at it via `target.object` (monitor.bluez.rules),
#   so music (A2DP) never passes through the AEC.
#
# * Pairing/agent: a small Python D-Bus agent (bt-car-agent.service) instead
#   of bt-agent from bluez-tools. nicokaiser/rpi-audio-receiver uses
#   `bt-agent --capability=NoInputNoOutput` + main.conf tweaks; we copy its
#   main.conf settings, but bt-agent does not mark devices Trusted, does not
#   survive a bluetoothd restart cleanly and cannot reconnect the phone after
#   reboot. The agent here: registers as default NoInputNoOutput agent,
#   auto-accepts + auto-trusts, (re)applies alias/discoverable/pairable,
#   hides discoverability while a phone is connected (as nicokaiser's udev
#   hook does) and actively reconnects trusted phones after boot / link loss.
#
# * USB card is the default output: HDMI/onboard audio is disabled in
#   config.txt AND ignored by WirePlumber (belt and braces), so the USB card
#   is the only ALSA device.
# =============================================================================

set -euo pipefail

# ----------------------------- settings --------------------------------------
TARGET_USER="${ZVUKAR_USER:-pi}"   # image build: pi
BT_NAME="${BT_NAME:-zvukar DSP}"    # Bluetooth alias shown on the iPhone
HOSTNAME_WANTED="${ZVUKAR_HOSTNAME:-audi-dsp}"
BT_CLASS="0x200420"                 # Audio/Video major, Car Audio minor (BlueZ uses only major/minor bits)
ENABLE_AEC="${ENABLE_AEC:-1}"       # 1 = WebRTC echo cancellation for calls, 0 = plain routing
SINK_VOLUME="0.70"                  # wpctl (cubic) volume of USB output
SOURCE_VOLUME="0.50"                # wpctl (cubic) volume of USB mic
ALSA_PLAY_PCT="100%"                # hw mixer playback level (PipeWire volume does the attenuation)
ALSA_CAP_PCT="50%"                  # hw mixer mic capture gain (moderate; AGC in WebRTC does the rest)
# -----------------------------------------------------------------------------

log()  { printf '\n\033[1;32m==> %s\033[0m\n' "$*"; }
warn() { printf '\033[1;33m[warn] %s\033[0m\n' "$*" >&2; }
die()  { printf '\033[1;31m[err] %s\033[0m\n' "$*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "run as root: sudo bash $0"
id "$TARGET_USER" >/dev/null 2>&1 || die "user $TARGET_USER does not exist"

TARGET_UID="$(id -u "$TARGET_USER")"
TARGET_HOME="$(getent passwd "$TARGET_USER" | cut -d: -f6)"
XDG_RT="/run/user/${TARGET_UID}"
REBOOT_NEEDED=0

# write_file <path> <mode> [owner]  - content on stdin; only touches the file
# if content differs (keeps mtimes stable on re-runs)
write_file() {
    local path="$1" mode="$2" owner="${3:-root:root}" tmp
    tmp="$(mktemp)"
    cat >"$tmp"
    install -d -m 0755 "$(dirname "$path")"
    if [[ -f "$path" ]] && cmp -s "$tmp" "$path"; then
        rm -f "$tmp"
        echo "   unchanged: $path"
    else
        install -m "$mode" "$tmp" "$path"
        rm -f "$tmp"
        echo "   written:   $path"
    fi
    chown "$owner" "$path"
}

# Run a command as the target user inside its (lingering) user session.
as_user() {
    runuser -u "$TARGET_USER" -- env \
        XDG_RUNTIME_DIR="$XDG_RT" \
        DBUS_SESSION_BUS_ADDRESS="unix:path=${XDG_RT}/bus" \
        "$@"
}

. /etc/os-release
if [[ "${VERSION_ID:-}" != "13" ]]; then
    warn "expected Debian 13 (trixie), found ${PRETTY_NAME:-unknown} - continuing anyway"
fi

# =============================================================================
log "1/9 Packages"
# =============================================================================
PKGS=(
    pipewire pipewire-bin pipewire-pulse pipewire-alsa wireplumber
    libspa-0.2-bluetooth libspa-0.2-modules
    bluez
    alsa-utils pulseaudio-utils
    python3 python3-dbus python3-gi
    rfkill
)
# Raspberry Pi specific firmware / UART attach helper (present on Pi OS repos)
for p in bluez-firmware pi-bluetooth; do
    apt-cache show "$p" >/dev/null 2>&1 && PKGS+=("$p")
done

MISSING=()
for p in "${PKGS[@]}"; do
    dpkg-query -W -f='${Status}' "$p" 2>/dev/null | grep -q "install ok installed" || MISSING+=("$p")
done
if ((${#MISSING[@]})); then
    export DEBIAN_FRONTEND=noninteractive
    apt-get update
    apt-get install -y --no-install-recommends "${MISSING[@]}"
else
    echo "   all packages already installed"
fi

# Competing stacks must not grab the BT audio profiles.
for svc in bluealsa bluealsa-aplay; do
    if systemctl list-unit-files --no-legend "${svc}.service" 2>/dev/null | grep -q .; then
        systemctl disable --now "${svc}.service" || true
        warn "disabled ${svc}.service (conflicts with PipeWire BT)"
    fi
done

# =============================================================================
log "2/9 Hostname, groups, linger"
# =============================================================================
if [[ "$(hostname)" != "$HOSTNAME_WANTED" ]]; then
    hostnamectl set-hostname "$HOSTNAME_WANTED"
    sed -i -E "s/^(127\.0\.1\.1\s+).*/\1${HOSTNAME_WANTED}/" /etc/hosts
    grep -q "^127\.0\.1\.1" /etc/hosts || echo "127.0.1.1 ${HOSTNAME_WANTED}" >>/etc/hosts
fi
# Pretty hostname is what BlueZ falls back to for the adapter name.
hostnamectl set-hostname --pretty "$BT_NAME"

for g in audio bluetooth; do
    getent group "$g" >/dev/null || groupadd --system "$g"
    id -nG "$TARGET_USER" | tr ' ' '\n' | grep -qx "$g" || usermod -aG "$g" "$TARGET_USER"
done

loginctl enable-linger "$TARGET_USER"
systemctl start "user@${TARGET_UID}.service"
for _ in $(seq 1 30); do [[ -S "${XDG_RT}/bus" ]] && break; sleep 1; done
[[ -S "${XDG_RT}/bus" ]] || die "user session bus for $TARGET_USER did not come up"

# =============================================================================
log "3/9 Disable HDMI / onboard audio (config.txt)"
# =============================================================================
CFG=/boot/firmware/config.txt
[[ -f $CFG ]] || CFG=/boot/config.txt
if [[ -f $CFG ]]; then
    [[ -f "${CFG}.orig-audi-dsp" ]] || cp -a "$CFG" "${CFG}.orig-audi-dsp"
    # onboard bcm2835 audio driver off (Zero 2 W has no analog jack anyway)
    if grep -qE '^\s*dtparam=audio=on' "$CFG"; then
        sed -i -E 's/^\s*dtparam=audio=on/dtparam=audio=off/' "$CFG"; REBOOT_NEEDED=1
    elif ! grep -qE '^\s*dtparam=audio=off' "$CFG"; then
        echo 'dtparam=audio=off' >>"$CFG"; REBOOT_NEEDED=1
    fi
    # HDMI audio off: dtoverlay=vc4-kms-v3d -> dtoverlay=vc4-kms-v3d,noaudio
    if grep -qE '^\s*dtoverlay=vc4-(f)?kms-v3d' "$CFG" &&
       grep -E '^\s*dtoverlay=vc4-(f)?kms-v3d' "$CFG" | grep -qv 'noaudio'; then
        sed -i -E '/^\s*dtoverlay=vc4-(f)?kms-v3d/{/noaudio/!s/$/,noaudio/}' "$CFG"
        REBOOT_NEEDED=1
    fi
    # Bluetooth must stay on the PL011 UART: warn about overlays that break it
    if grep -qE '^\s*dtoverlay=(disable-bt|miniuart-bt)' "$CFG"; then
        warn "$CFG contains disable-bt/miniuart-bt overlay - Bluetooth will be missing or unstable!"
    fi
    echo "   $CFG ok (backup: ${CFG}.orig-audi-dsp)"
else
    warn "config.txt not found, skipping HDMI audio disable"
fi

# =============================================================================
log "4/9 BlueZ main.conf"
# =============================================================================
# Settings taken from nicokaiser/rpi-audio-receiver (Class, DiscoverableTimeout,
# JustWorksRepairing, AutoEnable) + reconnect policy + always pairable.
# BlueZ 5.8x has no main.conf.d, so the file is replaced (original backed up).
[[ -f /etc/bluetooth/main.conf.orig-audi-dsp ]] ||
    cp -a /etc/bluetooth/main.conf /etc/bluetooth/main.conf.orig-audi-dsp 2>/dev/null || true
write_file /etc/bluetooth/main.conf 0644 <<EOF
# Managed by setup_bt_audio.sh (audi-dsp). Original: main.conf.orig-audi-dsp
[General]
Name = ${BT_NAME}
# Major class Audio/Video, minor Car Audio. Service bits are set by BlueZ
# itself from the registered profiles (A2DP sink, HFP HF).
Class = ${BT_CLASS}
# Stay discoverable/pairable forever (the agent hides us while connected).
DiscoverableTimeout = 0
PairableTimeout = 0
AlwaysPairable = true
# A phone that "forgot" the Pi can pair again without manual cleanup here.
JustWorksRepairing = always
# Faster page scan -> phone reconnects quicker (costs a few mW, fine in a car).
FastConnectable = true
# Dual mode: classic for A2DP/HFP + LE for the zvukar control app (GATT,
# see pi/dsp/PROTOKOL.md). Advertising is slow and stops while the app is
# connected, so the extra radio time is small. Was bredr before zvukar.
ControllerMode = dual

[Policy]
AutoEnable = true
# Reconnect after link loss (out of range, phone BT toggled).
ReconnectAttempts = 7
ReconnectIntervals = 1, 2, 4, 8, 16, 32, 64
EOF

rfkill unblock bluetooth || true
systemctl enable bluetooth.service >/dev/null
systemctl restart bluetooth.service

# =============================================================================
log "5/9 Pairing agent + reconnect daemon (bt-car-agent)"
# =============================================================================
write_file /usr/local/bin/bt-car-agent 0755 <<'PYEOF'
#!/usr/bin/python3
"""bt-car-agent: headless BlueZ agent for the audi-dsp car kit.

- registers a NoInputNoOutput default agent, accepts every pairing and
  service authorization and marks the device Trusted
- keeps the adapter powered, aliased, pairable and (while idle) discoverable
- hides discoverability while a device is connected
- reconnects trusted devices when nothing is connected (after boot or
  when the phone comes back into range), with backoff
- two phones: the priority phone (zvukar config bt.priority_device) is paged
  first after boot and only one phone streams A2DP at a time (bt_policy.py
  from /opt/zvukar; without it the old round robin is used)
- calm guard: a phone kicked for the priority phone is dropped right at
  Connected=True (before A2DP, so no audio flap, no chime) and its service
  authorizations are rejected while the priority phone stays connected.
  In memory only, Trusted/Blocked are never changed.
"""
import os
import sys
import time

import dbus
import dbus.mainloop.glib
import dbus.service
from gi.repository import GLib

sys.path.insert(0, "/opt/zvukar")
try:
    import bt_policy
except ImportError:
    bt_policy = None

BUS_NAME = "org.bluez"
AGENT_PATH = "/org/audidsp/agent"
CAPABILITY = "NoInputNoOutput"
ALIAS = os.environ.get("BT_ALIAS", "audi-dsp")
HIDE_WHEN_CONNECTED = os.environ.get("HIDE_WHEN_CONNECTED", "1") == "1"
RECONNECT = os.environ.get("RECONNECT", "1") == "1"
# UUIDs that must be registered locally (by PipeWire) before reconnecting
A2DP_SINK_UUID = "0000110b-0000-1000-8000-00805f9b34fb"
HFP_HF_UUID = "0000111e-0000-1000-8000-00805f9b34fb"

DEV_IF = "org.bluez.Device1"
ADP_IF = "org.bluez.Adapter1"
PROPS_IF = "org.freedesktop.DBus.Properties"


def log(msg):
    print(msg, flush=True)


class Rejected(dbus.DBusException):
    _dbus_error_name = "org.bluez.Error.Rejected"


bus = None
agent = None
reconnect_pending = False
reconnect_delay = 10
next_reconnect = 0.0
rr_index = 0
policy = bt_policy.Policy() if bt_policy else None
prio_reader = bt_policy.PriorityReader() if bt_policy else None


def priority():
    try:
        return prio_reader.get() if prio_reader else None
    except Exception as e:
        log(f"priority read failed: {e}")
        return None


def enforce_one_source():
    """Only one phone streams: drop the others (priority phone wins)."""
    if not policy:
        return False
    try:
        audio = bt_policy.audio_devices(bt_policy.summarize(objects()))
        drop = policy.to_disconnect(audio, priority())
    except dbus.DBusException as e:
        log(f"one source check failed: {e}")
        return False
    for path in drop:
        disconnect(path, "one phone at a time")
    return False


def disconnect(path, why):
    log(f"{why}: disconnect {path}")
    dbus.Interface(bus.get_object(BUS_NAME, path), DEV_IF).Disconnect(
        reply_handler=lambda: None,
        error_handler=lambda e, p=path: log(f"disconnect {p} failed: {e}"),
        timeout=10)


def guarded(path):
    try:
        return bool(policy) and policy.is_guarded(str(path), priority())
    except Exception as e:
        log(f"guard check failed: {e}")
        return False


def objects():
    om = dbus.Interface(bus.get_object(BUS_NAME, "/"),
                        "org.freedesktop.DBus.ObjectManager")
    return om.GetManagedObjects()


def adapter_path():
    for path, ifaces in objects().items():
        if ADP_IF in ifaces:
            return path
    return None


def props(path):
    return dbus.Interface(bus.get_object(BUS_NAME, path), PROPS_IF)


def trust(path):
    try:
        p = props(path)
        if not p.Get(DEV_IF, "Trusted"):
            p.Set(DEV_IF, "Trusted", dbus.Boolean(True))
            log(f"trusted {path}")
    except dbus.DBusException as e:
        log(f"trust {path} failed: {e}")


def set_discoverable(on):
    ap = adapter_path()
    if not ap:
        return
    try:
        p = props(ap)
        if bool(p.Get(ADP_IF, "Discoverable")) != on:
            p.Set(ADP_IF, "Discoverable", dbus.Boolean(on))
            log(f"discoverable -> {on}")
    except dbus.DBusException as e:
        log(f"set discoverable failed: {e}")


def any_connected():
    for _, ifaces in objects().items():
        d = ifaces.get(DEV_IF)
        if d and d.get("Connected"):
            return True
    return False


class Agent(dbus.service.Object):
    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Release(self):
        log("agent released")

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def AuthorizeService(self, device, uuid):
        if guarded(device):
            log(f"AuthorizeService {device} {uuid} -> reject (priority phone on)")
            raise Rejected("priority phone connected")
        log(f"AuthorizeService {device} {uuid} -> accept")
        trust(device)

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="s")
    def RequestPinCode(self, device):
        log(f"RequestPinCode {device} -> 0000")
        trust(device)
        return "0000"

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="u")
    def RequestPasskey(self, device):
        log(f"RequestPasskey {device} -> 0")
        trust(device)
        return dbus.UInt32(0)

    @dbus.service.method("org.bluez.Agent1", in_signature="ouq", out_signature="")
    def DisplayPasskey(self, device, passkey, entered):
        log(f"DisplayPasskey {device} {passkey:06d}")

    @dbus.service.method("org.bluez.Agent1", in_signature="os", out_signature="")
    def DisplayPinCode(self, device, pincode):
        log(f"DisplayPinCode {device} {pincode}")

    @dbus.service.method("org.bluez.Agent1", in_signature="ou", out_signature="")
    def RequestConfirmation(self, device, passkey):
        log(f"RequestConfirmation {device} {passkey:06d} -> accept")
        trust(device)

    @dbus.service.method("org.bluez.Agent1", in_signature="o", out_signature="")
    def RequestAuthorization(self, device):
        log(f"RequestAuthorization {device} -> accept")
        trust(device)

    @dbus.service.method("org.bluez.Agent1", in_signature="", out_signature="")
    def Cancel(self):
        log("pairing cancelled by remote")


def setup_adapter():
    ap = adapter_path()
    if not ap:
        log("no adapter yet")
        return False
    p = props(ap)
    for key, val in (("Powered", dbus.Boolean(True)),
                     ("Alias", dbus.String(ALIAS)),
                     ("PairableTimeout", dbus.UInt32(0)),
                     ("Pairable", dbus.Boolean(True)),
                     ("DiscoverableTimeout", dbus.UInt32(0))):
        try:
            p.Set(ADP_IF, key, val)
        except dbus.DBusException as e:
            log(f"adapter set {key} failed: {e}")
    set_discoverable(not (HIDE_WHEN_CONNECTED and any_connected()))
    log(f"adapter {ap} ready (alias {ALIAS})")
    return True


def register_agent():
    try:
        mgr = dbus.Interface(bus.get_object(BUS_NAME, "/org/bluez"),
                             "org.bluez.AgentManager1")
        try:
            mgr.UnregisterAgent(AGENT_PATH)
        except dbus.DBusException:
            pass
        mgr.RegisterAgent(AGENT_PATH, CAPABILITY)
        mgr.RequestDefaultAgent(AGENT_PATH)
        log(f"agent registered ({CAPABILITY}) as default")
        return True
    except dbus.DBusException as e:
        log(f"agent registration failed: {e}")
        return False


def bluez_up():
    # retry until bluetoothd and the adapter are there
    def attempt():
        if register_agent() and setup_adapter():
            return False
        return True
    if attempt():
        GLib.timeout_add_seconds(3, attempt)


def on_name_owner_changed(name, old, new):
    if name == BUS_NAME and new:
        log("bluetoothd (re)started")
        GLib.timeout_add_seconds(1, lambda: (bluez_up(), False)[1])


def on_props_changed(iface, changed, invalidated, path=None):
    global reconnect_delay
    if iface == DEV_IF:
        if changed.get("Paired") or changed.get("Bonded"):
            log(f"paired {path}")
            trust(path)
        if "Connected" in changed:
            log(f"{path} connected={bool(changed['Connected'])}")
            if policy:
                if changed["Connected"]:
                    if policy.device_connected(str(path), priority()):
                        disconnect(path, "kicked for the priority phone")
                else:
                    policy.device_disconnected(str(path), priority())
            if changed["Connected"]:
                reconnect_delay = 10
            if HIDE_WHEN_CONNECTED:
                set_discoverable(not any_connected())
    elif iface == ADP_IF and changed.get("Powered") is not None:
        if changed["Powered"]:
            setup_adapter()


def on_ifaces_added(path, ifaces):
    if "org.bluez.MediaTransport1" in ifaces:
        GLib.timeout_add(500, enforce_one_source)   # before zvukar's chime
    if ADP_IF in ifaces:
        log(f"adapter appeared {path}")
        bluez_up()


def reconnect_tick():
    """Every 5 s: if nothing is connected, page one trusted device
    (round-robin) with exponential backoff 10 s .. 60 s."""
    global reconnect_pending, reconnect_delay, next_reconnect, rr_index
    enforce_one_source()
    if not RECONNECT or reconnect_pending:
        return True
    now = time.monotonic()
    if now < next_reconnect:
        return True
    try:
        objs = objects()
        ap = next((p for p, i in objs.items() if ADP_IF in i), None)
        if not ap or not objs[ap][ADP_IF].get("Powered"):
            return True
        local_uuids = [str(u).lower() for u in objs[ap][ADP_IF].get("UUIDs", [])]
        if A2DP_SINK_UUID not in local_uuids and HFP_HF_UUID not in local_uuids:
            return True  # PipeWire/WirePlumber not registered yet
        devs = []
        for path, ifaces in objs.items():
            d = ifaces.get(DEV_IF)
            if not d:
                continue
            if d.get("Connected"):
                return True  # something is connected, nothing to do
            if d.get("Paired") and d.get("Trusted") and not d.get("Blocked"):
                devs.append(str(path))
        if not devs:
            return True
        if policy:
            target = policy.pick_reconnect(devs, priority())
            if target is None:
                return True
        else:
            devs.sort()
            target = devs[rr_index % len(devs)]
            rr_index += 1
    except dbus.DBusException as e:
        log(f"reconnect scan failed: {e}")
        return True

    reconnect_pending = True
    next_reconnect = now + reconnect_delay
    reconnect_delay = min(reconnect_delay * 2, 60)
    log(f"reconnect -> {target}")

    def ok():
        global reconnect_pending
        reconnect_pending = False
        log(f"reconnect ok {target}")

    def err(e):
        global reconnect_pending
        reconnect_pending = False
        log(f"reconnect {target} failed: {e.get_dbus_name()}")

    dbus.Interface(bus.get_object(BUS_NAME, target), DEV_IF).Connect(
        reply_handler=ok, error_handler=err, timeout=30)
    return True


def main():
    global bus, agent
    dbus.mainloop.glib.DBusGMainLoop(set_as_default=True)
    bus = dbus.SystemBus()
    agent = Agent(bus, AGENT_PATH)
    bus.add_signal_receiver(on_name_owner_changed, "NameOwnerChanged",
                            "org.freedesktop.DBus", "org.freedesktop.DBus",
                            "/org/freedesktop/DBus", arg0=BUS_NAME)
    bus.add_signal_receiver(on_props_changed, "PropertiesChanged", PROPS_IF,
                            BUS_NAME, path_keyword="path")
    bus.add_signal_receiver(on_ifaces_added, "InterfacesAdded",
                            "org.freedesktop.DBus.ObjectManager", BUS_NAME)
    bluez_up()
    GLib.timeout_add_seconds(5, reconnect_tick)
    log("bt-car-agent running")
    GLib.MainLoop().run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(0)
PYEOF

write_file /etc/systemd/system/bt-car-agent.service 0644 <<EOF
[Unit]
Description=audi-dsp Bluetooth pairing agent + phone reconnect
Requires=bluetooth.service
After=bluetooth.service

[Service]
Type=simple
Environment=BT_ALIAS=${BT_NAME}
Environment=HIDE_WHEN_CONNECTED=1
Environment=RECONNECT=1
Environment=PYTHONUNBUFFERED=1
ExecStart=/usr/local/bin/bt-car-agent
Restart=always
RestartSec=3

[Install]
WantedBy=multi-user.target
EOF

# If bt-agent from bluez-tools was set up earlier (other guides), disable it -
# two agents fight over "default agent".
for u in $(systemctl list-unit-files --no-legend 'bt-agent*' 2>/dev/null | awk '{print $1}'); do
    [[ "$u" == *"@.service" ]] && continue
    systemctl disable --now "$u" || true
done
systemctl disable --now 'bt-agent@hci0.service' 2>/dev/null || true

systemctl daemon-reload
systemctl enable bt-car-agent.service >/dev/null
systemctl restart bt-car-agent.service

# =============================================================================
log "6/9 PipeWire config (user ${TARGET_USER})"
# =============================================================================
PW_DIR="${TARGET_HOME}/.config/pipewire/pipewire.conf.d"
WP_DIR="${TARGET_HOME}/.config/wireplumber/wireplumber.conf.d"
OWN="${TARGET_USER}:${TARGET_USER}"
install -d -o "$TARGET_USER" -g "$TARGET_USER" -m 0755 \
    "${TARGET_HOME}/.config" "${TARGET_HOME}/.config/pipewire" "$PW_DIR" \
    "${TARGET_HOME}/.config/wireplumber" "$WP_DIR"

# Graph clock: let the USB card run natively at 44.1 kHz (A2DP SBC from iOS)
# or 48 kHz, bigger quantum = less CPU on the Zero 2 W (latency irrelevant
# for music; HFP still works fine at 1024/48000 = 21 ms).
write_file "${PW_DIR}/50-audi-dsp-clock.conf" 0644 "$OWN" <<'EOF'
# audi-dsp: managed by setup_bt_audio.sh
context.properties = {
    default.clock.rate          = 48000
    default.clock.allowed-rates = [ 44100 48000 ]
    default.clock.quantum       = 1024
    default.clock.min-quantum   = 512
    default.clock.max-quantum   = 2048
}
EOF

if [[ "$ENABLE_AEC" == "1" ]]; then
    # WebRTC AEC. Sink "audi_ec_sink" = call audio (also the echo reference),
    # played to the default sink (USB). Source "audi_ec_source" = cleaned mic,
    # captured from the default source (USB mic). Capture/playback are passive
    # so the AEC only runs while a call stream is linked to it.
    write_file "${PW_DIR}/60-audi-dsp-echo-cancel.conf" 0644 "$OWN" <<'EOF'
# audi-dsp: managed by setup_bt_audio.sh
context.modules = [
    {   name = libpipewire-module-echo-cancel
        args = {
            library.name   = aec/libspa-aec-webrtc
            monitor.mode   = false
            audio.channels = 1
            audio.position = [ MONO ]
            aec.args = {
                webrtc.high_pass_filter  = true
                webrtc.noise_suppression = true
                webrtc.gain_control      = true
                webrtc.extended_filter   = true
                webrtc.delay_agnostic    = true
                webrtc.voice_detection   = true
            }
            capture.props = {
                node.name    = "audi_ec_capture"
                node.passive = true
            }
            source.props = {
                node.name        = "audi_ec_source"
                node.description = "Call mic (echo cancelled)"
                priority.session = 1
            }
            sink.props = {
                node.name        = "audi_ec_sink"
                node.description = "Call speaker (AEC reference)"
                priority.session = 1
            }
            playback.props = {
                node.name    = "audi_ec_playback"
                node.passive = true
            }
        }
    }
]
EOF
else
    rm -f "${PW_DIR}/60-audi-dsp-echo-cancel.conf"
fi

# =============================================================================
log "7/9 WirePlumber config (0.5.x format)"
# =============================================================================
write_file "${WP_DIR}/50-audi-dsp-bluez.conf" 0644 "$OWN" <<'EOF'
# audi-dsp: managed by setup_bt_audio.sh

# Headless: do not tie Bluetooth to an active logind seat (we run lingering,
# without any login). Documented in WirePlumber 0.5 bluetooth reference.
wireplumber.profiles = {
    main = {
        monitor.bluez.seat-monitoring = disabled
    }
}

wireplumber.settings = {
    # We are the headset, not the PC: never autoswitch remote profiles.
    bluetooth.autoswitch-to-headset-profile = false
    # Defaults for a fresh card (linear: 0.343 = 70 % on wpctl's cubic scale,
    # 0.125 = 50 %). Saved user changes still win.
    device.routes.default-sink-volume   = 0.343
    device.routes.default-source-volume = 0.125
}

monitor.bluez.properties = {
    # Pi = speaker (A2DP sink) + hands-free unit (HFP HF). Nothing else.
    bluez5.roles          = [ a2dp_sink hfp_hf ]
    # PipeWire's own HFP implementation (no oFono needed, HF role since 1.4)
    bluez5.hfphsp-backend = "native"
    # Wideband speech for calls + high quality SBC for music
    bluez5.enable-msbc    = true
    bluez5.enable-sbc-xq  = true
    bluez5.enable-hw-volume = true
}

monitor.bluez.rules = [
    {
        # The phone: profile names here are the *remote* roles
        # (phone = A2DP source + HFP audio gateway).
        matches = [ { device.name = "~bluez_card.*" } ]
        actions = {
            update-props = {
                bluez5.auto-connect = [ hfp_ag a2dp_source ]
                # iPhone volume buttons drive our volume (AVRCP abs. volume,
                # HFP +VGS) instead of a second, fixed volume stage.
                bluez5.hw-volume    = [ hfp_ag a2dp_source ]
            }
        }
    }
    {
        # Music from the phone behaves like a local player -> default sink.
        matches = [ { node.name = "~bluez_input.*" api.bluez5.profile = "a2dp-source" } ]
        actions = {
            update-props = {
                bluez5.media-source-role = "playback"
            }
        }
    }
]
EOF

if [[ "$ENABLE_AEC" == "1" ]]; then
    # Route only the call (SCO) streams through the echo canceller.
    # If audi_ec_* is missing, WirePlumber falls back to the default devices.
    write_file "${WP_DIR}/60-audi-dsp-hfp-aec.conf" 0644 "$OWN" <<'EOF'
# audi-dsp: managed by setup_bt_audio.sh
monitor.bluez.rules = [
    {
        # phone -> Pi call audio (Stream/Output/Audio) -> AEC sink -> USB out
        matches = [ { factory.name = "api.bluez5.sco.source" api.bluez5.profile = "headset-audio-gateway" } ]
        actions = { update-props = { target.object = "audi_ec_sink" } }
    }
    {
        # AEC source (USB mic, cleaned) -> Pi -> phone (Stream/Input/Audio)
        matches = [ { factory.name = "api.bluez5.sco.sink" api.bluez5.profile = "headset-audio-gateway" } ]
        actions = { update-props = { target.object = "audi_ec_source" } }
    }
]
EOF
else
    rm -f "${WP_DIR}/60-audi-dsp-hfp-aec.conf"
fi

write_file "${WP_DIR}/51-audi-dsp-alsa.conf" 0644 "$OWN" <<'EOF'
# audi-dsp: managed by setup_bt_audio.sh
monitor.alsa.rules = [
    {
        # Ignore HDMI (vc4) and onboard bcm2835 audio even if the kernel
        # still exposes them -> the USB card is the only device.
        matches = [ { device.name = "~alsa_card.platform-.*" } ]
        actions = { update-props = { device.disabled = true } }
    }
    {
        # USB card: highest priority, never suspend the output (no pops /
        # cut first syllable when a stream starts).
        matches = [ { node.name = "~alsa_output.usb-.*" } ]
        actions = {
            update-props = {
                priority.session = 2000
                priority.driver  = 2000
                session.suspend-timeout-seconds = 0
            }
        }
    }
    {
        matches = [ { node.name = "~alsa_input.usb-.*" } ]
        actions = {
            update-props = {
                priority.session = 2000
            }
        }
    }
]
EOF

# =============================================================================
log "8/9 USB card mixer levels"
# =============================================================================
USB_CARD=""
USB_CARD_ID=""
if [[ -r /proc/asound/cards ]]; then
    # lines like: " 1 [Device         ]: USB-Audio - USB Audio Device"
    USB_CARD="$(awk '/USB-Audio/ {print $1; exit}' /proc/asound/cards || true)"
fi
if [[ -n "$USB_CARD" ]]; then
    echo "   USB card index: $USB_CARD ($(awk -v c="$USB_CARD" '$1==c' /proc/asound/cards | sed 's/^ *//'))"
    # Hardware mixer: playback at full scale (PipeWire/iPhone volume attenuates
    # digitally before the DAC - best SNR on cheap cards), mic moderate,
    # capture switched on, hardware AGC off (WebRTC does AGC).
    while IFS= read -r ctl; do
        ctl="${ctl#Simple mixer control }"
        info="$(amixer -c "$USB_CARD" sget "$ctl" 2>/dev/null || true)"
        if grep -q "pvolume" <<<"$info"; then
            amixer -q -c "$USB_CARD" sset "$ctl" "$ALSA_PLAY_PCT" unmute 2>/dev/null ||
                amixer -q -c "$USB_CARD" sset "$ctl" "$ALSA_PLAY_PCT" 2>/dev/null || true
        elif grep -q "pswitch" <<<"$info"; then
            amixer -q -c "$USB_CARD" sset "$ctl" unmute 2>/dev/null || true
        fi
        if grep -q "cvolume" <<<"$info"; then
            amixer -q -c "$USB_CARD" sset "$ctl" "$ALSA_CAP_PCT" cap 2>/dev/null ||
                amixer -q -c "$USB_CARD" sset "$ctl" "$ALSA_CAP_PCT" 2>/dev/null || true
        elif grep -q "cswitch" <<<"$info"; then
            amixer -q -c "$USB_CARD" sset "$ctl" cap 2>/dev/null || true
        fi
        if [[ "$ctl" == *"Auto Gain"* ]]; then
            amixer -q -c "$USB_CARD" sset "$ctl" off 2>/dev/null || true
        fi
    done < <(amixer -c "$USB_CARD" scontrols 2>/dev/null)
    # Mic monitoring (mic -> headphones inside the card) causes feedback/echo
    # on many C-Media cards: mute the "Mic" *playback* path if it exists.
    if amixer -c "$USB_CARD" sget Mic 2>/dev/null | grep -q pvolume; then
        amixer -q -c "$USB_CARD" sset Mic playback 0% mute 2>/dev/null ||
            amixer -q -c "$USB_CARD" sset Mic 0% mute 2>/dev/null || true
        amixer -q -c "$USB_CARD" sset Mic capture "$ALSA_CAP_PCT" cap 2>/dev/null || true
    fi
    alsactl store "$USB_CARD" 2>/dev/null || alsactl store || true
    USB_CARD_ID="$(awk -F'[][]' -v c="$USB_CARD" '$1+0==c {gsub(/ /,"",$2); print $2; exit}' /proc/asound/cards)"
else
    warn "no USB-Audio card found in /proc/asound/cards - plug it in and re-run this script"
fi

# =============================================================================
log "9/9 Start PipeWire/WirePlumber for ${TARGET_USER} (lingering)"
# =============================================================================
# Debian enables pipewire/wireplumber globally but they are socket-activated;
# with no login nothing would ever connect, so the BlueZ endpoints would not
# be registered. Enable the services explicitly so they start at boot.
systemctl --user -M "${TARGET_USER}@" daemon-reload
systemctl --user -M "${TARGET_USER}@" enable \
    pipewire.socket pipewire-pulse.socket \
    pipewire.service pipewire-pulse.service wireplumber.service >/dev/null 2>&1 || true
# Make sure no PulseAudio (if ever installed) competes for the BT profiles.
systemctl --user -M "${TARGET_USER}@" mask pulseaudio.service pulseaudio.socket >/dev/null 2>&1 || true
systemctl --user -M "${TARGET_USER}@" restart pipewire.service pipewire-pulse.service wireplumber.service

PW_OK=0
for _ in $(seq 1 20); do
    if as_user wpctl status >/dev/null 2>&1 && as_user wpctl inspect @DEFAULT_AUDIO_SINK@ >/dev/null 2>&1; then
        PW_OK=1; break
    fi
    sleep 1
done
if ((PW_OK)); then
    as_user wpctl set-volume @DEFAULT_AUDIO_SINK@ "$SINK_VOLUME" || true
    as_user wpctl set-mute @DEFAULT_AUDIO_SINK@ 0 || true
    if as_user wpctl inspect @DEFAULT_AUDIO_SOURCE@ >/dev/null 2>&1; then
        as_user wpctl set-volume @DEFAULT_AUDIO_SOURCE@ "$SOURCE_VOLUME" || true
        as_user wpctl set-mute @DEFAULT_AUDIO_SOURCE@ 0 || true
    fi
    echo "   default sink:   $(as_user wpctl inspect @DEFAULT_AUDIO_SINK@ 2>/dev/null | awk -F'"' '/node.description/ {print $2; exit}')"
    echo "   default source: $(as_user wpctl inspect @DEFAULT_AUDIO_SOURCE@ 2>/dev/null | awk -F'"' '/node.description/ {print $2; exit}')"
else
    warn "PipeWire has no default sink yet (USB card missing?). Volumes will use the WirePlumber defaults (70 % / 50 %)."
fi

# Restart the agent once more: PipeWire has now registered A2DP/HFP UUIDs.
systemctl restart bt-car-agent.service

# =============================================================================
cat <<EOF

==========================================================================
 DONE.  $( ((REBOOT_NEEDED)) && echo "config.txt changed -> REBOOT REQUIRED: sudo reboot" || echo "No reboot strictly required (a reboot test is still recommended).")
==========================================================================
 Pair: iPhone > Settings > Bluetooth > "${BT_NAME}" (no PIN). Allow
 "Share System Notifications"/contacts prompts as you like.

 --- TESTS (run as ${TARGET_USER}, no sudo) ---
 # sound cards (USB card should be the only/first one after reboot)
 aplay -l
 arecord -l
 cat /proc/asound/cards

 # PipeWire graph: USB card = default (*) sink and source, phone appears
 # under Devices/Streams once connected
 wpctl status
 wpctl inspect @DEFAULT_AUDIO_SINK@ | grep -E 'node.name|description'

 # Bluetooth adapter: Alias ${BT_NAME}, Powered/Discoverable/Pairable yes,
 # UUIDs must include "Audio Sink" and "Handsfree"
 bluetoothctl show
 bluetoothctl devices Paired
 bluetoothctl info <PHONE_MAC>        # Trusted: yes, Connected: yes

 # speaker test via PipeWire (pipewire-alsa routes ALSA 'default' into PW)
 speaker-test -c 2 -t wav -l 1
 pw-play /usr/share/sounds/alsa/Front_Center.wav

 # speaker test directly on the hardware (bypasses PipeWire, stop it first)
 systemctl --user stop wireplumber pipewire-pulse pipewire pipewire.socket pipewire-pulse.socket
 speaker-test -D plughw:CARD=${USB_CARD_ID:-<card>},DEV=0 -c 2 -t wav -l 1
 systemctl --user start pipewire.socket pipewire-pulse.socket pipewire pipewire-pulse wireplumber

 # mic -> speaker: record 5 s, then play it back
 arecord -f S16_LE -r 48000 -c 1 -d 5 /tmp/mic.wav && aplay /tmp/mic.wav
 # live mic loopback (use headphones or you get feedback), Ctrl+C to stop
 arecord -f S16_LE -r 48000 -c 1 | aplay

 # echo canceller loaded (ENABLE_AEC=1): expect audi_ec_sink / audi_ec_source
 pw-cli ls Node | grep audi_ec

 # during a call: phone streams must be linked to audi_ec_sink/source
 pw-link -l | grep -A2 -i bluez

 # logs
 journalctl -u bt-car-agent -f                   (sudo)
 journalctl -u bluetooth -b                      (sudo)
 journalctl --user -u wireplumber -u pipewire -b
==========================================================================
EOF
