# Pi Zero 2 W: Bluetooth repro + hands-free (proof of concept)

`setup_bt_audio.sh` udělá z Pi (`audi-dsp`, Pi OS Lite 64bit trixie) bluetooth reproduktor a handsfree pro iPhone:

- **Hudba (A2DP sink):** iPhone → Pi → USB zvuková karta (jack výstup).
- **Hovory (HFP HF):** hlas z telefonu jde na výstup USB karty, mikrofon USB karty jde do telefonu. Potlačení ozvěny: WebRTC (PipeWire `module-echo-cancel`), používá se jen pro hovory, hudba jde mimo něj.
- **Párování bez obrazovky:** Pi je pořád viditelné jako `audi-dsp` (třída Car Audio), páruje se bez PINu a zařízení rovnou označí jako důvěryhodné. Když je telefon připojený, Pi se skryje. Po startu nebo výpadku se samo znovu připojí k naposledy spárovanému telefonu.

## Spuštění
```bash
scp pi/setup_bt_audio.sh audi-dsp:
ssh audi-dsp 'sudo bash setup_bt_audio.sh'
ssh audi-dsp 'sudo reboot'      # poprvé nutné (vypnutí HDMI zvuku v config.txt)
```
Skript jde pouštět opakovaně. USB kartu připoj předem, jinak se nenastaví úrovně mixeru (stačí skript pustit znovu). Bez potlačení ozvěny: `sudo ENABLE_AEC=0 bash setup_bt_audio.sh`.

## Co nastaví
| Část | Kde |
|---|---|
| Balíky: pipewire, wireplumber, libspa-0.2-bluetooth, bluez, alsa-utils, pulseaudio-utils, python3-dbus | apt `--no-install-recommends` |
| PipeWire + WirePlumber jako uživatelské služby `pi`, `loginctl enable-linger` (běží i bez přihlášení) | `systemctl --user` |
| Role BT `a2dp_sink hfp_hf`, nativní HFP backend (bez oFono), mSBC, `seat-monitoring = disabled` | `~/.config/wireplumber/wireplumber.conf.d/50-audi-dsp-bluez.conf` |
| Hovory přes potlačení ozvěny (`target.object`) | `.../60-audi-dsp-hfp-aec.conf` + `~/.config/pipewire/pipewire.conf.d/60-audi-dsp-echo-cancel.conf` |
| Ignoruje HDMI/onboard zvuk, USB karta má prioritu a neusíná | `.../51-audi-dsp-alsa.conf`, `config.txt`: `dtparam=audio=off`, `vc4-kms-v3d,noaudio` |
| Takt 44,1/48 kHz, quantum 1024 (šetří CPU) | `.../50-audi-dsp-clock.conf` |
| BlueZ: jméno, třída, viditelnost bez limitu, `JustWorksRepairing`, jen BR/EDR, reconnect | `/etc/bluetooth/main.conf` (záloha `.orig-audi-dsp`) |
| Agent pro párování a reconnect | `/usr/local/bin/bt-car-agent`, `bt-car-agent.service` |
| Hlasitost: výstup 70 %, mikrofon 50 %, HW mixer karty výstup 100 % a mic 50 % | wpctl + amixer/alsactl |

## Ověření
Na konci skript vypíše testy. Nejdůležitější:
```bash
aplay -l; arecord -l                 # USB karta je vidět
wpctl status                         # USB karta je výchozí (*) výstup a vstup
bluetoothctl show                    # Alias audi-dsp, UUIDs: Audio Sink + Handsfree
speaker-test -c 2 -t wav -l 1        # zvuk do jacku
arecord -f S16_LE -r 48000 -c 1 -d 5 /tmp/mic.wav && aplay /tmp/mic.wav
journalctl -u bt-car-agent -f        # párování a reconnect
```
Pak na iPhonu: spárovat `audi-dsp`, pustit hudbu, zavolat. V průběhu hovoru `pw-link -l | grep -A2 bluez` (telefon je propojený s `audi_ec_sink` a `audi_ec_source`).

## Známé záludnosti
- **Wi-Fi a BT sdílí jeden čip i anténu** (CYW43436, jen 2,4 GHz). Při hudbě a zároveň hodně Wi-Fi provozu se zvuk může trhat. Pomáhá: během testů nestahovat přes Wi-Fi, Wi-Fi blízko routeru, v autě Wi-Fi úplně vypnout (`dtoverlay=disable-wifi` nebo `nmcli radio wifi off`). BLE je vypnuté (`ControllerMode = bredr`), aby rádio mělo víc času.
- **BT jede přes UART.** Overlay `miniuart-bt` nebo `disable-bt` v `config.txt` BT rozbije, skript na to upozorní. Nezapínat sériovou konzoli na `serial0`.
- **Kodek jen SBC (mSBC u hovorů).** Debian kvůli licenci nemá AAC (fdk-aac), iPhone tedy posílá SBC, na repro v autě to stačí.
- **Kdokoli poblíž se může spárovat**, když Pi nemá připojený telefon (bez PINu). Na proof of concept je to v pořádku, později jde párování povolit jen po stisku tlačítka (GPIO).
- **Zpoždění hudby** je kvůli bufferům A2DP asi 150–250 ms. U hudby to nevadí, u videa iOS zpoždění samo vyrovná.
- **Ozvěna:** potlačení ozvěny funguje jen tehdy, když mikrofon nesnímá hlavně z repro a hlasitost není extrémní. Mikrofon dát ke stropu nebo ke sloupku, ne k reproduktoru. Když hovor zní divně, zkusit `ENABLE_AEC=0`.
- **Levné USB karty** posílají mikrofon zpátky do sluchátek (C-Media „Mic playback“). Skript ho ztlumí. Když se piská, kontroluj `alsamixer -c 1`.
- **Napájení:** Pi Zero 2 W a USB karta potřebují aspoň 2,5 A. Slabý zdroj nebo kabel způsobí výpadky BT a lupání (`vcgencmd get_throttled`).

