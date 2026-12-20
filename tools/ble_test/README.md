# ble_test: testovací BLE klient pro audi-dsp (Mac)

Ověřuje GATT server na Pi proti protokolu (`pi/dsp/PROTOKOL.md`).

| Soubor | K čemu |
|---|---|
| `audidsp_proto.py` | UUID, rámování (chunk, Reassembler), kontrola schématu stavu. Referenční implementace pro Pi i iOS |
| `vectors.json` (= `pi/dsp/PROTOKOL_VEKTORY.json`) | golden vektory rámování při MTU 23/185/512, generuje `make_vectors.py` |
| `audidsp_client.py` | async klient (bleak/CoreBluetooth), páruje odpovědi podle `id`, eventy do fronty |
| `conformance.py` | živé testy proti Pi (scan, schéma, set + changed, rozsahy, presety, reset, tón, status, velké zprávy, souběh, reconnect). Co změní, vrátí zpět |
| `mock_server.py` | referenční server v paměti (bez BLE), na offline testy |
| `cli.py` | ruční ladění: `get`, `set <path> <value>`, `save/load/del`, `tone`, `events` |
| `run_live.sh` | spouští BLE skripty přes mini .app s Bluetooth oprávněním |

## Spuštění
```bash
cd tools/ble_test
python3 -m venv .venv && .venv/bin/pip install bleak pytest   # jednou
.venv/bin/pytest -q                       # offline: framing, vektory, conformance proti mocku (69 testů, včetně celé suity přes TCP proti mocku)
./run_live.sh scan                        # najde audi-dsp v dosahu?
./run_live.sh conformance.py -v           # živé testy proti Pi
./run_live.sh conformance.py --only presets,status_event
# debug TCP (rámování stejné, paket = 2 B big-endian délka + paket ≤ 182 B, MTU 185):
.venv/bin/python conformance.py --tunnel audi-dsp --ssh audi-dsp            # tunel si otevře sám
.venv/bin/python conformance.py --tunnel audi-dsp --ssh audi-dsp --reboot   # + 1× reboot na konci
.venv/bin/python mock_server.py --port 7878 & .venv/bin/python conformance.py --tcp 127.0.0.1:7878  # offline
```
Stress a robustnost: 1000 rychlých `set` (tažení slideru), dva klienti najednou (eventy jdou oběma), zprávy 20 kB,
nedokončená zpráva + resync, nevalidní JSON, neznámé příkazy, fuzz 2000 náhodných paketů, porušení TCP rámování
(nulová/přerostlá délka, useknutý rámec, náhodný proud), 8 spojení naráz. Persistence: `set` → `systemctl --user
restart zvukar` → hodnota drží; s `--reboot` totéž přes reboot (overlayroot). Reboot se přeskočí, když na Pi běží apt/setup.
Interaktivní `cli.py` potřebuje terminál: v Terminal.app `.venv/bin/python cli.py`.

## Záludnosti
- **macOS zabije python (SIGABRT, kód 134)**, když BLE spustí proces bez `NSBluetoothAlwaysUsageDescription` (např. `claude` CLI). Proto `run_live.sh` balí běh do `build/AudiDspBleTest.app` s tím klíčem. Terminal.app klíč má, tam jde python přímo.
- **Pakety jedné zprávy se nesmí prokládat** s pakety jiné zprávy. Klient má zámek na zápis; Pi musí stejně serializovat notifikace (odpověď a eventy celé po sobě).
- Plný stav má ~2,5 kB: při MTU 23 je to 136 paketů, takže index paketu přeteče přes 127 (mod 128) běžně.
- Events: `changed` s `path` = konkrétní cesta; `""` = celý stav (preset_load, reset_defaults); `presets` a `active_preset` po preset_save/delete; set při aktivním presetu pošle i `active_preset` = null.

## Neinteraktivní příkazy a ladění paketů
- `./run_live.sh oneshot.py state|status|set <path> <v>|tone <chid> [s]` (run_live nepředává stdin, proto ne cli.py)
- Mapování repráků v autě: `.venv/bin/python mapping_walk.py --tunnel audi-dsp --ask` vypíše kanál -> výstup, pustí tón do každého
  kanálu a podle odpovědí (odkud hrálo) spočítá opravné `set channels.<id>.output`; `--apply` je pošle. `--swap-zones [--apply]` prohodí
  výstupy předku a zadku po zesilovačích (palubka <-> zadní dveře, přední dveře <-> D sloupky), znovu = zpět. `--state` jen výpis.
- `./run_live.sh rawdump.py` vypíše každý notify paket (délka, hlavička)
- Když chodí eventy status, ale žádná odpověď na příkaz: Mac není na allowlistu Pi (první spárované zařízení = iPhone). Na Pi: zastavit službu, `zvukar --ble-allow-next`, spustit, znovu připojit z Macu.
- run_live.sh sdílí build/args a build/last_run.log: nespouštět dva běhy naráz.
