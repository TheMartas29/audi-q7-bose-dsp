#!/bin/bash
# zvukar-wifi-watch (root): leave the fallback AP "audi-dsp" for the home
# Wi-Fi or the iPhone hotspot as soon as one of them is around.
# Every 60 s while the AP is up and NO client is connected to it: scan; if a
# known network is visible (or the scan is impossible in AP mode) try it for
# 20 s, else come back to the AP. With a client on the AP nothing is touched.
# names of the NetworkManager connections, override in /etc/default/zvukar-wifi-watch
AP=${ZVUKAR_AP_CON:-audi-dsp-ap}
read -r -a NETS <<<"${ZVUKAR_WIFI_NETS:-YOUR_HOME_WIFI iphone-hotspot}"
log() { echo "wifi-watch: $*"; }
while true; do
  sleep 60
  # no fallback AP configured (image without hotspot): nothing to do
  nmcli -t -f NAME con show 2>/dev/null | grep -qxF "$AP" || continue
  active=$(nmcli -t -f NAME con show --active 2>/dev/null)
  if ! grep -qx "$AP" <<<"$active"; then
    # nothing up at all -> let NM retry; make sure we are not stuck offline
    if ! grep -qE "^($(IFS='|'; echo "${NETS[*]}"))$" <<<"$active"; then
      log "no wifi connection, starting $AP"
      nmcli con up "$AP" >/dev/null 2>&1
    fi
    continue
  fi
  clients=$(iw dev wlan0 station dump 2>/dev/null | grep -c '^Station')
  [[ $clients -gt 0 ]] && continue
  seen=$(iw dev wlan0 scan 2>/dev/null | sed -n 's/^\s*SSID: //p')
  for n in "${NETS[@]}"; do
    ssid=$(nmcli -g 802-11-wireless.ssid con show "$n" 2>/dev/null) || continue
    [[ -z $ssid ]] && continue
    if [[ -z $seen ]] || grep -qxF "$ssid" <<<"$seen"; then
      log "trying $n"
      if nmcli --wait 20 con up "$n" >/dev/null 2>&1; then
        log "connected to $n"
        continue 2
      fi
    fi
  done
  grep -qx "$AP" <<<"$(nmcli -t -f NAME con show --active)" || {
    log "back to $AP"; nmcli con up "$AP" >/dev/null 2>&1; }
done