# zvukar: DSP + BLE ovládání (`setup_dsp.sh`, `dsp/`)

Celé zvukové zpracování běží v Pi: **PipeWire filter-chain**, ne CamillaDSP. Ten se sám přizpůsobí, když se nějaká zvukovka odpojí nebo připojí, hovory jdou stejnou cestou a každá hodnota se dá měnit za běhu bez výpadku zvuku. Ovládá se z iOS appky přes **BLE** (protokol `dsp/PROTOKOL.md`).

```
iPhone A2DP / hovory → null sink audi_dsp [FL FR] → zvukar-chain (pipewire -c $XDG_RUNTIME_DIR/zvukar/chain.conf)
   main: 8× (mixer → HPF LR4 → LPF LR4 → 3× PEQ → bass/treble → polarita → delay) → audi_startech_out (7.1)
   sub:  1× totéž, mono (L+R)/2 → audi_small_out (malá karta, jen když je připojená)
```

| Část | Kde |
|---|---|
| program | `/opt/zvukar/*.py`, `zvukar` v `/usr/local/bin` |
| služby (uživatel pi) | `zvukar.service` (API, BLE, TCP 127.0.0.1:7878, hlídání karet), `zvukar-chain.service` (filter-chain) |
| uložené nastavení | `/boot/firmware/zvukar/config.json` (+ `.bak`), zapisuje root helper `/usr/local/sbin/zvukar-save` (remount rw, fsync, remount ro), funguje i se zapnutým overlayem |
| PipeWire | `~/.config/pipewire/pipewire.conf.d/55-zvukar-rate.conf` (graf napevno 48 kHz), `70-zvukar-sink.conf` (audi_dsp) |
| WirePlumber | `70-zvukar-devices.conf` (jména karet audi_startech_out/in, audi_small_out) |
| BlueZ | `ControllerMode = dual` (BLE pro appku), advertising jen bez připojené appky |

Instalace (overlay musí být vypnutý):
```bash
ssh audi-dsp 'sudo bash setup_car_mode.sh overlay-off && sudo reboot'
ssh audi-dsp 'rm -rf zvukar_src && mkdir zvukar_src' && scp -r pi/dsp pi/setup_dsp.sh audi-dsp:zvukar_src/
ssh audi-dsp 'sudo bash zvukar_src/setup_dsp.sh && sudo reboot'
ssh audi-dsp 'sudo bash setup_car_mode.sh overlay-on && sudo reboot'
```
Rychlá změna kódu (overlay vypnutý): `pi/deploy_dsp.sh`.

Znělky (`dsp/chime.py`): ready po startu (Pi připravené na připojení), connected a disconnected u telefonu. Vypnout: `set options.chimes false`. Dva telefony (`dsp/bt_policy.py` + bt-car-agent): přednost má `bt.priority_device`, hraje vždy jen jeden telefon. Detaily v `dsp/PROTOKOL.md`. `deploy_dsp.sh` nasadí i bt-car-agent.

Testy:
- `cd pi/dsp && python3 -m unittest discover -s tests` (Mac, 38 testů),
- `ssh audi-dsp 'python3 /opt/zvukar/selftest.py'` měří skutečné DSP na Pi (tichý signál -30 dBFS, výstupy karet ztlumené přes amixer, nastavení se zálohuje a vrátí),
- `tools/ble_test/conformance.py` testuje protokol přes TCP tunel.

Logy: `sudo journalctl _SYSTEMD_USER_UNIT=zvukar.service -f`.
Nový telefon pro ovládání: `systemctl --user stop zvukar; zvukar --reset-ble-allow; systemctl --user start zvukar`.

# Rychlý start (`setup_fast_boot.sh`)
Zkrácení startu, aby hudba hrála co nejdřív po nastartování. Měření, plán a zdroje jsou v `docs/RYCHLY_START_PI.md`. Nasazuje se s vypnutým overlayem: `sudo bash setup_fast_boot.sh apply`, vrácení `undo`, stav `status`. Testy: `python3 -m unittest discover -s pi/tests`.

# Hotový image pro cizí lidi (`image/`)
Stažitelný image pro Pi Zero 2 W (balenaEtcher/Imager → zapnout → hraje). Stock Raspberry Pi OS Lite + předinstalované balíky + první start pustí tytéž `setup_*.sh` offline, pak overlay a reboot. Nastavení přes `zvukar/settings.txt` na boot oddílu. Návod a build (lokálně i GitHub Actions): `image/README.md`, kontroly `bash pi/image/tests/run_all.sh`. Skripty berou z prostředí `ZVUKAR_USER`, `BT_NAME`, `ZVUKAR_HOSTNAME`, `setup_car_mode.sh` umí `NO_AP=1`; bez nich se chovají jako dřív.
