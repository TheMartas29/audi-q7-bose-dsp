# CLAUDE.md: context for an AI coding session

<!-- Paths in this file assume the public repo layout: pi/, ios/, docs/, tools/.
     Give this file to your own Claude Code (or other agent) session as project context.
     AGENTS.md points here. -->

## What this project is

A replacement for the factory Bose amplifier in an Audi Q7 4L (model year 2007, MMI 2G High).
The Bose amp (J525, part 4L0 035 223 D, "AMP 6000 MOST Gen III") sits behind the right trunk
side panel, under the rear window. In this car it was locked by Component Protection (only the left speakers
played; the navigation voice still came from both sides, which shows the amp is locked, not
broken). Unlocking needs a dealer with an online account (GeKo), and a used amp has the same lock.
This project removes the Bose amp from the picture instead of unlocking or bypassing it.

Signal chain as built:

```
phone --Bluetooth A2DP / HFP--> Raspberry Pi Zero 2 W ("audi-dsp")
      --PipeWire filter-chain DSP (8 channels)--> USB 7.1 card (C-Media CM106)
      --4x 3.5 mm jack to 2x RCA--> 2x VEVOR MXAB400.4 (4 ch each)
      --speaker wire--> salvaged T32c header --> car's own 32-pin plug --> factory speakers
iOS app "zvuCar" --BLE GATT--> Pi (volume, EQ, crossovers, delays, mapping, presets)
```

- The MOST fiber ring is closed with an optical loop plug where the amp used to be. MMI keeps
  working, but MMI sources (radio, navigation prompts, MMI phone) have no sound. Sound comes only
  from the phone over Bluetooth. Volume is set on the phone or in the app, not with the MMI knob.
- Status: work in progress. Daily use works (music, app). Calls: HFP and echo cancel are set up on
  the Pi, but no microphone is fitted yet, so calls don't work. Open items are at the end.
- Future: a DIY MOST25 node that answers as the amplifier in the ring, so MMI audio and the MMI
  volume knob come back. Research stage, see "MOST research" below.

## Hardware facts a session must know

Full parts list: `docs/BOM.md`. Wiring diagrams: `docs/diagrams/` (power, speakers, signal).

### T32c connector (car side, as used)

The car keeps the female 32-pin plug that used to go into the Bose amp. The build uses the male
header cut out of the old amp (speaker wires on spade terminals pushed onto its pins), so no
factory wiring is cut. Wires are joined with WAGO lever connectors; spade terminals were squeezed on with pliers.
Pin numbers are moulded into the plastic. Always read them, do not rely on the photos.

| Pin(s) | Function |
|---|---|
| 1 | +12 V constant (terminal 30), fused in the trunk fuse panel (original Bose fuse, 30 A). Never fit a bigger fuse |
| 2 | ground (same size as pin 1, used as the only ground for the build) |
| 8+ / 7- | dash left (mid in the dash + tweeter in the mirror triangle) |
| 4+ / 3- | dash right |
| 6+ / 18- | front door left (woofer) |
| 5+ / 17- | front door right |
| 22+ / 21- | rear door left |
| 20+ / 19- | rear door right |
| 14+ / 13- | D-pillar left |
| 12+ / 11- | D-pillar right |
| 16+ / 15- | spare-wheel subwoofer + dash centre on one output (centre has a series capacitor). Not connected yet |
| 10 / 9 / 23 | roof microphone (+ / - / shield). Not connected (planned for calls) |
| 25 / 24 | second microphone (older cars) |
| 29 | ring-break diagnostics, leave alone |
| 26, 27, 28, 30, 31, 32 | not connected |

- Speaker impedance is low (expect about 2 to 4 ohm per pair). Measure each pair at the plug
  before connecting an amp. An open circuit means a dead speaker or wire.
- One amp channel per speaker pair. Never tie speaker outputs to ground or to each other.
  Plus goes to plus.
- The Bose amp had no CAN and no ignition wire: only terminal 30 plus wake-up by light on MOST.

### There is no ignition-switched wire in the trunk

Checked on this car (2007, before 05/2009): every used position in the trunk fuse panel is
terminal 30 (constant). The free 2-pin connector next to the panel (893 971 632, violet/brown)
is live only while the tailgate is open (trunk light). Do not use it for REM.

### Power switching: XH-M609 voltage switch

