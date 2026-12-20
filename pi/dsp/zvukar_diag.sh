#!/bin/bash
# zvukar-diag (root): keep the last minutes of logs on the SD card so a crash
# in the car can be diagnosed after the next boot (journal is RAM only).
# At start: last.log -> prev-1.log (prev-1 -> prev-2 -> prev-3).
# Then every 60 s (first after 20 s): last 400 journal lines, 120 dmesg
# lines, throttling, temperature, memory -> /boot/firmware/zvukar/diag/last.log
D=/boot/firmware/zvukar/diag
M=/boot/firmware
LOCK=/run/zvukar-boot.lock

rw_do() {   # run "$@" with /boot/firmware writable, serialised with zvukar-save
  exec 9>"$LOCK"
  flock -w 20 9 || return 1
  local was_ro=0
  findmnt -n -o OPTIONS "$M" | grep -q '^ro' && was_ro=1
  [[ $was_ro == 1 ]] && mount -o remount,rw "$M"
  "$@"
  sync
  [[ $was_ro == 1 ]] && mount -o remount,ro "$M"
  flock -u 9
}

rotate() {
  mkdir -p "$D"
  [[ -f $D/prev-2.log ]] && mv -f "$D/prev-2.log" "$D/prev-3.log"
  [[ -f $D/prev-1.log ]] && mv -f "$D/prev-1.log" "$D/prev-2.log"
  [[ -f $D/last.log ]] && mv -f "$D/last.log" "$D/prev-1.log"
  true
}

snapshot() {
  {
    echo "== $(date -Is) up $(cut -d' ' -f1 /proc/uptime)s"
    vcgencmd get_throttled 2>/dev/null; vcgencmd measure_temp 2>/dev/null
    vcgencmd measure_volts core 2>/dev/null
    free -m | head -2; cat /proc/loadavg
    nmcli -t -f NAME,DEVICE con show --active 2>/dev/null
    # rtkit prints 3 "Supervising" lines for every pw-dump/pw-cli call (~2/s);
    # without the filter they fill 60 % of the window (only ~2 min was kept)
    echo "== journal"; journalctl -b -n 1500 --no-pager -o short-monotonic 2>/dev/null |
      grep -v 'rtkit-daemon.*Supervising' | tail -400
    echo "== dmesg"; dmesg -T 2>/dev/null | tail -120
  } > /run/zvukar-diag.tmp 2>&1
}

save() { cp /run/zvukar-diag.tmp "$D/last.log.new" && mv -f "$D/last.log.new" "$D/last.log"; }

rw_do rotate
sleep 20
while true; do
  snapshot
  rw_do save
  sleep 60
done
