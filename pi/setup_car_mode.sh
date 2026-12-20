#!/bin/bash
# audi-dsp: "car mode" – fast boot, own Wi-Fi hotspot fallback, safe hard power-off.
# Run AFTER setup_bt_audio.sh:  sudo AP_PSK='...' bash setup_car_mode.sh   (or NO_AP=1)
# Read-only overlay is enabled separately (after the iPhone is paired):
#   sudo bash setup_car_mode.sh overlay-on   |  overlay-off
set -euo pipefail

CFG=/boot/firmware/config.txt
CMD=/boot/firmware/cmdline.txt

overlay() {
  case "$1" in
    on)  raspi-config nonint do_overlayfs 0 ;;   # 0 = enable (root read-only, RAM overlay)
    off) raspi-config nonint do_overlayfs 1 ;;
  esac
  echo "overlay $1 – reboot needed"
}
if [[ "${1:-}" == overlay-on ]]; then overlay on; exit 0; fi
if [[ "${1:-}" == overlay-off ]]; then overlay off; exit 0; fi

# AP_PSK set -> own hotspot; NO_AP=1 -> skip it (image build, hotspot comes
# from /boot/firmware/zvukar/settings.txt there)
if [[ ${NO_AP:-0} != 1 ]]; then
: "${AP_PSK:?set AP_PSK (or NO_AP=1)}"

# 1) Own hotspot when home Wi-Fi is not around (in the car).
#    Home Wi-Fi gets higher autoconnect priority; AP is the fallback.
HOME_CON=$(nmcli -t -f NAME,TYPE con show | awk -F: '$2=="802-11-wireless" && $1!="audi-dsp-ap"{print $1; exit}')
[[ -n "$HOME_CON" ]] && nmcli con mod "$HOME_CON" connection.autoconnect-priority 10 connection.autoconnect-retries 2
nmcli con delete audi-dsp-ap >/dev/null 2>&1 || true
nmcli con add type wifi ifname wlan0 con-name audi-dsp-ap ssid audi-dsp \
  802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 \
  ipv4.method shared ipv4.addresses 10.42.0.1/24 ipv6.method disabled \
  wifi-sec.key-mgmt wpa-psk wifi-sec.psk "$AP_PSK" \
  connection.autoconnect yes connection.autoconnect-priority 0 >/dev/null
echo "hotspot audi-dsp configured (fallback)"
fi

# 2) Fast boot: drop services not needed in the car.
touch /etc/cloud/cloud-init.disabled
for u in apt-daily.timer apt-daily-upgrade.timer man-db.timer e2scrub_reap.service \
         NetworkManager-wait-online.service ModemManager.service keyboard-setup.service \
         triggerhappy.service triggerhappy.socket dphys-swapfile.service rpi-eeprom-update.service \
         systemd-networkd-wait-online.service cups.service avahi-daemon.socket; do
  systemctl disable "$u" >/dev/null 2>&1 || true
done
systemctl mask NetworkManager-wait-online.service >/dev/null 2>&1 || true
# keep avahi-daemon.service itself (audi-dsp.local), only socket activation off
systemctl enable avahi-daemon.service >/dev/null 2>&1 || true

grep -q '^# audi-dsp fastboot' "$CFG" || cat >> "$CFG" <<'EOF'

# audi-dsp fastboot
[all]
disable_splash=1
boot_delay=0
initial_turbo=30
EOF
grep -qw quiet "$CMD" || sed -i '1 s/$/ quiet loglevel=3/' "$CMD"

# 3) Journal in RAM only (fewer SD writes, fine with hard power-off)
mkdir -p /etc/systemd/journald.conf.d
printf '[Journal]\nStorage=volatile\nRuntimeMaxUse=16M\n' > /etc/systemd/journald.conf.d/audi-dsp.conf

echo "car mode done – reboot, then check: systemd-analyze; systemd-analyze critical-chain"