The amps' REM inputs and the 12 V to 5 V converter for the Pi are switched by an XH-M609
voltage-sensing relay board, so the system plays only while the engine runs (alternator voltage).

- IN+ from an add-a-fuse (MINI size) in a constant slot, 10 A fuse. IN- to ground.
  OUT+ to a WAGO that feeds both REM inputs and the converter. OUT- not connected.
- Before wiring, check with a meter that IN- and OUT- are connected (the relay must switch plus).
  If they are not, the board switches minus and is useless for REM.
- Settings used: switch off below 13.0 V, hysteresis 0.5 V (switches on at about 13.5 V).
  Measure the trunk voltage with the engine running and music loud first; set the lower limit at
  least 0.4 V below that, but not under 12.8 V. Too high a limit plus a large hysteresis means it
  never switches on (example: 12.4 V + 2.0 V = 14.4 V, the alternator may never reach it).
- Button gotchas (verified on one board, other batches may differ):
  - HOLD + or - = display calibration (shifts the shown voltage, not the threshold).
    If you did this by mistake, calibrate back against a multimeter on IN+/IN-.
  - DOUBLE-CLICK + = switch-off voltage; DOUBLE-CLICK - = hysteresis (min 0.5 V).
    Fine-tune with short presses; it saves by itself a few seconds after blinking stops.
  - Short + or - only shows the current limit or hysteresis.
  - Factory default was 12.0 V with 2.0 V hysteresis.
- Standby drain is 20 to 120 mA (display) even with the relay off. If the car stands for more than
  about a week, pull the 10 A fuse from the add-a-fuse.
- Switched load is about 0.8 A (two REM inputs + Pi). The relay is rated 10 A NO.

### Power for the amps

Pin 1 -> 4 mm2 red -> WAGO 221-413 -> +12 V of both amps. Pin 2 -> 4 mm2 black -> WAGO 221-415 ->
ground of both amps, the converter and the XH-M609. No body-bolt ground, no new battery cable.
The Pi gets 5 V from a 3 A buck converter into its "PWR" micro-USB port; the sound card goes into
the middle "USB" port through an OTG adapter, without a hub.

### Channel to speaker mapping

The sound card has 8 outputs (FL FR FC LFE RL RR SL SR). The DSP has 8 main channels plus
`sub_center`. The mapping channel -> card output lives in the Pi config and can be changed from the
app (`set channels.<chid>.output`, always a swap, so it stays a permutation).

Verified by ear in the car (one channel at a time) for this build's cabling:

| chid | speaker | card output |
|---|---|---|
| `dash_l` / `dash_r` | dash L / R | RL / RR |
| `front_door_l` / `front_door_r` | front door L / R | FC / LFE |
| `rear_door_l` / `rear_door_r` | rear door L / R | FL / FR |
| `pillar_l` / `pillar_r` | D-pillar L / R | SL / SR |

- The default mapping in `pi/dsp/dsp_core.py` (`CH_INFO`, also in `pi/dsp/PROTOKOL.md`) is
  different (dash = FL/FR, etc.). It was derived on paper and was wrong for this car: front and
  rear zones were swapped. Your cabling will differ too. Always re-verify.
- How to re-verify: amps on, low volume, nobody with ears close to a speaker. Play a test tone on
  ONE channel (`test_tone` command, app channel detail, or `tools/ble_test/mapping_walk.py --ask`),
  note which speaker plays, fix with `set channels.<chid>.output` (or `mapping_walk.py --apply`).
  Use pink noise for the doors, a tone around 1 kHz for the dash and pillars.
  `mapping_walk.py --swap-zones` swaps front and rear zones in one step.
- On the AXAGON ADA-71 the jacks are labelled FRONT, SIDE, C/SUB, REAR. Linux calls the card
  "ICUSBAUDIO7D" (same chip as the StarTech card), so names in code say "startech".

### 12 V safety

- Disconnect the battery or pull the relevant fuse before working on the T32c plug or the amps.
- Every new +12 V branch gets its own fuse close to the source. Never upsize an existing fuse.
- Insulate all unused wire ends (the trunk harness in this car had a bare end on a repair splice).
- Water: mount electronics high and vertical, terminals down, drip loops on all cables.
- Amps with gain turned up and no DSP limits can damage speakers. Start gains at MIN.

## Software layout

### pi/ (Raspberry Pi OS Lite 64-bit, Debian 13 trixie, Pi Zero 2 W)

