#!/bin/bash
# shellcheck disable=SC2016  # literal $(...) on purpose: must NOT run
# Tests for zvukar-bootcfg's settings.txt parser (no root, runs on macOS bash 3.2 too).
#   bash pi/image/tests/test_bootcfg.sh
set -uo pipefail
HERE=$(cd "$(dirname "$0")" && pwd)
CFG=$HERE/../files/usr/local/sbin/zvukar-bootcfg
TPL=$HERE/../files/boot/zvukar/settings.txt
T=$(mktemp -d); trap 'rm -rf "$T"' EXIT
fails=0; n=0

# load <settings content> -> variables of the parsed settings in this shell
load() {
  printf '%s' "$1" >"$T/s.txt"
  bash "$CFG" parse "$T/s.txt" >"$T/env" 2>"$T/log" || { echo "parse failed"; cat "$T/log"; }
  unset BT_NAME WIFI_SSID WIFI_PSK WIFI_COUNTRY HOTSPOT_SSID HOTSPOT_PSK SSH PASSWORD_HASH HOSTNAME_SET ECHO_CANCEL READ_ONLY SSH_KEYS
  # shellcheck disable=SC1091
  . "$T/env"
}
eq() {  # eq <name> <expected> <actual>
  n=$((n+1))
  if [[ $2 == "$3" ]]; then echo "ok   $1"; else echo "FAIL $1: expected [$2] got [$3]"; fails=$((fails+1)); fi
}

load ""
eq "defaults: bt name" "zvukar DSP" "$BT_NAME"
eq "defaults: ssh off" "0" "$SSH"
eq "defaults: read only" "1" "$READ_ONLY"
eq "defaults: no wifi" "" "$WIFI_SSID"
eq "defaults: no keys" "0" "${#SSH_KEYS[@]}"

load "$(cat "$TPL")"
eq "template: bt name" "zvukar DSP" "$BT_NAME"
eq "template: ssh off" "0" "$SSH"
eq "template: no hotspot" "" "$HOTSPOT_PSK"
eq "template: hostname" "zvukar" "$HOSTNAME_SET"
eq "template: no warnings" "" "$(cat "$T/log")"

load $'BT_NAME="My Car"\r\nWIFI_SSID=Home Net\r\nWIFI_PSK=\'pass word1\'\r\nWIFI_COUNTRY=cz\r\n  SSH = 1\r\n'
eq "crlf+quotes: bt name" "My Car" "$BT_NAME"
eq "crlf: ssid with space" "Home Net" "$WIFI_SSID"
eq "single quotes stripped" "pass word1" "$WIFI_PSK"
eq "country upper case" "CZ" "$WIFI_COUNTRY"
eq "spaces around key" "1" "$SSH"

cd "$T" || exit 1
load 'BT_NAME=$(touch pwned)
WIFI_PSK=a;b$(touch pwned)`touch pwned`
FOO=bar
'
eq "bt name with \$ rejected" "zvukar DSP" "$BT_NAME"
eq "psk kept literally" 'a;b$(touch pwned)`touch pwned`' "$WIFI_PSK"
eq "nothing executed" "no" "$([[ -e $T/pwned ]] && echo yes || echo no)"
eq "unknown key warned" "1" "$(grep -c "unknown key 'FOO'" "$T/log")"

load $'WIFI_PSK=short\nHOTSPOT_PSK=1234567\nSSH=yes\nWIFI_COUNTRY=CZE\nHOSTNAME=Bad_Name\nREAD_ONLY=0\n'
eq "short wifi psk ignored" "" "$WIFI_PSK"
eq "short hotspot psk = off" "" "$HOTSPOT_PSK"
eq "ssh must be 0/1" "0" "$SSH"
eq "bad country ignored" "" "$WIFI_COUNTRY"
eq "bad hostname ignored" "" "$HOSTNAME_SET"
eq "read only off" "0" "$READ_ONLY"

load $'SSH_KEY=ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeKeyForTests me@laptop\nSSH_KEY=ssh-rsa AAAAB3NzaFake\nSSH_KEY=not a key\nSSH_KEY=\n'
eq "two valid keys" "2" "${#SSH_KEYS[@]}"
eq "key kept whole" "ssh-ed25519 AAAAC3NzaC1lZDI1NTE5AAAAIFakeKeyForTests me@laptop" "${SSH_KEYS[0]}"

load $'PASSWORD_HASH=$6$salt$abcdefGHIJ./0123\n'
eq "sha512 hash accepted" "\$6\$salt\$abcdefGHIJ./0123" "$PASSWORD_HASH"
load $'PASSWORD_HASH=plaintext\n'
eq "plain password rejected" "" "$PASSWORD_HASH"

# early: bt.env for systemd
printf 'BT_NAME=Q7 sound\n' >"$T/s.txt"
SETTINGS=$T/s.txt RUN_DIR=$T/run bash "$CFG" early 2>/dev/null
eq "early: bt.env" 'BT_ALIAS="Q7 sound"' "$(cat "$T/run/bt.env")"
eq "early: settings.env private" "1" "$(find "$T/run/settings.env" -perm 600 | wc -l | tr -d ' ')"

echo "$((n-fails))/$n passed"
((fails == 0))
