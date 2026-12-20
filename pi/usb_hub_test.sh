#!/usr/bin/env bash
# =============================================================================
# usb_hub_test.sh - second USB sound card behind a hub: diagnostics + dwc_otg
# kernel parameter experiments (docs/USB_HUB_RESERSE.md).
#
# Runs ON the Pi as root. From the Mac:  tools/usb_hub_test_mac.sh <cmd> ...
#   status                          compact report (hubs/TT, cards, hw_ptr, dmesg)
#   apply speed1|nofiq|mask7|mask1|speed1+nofiq [--reboot]
#                                   put dwc_otg test params into cmdline.txt
#   revert [--reboot]               back to the cmdline.txt from before the tests
#   listen [seconds]                watch hw_ptr + new kernel errors (default 600)
#   wireplumber-nosuspend on|off    ALSA nodes never suspend (persists under overlay)
#
# Safety: only known-safe dwc_otg params are touched (Wi-Fi/ssh on the Zero 2 W
# is SDIO, not USB, so the Pi stays reachable whatever USB does). If it does not
# boot: SD card into the Mac, edit cmdline.txt on the "bootfs" volume (or copy
# cmdline.txt.orig-usbtest over it).
# =============================================================================
set -euo pipefail

CMDLINE=${USBTEST_CMDLINE:-/boot/firmware/cmdline.txt}
BACKUP=${USBTEST_BACKUP:-${CMDLINE%/*}/cmdline.txt.orig-usbtest}
BOOT_MNT=${USBTEST_BOOT_MNT:-/boot/firmware}
NO_REMOUNT=${USBTEST_NO_REMOUNT:-0}
LOCK=${USBTEST_LOCK:-/run/zvukar-boot.lock}        # shared with zvukar-save/diag
U=${ZVUKAR_USER:-${SUDO_USER:-pi}}
[[ $U == root ]] && U=pi

# the only params this script adds or removes
TEST_PARAM_RE='^dwc_otg\.(speed|fiq_enable|fiq_fsm_enable|fiq_fsm_mask)='

params_for() {
  case "$1" in
    speed1)       echo "dwc_otg.speed=1" ;;
    nofiq)        echo "dwc_otg.fiq_enable=0 dwc_otg.fiq_fsm_enable=0" ;;
    mask7)        echo "dwc_otg.fiq_fsm_mask=0x7" ;;
    mask1)        echo "dwc_otg.fiq_fsm_mask=0x1" ;;
    speed1+nofiq) echo "dwc_otg.speed=1 dwc_otg.fiq_enable=0 dwc_otg.fiq_fsm_enable=0" ;;
    *) return 1 ;;
  esac
}

# --- pure line editing (unit tested) -----------------------------------------
strip_test_params() {   # $1 line -> line without our params
  local out="" t toks
  read -ra toks <<<"$1"
  for t in ${toks[@]+"${toks[@]}"}; do
    [[ $t =~ $TEST_PARAM_RE ]] && continue
    out+="${out:+ }$t"
  done
  printf '%s\n' "$out"
}

with_params() {         # $1 line, $2 params -> stripped line + params
  local base
  base=$(strip_test_params "$1")
  printf '%s\n' "$base${2:+ $2}"
}

read_line() {           # validated single line of a cmdline file
  local f=$1 n
  [[ -f $f ]] || { echo "missing $f" >&2; return 1; }
  n=$(grep -c '' "$f" || true)
  [[ $n == 1 ]] || { echo "$f has $n lines, expected 1, refusing" >&2; return 1; }
  head -n1 "$f" | tr -d '\r'
}

validate_line() {
  local l=$1
  [[ $l != *$'\n'* ]] || { echo "invalid: multiple lines" >&2; return 1; }
  [[ " $l " == *" root="* ]] || { echo "invalid: no root=" >&2; return 1; }
  (( ${#l} >= 20 && ${#l} <= 1900 )) || { echo "invalid: length ${#l}" >&2; return 1; }
}

# --- /boot/firmware writes ---------------------------------------------------
rw_do() {   # run "$@" with the boot partition writable (it is ro under overlay)
  if [[ $NO_REMOUNT == 1 ]]; then "$@"; return; fi
  exec 9>"$LOCK"
  flock -w 20 9 || { echo "lock busy" >&2; return 1; }
  local was_ro=0 rc=0
  [[ $(findmnt -n -o OPTIONS "$BOOT_MNT") == ro* ]] && was_ro=1
  [[ $was_ro == 1 ]] && mount -o remount,rw "$BOOT_MNT"
  "$@" || rc=$?
  sync
  [[ $was_ro == 1 ]] && mount -o remount,ro "$BOOT_MNT"
  flock -u 9
  return $rc
}

write_line() {          # atomic: tmp + fsync + rename on the same FAT volume
  local f=$1 l=$2
  printf '%s\n' "$l" > "$f.new"
  sync
  mv -f "$f.new" "$f"
}

make_backup() {         # once; never overwrite an existing backup
  if [[ -e $BACKUP ]]; then
    echo "backup kept: $BACKUP"
  else
    cp -p "$CMDLINE" "$BACKUP"
    echo "backup created: $BACKUP"
  fi
}

show_diff() { diff <(tr ' ' '\n' <<<"$1") <(tr ' ' '\n' <<<"$2") | grep '^[<>]' || echo "(no change)"; }

maybe_reboot() {
  if [[ $1 == 1 ]]; then echo "rebooting..."; systemctl reboot; else echo "reboot needed: sudo reboot (or add --reboot)"; fi
}

cmd_apply() {
  local variant=${1:-} reboot=0 params old new
  [[ ${2:-} == --reboot ]] && reboot=1
  params=$(params_for "$variant") || { echo "variant: speed1|nofiq|mask7|mask1|speed1+nofiq" >&2; return 2; }
  old=$(read_line "$CMDLINE")
  validate_line "$old"
  new=$(with_params "$old" "$params")
  validate_line "$new"
  if [[ $new == "$old" ]]; then echo "already applied: $params"; return 0; fi
  rw_do make_backup
  rw_do write_line "$CMDLINE" "$new"
  [[ $(read_line "$CMDLINE") == "$new" ]] || { echo "write verify failed" >&2; return 1; }
  echo "cmdline.txt changes:"; show_diff "$old" "$new"
  maybe_reboot $reboot
}

cmd_revert() {
  local reboot=0 old new bak
  [[ ${1:-} == --reboot ]] && reboot=1
  old=$(read_line "$CMDLINE")
  new=$(strip_test_params "$old")
  if [[ -f $BACKUP ]]; then
    bak=$(read_line "$BACKUP")
    if [[ $(strip_test_params "$bak") == "$new" ]]; then
      new=$bak      # only our params differ: restore the backup exactly
    else
      echo "warning: cmdline.txt changed in other ways since the backup (overlay on/off?)," \
           "only removing the test params; backup left in $BACKUP" >&2
    fi
  else
    echo "no backup, only removing the test params" >&2
  fi
  validate_line "$new"
  if [[ $new == "$old" ]]; then echo "nothing to revert"; return 0; fi
  rw_do write_line "$CMDLINE" "$new"
  echo "cmdline.txt changes:"; show_diff "$old" "$new"
  maybe_reboot $reboot
}

# --- diagnostics -------------------------------------------------------------
as_user() {
  local uid; uid=$(id -u "$U")
  sudo -u "$U" XDG_RUNTIME_DIR="/run/user/$uid" DBUS_SESSION_BUS_ADDRESS="unix:path=/run/user/$uid/bus" "$@"
}

usb_cards() {   # card numbers of USB sound cards
  local d
  for d in /proc/asound/card[0-9]*; do
    [[ -f $d/usbid ]] && echo "${d##*card}"
  done
  return 0
}

pcm_state() {   # $1 card -> "pcmXp:STATE:hw_ptr" per playback substream
  local f st hp
  for f in /proc/asound/card"$1"/pcm*p/sub0/status; do
    [[ -f $f ]] || continue
    st=$(awk '$1=="state:"{print $2}' "$f"); hp=$(awk '$1=="hw_ptr"{print $3}' "$f")
    echo "$(basename "$(dirname "$(dirname "$f")")"):${st:-closed}:${hp:--}"
  done
}

cmd_status() {
  echo "== system: $(uname -m) $(uname -r)  throttled: $(vcgencmd get_throttled 2>/dev/null || echo n/a)"
  echo "== cmdline.txt"; cat "$CMDLINE"
  [[ -f $BACKUP ]] && echo "(test backup present: $BACKUP)"
  grep -nE '^[[:space:]]*dtoverlay=dwc2' "${CMDLINE%/*}/config.txt" 2>/dev/null && echo "(dwc2 overlay active, dwc_otg params ignored!)"
  echo "== overlay root: $(findmnt -n -o FSTYPE / 2>/dev/null)  boot: $(findmnt -n -o OPTIONS "$BOOT_MNT" 2>/dev/null | cut -d, -f1)"
  echo "== lsusb"; lsusb
  echo "== lsusb -t"; lsusb -t
  echo "== hubs (bDeviceProtocol 0=full-speed 1=Single TT 2=TT per port)"
  local d p alt
  for d in /sys/bus/usb/devices/*; do
    [[ -f $d/bDeviceClass && $(cat "$d/bDeviceClass") == 09 ]] || continue
    p=$(cat "$d/bDeviceProtocol")
    case $p in 00) p="0 full-speed/root";; 01) p="1 Single TT";; 02) p="2 TT per port (MTT)";; esac
    alt=$(cat "$d"/*:1.0/bAlternateSetting 2>/dev/null | tr -d ' ' | head -1)
    echo "  ${d##*/} $(cat "$d/idVendor"):$(cat "$d/idProduct") $(cat "$d/product" 2>/dev/null) speed=$(cat "$d/speed")M proto=$p alt=${alt:-?}"
  done
  echo "== /proc/asound/cards"; cat /proc/asound/cards
  echo "== usb playback hw_ptr (1 s apart)"
  local c a b
  for c in $(usb_cards); do
    a=$(pcm_state "$c" | tr '\n' ' '); sleep 1; b=$(pcm_state "$c" | tr '\n' ' ')
    echo "  card$c $(cat /proc/asound/card"$c"/id): $a-> $b"
  done
  echo "== dmesg (dwc|fsm|usb|xrun), last 40"
  dmesg | grep -iE "dwc|fsm|usb|xrun" | tail -40 || true
  echo "== services"
  local s
  for s in pipewire wireplumber zvukar zvukar-chain; do
    printf '  user %-14s %s\n' "$s" "$(as_user systemctl --user is-active "$s" 2>/dev/null || true)"
  done
  for s in zvukar-diag zvukar-wifi-watch; do
    printf '  sys  %-14s %s\n' "$s" "$(systemctl is-active "$s" 2>/dev/null || true)"
  done
}