Run in this order on a fresh SD card (hostname `audi-dsp`, user with sudo):

1. `pi/setup_bt_audio.sh`: PipeWire + WirePlumber as user services (linger), BlueZ as A2DP sink and
   HFP hands-free, WebRTC echo cancel for calls only, pairing agent `bt-car-agent` (no PIN, auto
   reconnect). Reboot once after it. `ENABLE_AEC=0` disables echo cancel.
2. `pi/setup_car_mode.sh`: fallback Wi-Fi access point `audi-dsp` (password from `AP_PSK` env),
   drops unneeded services, journal in RAM. `overlay-on` / `overlay-off` subcommands.
3. `pi/setup_dsp.sh` with `pi/dsp/`: the "zvukar" service (Python) in `/opt/zvukar`, the
   filter-chain service, BLE GATT server, TCP test port, config saving, Wi-Fi watchdog, diagnostics.
4. Optional `pi/setup_fast_boot.sh apply|undo|status`: boot time cuts (uncompressed kernel, slimmer
   initramfs, masked generators, WirePlumber features off). Music ready about 18 s after power.
5. Pair the phone, then turn the overlay on.

Personal values to configure (the scripts in the private build had them hard-coded; check the
top of each script):

- user name: `ZVUKAR_USER` (`setup_dsp.sh`), `ZUSER` (`setup_fast_boot.sh`), `TARGET_USER`
  (`setup_bt_audio.sh`). Default should be your Pi user.
- Bluetooth name shown on the phone: `BT_NAME` in `setup_bt_audio.sh`.
- Env overrides (being added to the scripts, check the script headers): `ZVUKAR_USER`,
  `BT_NAME`, `ZVUKAR_HOSTNAME`; Wi-Fi watchdog reads `ZVUKAR_WIFI_NETS` (space-separated
  NetworkManager connection names, e.g. home Wi-Fi and phone hotspot) and `ZVUKAR_AP_CON` from
  `/etc/default/zvukar-wifi-watch`.
- Wi-Fi: create the connections on the Pi with `nmcli`; keep SSIDs and passwords in `.secrets/`.
- `AP_PSK` for the fallback access point: pass it as an env variable, never write it in a file
  that gets committed.
- ssh alias `audi-dsp`: scripts call `ssh audi-dsp`. Add a `Host audi-dsp` entry in
  `~/.ssh/config` with your Pi's address and key.

DSP (`pi/dsp/`):

- Graph: phone -> null sink `audi_dsp` [FL FR] -> `zvukar-chain` (pipewire -c chain.conf, generated
  by zvukar) -> per channel: mixer, HPF LR4, LPF LR4, 3x PEQ, bass/treble, polarity, delay ->
  `audi_startech_out` (7.1). `sub_center` is mono (L+R)/2 to a second small USB card when present.
  Global: volume, balance, fader, 10-band EQ with automatic preamp headroom, loudness.
- Graph rate is fixed 48 kHz, quantum 1024 (CPU headroom on the Zero 2).
- Built-in profiles come from `docs/zvukar_profily.json` (deployed as `profiles.json`).
- Files: `dsp_core.py` (state, ranges, mapping), `dsp_api.py` (commands, shared by BLE and TCP),
  `pw_backend.py` (filter-chain config and live param updates), `ble_gatt.py`, `tcp_transport.py`,
  `audidsp_proto.py` (framing; must stay byte-identical to `tools/ble_test/audidsp_proto.py`,
  a test checks it), `chime.py`, `bt_policy.py`, `alsa_mixer.py`, `zvukar_save.py`, `selftest.py`.
- Saved state: `/boot/firmware/zvukar/config.json` (+ `.bak`), written by the root helper
  `/usr/local/sbin/zvukar-save` (remount rw, fsync, remount ro). Works with the overlay on.
- BLE protocol: `pi/dsp/PROTOKOL.md` (GATT UUIDs, framing, commands, events, state) and golden
  vectors `pi/dsp/PROTOKOL_VEKTORY.json`. Change the protocol there first, regenerate vectors
  (`tools/ble_test/make_vectors.py`), copy them to `ios/ZvukarTests/Resources/`.
- BLE security: encrypted link (Just Works) plus trust-on-first-use allowlist. A new phone:
  `systemctl --user stop zvukar; zvukar --reset-ble-allow; systemctl --user start zvukar`.
  Allow one extra device (a test Mac): `zvukar --ble-allow-next`.
