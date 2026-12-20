#!/bin/bash
# Check a mounted, built image before it is compressed (build.sh runs it).
#   sudo pi/image/validate_rootfs.sh <root mount> <boot mount>
# Fails on: missing packages or files, first-boot service not enabled, and
# anything personal or machine specific left in the image.
set -euo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
R=${1:?root mount}; B=${2:?boot mount}
# shellcheck source=config.env source-path=SCRIPTDIR
. "$HERE/config.env"
err=0
bad() { echo "validate: $*" >&2; err=1; }

for p in $PACKAGES; do
  st=$(dpkg-query --admindir="$R/var/lib/dpkg" -W -f='${Status}' "$p" 2>/dev/null || true)
  [[ $st == 'install ok installed' ]] || bad "package $p not installed"
done

for f in opt/zvukar-setup/setup_bt_audio.sh opt/zvukar-setup/setup_dsp.sh opt/zvukar-setup/setup_car_mode.sh \
         opt/zvukar-setup/setup_fast_boot.sh opt/zvukar-setup/image.env opt/zvukar-setup/dsp/zvukar.py \
         opt/zvukar-setup/dsp/profiles.json usr/local/sbin/zvukar-firstboot usr/local/sbin/zvukar-bootcfg \
         etc/zvukar-image-version etc/default/zvukar-wifi-watch \
         etc/systemd/system/bt-car-agent.service.d/zvukar-image.conf; do
  [[ -f $R/$f ]] || bad "missing /$f"
done
[[ -x $R/usr/local/sbin/zvukar-firstboot && -x $R/usr/local/sbin/zvukar-bootcfg ]] || bad "zvukar scripts not executable"
[[ -f $B/zvukar/settings.txt ]] || bad "missing boot/zvukar/settings.txt"
[[ -L $R/etc/systemd/system/multi-user.target.wants/zvukar-firstboot.service ]] || bad "zvukar-firstboot not enabled"
[[ -L $R/etc/systemd/system/multi-user.target.wants/zvukar-bootcfg.service ]] || bad "zvukar-bootcfg not enabled"
[[ -L $R/etc/systemd/system/sysinit.target.wants/zvukar-bootcfg-early.service ]] || bad "zvukar-bootcfg-early not enabled"
[[ ! -e $R/etc/systemd/system/multi-user.target.wants/userconfig.service ]] || bad "userconfig still enabled (would rename $ZVUKAR_USER)"
[[ ! -e $R/var/lib/zvukar/firstboot.done ]] || bad "firstboot already marked done"
[[ ! -e $R/usr/sbin/policy-rc.d ]] || bad "policy-rc.d left behind"
[[ ! -e $R/usr/sbin/update-initramfs.distrib ]] || bad "update-initramfs still diverted"
grep -q 'skipped in image build' "$R/usr/sbin/update-initramfs" 2>/dev/null && bad "update-initramfs is the build stub"
grep -q 'overlayroot=' "$B/cmdline.txt" && bad "overlay already on in cmdline.txt (first boot must run writable)"

line=$(grep "^$ZVUKAR_USER:" "$R/etc/passwd" || true)
[[ $line == *:/bin/bash ]] || bad "$ZVUKAR_USER shell is not /bin/bash"
pw=$(grep "^$ZVUKAR_USER:" "$R/etc/shadow" | cut -d: -f2)
[[ $pw == '!'* || $pw == '*'* ]] || bad "$ZVUKAR_USER has a usable password in the image"

# nothing personal or machine specific
compgen -G "$R/etc/ssh/ssh_host_*" >/dev/null && bad "ssh host keys in the image"
keys=$(find "$R/home" "$R/root" -name authorized_keys 2>/dev/null)
[[ -z $keys ]] || bad "authorized_keys in the image: $keys"
nm=$(find "$R/etc/NetworkManager/system-connections" -type f 2>/dev/null)
[[ -z $nm ]] || bad "saved Wi-Fi connections: $nm"
[[ -z $(find "$R/etc/netplan" -name '*.yaml' -newer "$R/etc/os-release" 2>/dev/null) ]] || bad "netplan files added"
bt=$(find "$R/var/lib/bluetooth" -mindepth 2 -maxdepth 2 2>/dev/null)
[[ -z $bt ]] || bad "paired Bluetooth devices: $bt"
[[ ! -e $B/zvukar/config.json ]] || bad "zvukar config.json (has the priority phone MAC) on the boot partition"
mid=$(cat "$R/etc/machine-id" 2>/dev/null || true)
[[ -z $mid || $mid == uninitialized ]] || bad "machine-id is set ($mid)"
lists=$(find "$R/var/lib/apt/lists" -maxdepth 1 -type f ! -name lock 2>/dev/null)
[[ -z $lists ]] || bad "apt lists left (image size)"
hits=""
# owner-specific strings come from a gitignored file passed via ZVUKAR_DENY_FILE (never committed)
if [[ -n ${ZVUKAR_DENY_FILE:-} && -s $ZVUKAR_DENY_FILE ]]; then
  hits=$(grep -rIlF -f "$ZVUKAR_DENY_FILE" "$R/etc" "$B" "$R/home" 2>/dev/null || true)
fi
[[ -z $hits ]] || bad "owner names in: $hits"
macs=$(grep -rIlE '([0-9A-Fa-f]{2}:){5}[0-9A-Fa-f]{2}' "$B/zvukar" "$R/opt/zvukar-setup/dsp/profiles.json" 2>/dev/null || true)
[[ -z $macs ]] || bad "MAC addresses in: $macs"

if ((err)); then echo "validate: FAILED" >&2; exit 1; fi
echo "validate: ok"
