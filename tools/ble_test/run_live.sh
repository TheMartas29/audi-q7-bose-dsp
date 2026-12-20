#!/usr/bin/env bash
# Run a BLE script from a tiny .app wrapper, so macOS asks for Bluetooth permission
# (python started from a CLI without NSBluetoothAlwaysUsageDescription gets killed by TCC).
#   ./run_live.sh conformance.py [-v] [--only presets,status_event]
#   ./run_live.sh scan            # just look for audi-dsp
# First run: macOS shows "AudiDspBleTest would like to use Bluetooth" -> Allow (once).
# Interactive cli.py needs a terminal: run it in Terminal.app: .venv/bin/python cli.py
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
APP="$HERE/build/AudiDspBleTest.app"
LOG="$HERE/build/last_run.log"
mkdir -p "$HERE/build"
if [ ! -x "$APP/Contents/MacOS/run" ]; then
  mkdir -p "$APP/Contents/MacOS"
  cat > "$APP/Contents/Info.plist" <<'PL'
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0"><dict>
<key>CFBundleIdentifier</key><string>com.example.audidsp.bletest</string>
<key>CFBundleName</key><string>AudiDspBleTest</string>
<key>CFBundleExecutable</key><string>run</string>
<key>CFBundlePackageType</key><string>APPL</string>
<key>LSUIElement</key><true/>
<key>NSBluetoothAlwaysUsageDescription</key><string>test BLE ovladani audi-dsp</string>
</dict></plist>
PL
  cat > "$APP/Contents/MacOS/run" <<'SH'
#!/bin/bash
D="$(cd "$(dirname "$0")/../../../.." && pwd)"
cd "$D"
ARGS=()
while IFS= read -r l; do ARGS+=("$l"); done < "$D/build/args"
.venv/bin/python -u "${ARGS[@]}" > "$D/build/last_run.log" 2>&1
echo "exit $?" >> "$D/build/last_run.log"
SH
  chmod +x "$APP/Contents/MacOS/run"
  codesign -s - --force "$APP" >/dev/null 2>&1 || true
fi
if [ "${1:-}" = "scan" ]; then set -- scan.py; fi
printf '%s\n' "$@" > "$HERE/build/args"
rm -f "$LOG"
open -W -n "$APP"
cat "$LOG"
tail -1 "$LOG" | grep -q "exit 0"
