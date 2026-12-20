#!/bin/bash
# audi-dsp: faster boot -> music sooner after engine start.
# Plan, measurements and sources: docs/RYCHLY_START_PI.md
#
#   sudo bash setup_fast_boot.sh apply    # idempotent, run as often as you like
#   sudo bash setup_fast_boot.sh undo     # revert everything this script did
#   sudo bash setup_fast_boot.sh status   # show what is applied
#
# Root fs parts need the overlay OFF (setup_car_mode.sh overlay-off + reboot).
# Boot partition parts (config.txt, cmdline.txt, kernel8.img) are on
# /boot/firmware and are remounted rw for the edit.
#
# Knobs (env):
#   UNCOMPRESSED_KERNEL=0  keep the gzip kernel8.img (firmware gunzip ~2.5 s)
#   SLIM_INITRAMFS=0       keep udev hwdb.bin in the initramfs
#   ONLY_BOOT=1            only edit CFG / CMD / KERNEL (used by tests)
#   CFG, CMD, KERNEL       file paths (tests point them at copies)
set -euo pipefail

ACTION=${1:-apply}
BOOT=${BOOT:-/boot/firmware}
CFG=${CFG:-$BOOT/config.txt}
CMD=${CMD:-$BOOT/cmdline.txt}
KERNEL=${KERNEL:-$BOOT/kernel8.img}
ONLY_BOOT=${ONLY_BOOT:-0}
UNCOMPRESSED_KERNEL=${UNCOMPRESSED_KERNEL:-1}
SLIM_INITRAMFS=${SLIM_INITRAMFS:-1}
ZUSER=${ZUSER:-pi}
STATE_DIR=${STATE_DIR:-/etc/audi-dsp-fastboot}
STATE=$STATE_DIR/state

TAG='#audi-dsp-fastboot# '
BEGIN='# >>> audi-dsp fastboot (pi/setup_fast_boot.sh)'
END='# <<< audi-dsp fastboot'
# config.txt lines we switch off (commented out with $TAG, values in our block)
CFG_OVERRIDE_RE='^(camera_auto_detect=|display_auto_detect=|max_framebuffers=|dtoverlay=vc4-(f)?kms-v3d)'
CMD_ADD=(fsck.mode=skip logo.nologo)
CMD_DROP_RE='^console=(serial0|ttyS0|ttyAMA0|ttyS1)'

# root fs parts
GENERATORS=(rpi-swap-generator zram-generator cloud-init-generator)
SYS_UNITS=(cloud-init-local.service cloud-init-main.service cloud-init-network.service
           cloud-config.service cloud-final.service cloud-init-hotplugd.socket
           sshswitch.service console-setup.service keyboard-setup.service udisks2.service
           dpkg-db-backup.timer e2scrub_all.timer fstrim.timer logrotate.timer man-db.timer
           apt-daily.timer apt-daily-upgrade.timer)
USER_UNITS=(filter-chain.service mpris-proxy.service gpg-agent.socket gpg-agent-ssh.socket
            gpg-agent-extra.socket gpg-agent-browser.socket dirmngr.socket keyboxd.socket
            ssh-agent.socket)
NM_DROPIN=/etc/systemd/system/NetworkManager.service.d/50-audi-dsp-fastboot.conf
WP_CONF_NAME=45-audi-dsp-fastboot.conf
HWDB_HOOK=/etc/initramfs-tools/hooks/zz-audi-dsp-fastboot
KERNEL_HOOK=/etc/kernel/postinst.d/z90-audi-dsp-unzip-kernel

log() { echo "== $*"; }
die() { echo "ERROR: $*" >&2; exit 1; }

# portable in-place sed (GNU on the Pi, BSD in tests on the Mac); keeps owner/mode
sed_inplace() {
  local f=$1; shift
  sed -E "$@" "$f" >"$f.fastboot-tmp"
  cat "$f.fastboot-tmp" >"$f"
  rm -f "$f.fastboot-tmp"
}

