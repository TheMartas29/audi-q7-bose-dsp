# zvukar: BLE protocol (Pi audi-dsp ↔ iOS app)

Version 1. Reference implementation of the framing: `audidsp_proto.py`, a copy of `tools/ble_test/audidsp_proto.py` that must stay byte-for-byte identical (a test checks this). The golden vectors are in `PROTOKOL_VEKTORY.json`. The Pi server is `ble_gatt.py` (BLE) plus `tcp_transport.py` (test transport). All transports share one core, `dsp_api.py`.

## GATT

| What | UUID | Properties |
|---|---|---|
| service | `6A7D0001-3C2B-4E8A-9F11-2B5C0A1D7E01` | primary |
| command (client → Pi) | `6A7D0002-3C2B-4E8A-9F11-2B5C0A1D7E01` | write, write without response (both need encryption) |
| state (Pi → client) | `6A7D0003-3C2B-4E8A-9F11-2B5C0A1D7E01` | notify, read (read needs encryption) |

- **Advertising:** local name `audi-dsp`, with the service UUID. The interval is 500 to 1000 ms. The Pi advertises only while no client is subscribed to `state`; after `StopNotify` or a disconnect it advertises again.
- **Security:**
  - Both characteristics require an encrypted link. The first write or read makes iOS pair (Just Works, no PIN).
  - On top of that the Pi has an allowlist using trust on first use: the first bonded device that writes is stored, and any other device gets `NotAuthorized` (ATT error 0x08).
  - A fixed MAC whitelist would not work because iOS uses a random resolvable LE address; the identity address is only known after bonding.
  - **Reset** (for example after a new phone) is done on the Pi:
    ```
    systemctl --user stop zvukar
    zvukar --reset-ble-allow
    zvukar --ble-allow-next     # one more bonded device (e.g. a test Mac) may write once it connects
    systemctl --user start zvukar
    ```
- **Read on state** returns only `{"v":1,"seq":N}`. Use it to check whether the app's copy is current. The full state is fetched with `get_state` and arrives as notifications.

## Framing

- A message is UTF-8 JSON, compact (`separators=(",",":")`, `ensure_ascii=False`, no spaces).
- It is split into packets. Byte 0 of each packet is a header; the rest is payload:
  - **bit7** = 1 on the last packet of the message,
  - **bits0-6** = index of the packet within the message, modulo 128 (0, 1, ... 127, 0 ...).
- **Payload max = ATT MTU − 3 − 1.**
  - Pi → iOS: the Pi uses the MTU that BlueZ reports with the write (otherwise 23).
  - iOS → Pi: use `maximumWriteValueLength(for: .withoutResponse) − 1` as the payload size.
- A message always has at least 1 packet.
- **Reassembly:** the receiver appends payloads up to bit7, then decodes UTF-8 and JSON. If an index doesn't follow on, the partial message is dropped and the receiver waits for a packet with index 0.
- **Every message, response and event is sent atomically:** packets of two messages never interleave.
- **Invalid JSON** gets the response `{"id":null,"ok":false,"error":"bad json"}`.

## Commands (client → Pi)

Every command has `"id"`, a whole number chosen by the client, and gets exactly one response with the same `id`.

```json
{"id":1,"cmd":"get_state"}
{"id":2,"cmd":"set","path":"global.volume_db","value":-20}
{"id":3,"cmd":"preset_save","name":"řidič"}
{"id":4,"cmd":"preset_load","name":"řidič"}
{"id":5,"cmd":"preset_delete","name":"řidič"}
{"id":6,"cmd":"reset_defaults"}
{"id":10,"cmd":"set","path":"channels.dash_l.output","value":"RL"}
{"id":11,"cmd":"reset_mapping"}
{"id":7,"cmd":"test_tone","channel":"dash_l","kind":"pink"}
{"id":8,"cmd":"test_tone","channel":"pillar_r","kind":"sine","freq":1000}
{"id":9,"cmd":"test_tone","channel":null}
```

### `set` paths

- `global.<key>`
- `global.eq10.<0-9>` (one band) or `global.eq10` with a list of 10 numbers
- `channels.<chid>.<key>`
- `channels.<chid>.hpf.on` and `channels.<chid>.hpf.freq`
- `channels.<chid>.lpf.on` and `channels.<chid>.lpf.freq`
- `channels.<chid>.peq.<0-2>.freq`, `.gain_db` and `.q`
- `channels.<chid>.available` (bool, see `available`)
- `channels.<chid>.output` (only the 8 main channels; `sub_center` gives `ok:false`), see Output mapping
- `options.chimes` (bool), see Chimes
- `bt.priority_device` (MAC string or `null`), see Two phones

