#!/bin/bash
# shellcheck disable=SC2016  # literal ${...} patterns are grepped on purpose
# Dry run: check config.env and the files the build copies, no root needed.
#   pi/image/check_config.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
err=0
bad() { echo "config: $*" >&2; err=1; }

# config.env must be plain KEY=value (it is sourced)
while IFS= read -r line || [[ -n $line ]]; do
  [[ -z $line || $line == \#* ]] && continue
  [[ $line =~ ^[A-Z_][A-Z0-9_]*=(\"[^\"\`\$]*\"|[^\"\`\$\;\&\|\ ]*)$ ]] || bad "not KEY=value: $line"
done <"$HERE/config.env"
# shellcheck source=config.env source-path=SCRIPTDIR
. "$HERE/config.env"

[[ $BASE_URL =~ ^https://downloads\.raspberrypi\.com/raspios_lite_arm64/images/.+-arm64-lite\.img\.xz$ ]] \
  || bad "BASE_URL must be a Raspberry Pi OS Lite arm64 .img.xz from downloads.raspberrypi.com"
[[ $BASE_URL == *trixie* ]] || bad "BASE_URL: the setup scripts expect trixie (Debian 13)"
[[ $BASE_SHA256 =~ ^[0-9a-f]{64}$ ]] || bad "BASE_SHA256 must be 64 hex chars"
[[ $IMAGE_NAME =~ ^[a-z0-9][a-z0-9.-]*$ ]] || bad "IMAGE_NAME"
[[ $EXTRA_MB =~ ^[0-9]+$ && $EXTRA_MB -ge 256 ]] || bad "EXTRA_MB >= 256"
[[ $ZVUKAR_USER =~ ^[a-z][a-z0-9-]*$ ]] || bad "ZVUKAR_USER"

# every package the setup scripts would apt-get install must be preinstalled
need=$(sed -n '/^PKGS=(/,/^)/p' "$REPO/pi/setup_bt_audio.sh" | sed '1d;$d' | tr -s ' \n' '\n')
need+=$'\n'$(grep -o 'for p in [a-z0-9 .-]*; do' "$REPO/pi/setup_dsp.sh" | sed 's/for p in //; s/; do//' | tr ' ' '\n')
need+=$'\noverlayroot'
for p in $need; do
  [[ " $PACKAGES " == *" $p "* ]] || bad "package $p is installed by the setup scripts but missing in PACKAGES (first boot would need network)"
done

for f in pi/setup_bt_audio.sh pi/setup_dsp.sh pi/setup_car_mode.sh pi/setup_fast_boot.sh \
         pi/dsp/zvukar.py pi/dsp/zvukar_save.py pi/dsp/zvukar_wifi_watch.sh pi/dsp/zvukar_diag.sh \
         docs/zvukar_profily.json \
         pi/image/files/boot/zvukar/settings.txt \
         pi/image/files/usr/local/sbin/zvukar-firstboot pi/image/files/usr/local/sbin/zvukar-bootcfg \
         pi/image/files/etc/systemd/system/zvukar-firstboot.service \
         pi/image/files/etc/systemd/system/zvukar-bootcfg.service \
         pi/image/files/etc/systemd/system/zvukar-bootcfg-early.service; do
  [[ -f $REPO/$f ]] || bad "missing $f"
done
python3 -c 'import json,sys; json.load(open(sys.argv[1]))' "$REPO/docs/zvukar_profily.json" || bad "profiles json"

# setup scripts must take the user / name / hostname from the environment
grep -q 'TARGET_USER="${ZVUKAR_USER:-' "$REPO/pi/setup_bt_audio.sh" || bad "setup_bt_audio.sh: TARGET_USER not from ZVUKAR_USER"
grep -q 'BT_NAME="${BT_NAME:-' "$REPO/pi/setup_bt_audio.sh" || bad "setup_bt_audio.sh: BT_NAME not from env"
grep -q 'HOSTNAME_WANTED="${ZVUKAR_HOSTNAME:-' "$REPO/pi/setup_bt_audio.sh" || bad "setup_bt_audio.sh: hostname not from env"
grep -q 'NO_AP' "$REPO/pi/setup_car_mode.sh" || bad "setup_car_mode.sh: no NO_AP switch"

# no personal data in what goes into the image
# owner-specific strings come from a gitignored file (never committed); keys are always checked
DENY_FILE="${ZVUKAR_DENY_FILE:-$REPO/.secrets/publish_denylist.txt}"
leak=$(grep -rIlE 'BEGIN (OPENSSH|RSA) PRIVATE' \
  "$REPO/pi/image/files" "$REPO/pi/image/config.env" "$REPO/docs/zvukar_profily.json" 2>/dev/null || true)
if [[ -s $DENY_FILE ]]; then
  leak+=$(grep -rIlF -f "$DENY_FILE" \
    "$REPO/pi/image/files" "$REPO/pi/image/config.env" "$REPO/docs/zvukar_profily.json" 2>/dev/null || true)
fi
[[ -z $leak ]] || bad "personal data in: $leak"
# the settings template ships with no network, key or password filled in
if grep -nE '^(WIFI_SSID|WIFI_PSK|HOTSPOT_PSK|SSH_KEY|PASSWORD_HASH)=.' "$REPO/pi/image/files/boot/zvukar/settings.txt"; then
  bad "settings.txt template has a secret filled in"
fi
grep -qx 'SSH=0' "$REPO/pi/image/files/boot/zvukar/settings.txt" || bad "settings.txt: SSH must default to 0"
if grep -qiE '"priority_device" *: *"[0-9a-f]{2}:' "$REPO/docs/zvukar_profily.json"; then bad "priority phone MAC in profiles"; fi

if ((err)); then echo "check_config: FAILED" >&2; exit 1; fi
echo "check_config: ok"