- Chimes: ready (once per boot), phone connected, phone disconnected. Off with
  `set options.chimes false`.
- Two phones: `bt.priority_device` (MAC) wins; only one phone plays at a time
  (`bt_policy.py` + `bt-car-agent`).
- Logs: `sudo journalctl _SYSTEMD_USER_UNIT=zvukar.service -f`, `journalctl -u bt-car-agent -f`.

### Read-only root (overlayroot) and deploying

The Pi loses power hard when the engine stops, so the root file system runs read-only with a RAM
overlay. Anything written to `/` is gone after a reboot. Only `/boot/firmware/zvukar/` is written
on purpose (config, diag logs).

Deploy procedure (always all steps):

```bash
ssh audi-dsp 'sudo bash setup_car_mode.sh overlay-off && sudo reboot'
pi/deploy_dsp.sh                      # quick code update: /opt/zvukar + bt-car-agent, restarts zvukar
# or a full install:
ssh audi-dsp 'rm -rf zvukar_src && mkdir zvukar_src' && scp -r pi/dsp pi/setup_dsp.sh audi-dsp:zvukar_src/
ssh audi-dsp 'sudo bash zvukar_src/setup_dsp.sh && sudo reboot'
# check it works (music, app), then:
ssh audi-dsp 'sudo bash setup_car_mode.sh overlay-on && sudo reboot'
```

- A deploy with the overlay on "works" until the next reboot and then silently disappears.
  Check with `findmnt /` (overlay) before deploying.
- Overlay on/off regenerates the initramfs; on a Zero 2 that takes 1 to 2 minutes.
- Do not deploy while someone is driving with the system in use.

### Diagnostics

- `zvukar-diag` (root service, `pi/dsp/zvukar_diag.sh`): keeps the last minutes of journal, dmesg,
  throttling, temperature and memory in `/boot/firmware/zvukar/diag/last.log`, rotated to
  `prev-1..3.log` at boot. Read these after a problem in the car, since the journal is RAM only.
- Quick checks: `vcgencmd get_throttled` (0x0 = power OK), `wpctl status`, `aplay -l`,
  `bluetoothctl show`, `systemd-analyze critical-chain`, `pw-link -l`.
- Known issues: Wi-Fi and BT share one radio (2.4 GHz only), heavy Wi-Fi traffic causes audio
  dropouts; `miniuart-bt` / `disable-bt` overlays break BT; codec is SBC only (no AAC in Debian);
  weak 5 V supply causes BT dropouts and pops.

### ios/ (zvuCar app)

- SwiftUI, iOS 15+, target name `Zvukar`, display name "zvuCar". Project is generated from
  `ios/project.yml` with `xcodegen generate`; `Zvukar.xcodeproj` is committed too.
- Set your own `DEVELOPMENT_TEAM` and bundle ID prefix in `ios/project.yml` (leave them empty /
  `org.example` in commits). Never commit your Team ID.
- Structure: `Zvukar/Protocol/` (framing, models, parameter ranges), `Zvukar/Transport/`
  (`BLETransport`, `MockDevice` = demo mode, `TCPTransport` = DEBUG only), `Zvukar/Store/`
  (`DSPStore`, throttle 15 sets/s, optimistic updates), `Zvukar/Views/`.
- Demo mode: an in-memory fake Pi (`MockDevice`). Default in the simulator, so UI work needs no
  hardware. `ZVUKAR_TCP=1` in the scheme environment connects the simulator to a real Pi over an
  ssh tunnel instead.
- `ios/deploy.sh [UDID]` builds Release and installs with `ios-deploy` over the cable (used for an
  old iOS 15 device that current Xcode no longer pairs). Pass your own UDID.

### tools/

- `tools/ble_test/`: Python BLE test client (bleak) for the Mac: protocol reference implementation,
  mock server, conformance suite, `cli.py`, `oneshot.py`, `mapping_walk.py`, `rawdump.py`.
  On macOS, BLE from a process without `NSBluetoothAlwaysUsageDescription` gets killed (SIGABRT);
  `run_live.sh` wraps runs in a small .app for that reason. Do not run two `run_live.sh` at once.
