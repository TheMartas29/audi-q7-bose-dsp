#!/bin/bash
# Build the zvukar Raspberry Pi image: stock Raspberry Pi OS Lite (pinned in
# config.env) + preinstalled packages + the zvukar files + a first-boot
# service that runs the normal pi/setup_*.sh scripts on the Pi.
#
#   sudo pi/image/build.sh [--out DIR] [--work DIR] [--version V] [--keep]
#
# Needs: Linux, root, curl, xz, sfdisk, losetup, e2fsck, resize2fs, chroot.
# On an x86_64 host also qemu-user-static with binfmt (package
# qemu-user-binfmt / qemu-user-static on Debian/Ubuntu); on arm64 (Pi, GitHub
# ubuntu-24.04-arm) it runs natively.
# Output: DIR/<IMAGE_NAME>-<version>.img.xz and .sha256
set -euo pipefail

HERE=$(cd "$(dirname "$0")" && pwd)
REPO=$(cd "$HERE/../.." && pwd)
OUT=$HERE/out
WORK=$HERE/work
VERSION=""
KEEP=0
while (($#)); do
  case $1 in
    --out) OUT=$2; shift 2 ;;
    --work) WORK=$2; shift 2 ;;
    --version) VERSION=$2; shift 2 ;;
    --keep) KEEP=1; shift ;;
    *) echo "unknown option $1" >&2; exit 2 ;;
  esac
done

# shellcheck source=config.env source-path=SCRIPTDIR
. "$HERE/config.env"
"$HERE/check_config.sh"
[[ $EUID -eq 0 ]] || { echo "run as root (sudo)" >&2; exit 1; }
[[ $(uname -s) == Linux ]] || { echo "Linux only" >&2; exit 1; }
if [[ -z $VERSION ]]; then
  VERSION=$(git -C "$REPO" describe --tags --always --dirty 2>/dev/null || date -u +%Y%m%d)
fi
NAME=$IMAGE_NAME-$VERSION
ARCH=$(uname -m)
if [[ $ARCH != aarch64 && ! -e /proc/sys/fs/binfmt_misc/qemu-aarch64 ]]; then
  echo "host is $ARCH: install qemu-user-static (binfmt qemu-aarch64) first" >&2; exit 1
fi

log() { printf '\n== %s\n' "$*"; }
mkdir -p "$WORK" "$OUT"
BASE=$WORK/$(basename "$BASE_URL")
IMG=$WORK/$NAME.img
MNT=$WORK/mnt
LOOP=""

cleanup() {
  set +e
  for m in dev/pts dev proc sys run boot/firmware ""; do
    mountpoint -q "$MNT/$m" && umount -l "$MNT/$m"
  done
  [[ -n $LOOP ]] && losetup -d "$LOOP"
  [[ $KEEP == 1 ]] || rm -f "$IMG"
}
trap cleanup EXIT

log "base image"
if [[ ! -f $BASE ]] || ! echo "$BASE_SHA256  $BASE" | sha256sum -c --quiet - 2>/dev/null; then
  curl -fL --retry 3 -o "$BASE.part" "$BASE_URL"
  mv "$BASE.part" "$BASE"
fi
echo "$BASE_SHA256  $BASE" | sha256sum -c -

log "unpack + grow root partition by ${EXTRA_MB} MB"
xz -dc "$BASE" >"$IMG"
truncate -s +"${EXTRA_MB}M" "$IMG"
echo ", +" | sfdisk -q --no-reread -N 2 "$IMG"
LOOP=$(losetup -fP --show "$IMG")
e2fsck -pf "${LOOP}p2" || [[ $? -le 1 ]]
resize2fs "${LOOP}p2"

log "mount"
mkdir -p "$MNT"
mount "${LOOP}p2" "$MNT"
mount "${LOOP}p1" "$MNT/boot/firmware"
mount -t proc proc "$MNT/proc"
mount -t sysfs sys "$MNT/sys"
mount --bind /dev "$MNT/dev"
mount --bind /dev/pts "$MNT/dev/pts"
mount -t tmpfs tmpfs "$MNT/run"
cp "$MNT/etc/resolv.conf" "$WORK/resolv.conf.orig" 2>/dev/null || true
rm -f "$MNT/etc/resolv.conf"; cp -L /etc/resolv.conf "$MNT/etc/resolv.conf"