`options.*` and `bt.*` are device settings, not sound: they are not part of presets, `reset_defaults` doesn't change them, and a set doesn't clear `active_preset`. A change sends `{"event":"changed","path":"options.chimes","value":false}` like any other set.

### Chimes (`options.chimes`)

Short soft chord swells played by the Pi through `audi_dsp` (so volume, mute, mapping and EQ apply), peak about −15.9 dBFS. Default `true`; `false` turns all three off.

| chime | when |
|---|---|
| ready (Cmaj9 swell, 2.6 s) | once per boot, when the Pi is ready to connect: bluetoothd up, adapter powered and visible, A2DP sink endpoint registered, DSP chain and StarTech up. Skipped if music already plays or not ready within 45 s. |
| connected (rising, 1.4 s) | a phone connected for audio (new A2DP transport). Skipped while music already plays or a test tone runs. |
| disconnected (falling minor, 1.5 s) | the last audio phone went away. Not when another phone is still on audio (a phone that replaced another one stays calm), not on Pi shutdown. |

Same chime for the same phone at most once per 20 s.

### Two phones (`bt.priority_device`)

- Rule: the priority phone wins. `bt.priority_device` is its Bluetooth MAC (`"AA:BB:CC:DD:EE:FF"`, any case on input, stored upper case). While it is `null`, the first phone that connects for audio becomes the priority phone (event `changed` on `bt.priority_device`).
- After boot the Pi pages only the priority phone for 15 s, then all paired phones in turn.
- Only one phone streams A2DP at a time: when the priority phone is on audio, every other phone is disconnected; without it, the newest phone wins.
- When the priority phone disconnects (for example by hand on the phone), the Pi stops paging it until the next boot, so the other phones can connect. If it connects again by itself, it takes over again.
- Implemented by `bt-car-agent` (root), which reads `bt` from config.json; `bt_policy.py` holds the rules.

### Presets

- `preset_save` stores everything except `global.volume_db` and `global.mute` (a preset never changes loudness). An existing name is overwritten.
- The name has 1 to 32 characters; there can be at most 20 presets.
- A `set` on anything other than volume or mute clears `active_preset` to null.

### Built-in profiles

- `state.builtin_presets` = `[{"id":"...","name":"..."}]`, read-only. The values are in `/opt/zvukar/profiles.json` on the Pi (source `docs/zvukar_profily.json`).
- `preset_load {"name": "<id>"}` loads a built-in profile.
- `preset_save` and `preset_delete` with a built-in id give `ok:false`.
- A profile sets only what it contains: `eq10`, `loudness`, `global.*` and, per channel, `gain_db`, `delay_ms`, `hpf.on/freq`, `lpf.on/freq`. Invalid values from the file are skipped.
- Ignored profile fields: per-channel `mute` (a profile never changes mute), `sub_ready` (hint for later, while `sub_center.available` is false), `preamp_db` (the Pi computes the same value automatically, see `preamp_db`).
- Built-in profiles never set a channel `gain_db` above 0 dB (higher values in the file are capped at 0). The user range stays −30..6.
- **Loading any preset** (built-in or user) never changes `volume_db`, `global.mute`, the per-channel `mute`, `available` or the output mapping.
- After loading: event `changed` with `path:""` (full state), `active_preset` = id.

### `reset_defaults`

Resets `global` and `channels` to the default values. Presets, `available` and the mapping stay.

### Output mapping (`output`)

- `set channels.<chid>.output` = one of `FL FR FC LFE RL RR SL SR` is a **swap**: the channel gets that card output, and the channel that had it gets this channel's old output. The mapping is always a permutation of all 8 outputs.
- After a change the Pi briefly restarts the DSP chain (dropout of about 1 s) and sends `{"event":"changed","path":"","value":{full state}}`.
- `reset_mapping` restores the default mapping (table below).
- The mapping is saved persistently (config.json `mapping`). It is not part of presets and `reset_defaults` doesn't change it.

### `test_tone`

- `channel` is a channel id; `null` stops the tone.
- `kind` is `"pink"` (default) or `"sine"`. `freq` (20 to 20000) is used only with `sine`.
- The level is fixed and limited to −30 dBFS (pink peaks at −30 dBFS). It stops automatically after 30 s.
- During the test the music is muted on all channels. The signal goes only to the selected channel and passes through its own HPF, LPF, EQ, polarity and delay; volume, gain and mute don't apply.
- Pink noise is fed into the L/R input. Music would mix into the tested channel too, so pause it during the test.
- `sub_center` works only when the small card is connected; otherwise `ok:false`.

### Responses (Pi → client, notify)