- `tools/most_sniffer/`: Raspberry Pi Pico 2 firmware + Mac decoder for passive MOST25 listening.
  Decoder verified only in simulation; firmware not yet run on hardware. Ship the `.uf2` as a
  release asset, not in git.

## How to work

### Tests (run before every commit that touches the code)

```bash
cd pi/dsp && python3 -m unittest discover -s tests          # DSP, API, BLE link, chimes, bt policy
python3 -m unittest discover -s pi/tests                     # setup_fast_boot, usb_hub_test (from repo root)
cd tools/ble_test && python3 -m venv .venv && .venv/bin/pip install bleak pytest && .venv/bin/pytest -q
cd ios && xcodebuild -project Zvukar.xcodeproj -scheme Zvukar \
  -destination 'platform=iOS Simulator,name=<simulator>' test
```

- iOS unit tests cover framing against the golden vectors, models, ranges, store vs. MockDevice,
  TCP transport, snapshots at 320 pt width. UI tests run against demo mode by default.
- Against a real Pi (changes real values, restores them, tones are quiet):
  `ssh -N -L 7878:127.0.0.1:7878 audi-dsp &` then `TEST_RUNNER_ZVUKAR_TCP=1 xcodebuild ... -only-testing:ZvukarUITests test`,
  or `tools/ble_test/.venv/bin/python conformance.py --tunnel audi-dsp --ssh audi-dsp`.
- New features and fixes come with tests. Protocol changes update `PROTOKOL.md`, the vectors, the
  Python reference, the mock server and the iOS tests together.

### On-Pi selftest (read the rule below first)

`python3 /opt/zvukar/selftest.py [--quick] [--force]` measures the real DSP: it plays -30 dBFS
signals into `audi_dsp` and records the card sink monitors. Before that it saves the current
settings as preset `_selftest_backup` and mutes the cards' hardware outputs with amixer; at the
end it unmutes, loads the backup, deletes it, and restores volume, mute, active preset and mapping.

If it is killed hard (SIGKILL, ssh drop, power loss) the `finally` block does not run: the cards
may stay muted, or the DSP keeps test settings (changed mapping, test tone, gains). Recover with
`preset_load _selftest_backup`, `preset_delete _selftest_backup`, `test_tone channel=null`, and
unmute with `alsamixer` / `amixer` on the USB cards. If the mute step fails on a card without a
playback switch, the tones go to the amps unmuted.

### Adapting to another car

Other Audi/VW group cars with a Bose or other MOST amplifier (A6 4F, A8 4E, Q7 4L facelift,
Touareg 7L, Phaeton) can use the same idea, but check everything per car:

- Amplifier connector and pinout: different part numbers, pin counts and pairs. Get the pinout
  from your car's wiring diagram (your own access to official service information) and confirm
  every pair at the plug with a meter. Do not reuse the T32c table above blindly.
- Speaker count and impedance: decides how many amp channels you need and which DSP channels make
  sense. Edit `CH_INFO` / channel list in `pi/dsp/dsp_core.py`, the app's channel list and
  `docs/zvukar_profily.json`; keep the protocol channel ids stable or update every client.
- Mapping: re-verify by ear as described above.
- Amp choice: must be stable at the speakers' impedance (often 2 ohm in Bose systems). Class AB is
  fine; class D boards save current.
- Power and switching: find out whether the trunk has an ignition-switched feed in your car. If not,
  use a voltage switch like here, a CAN-based "terminal 15" interface, or a wire from the front.
- MMI generation: MMI 2G and 3G amps are not interchangeable, and the MOST behaviour differs.
  The optical loop approach works on MOST cars generally, at the cost of MMI audio.
- Sound card: any USB card with 8 real analog outputs that works with ALSA. Check the channel order
  it really uses, then fix the mapping.

## Hard rules for the AI session

1. Never run loud tests with the amps powered in a car with people inside or near the speakers.
   Never run `selftest.py`, `test_tone`, conformance or mapping tests in the car at volume. Ask the
   human to turn gains / volume down first. Explain what will play before playing it.
2. Never commit Wi-Fi SSIDs, Wi-Fi passwords, the AP password, ssh keys, Apple Team ID, device UDIDs
   or real Bluetooth MACs. Keep them in a gitignored `.secrets/` folder and pass them as env
   variables. Check `git diff --cached` before every commit.
3. Any 12 V wiring step (what connects where, fuse size, wire size) must be confirmed with the human
   before they do it. Say clearly what is measured and what is assumed. Never suggest a bigger fuse.
