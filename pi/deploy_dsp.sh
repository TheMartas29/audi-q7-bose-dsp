#!/usr/bin/env bash
# Quick deploy of pi/dsp to /opt/zvukar (overlay must be OFF) + restart.
set -euo pipefail
cd "$(dirname "$0")"
ssh audi-dsp 'rm -rf zvukar_src && mkdir -p zvukar_src'
scp -qr dsp setup_dsp.sh audi-dsp:zvukar_src/
scp -q ../docs/zvukar_profily.json audi-dsp:zvukar_src/dsp/profiles.json
ssh audi-dsp 'cd zvukar_src/dsp && for f in dsp_core.py dsp_api.py pw_backend.py ble_gatt.py tcp_transport.py audidsp_proto.py zvukar.py selftest.py zvukar_save.py alsa_mixer.py chime.py bt_policy.py; do [ -f $f ] && sudo install -m 644 $f /opt/zvukar/$f; done; sudo install -m 644 profiles.json /opt/zvukar/profiles.json; sudo chmod 755 /opt/zvukar/zvukar.py; sudo install -m 755 zvukar_save.py /usr/local/sbin/zvukar-save; XDG_RUNTIME_DIR=/run/user/$(id -u) systemctl --user restart zvukar'
# bt-car-agent (pairing, reconnect, priority phone) lives in setup_bt_audio.sh:
# install just the agent from its heredoc, it imports /opt/zvukar/bt_policy.py
sed -n "/^write_file \/usr\/local\/bin\/bt-car-agent 0755 <<'PYEOF'$/,/^PYEOF$/p" setup_bt_audio.sh | sed '1d;$d' |
  ssh audi-dsp 'cat > zvukar_src/bt-car-agent && sudo install -m 755 zvukar_src/bt-car-agent /usr/local/bin/bt-car-agent && sudo systemctl restart bt-car-agent'