in_chroot() { chroot "$MNT" /usr/bin/env -i PATH=/usr/sbin:/usr/bin:/sbin:/bin \
  DEBIAN_FRONTEND=noninteractive LANG=C.UTF-8 "$@"; }

log "packages (no service starts, no initramfs rebuild: the first boot does it)"
printf '#!/bin/sh\nexit 101\n' >"$MNT/usr/sbin/policy-rc.d"; chmod 755 "$MNT/usr/sbin/policy-rc.d"
in_chroot dpkg-divert --quiet --local --rename --add /usr/sbin/update-initramfs
printf '#!/bin/sh\necho "update-initramfs skipped in image build"\n' >"$MNT/usr/sbin/update-initramfs"
chmod 755 "$MNT/usr/sbin/update-initramfs"
in_chroot apt-get update
# shellcheck disable=SC2086
in_chroot apt-get install -y --no-install-recommends $PACKAGES
in_chroot apt-get clean
rm -f "$MNT/usr/sbin/update-initramfs"
in_chroot dpkg-divert --quiet --local --rename --remove /usr/sbin/update-initramfs
rm -f "$MNT/usr/sbin/policy-rc.d"

log "zvukar files"
S=$MNT/opt/zvukar-setup
rm -rf "$S"; install -d "$S/dsp"
install -m 644 "$REPO"/pi/setup_bt_audio.sh "$REPO"/pi/setup_dsp.sh \
  "$REPO"/pi/setup_car_mode.sh "$REPO"/pi/setup_fast_boot.sh "$S/"
# program files only (no tests, no protocol docs)
for f in "$REPO"/pi/dsp/*.py "$REPO"/pi/dsp/*.sh; do install -m 644 "$f" "$S/dsp/"; done
install -m 644 "$REPO/docs/zvukar_profily.json" "$S/dsp/profiles.json"
printf 'ZVUKAR_USER=%s\n' "$ZVUKAR_USER" >"$S/image.env"
(cd "$HERE/files" && find etc usr -type f) | while read -r f; do
  install -D -m "$(if [[ $f == usr/local/sbin/* ]]; then echo 755; else echo 644; fi)" \
    "$HERE/files/$f" "$MNT/$f"
done
install -d "$MNT/boot/firmware/zvukar"
install -m 644 "$HERE/files/boot/zvukar/settings.txt" "$MNT/boot/firmware/zvukar/settings.txt"
echo "$VERSION" >"$MNT/etc/zvukar-image-version"

log "system setup"
in_chroot systemctl enable zvukar-bootcfg-early.service zvukar-bootcfg.service zvukar-firstboot.service
# userconfig would rename "pi" (our audio user) on the console; the Raspberry
# Pi Imager customisation (cloud-init) keeps working
in_chroot systemctl disable userconfig.service || true
in_chroot usermod -s /bin/bash "$ZVUKAR_USER"
in_chroot passwd -l "$ZVUKAR_USER" >/dev/null

log "scrub"
rm -f "$MNT/etc/resolv.conf"
if [[ -e $WORK/resolv.conf.orig || -L $WORK/resolv.conf.orig ]]; then cp -P "$WORK/resolv.conf.orig" "$MNT/etc/resolv.conf"; fi
rm -rf "$MNT"/var/lib/apt/lists/* "$MNT"/var/cache/apt/*.bin "$MNT"/var/cache/debconf/*-old \
  "$MNT"/root/.bash_history "$MNT"/tmp/* "$MNT"/var/tmp/*
rm -f "$MNT"/etc/ssh/ssh_host_*
find "$MNT/var/log" -type f -exec truncate -s 0 {} +

log "validate"
"$HERE/validate_rootfs.sh" "$MNT" "$MNT/boot/firmware"

log "unmount + compress"
for m in dev/pts dev proc sys run boot/firmware ""; do umount "$MNT/$m"; done
e2fsck -pf "${LOOP}p2" || [[ $? -le 1 ]]
losetup -d "$LOOP"; LOOP=""
xz -T0 -6 -c "$IMG" >"$OUT/$NAME.img.xz"
(cd "$OUT" && sha256sum "$NAME.img.xz" >"$NAME.img.xz.sha256")
ls -l "$OUT/$NAME.img.xz"
cat "$OUT/$NAME.img.xz.sha256"