4. Do not download, use or link leaked or pirated Audi material (ELSA, ODIS, workshop manual
   copies, dealer software, firmware dumps from forums). Use public sources (Audi Self Study
   Programme numbers can be cited by number), your own measurements and your own photos.
5. Component Protection bypass (EEPROM cloning, CP offsets, "virgin" dumps) is out of scope. This
   project avoids CP by not using an Audi amp at all.
6. Do not deploy with the overlay on (changes vanish) and always turn the overlay back on after a
   deploy (hard power-off with a writable root can corrupt the SD card).
7. MOST experiments: an unpowered node in the ring breaks the ring (MMI loses all MOST functions
   until the loop plug is back). Keep the optical loop plug at hand. Never change settings in the
   MMI hidden (red) menu or start software updates from it.

## Glossary

- **MOST** (Media Oriented Systems Transport): optical ring bus (MOST25, 650 nm plastic fiber) that
  carries audio and control between MMI units. Audi runs it at 44.1 kHz. The amp applies volume,
  balance, fader and tone, which arrive as MOST commands.
- **MMI 2G**: Audi Multi Media Interface, second generation (2005 to about 2009, High version here).
  The MMI head unit J523 is the ring master.
- **J525**: Audi's code for the digital sound system control unit, the Bose amp. Diagnostic address 47.
- **T32c**: the black 32-pin connector between the car harness and J525.
- **REM**: remote turn-on input of a car amp. +12 V on it turns the amp on.
- **A2DP**: Bluetooth profile for stereo music. **HFP**: hands-free profile for calls.
- **filter-chain**: PipeWire module that runs a graph of built-in filters (biquads, delays, mixers)
  as a virtual sink. Used here instead of CamillaDSP.
- **overlayroot**: read-only root with a tmpfs overlay (Raspberry Pi OS `raspi-config` overlay
  file system). Writes go to RAM.
- **Component Protection (CP)**: Audi anti-theft lock that limits a used control unit until a dealer
  adapts it online.
- **add-a-fuse**: fuse tap that takes a second fused feed from a fuse slot.

## Open problems / roadmap

- Startup pop: amps come on (REM) before the Pi and the sound card are up, so a pop can play.
  Plan: a delay relay (or a GPIO-driven relay from the Pi) on the REM line so the amps turn on a few
  seconds after the card. Also check the shutdown order.
- Right D-pillar speaker silent: measure resistance at pins 12/11 (expect 2 to 4 ohm), then wiring.
- Subwoofer + centre (pins 16/15), not wired yet: small mono class D board (XH-M311, TPA3118, 2 ohm)
  fed from the switched WAGO through its own 10 A fuse; DSP channel `sub_center` already exists.
  Blocker: it needs a second USB card, and the Pi Zero 2 has one USB port. Through a single-TT
  USB 2.0 hub (Alcor 058f:6254) the two full-speed cards stalled (FSM timeouts, hw_ptr frozen), so
  the 8-channel card is plugged in directly. Options in `docs/USB_HUB_RESERSE.md`:
  `dwc_otg.speed=1` (test with `pi/usb_hub_test.sh`), a Multi-TT hub, or an I2S DAC.
- Calls (not done, no microphone fitted): plan is the roof microphone (pins 10/9/23) into the
  sound card's mic input. Measure its type and supply first.
- Startup time: music ready about 18 s after power. Next steps listed in `docs/RYCHLY_START_PI.md`
  (agent reconnect on adapter UUID change, cached chain.conf, systemd-networkd).
- Switching: the voltage switch only plays with the engine running and drains the battery a little.
  Alternatives: a Comfort-CAN "terminal 15" interface in the trunk, or waking on MOST light.
- MOST research (`docs/index.md`): a node with an OS8104A MOST transceiver and the fiber
  optic transceiver salvaged from the Bose amp, a Pico 2 for the MOST protocol, I2S audio into the
  Pi. Steps: passive sniffing (`tools/most_sniffer`), a reference recording of MMI <-> a working
  J525, a board, firmware that announces FBlock AudioAmplifier (0x22) and maps MMI volume / fader /
  tone to the DSP. Audi-specific function IDs are not public and must be recorded. Commercial
  shortcut: a MOST-to-analog interface for MMI 2G (6 analog outputs) in front of the same DSP.