```json
{"id":2,"ok":true}
{"id":2,"ok":false,"error":"value out of range -60..0"}
{"id":1,"ok":true,"state":{...}}
```

An unknown command, path, key, a value out of range or of the wrong type (a number where `bool` is expected and so on) gives `ok:false`. Any internal Pi error also gives `ok:false` with `"error":"internal error..."`; the connection is never dropped.

### Events (Pi → every client, notify)

- `{"event":"changed","path":"global.volume_db","value":-20.0}`: after every change made by **another** client. The client that sent the `set` gets `{"id":N,"ok":true}` at once (before the value reaches PipeWire) and no echo of that path; on `ok` it keeps its own value. Side effects of its set (`active_preset` → null, `preamp_db`) and preset/full-state events still go to the sender too. Exception: when several BLE centrals are connected at once, everybody gets every event (see below).
- Events are batched: at most one burst per 50 ms, and within a burst only the last value of each path is sent (a slider at 60 sets/s gives at most 20 changed per path per second). Events therefore always arrive **after** the response.
- `{"event":"changed","path":"","value":{full state}}`: after `preset_load`, `reset_defaults` or a mapping change, sent once to **every** client including the sender (the response `ok` comes first, about 50 ms earlier); an empty path means the whole state is replaced. It replaces any single changed queued before it.
- `{"event":"changed","path":"presets","value":["můj"]}` and `{"event":"changed","path":"active_preset","value":null}`: after preset changes.
- `{"event":"status","cards":{"startech":true,"small":false},"bt_audio":"Owner - iPhone","cpu_temp":48.3,"throttled":false}`: when cards, `bt_audio` or `throttled` change (`cpu_temp` alone is not a change) and otherwise every 30 s.
  - `bt_audio` is the name of the phone connected for audio, or null.
  - `throttled` = undervoltage or the Pi is throttling right now.

Numbers in responses are floats (`-20.0`). The client must accept both int and float.

## State

```json
{"v":1,"seq":12,
 "global":{"volume_db":-25.0,"mute":false,"balance":0.0,"fader":0.0,"sub_db":0.0,"bass_db":0.0,"treble_db":0.0,"eq10":[0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0,0.0],"loudness":false},
 "channels":[{"id":"dash_l","name":"palubka l","gain_db":-6.0,"mute":false,"invert":false,"delay_ms":0.0,
   "output":"FL","available":true,"hpf":{"on":true,"freq":150.0},"lpf":{"on":false,"freq":20000.0},
   "peq":[{"freq":100.0,"gain_db":0.0,"q":1.0},{"freq":1000.0,"gain_db":0.0,"q":1.0},{"freq":8000.0,"gain_db":0.0,"q":1.0}]}, ...9×],
 "presets":["můj"],"builtin_presets":[{"id":"bose","name":"bose"}],"active_preset":null,"preamp_db":0.0,"listening_distances_cm":{"dash_l":90,"dash_r":135,"front_door_l":85,"front_door_r":140,"rear_door_l":95,"rear_door_r":140,"pillar_l":215,"pillar_r":235,"sub_center":240},
 "options":{"chimes":true},"bt":{"priority_device":null}}
```

`seq` increases with every state change.

### Global parameters

| key | range | meaning |
|---|---|---|
| `volume_db` | −60..0 | DSP master volume. Default −25. At Pi startup it is never above −15, even if more was saved. The iPhone's own volume (AVRCP) applies on top of it. |
| `mute` | bool | everything muted |
| `balance` | −1..1 | −1 = left only, +1 = right only, linear attenuation of the other side |
| `fader` | −1..1 | +1 = front only (dash, front doors), −1 = rear only (rear doors, D-pillars) |
| `sub_db` | −20..10 | extra level for `sub_center` |
| `bass_db` | −12..12 | low shelf at 100 Hz, all channels |
| `treble_db` | −12..12 | high shelf at 8 kHz, all channels |
| `eq10` | list of 10 numbers, each −12..12 dB | 10-band EQ on the stereo input before the split: 31 Hz (low shelf), 63, 125, 250, 500, 1k, 2k, 4k, 8k (peaking, Q 1.41), 16 kHz (high shelf) |
| `loudness` | bool | dynamic compensation by `volume_db`: low shelf at 100 Hz +8 dB at −40 dB and below, linearly down to 0 dB at −10 dB and above; high shelf at 10 kHz at 3/8 of the bass boost (max +3 dB) |

### Channel parameters

