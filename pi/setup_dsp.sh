#!/usr/bin/env bash
# =============================================================================
# setup_dsp.sh - zvukar: DSP (PipeWire filter-chain) + BLE control for audi-dsp
#
# Run AFTER setup_bt_audio.sh (and setup_car_mode.sh), with the overlay OFF:
#   sudo bash setup_car_mode.sh overlay-off && sudo reboot
#   scp -r pi/dsp pi/setup_dsp.sh audi-dsp:zvukar_src/
#   ssh audi-dsp 'sudo bash zvukar_src/setup_dsp.sh'
#   sudo bash setup_car_mode.sh overlay-on && sudo reboot
# Idempotent: every file is rewritten with fixed content.
# =============================================================================
set -euo pipefail
[[ $EUID -eq 0 ]] || { echo "run with sudo"; exit 1; }
U=${ZVUKAR_USER:-pi}
UH=$(getent passwd "$U" | cut -d: -f6)
UID_N=$(id -u "$U")
SRC=$(cd "$(dirname "$0")" && pwd)/dsp
[[ -f $SRC/zvukar.py ]] || { echo "missing $SRC/zvukar.py"; exit 1; }
if findmnt -n -o FSTYPE / | grep -q overlay; then
  echo "overlay is ON: changes would be lost. Run: sudo bash setup_car_mode.sh overlay-off && sudo reboot"
  exit 1
fi
as_user() { sudo -u "$U" XDG_RUNTIME_DIR=/run/user/$UID_N DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/$UID_N/bus "$@"; }

echo "== packages"
need=()
for p in python3-dbus python3-gi pulseaudio-utils pipewire-bin; do
  dpkg -s "$p" >/dev/null 2>&1 || need+=("$p")