# ---------------------------------------------------------------- config.txt
cfg_strip_block() {
  sed_inplace "$1" "/^# >>> audi-dsp fastboot/,/^# <<< audi-dsp fastboot/d"
  # drop trailing empty lines left behind by the block
  awk 'NF{for(;n>0;n--)print "";print;next}{n++}' "$1" >"$1.fastboot-tmp"
  cat "$1.fastboot-tmp" >"$1"; rm -f "$1.fastboot-tmp"
}

cfg_apply() {
  local f=$1
  [[ -f $f ]] || die "$f not found"
  sed_inplace "$f" "s/${CFG_OVERRIDE_RE}/${TAG}\\1/"
  cfg_strip_block "$f"
  cat >>"$f" <<EOF

$BEGIN
# headless car unit: no camera/display probing, no framebuffer (no HDMI EDID retries)
[all]
camera_auto_detect=0
display_auto_detect=0
max_framebuffers=0
force_eeprom_read=0
disable_splash=1
boot_delay=0
$END
EOF
}

cfg_undo() {
  local f=$1
  [[ -f $f ]] || return 0
  cfg_strip_block "$f"
  sed_inplace "$f" "s/^${TAG}//"
}

# --------------------------------------------------------------- cmdline.txt
# state next to cmdline.txt: "added <tok>" / "removed <tok>"
cmd_apply() {
  local f=$1 st="$1.fastboot-state" t a keep found
  local -a toks out=()
  [[ -f $f ]] || die "$f not found"
  read -r -a toks <"$f"
  for t in "${toks[@]}"; do
    if [[ $t =~ $CMD_DROP_RE ]]; then
      grep -qxF "removed $t" "$st" 2>/dev/null || echo "removed $t" >>"$st"
    else
      out+=("$t")
    fi
  done
  for a in "${CMD_ADD[@]}"; do
    found=0
    for keep in "${out[@]}"; do if [[ $keep == "$a" ]]; then found=1; fi; done
    if [[ $found == 0 ]]; then
      out+=("$a")
      grep -qxF "added $a" "$st" 2>/dev/null || echo "added $a" >>"$st"
    fi
  done
  printf '%s\n' "${out[*]}" >"$f"
}

cmd_undo() {
  local f=$1 st="$1.fastboot-state" t kind tok
  local -a toks out=() back=()
  [[ -f $f && -f $st ]] || return 0
  read -r -a toks <"$f"
  for t in "${toks[@]}"; do
    grep -qxF "added $t" "$st" || out+=("$t")
  done
  while read -r kind tok; do
    if [[ $kind == removed ]]; then back+=("$tok"); fi
  done <"$st"
  printf '%s\n' "${back[*]+${back[*]} }${out[*]}" >"$f"
  rm -f "$st"
}

# ------------------------------------------------------------- kernel8.img
is_gzip() { [[ "$(od -An -tx1 -N2 "$1" | tr -d ' \n')" == 1f8b ]]; }

kernel_apply() {
  local k=$1
  [[ -f $k ]] || { echo "   $k not found, skip"; return 0; }
  if is_gzip "$k"; then
    gzip -dc "$k" >"$k.fastboot-tmp"
    [[ -s $k.fastboot-tmp ]] || die "unpacking $k failed"
    cat "$k.fastboot-tmp" >"$k"; rm -f "$k.fastboot-tmp"
    echo "   $k unpacked ($(wc -c <"$k" | tr -d ' ') bytes)"
  else
    echo "   $k already uncompressed"
  fi
}

kernel_undo() {
  local k=$1
  [[ -f $k ]] || return 0
  if ! is_gzip "$k"; then
    gzip -9 -n -c "$k" >"$k.fastboot-tmp"
    cat "$k.fastboot-tmp" >"$k"; rm -f "$k.fastboot-tmp"
    echo "   $k gzip again"
  fi
}

# ------------------------------------------------------------- root fs parts
state_add() {
  mkdir -p "$STATE_DIR"
  if ! grep -qxF "$1" "$STATE" 2>/dev/null; then echo "$1" >>"$STATE"; fi
}

user_home() { getent passwd "$ZUSER" | cut -d: -f6; }