| key | range | meaning |
|---|---|---|
| `gain_db` | −30..6 | channel level |
| `mute` | bool | |
| `invert` | bool | polarity flip |
| `delay_ms` | 0..20 | time alignment |
| `hpf.on`, `hpf.freq` | bool, 20..2000 Hz | high pass LR4 (24 dB/oct) |
| `lpf.on`, `lpf.freq` | bool, 20..20000 Hz | low pass LR4 |
| `peq.N.freq`, `.gain_db`, `.q` | 20..20000 Hz, −12..12 dB, 0.3..10 | 3 parametric bands, gain 0 = off |
| `available` | bool | false = channel is permanently silent (hardware not connected). `sub_center` defaults to false; while it's false the Pi doesn't use the small card at all. Not part of presets. |
| `output` | `FL FR FC LFE RL RR SL SR`, for `sub_center` always `"small"` (read-only) | which card jack the channel plays on, change by swapping |

`id` and `name` are read-only. State is extended backward-compatibly (new keys `eq10`, `loudness`, `available`, `builtin_presets`, `preamp_db`, `listening_distances_cm`, `options`, `bt`), so the client must ignore unknown keys.

### Read-only state keys

| key | meaning |
|---|---|
| `preamp_db` | automatic headroom = minus the largest positive `eq10` band (0 when no band is above 0). Applied on the stereo input before the EQ so a boosted band cannot clip. Changes send `{"event":"changed","path":"preamp_db","value":-5.0}`. |
| `listening_distances_cm` | `{"<chid>": cm}` estimated distance of each speaker from the driver's head (from `meta.distances_cm_driver` in the profiles file, ODHAD, to be measured). For the app's time alignment helper: delay = (farthest − this) / 343 m/s. |

### Channels (`chid`, in state order)

| chid | name | amplifier | card output |
|---|---|---|---|
| `dash_l` | palubka l | VEVOR 1 CH1 | StarTech FRONT L (FL) |
| `dash_r` | palubka p | VEVOR 1 CH2 | StarTech FRONT R (FR) |
| `front_door_l` | přední dveře l | VEVOR 1 CH3 | StarTech SURROUND L (SL) |
| `front_door_r` | přední dveře p | VEVOR 1 CH4 | StarTech SURROUND R (SR) |
| `rear_door_l` | zadní dveře l | VEVOR 2 CH1 | StarTech CENTER/BASS (FC) |
| `rear_door_r` | zadní dveře p | VEVOR 2 CH2 | StarTech CENTER/BASS (LFE) |
| `pillar_l` | d sloupek l | VEVOR 2 CH3 | StarTech BACK L (RL) |
| `pillar_r` | d sloupek p | VEVOR 2 CH4 | StarTech BACK R (RR) |
| `sub_center` | sub a centr | XH-M311 | small USB card, mono L+R/2 on both jacks |

- Inputs: L channels get L, R channels get R, `sub_center` gets (L+R)/2.
- Default HPF:

  | Channels | HPF |
  |---|---|
  | dash, D-pillars | 150 Hz |
  | doors | 80 Hz |
  | `sub_center` | 25 Hz (subsonic) |

- LPF is off by default, including on `sub_center`, because the centre speaker on the same amplifier needs mids. When switched on, `sub_center` starts at 120 Hz.
- The card output column is the **default mapping**. It was derived from FAKTA.md and the CM106 7.1 order. Check it with the test tones; if it's wrong, change it from the app (`output`).

## Default presets

- There are no default user presets any more. The old `všichni` and `řidič` are now the built-in profiles `vsichni` and `ridic`. On start the Pi deletes user presets with those two old names (only if the built-in profile exists) and moves `active_preset` to the new id. Other user presets stay.

## Test transport (TCP)

- On the Pi, `127.0.0.1:7878` only. From the Mac: `ssh -N -L 7878:127.0.0.1:7878 audi-dsp`.
- Every packet is `2 B big-endian length + packet`, the same framing as BLE.
- The server uses MTU 185 (payload 181); the client sends packets up to 182 B.
- Several clients can connect at once, and events go to all of them (BLE + TCP).
- Client: `tcp_transport.TcpClient`. Tests: `tools/ble_test/conformance.py`; DSP measurement on the Pi: `python3 /opt/zvukar/selftest.py`.

## Several centrals at once (iPhone + test Mac)
- BlueZ sends every notification to ALL subscribed centrals. The Pi cannot address one central, so with two or more centrals that have written to it, own changes are echoed back as well (a client must accept a changed for its own set). Answers to one client's `id` reach the others too, so clients must ignore ids they did not send (the Mac test client starts its ids at a random number above 100000).
- Notification packets are cut for the SMALLEST ATT MTU any connected central has reported (not the last writer's), otherwise the client with the smaller MTU gets truncated packets.
- A device that is not on the allowlist gets ATT NotAuthorized on writes. It can still read and receives notifications (status events), so the symptom is "status arrives, but no answer to any command". macOS does not always report that error to bleak.