done
[[ ${#need[@]} -eq 0 ]] || apt-get install -y --no-install-recommends "${need[@]}"

echo "== program /opt/zvukar"
install -d -m 755 /opt/zvukar
for f in dsp_core.py dsp_api.py pw_backend.py ble_gatt.py tcp_transport.py audidsp_proto.py zvukar.py selftest.py zvukar_save.py alsa_mixer.py chime.py bt_policy.py; do
  [[ -f $SRC/$f ]] || continue
  install -m 644 "$SRC/$f" /opt/zvukar/$f
done
chmod 755 /opt/zvukar/zvukar.py
ln -sf /opt/zvukar/zvukar.py /usr/local/bin/zvukar
rm -f /opt/zvukar/pink.wav

echo "== persistent config dir on /boot/firmware (FAT, stays rw-able under overlay)"
mount -o remount,rw /boot/firmware 2>/dev/null || true
install -d -m 755 /boot/firmware/zvukar
chown "$U" /boot/firmware/zvukar 2>/dev/null || true   # FAT ignores, fine

echo "== pipewire: 48 kHz graph + null sink audi_dsp"
PWD_D=$UH/.config/pipewire/pipewire.conf.d
install -d -o "$U" -g "$U" "$PWD_D"
cat > "$PWD_D/55-zvukar-rate.conf" <<'CONF'
# zvukar: managed by setup_dsp.sh. Biquad coefficients are computed for 48 kHz.
context.properties = {
    default.clock.rate          = 48000
    default.clock.allowed-rates = [ 48000 ]
    # bigger minimum buffer: fewer underruns (crackle) on the Pi Zero 2
    default.clock.min-quantum   = 1024
}
CONF
cat > "$PWD_D/70-zvukar-sink.conf" <<'CONF'
# zvukar: managed by setup_dsp.sh. Everything plays into audi_dsp; the zvukar
# chain process captures its monitor.
context.objects = [
    {   factory = adapter
        args = {
            factory.name            = support.null-audio-sink
            node.name               = "audi_dsp"
            node.description        = "zvukar dsp"
            media.class             = Audio/Sink
            audio.position          = [ FL FR ]
            audio.rate              = 48000
            priority.session        = 3000
            priority.driver         = 100
            monitor.channel-volumes = true
            session.suspend-timeout-seconds = 0
        }
    }
]
CONF
chown "$U:$U" "$PWD_D"/*.conf

echo "== echo cancel: only during calls"
# setup_bt_audio.sh loads it permanently inside pipewire (keeps the graph and
# CPU busy all the time); zvukar loads it with `pactl load-module
# module-echo-cancel` when HFP audio streams appear, moves the call streams
# onto it and unloads it after the call.
rm -f "$PWD_D/60-audi-dsp-echo-cancel.conf" /opt/zvukar/aec.conf
rm -f "$UH/.config/systemd/user/zvukar-aec.service"

echo "== wireplumber: name the cards"
WP_D=$UH/.config/wireplumber/wireplumber.conf.d
install -d -o "$U" -g "$U" "$WP_D"
cat > "$WP_D/70-zvukar-devices.conf" <<'CONF'
# zvukar: managed by setup_dsp.sh
monitor.alsa.rules = [
    {   # StarTech ICUSBAUDIO7D (8 ch) -> fixed name for the main chain
        matches = [ { node.name = "~alsa_output.*" alsa.card_name = "ICUSBAUDIO7D" } ]
        actions = { update-props = { node.name = "audi_startech_out" priority.session = 1000 } }
    }
    {   # StarTech mic in = call mic (car mic T32c pins 10 + / 9 - / 23 shield)
        matches = [ { node.name = "~alsa_input.*" alsa.card_name = "ICUSBAUDIO7D" } ]
        actions = { update-props = { node.name = "audi_startech_in" } }
    }
    {   # any other USB card = small card for sub + centre
        matches = [ { node.name = "~alsa_output.usb-.*" alsa.card_name = "!ICUSBAUDIO7D" } ]
        actions = { update-props = { node.name = "audi_small_out" priority.session = 900 } }
    }
    {   # its mic is not used (calls use the StarTech mic in)
        matches = [ { node.name = "~alsa_input.usb-.*" alsa.card_name = "!ICUSBAUDIO7D" } ]
        actions = { update-props = { priority.session = 100 } }
    }
]
CONF
chown "$U:$U" "$WP_D/70-zvukar-devices.conf"

echo "== user units"
SD=$UH/.config/systemd/user
install -d -o "$U" -g "$U" "$SD"
cat > "$SD/zvukar-chain.service" <<'UNIT'
[Unit]
Description=zvukar DSP chain (PipeWire filter-chain)
After=pipewire.service wireplumber.service
BindsTo=pipewire.service
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/pipewire -c %t/zvukar/chain.conf
Restart=on-failure
RestartSec=2
UNIT
cat > "$SD/zvukar.service" <<'UNIT'
[Unit]
Description=zvukar DSP + BLE control
After=pipewire.service wireplumber.service pipewire-pulse.service
Wants=pipewire.service wireplumber.service pipewire-pulse.service
StartLimitIntervalSec=0

[Service]
ExecStart=/usr/bin/python3 /opt/zvukar/zvukar.py
Restart=always
RestartSec=3
Nice=-5

[Install]
WantedBy=default.target
UNIT
chown "$U:$U" "$SD"/*.service

echo "== bluetooth: dual mode (BLE for the app), user may use BlueZ"
sed -i 's/^ControllerMode = .*/ControllerMode = dual/' /etc/bluetooth/main.conf
usermod -aG bluetooth "$U"

echo "== root helper for saving the config on the read-only /boot/firmware"
install -m 755 -o root -g root "$SRC/zvukar_save.py" /usr/local/sbin/zvukar-save
cat > /etc/sudoers.d/zvukar <<SUDO
$U ALL=(root) NOPASSWD: /usr/local/sbin/zvukar-save
SUDO
chmod 440 /etc/sudoers.d/zvukar
visudo -cf /etc/sudoers.d/zvukar >/dev/null

echo "== wifi: retry home/hotspot forever, leave the fallback AP when they are back"
for c in ${ZVUKAR_WIFI_NETS:-YOUR_HOME_WIFI iphone-hotspot}; do
  nmcli -t -f NAME con show | grep -qx "$c" && \
    nmcli con mod "$c" connection.autoconnect yes connection.autoconnect-retries 0
done
install -m 755 "$SRC/zvukar_wifi_watch.sh" /usr/local/sbin/zvukar-wifi-watch
cat > /etc/systemd/system/zvukar-wifi-watch.service <<'UNIT'
[Unit]
Description=zvukar: leave fallback AP when home Wi-Fi or iPhone hotspot is back
After=NetworkManager.service
[Service]
EnvironmentFile=-/etc/default/zvukar-wifi-watch
ExecStart=/usr/local/sbin/zvukar-wifi-watch
Restart=always
RestartSec=10
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable zvukar-wifi-watch.service >/dev/null

echo "== diagnostics: last minutes of journal + dmesg kept on /boot/firmware/zvukar/diag"
install -m 755 "$SRC/zvukar_diag.sh" /usr/local/sbin/zvukar-diag
cat > /etc/systemd/system/zvukar-diag.service <<'UNIT'
[Unit]
Description=zvukar: keep recent logs on the SD card for crash diagnosis
After=local-fs.target
[Service]
ExecStart=/usr/local/sbin/zvukar-diag
Restart=always
RestartSec=10
Nice=10
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable zvukar-diag.service >/dev/null

echo "== cpu: performance governor (ondemand ramp-up caused crackle at playback start)"
cat > /etc/systemd/system/zvukar-cpu.service <<'UNIT'
[Unit]
Description=zvukar: CPU performance governor for glitch-free audio
[Service]
Type=oneshot
ExecStart=/bin/sh -c 'for g in /sys/devices/system/cpu/cpu*/cpufreq/scaling_governor; do echo performance > $g; done'
RemainAfterExit=yes
[Install]
WantedBy=multi-user.target
UNIT
systemctl daemon-reload
systemctl enable zvukar-cpu.service >/dev/null

echo "== built-in sound profiles"
if [[ -f $SRC/profiles.json ]]; then
  install -m 644 "$SRC/profiles.json" /opt/zvukar/profiles.json
else
  echo "no profiles.json next to the sources, keeping $(ls /opt/zvukar/profiles.json 2>/dev/null || echo none)"
fi

echo "== alsa: outputs ON in the saved mixer state (alsa-restore at boot)"
# a selftest once left 'Speaker Playback Switch' off in asound.state and the
# car was silent after every boot; zvukar also forces it on at runtime
if (cd /opt/zvukar && python3 -c 'import alsa_mixer as m; import sys; sys.exit(0 if m.ensure_outputs() else 1)'); then
  alsactl store && echo "asound.state saved with outputs on"
else
  echo "no USB card present, asound.state unchanged (zvukar fixes it at runtime)"
fi

echo "== enable"
as_user systemctl --user daemon-reload
as_user systemctl --user enable zvukar.service >/dev/null
echo "done. reboot (bluetooth dual mode, groups, pipewire config), then:"
echo "  systemctl --user status zvukar; journalctl --user -u zvukar -f"