root_apply() {
  log "systemd generators (each daemon-reload re-runs them, NetworkManager does one at boot)"
  mkdir -p /etc/systemd/system-generators
  for g in "${GENERATORS[@]}"; do
    [[ -e /usr/lib/systemd/system-generators/$g ]] || continue
    if [[ -e /etc/systemd/system-generators/$g || -L /etc/systemd/system-generators/$g ]]; then continue; fi
    ln -s /dev/null "/etc/systemd/system-generators/$g"
    state_add "gen $g"; echo "   masked $g"
  done

  log "system units not needed in the car"
  for u in "${SYS_UNITS[@]}"; do
    if [[ "$(systemctl is-enabled "$u" 2>/dev/null || true)" == enabled ]]; then
      if systemctl disable "$u" >/dev/null 2>&1; then state_add "unit $u"; echo "   disabled $u"; fi
    fi
  done

  log "NetworkManager in the background (not needed for music)"
  mkdir -p "$(dirname "$NM_DROPIN")"
  cat >"$NM_DROPIN" <<'EOF'
# audi-dsp: managed by pi/setup_fast_boot.sh
# NM is not on the music path; let bluetooth + PipeWire win the CPU at boot.
[Service]
Nice=10
CPUWeight=20
IOWeight=20
EOF

  log "user units (all users): empty filter-chain, mpris-proxy, gpg/ssh agent sockets"
  for u in "${USER_UNITS[@]}"; do
    if [[ "$(systemctl --global is-enabled "$u" 2>/dev/null || true)" == enabled ]]; then
      if systemctl --global disable "$u" >/dev/null 2>&1; then state_add "uunit $u"; echo "   disabled $u"; fi
    fi
  done

  local home; home=$(user_home)
  if [[ -n $home && -d $home ]]; then
    log "WirePlumber: no camera / MIDI / portal monitors"
    local d=$home/.config/wireplumber/wireplumber.conf.d
    mkdir -p "$d"
    cat >"$d/$WP_CONF_NAME" <<'EOF'
# audi-dsp: managed by pi/setup_fast_boot.sh
# Headless car unit: skip camera (v4l2/libcamera), MIDI and portal probing so
# the Bluetooth A2DP endpoints register sooner after boot.
wireplumber.profiles = {
  main = {
    hardware.video-capture = disabled
    monitor.v4l2 = disabled
    monitor.libcamera = disabled
    monitor.alsa-midi = disabled
    monitor.bluez-midi = disabled
    support.portal-permissionstore = disabled
    script.client.access-portal = disabled
  }
}
EOF
    chown -R "$ZUSER:" "$home/.config/wireplumber"
  fi

  if [[ $SLIM_INITRAMFS == 1 ]]; then
    log "initramfs without udev hwdb.bin (13.7 MB of 40 MB, not needed to mount root)"
    cat >"$HWDB_HOOK" <<'EOF'
#!/bin/sh
# audi-dsp: managed by pi/setup_fast_boot.sh
PREREQ=""
prereqs() { echo "$PREREQ"; }
case "$1" in prereqs) prereqs; exit 0 ;; esac
rm -f "${DESTDIR}/usr/lib/udev/hwdb.bin" "${DESTDIR}/etc/udev/hwdb.bin"
EOF
    chmod 755 "$HWDB_HOOK"
    update-initramfs -u -k "$(uname -r)"
  fi

  if [[ $UNCOMPRESSED_KERNEL == 1 ]]; then
    log "kernel hook: keep kernel8.img uncompressed after kernel updates"
    mkdir -p "$(dirname "$KERNEL_HOOK")"
    cat >"$KERNEL_HOOK" <<EOF
#!/bin/sh
# audi-dsp: managed by pi/setup_fast_boot.sh (runs after z50-raspi-firmware)
K=$KERNEL
[ -f "\$K" ] || exit 0
[ "\$(od -An -tx1 -N2 "\$K" | tr -d ' \\n')" = 1f8b ] || exit 0
gzip -dc "\$K" > "\$K.fastboot-tmp" && [ -s "\$K.fastboot-tmp" ] && cat "\$K.fastboot-tmp" > "\$K"
rm -f "\$K.fastboot-tmp"
sync
EOF
    chmod 755 "$KERNEL_HOOK"
  fi
  systemctl daemon-reload
}

