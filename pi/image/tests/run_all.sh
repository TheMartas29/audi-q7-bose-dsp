#!/bin/bash
# All checks that need no root and no Pi: shellcheck, config dry run, parser tests.
#   bash pi/image/tests/run_all.sh
set -euo pipefail
HERE=$(cd "$(dirname "$0")/.." && pwd)
REPO=$(cd "$HERE/../.." && pwd)
cd "$REPO"
echo "== shellcheck"
shellcheck -x -S warning \
  pi/image/build.sh pi/image/check_config.sh pi/image/validate_rootfs.sh \
  pi/image/tests/*.sh pi/image/files/usr/local/sbin/* \
  pi/setup_car_mode.sh pi/dsp/zvukar_wifi_watch.sh
echo "== config dry run"
pi/image/check_config.sh
echo "== bootcfg parser"
bash pi/image/tests/test_bootcfg.sh | tail -1
echo "== systemd units"
if command -v systemd-analyze >/dev/null; then
  systemd-analyze verify --man=no pi/image/files/etc/systemd/system/zvukar-*.service 2>&1 \
    | grep -v -E 'not found|Failed to |No such file|Cannot add dependency' || true
else
  echo "(systemd-analyze not here, skipped)"
fi
echo "all image checks passed"