ERR_RE='fsm|timed out|xrun|underrun|error|reset|disconnect|over-current|babble|halted|-71|-110'

dmesg_after() {   # kernel lines with timestamp > $1 (seconds)
  dmesg | awk -v t="$1" -F'[][]' '{ s=$2+0 } s>t'
}

cmd_listen() {
  local dur=${1:-600} step=10 t=0 start bad=0 line c st
  start=$(awk '{print $1}' /proc/uptime)
  declare -A prev=()
  local key pv p hp
  for c in $(usb_cards); do
    while IFS=: read -r p st hp; do prev[$c.$p]=$hp; done < <(pcm_state "$c")
  done
  [[ ${#prev[@]} -gt 0 ]] || echo "warning: no USB playback substreams found"
  echo "listening ${dur}s, line every ${step}s (Δ = hw_ptr frames per ${step}s, ~$((48000*step)) expected at 48k)"
  while (( t < dur )); do
    sleep $step; t=$((t + step))
    line="t=${t}s"
    for c in $(usb_cards); do
      while IFS=: read -r p st hp; do
        key=$c.$p; pv=${prev[$key]:-}
        if [[ $st == RUNNING && $pv =~ ^[0-9]+$ && $hp =~ ^[0-9]+$ ]]; then
          line+="  card$c/$p Δ$((hp - pv))"
          (( hp - pv > 0 )) || { line+="!STALL"; bad=1; }
        else
          line+="  card$c/$p $st"
        fi
        prev[$key]=$hp
      done < <(pcm_state "$c")
    done
    echo "$line"
    local errs; errs=$(dmesg_after "$start" | grep -iE "$ERR_RE" || true)
    if [[ -n $errs ]]; then printf '  kernel: %s\n' "${errs//$'\n'/$'\n'  kernel: }"; bad=1; fi
    start=$(awk '{print $1}' /proc/uptime)
  done
  if [[ $bad == 0 ]]; then echo "VERDICT: OK"; else echo "VERDICT: STALL (see lines above)"; return 1; fi
}

# --- wireplumber: ALSA nodes never suspend ----------------------------------
WP_FILE=51-zvukar-nosuspend.conf
wp_conf() {
  cat <<'CONF'
# zvukar: managed by usb_hub_test.sh wireplumber-nosuspend (docs/USB_HUB_RESERSE.md)
# keep USB cards streaming: suspend/resume = control transfers through the hub TT
monitor.alsa.rules = [
    {   matches = [ { node.name = "~alsa_output.*" } { node.name = "~alsa_input.*" } ]
        actions = { update-props = { session.suspend-timeout-seconds = 0 } }
    }
]
CONF
}

wp_write_to() {   # $1 home root (/ or /media/root-ro), $2 on|off
  local uh d
  uh=$(getent passwd "$U" | cut -d: -f6)
  d=${1%/}$uh/.config/wireplumber/wireplumber.conf.d
  if [[ $2 == on ]]; then
    install -d -o "$U" -g "$U" "$d"
    wp_conf > "$d/$WP_FILE"; chown "$U:$U" "$d/$WP_FILE"
    echo "written $d/$WP_FILE"
  else
    rm -f "$d/$WP_FILE"; echo "removed $d/$WP_FILE"
  fi
}

cmd_wp() {
  local mode=${1:-}
  [[ $mode == on || $mode == off ]] || { echo "usage: wireplumber-nosuspend on|off" >&2; return 2; }
  wp_write_to / "$mode"                                   # live (tmpfs if overlay)
  if [[ $(findmnt -n -o FSTYPE /) == overlay ]]; then
    # overlayroot: the real root is the ro lower layer -> write there too
    local low=/media/root-ro
    findmnt -n "$low" >/dev/null || { echo "overlay on but $low not mounted: not persistent!" >&2; return 1; }
    mount -o remount,rw "$low"
    wp_write_to "$low" "$mode" || true
    sync; mount -o remount,ro "$low"
  fi
  echo "apply: systemctl --user restart wireplumber (audio blips) or reboot"
}

main() {
  [[ $EUID -eq 0 ]] || { echo "run with sudo" >&2; exit 1; }
  local cmd=${1:-}; shift || true
  case "$cmd" in
    status) cmd_status ;;
    apply)  cmd_apply "$@" ;;
    revert) cmd_revert "$@" ;;
    listen) cmd_listen "$@" ;;
    wireplumber-nosuspend) cmd_wp "$@" ;;
    *) sed -n '2,18p' "$0"; exit 2 ;;
  esac
}

if [[ ${BASH_SOURCE[0]} == "$0" ]]; then main "$@"; fi