root_undo() {
  local kind name home
  if [[ -f $STATE ]]; then
    while read -r kind name; do
      case $kind in
        gen)   rm -f "/etc/systemd/system-generators/$name"; echo "   unmasked $name" ;;
        unit)  systemctl enable "$name" >/dev/null 2>&1 || true; echo "   enabled $name" ;;
        uunit) systemctl --global enable "$name" >/dev/null 2>&1 || true; echo "   enabled (user) $name" ;;
      esac
    done <"$STATE"
    rm -f "$STATE"
  fi
  rm -f "$NM_DROPIN" "$KERNEL_HOOK"
  rmdir "$(dirname "$NM_DROPIN")" 2>/dev/null || true
  home=$(user_home)
  if [[ -n $home ]]; then rm -f "$home/.config/wireplumber/wireplumber.conf.d/$WP_CONF_NAME"; fi
  if [[ -f $HWDB_HOOK ]]; then
    rm -f "$HWDB_HOOK"
    update-initramfs -u -k "$(uname -r)"
  fi
  systemctl daemon-reload
}

# --------------------------------------------------------------------- main
BOOT_WAS_RO=0
boot_rw() {
  [[ $ONLY_BOOT == 1 ]] && return 0
  if grep -q '^ro' <<<"$(findmnt -n -o OPTIONS "$BOOT")"; then
    BOOT_WAS_RO=1; mount -o remount,rw "$BOOT"
  fi
}
boot_restore() {
  sync
  if [[ $BOOT_WAS_RO == 1 ]]; then mount -o remount,ro "$BOOT" || true; fi
}

need_root_fs() {
  [[ $EUID == 0 ]] || die "run as root (sudo)"
  if [[ "$(findmnt -n -o FSTYPE /)" == overlay ]]; then
    die "overlay is on, changes would be lost. Run: sudo bash setup_car_mode.sh overlay-off && sudo reboot"
  fi
}

status() {
  echo "config.txt block: $(grep -c "^# >>> audi-dsp fastboot" "$CFG" 2>/dev/null || true)"
  echo "config.txt switched off: $(grep -c "^${TAG}" "$CFG" 2>/dev/null || true) line(s)"
  echo "cmdline: $(cat "$CMD" 2>/dev/null)"
  if [[ -f $KERNEL ]]; then
    if is_gzip "$KERNEL"; then echo "kernel8.img: gzip"; else echo "kernel8.img: uncompressed"; fi
  fi
  if [[ -f $STATE ]]; then echo "root fs state:"; sed 's/^/   /' "$STATE"; fi
  if [[ -f $NM_DROPIN ]]; then echo "NetworkManager drop-in: yes"; fi
  if [[ -f $HWDB_HOOK ]]; then echo "initramfs hwdb hook: yes"; fi
  ls -la "$BOOT"/initramfs8 2>/dev/null || true
  return 0
}

case $ACTION in
  apply)
    [[ $ONLY_BOOT == 1 ]] || need_root_fs
    boot_rw; trap boot_restore EXIT
    log "config.txt ($CFG)"; cfg_apply "$CFG"
    log "cmdline.txt ($CMD)"; cmd_apply "$CMD"; echo "   $(cat "$CMD")"
    if [[ $UNCOMPRESSED_KERNEL == 1 ]]; then log "kernel8.img"; kernel_apply "$KERNEL"; fi
    [[ $ONLY_BOOT == 1 ]] || root_apply
    log "done. Reboot, then measure: systemd-analyze; sudo vclog --msg | grep -E 'Starting ARM|kernel8'"
    ;;
  undo)
    [[ $ONLY_BOOT == 1 ]] || need_root_fs
    boot_rw; trap boot_restore EXIT
    log "config.txt"; cfg_undo "$CFG"
    log "cmdline.txt"; cmd_undo "$CMD"
    log "kernel8.img"; kernel_undo "$KERNEL"
    [[ $ONLY_BOOT == 1 ]] || root_undo
    log "undone. Reboot."
    ;;
  status) status ;;
  *) die "usage: $0 apply|undo|status" ;;
esac
