# MOST25 odposlech: Pico 2 + Mac (krok 0 plánu)

Pasivní odposlech optického kruhu MOST25 v Audi Q7 4L (MMI 2G, 44,1 kHz). Optický modul TE z Bose (FOT) přijme světlo, jeho výstup jde drátem zpátky do vysílače (opakovač, kruh drží) a zároveň do Pico 2. Pico signál převzorkuje a pošle do Macu. Mac z toho dekóduje rámce, řídicí zprávy a synchronní data.

Cíl: zjistit, co MMI posílá, když zesilovač chybí. Hledáme zprávy na FBlock 0x22, opakované dotazy NetBlock na chybějící uzel, Connect/Allocate a nenulový zvuk v synchronní části. Plán je v `docs/index.md` a zapojení FOT v `docs/index.md`.

## Co je ověřené a co ne

| Část | Stav |
|---|---|
| Dekodér (`host/decode.py`) | **Ověřeno jen simulací.** 22 testů: syntetický kruh → biphase → převzorkování 300 i 150 Msps, odchylka ±150 ppm, jitter do 0,1 UI rms, nesymetrie střídy ±0,2 UI. Automaticky pozná 4 varianty parity, pořadí bitů, 3 tvary preambule a začátek bloku. |
| Generátor samotestu (`firmware/testgen.h`) | Ten samý C kód, který běží v Pico, se v testu přeloží na Macu a jeho výstup dekodér přečte (smyčka bez chyby, obě zprávy). |
| Firmware (`most_sniffer.uf2`) | **Přeloženo, na Pico 2 zatím nespuštěno.** Přetaktování na 300 MHz, PIO, DMA, USB a takt vzorkování jsou na hardwaru neověřené. |
| Skutečný signál MOST | **Neznámý.** Tvar preambule, pravidlo parity, pořadí bitů a CRC nejsou ve veřejné specifikaci. Dekodér je proto hádá a vypíše skóre všech kandidátů. Jestli je výstup FOT na 3,3 V a v jaké polaritě, je taky neověřené. |
| Zapojení FOT | Podle netlistu usb2most. Číslování pinů je potřeba ověřit pípáním na desce Bose. |

## Zapojení

Pico 2 je napájené z USB Macu. Fyzická čísla pinů Pico 2 jsou v závorce.

| FOT modul (J1 z Bose) | kam | poznámka |
|---|---|---|
| pin 3 + pin 5 (VCC) | Pico **3V3(OUT)** (36) | jen pokud je modul 3,3V, viz níže |
| pin 2 + pin 6 + stínění | Pico **GND** (38) | |
| pin 4 (CONT, výkon vysílače) | **rezistor 15 kΩ na 3V3** (36) | ne na GPIO (oprava 2026-12-16) |
| pin 8 (výstup přijímače, RX) | Pico **GP2** (4) **a zároveň** drátem na FOT pin 1 | opakovač, kruh drží |
| pin 1 (vstup vysílače, TX) | z FOT pin 8 | co nejkratší drát |
| pin 7 (STATUS, L = světlo) | Pico **GP3** (5) | Pico má zapnutý vnitřní pull-up |
| | Pico **GP4** (6) | jen pro samotest na stole, v autě nezapojovat |

Datové dráty (pin 8 → GP2, pin 8 → pin 1) dělej co nejkratší, ideálně pod 10 cm, a kroucené s GND. Signál má hrany každých 22 ns.

### Napájení 3,3 V, nebo 5 V? Nejdřív změřit

Usb2most (OS8104A) napájí modul 3,3 V. Bose má krystal 22,5792 MHz, takže v něm je nejspíš starý OS8104, a ten běží na 5 V. Modul tedy může být 5V verze.

1. Na desce Bose, dokud je modul připájený, změř napětí proti kostře na pinu 3 a 5. Deska musí být napájená. Jestli nejde napájet, změř aspoň, kam piny 3/5 vedou (LDO 3,3 V, nebo 5V větev).
2. Změř taky odpor mezi pinem 4 a VCC. Tolik má mít náš rezistor (u 3,3V modulu 15 kΩ).
3. **3,3 V:** zapoj podle tabulky.
4. **5 V:** VCC modulu dej na Pico **VBUS** (40), tedy 5 V z USB, a rezistor z pinu 4 na 5 V. Výstupy pin 8 a pin 7 pak mají 5V úrovně. Piny RP2350 sice snesou 5 V, ale jen když je Pico napájené. Proto dej na GP2 i GP3 dělič 1 kΩ (ze signálu) / 2,2 kΩ (na GND). Drát pin 8 → pin 1 zůstává přímý.

## Firmware

Hotový soubor je `most_sniffer.uf2`.

**Nahrání:** drž tlačítko BOOTSEL na Pico 2 a připoj USB. Objeví se disk `RP2350`. Zkopíruj na něj `most_sniffer.uf2`, Pico se samo restartuje. Pak se objeví port `/dev/cu.usbmodem…`.

**Sestavení od nuly** (bez sudo). Toolchain se jednou stáhne do `~/toolchains`:
```sh
mkdir -p ~/toolchains && cd ~/toolchains
curl -LO https://developer.arm.com/-/media/Files/downloads/gnu/14.2.rel1/binrel/arm-gnu-toolchain-14.2.rel1-darwin-arm64-arm-none-eabi.tar.xz
tar xJf arm-gnu-toolchain-14.2.rel1-darwin-arm64-arm-none-eabi.tar.xz && rm arm-gnu-toolchain-*.tar.xz
git clone --depth 1 -b 2.1.1 https://github.com/raspberrypi/pico-sdk.git
cd pico-sdk && git submodule update --init --depth 1 lib/tinyusb
cd ~/dev/audi_Q7_bose/tools/most_sniffer/firmware && ./build.sh   # cmake z brew; poprvé se sestaví i picotool
```

**Jak to funguje:**
- Takt 300 MHz (2× jmenovitý) při napětí jádra 1,20 V. Kód běží celý z RAM (`copy_to_ram`), takže flash přetaktování neomezuje.
- PIO dělá `in pins,1`, jeden vzorek za takt, tedy 300 Msps a asi 6,6 vzorku na UI. UI je 22,14 ns, protože 512 bitů × 44 100 × 2 (biphase).
- DMA ukládá vzorky do bufferu 416 KiB. Jeden burst tak trvá asi 11,4 ms, což je asi 500 rámců a 31 řídicích bloků.
- Přenos do Macu po USB Full Speed trvá na burst asi 0,5 až 1 s. Mezi bursty se nenahrává, takže zprávy chytáme vzorkem. MOST si ale zprávy opakuje (dotazy, notifikace).
- Když 300 MHz nepoběží stabilně, zkus `clk 250000` (pak 250 Msps, 5,5 vzorku/UI). Dekodér funguje i při 150 Msps (`div 2`, ověřeno simulací).

### Protokol (USB CDC, řádky s `\n`)

| příkaz | odpověď |
|---|---|
| `ping` | `PONG` |
| `info` | `INFO fw=… clk_hz=… sps=… max_ms=… status=… light=… edge_rate_mhz=…`. Krátká sonda RX: se světlem čekej zhruba 30 až 45 M hran/s. |
| `cap [ms]` | `CAP BEGIN seq= words= bytes= sps= … status_before= edges= trig=now`, pak přesně `bytes` binárních dat (32bit slova LE, první vzorek = bit 0), pak `\nCAP END seq= crc32=` (zlib CRC32) |
| `arm ms delay_us [status\|act] [timeout_ms]` | Čeká, až se rozsvítí (STATUS → 0), nebo na první hranu na RX. Pak počká `delay_us` a zachytí. Jakýkoli znak čekání zruší. |
| `mon 0\|1 [perioda_ms]` | Tep `HB t_us= status= light= edge_rate_mhz=`. Události `EV t_us= status= light=` chodí vždy, z přerušení na GP3. |
| `div n` / `clk khz` | Dělička vzorkování / takt jádra |
| `selftest 0\|1` | Generátor syntetického MOST signálu na GP4 |

LED na Pico svítí, když STATUS hlásí světlo.

## Mac: nahrávání a dekódování

Stačí Python 3 s numpy, bez rootu a bez pyserial (port se ovládá přes termios). Testy potřebují pytest.

```sh
cd ~/dev/audi_Q7_bose/tools/most_sniffer/host
python3 record.py info                 # zkouška spojení
python3 record.py cap --ms 0           # jeden burst (celý buffer)
python3 record.py arm --delay-us 0     # burst hned po rozsvícení kruhu (studený start)
python3 record.py session --every 5    # relace: tep, burst každých 5 s, značky z klávesnice
python3 decode.py ../recordings/<relace>/        # rozbor
python3 decode.py ../recordings/<relace>/ -v     # + skóre všech kandidátů (posun/pořadí bitů/parita)
python3 decode.py ../recordings/<relace>/ --wav 0   # synchronní bajty 1..4 → sync.wav
pytest -q tests                        # testy dekodéru (simulace)
```

Při relaci napiš značku a stiskni Enter (např. `odemceno`, `mmi zapnuto`, `radio`, `hlasitost +`). Značka se uloží s časem a hned se po ní zachytí burst. `c` + Enter udělá burst hned, `q` + Enter relaci ukončí. Nahrávky jsou v `tools/most_sniffer/recordings/` a git je ignoruje. Důležité relace přidej ručně přes `git add -f`.

**Co dekodér vypíše:**
- **Hodiny:** UI ve vzorcích, rámcová frekvence (44,1 nebo 48 kHz), histogram běhů 1/2/3 UI, rezidua PLL a nesymetrie střídy.
- **Rámce:** počet, chyby kódu, skluzy, zvolený posun preambule, pořadí bitů a parita s procentem shody, Boundary Descriptor, vzory preambule a způsob nalezení bloků.
- **Řídicí zprávy:** `zdroj->cíl typ FBlock.Inst.FktID.OpType` se jmény z MOST 2V5 a daty. Opakování jsou sloučená (`xN`).
- **Synchronní data:** které bajty 1..60 jsou nenulové (= zvuk na kruhu).
- **SOUHRN:** světlo (události STATUS), odesílatelé, FBlocky. Pak zvlášť **AudioAmplifier 0x22**, **NetBlock dotazy bez odpovědi** (chybějící uzel), Connect/alokace, Configuration, ShutDown a FktID výrobce 0xC00–0xEFF.

Když dekodér napíše **POZOR** nebo **NEJEDNOZNAČNÉ**, parita nerozhodla. To se stává hlavně na tichém kruhu, kde jsou v rámcích samé nuly. Pak se pusť s `-v` a případně zadej volby ručně: `--pre-offset`, `--bit-order`, `--parity`, `--block-offset`.

## Samotest na stole (před autem)

1. Nahraj firmware a spusť `python3 record.py info`. Má odpovědět `INFO … clk_hz=300000000`.
2. Propoj drátem **GP4 (pin 6) → GP2 (pin 4)**. FOT zatím nezapojuj.
3. `python3 record.py raw "selftest 1"`, pak `python3 record.py cap`, pak `python3 decode.py ../recordings/<relace>/`.
4. Očekávaný výsledek: 44,1 kHz, parita 100 %, bloky podle preambule a dvě zprávy: `0100->0110 22.01.400.0 AudioAmplifier.Volume … [40]` a `0100->0FFF 01.00.000.1 NetBlock.FBlockIDs.Get`. Synchronní bajty 1 až 4 budou nenulové.
5. Tím je ověřené vzorkování, DMA, USB i dekodér. Pak `selftest 0` a drát odpoj.
6. Pokud samotest neprojde, zkus `clk 250000` a znovu. Výsledek zapiš sem.

## V autě

**Bezpečnost:** uzel bez proudu = přerušený kruh. MMI pak nehraje, nemá zvuk ani navigační hlášení a může zapsat chyby. Smyčku **4E0 973 802** měj pořád u sebe a po měření ji vrať. Pico je napájené jen z Macu: když Mac usne nebo vytáhneš USB, kruh se přeruší. Na Macu proto vypni uspávání, nebo nech běžet `caffeinate -dis`.

1. Ověř zapojení FOT (tabulka výše) a napětí (3,3/5 V).
2. U zesilovače J525 vytáhni smyčku 4E0 973 802 a místo ní zasuň optický konektor auta do modulu FOT. Směr je důležitý: vlákno z MMI jde do přijímače, vysílač vede dál. Když kruh nenaskočí, zkus konektor otočit.
3. Pico připoj k Macu. `python3 record.py info` má ukázat `light=1` a `edge_rate_mhz` asi 30 až 45, jakmile je kruh vzhůru.
4. Spusť `python3 record.py session --every 3` a za běhu zapisuj značky:
   - **studený start:** auto zamčené a spící (kruh tmavý), Pico připojené. Na úplně první milisekundy spusť předem samostatně `python3 record.py arm --delay-us 0`, pak relaci. Pro další body (např. `arm --delay-us 200000` = 200 ms po rozsvícení) je potřeba kruh znovu nechat usnout a probudit.
   - `odemceno` (odemčení, kruh se probudí)
   - `mmi zapnuto`, `radio`, `cd/hudba`
   - `hlasitost +` a `hlasitost -` (po několika krocích), `balance`, `fader`, `basy`, `vysky`
   - `navigace hlaseni`, `telefon` (pokud jde)
   - `mmi vypnuto`, `zamceno`, pak počkat, až kruh zhasne (události EV light=0)
5. Po měření: vrátit smyčku 4E0 973 802 a zkontrolovat, že MMI hraje (bez zesilovače stejně nebude, ale nesmí hlásit nové chyby kruhu).
6. Doma: `python3 decode.py ../recordings/<relace>/ -v > ../recordings/<relace>/rozbor.txt` a závěry zapsat do `docs/index.md`.

## Soubory

- `firmware/sniffer.c`: hlavní program (USB, příkazy, vzorkování, STATUS, samotest)
- `firmware/sampler.pio`: PIO programy (vzorkovač, generátor samotestu)
- `firmware/testgen.h`: generátor syntetických rámců pro samotest (čisté C)
- `most_sniffer.uf2`: sestavený firmware
- `host/record.py`: nahrávání
- `host/decode.py`: rozbor a výpis
- `host/mostphy.py`: hodiny, biphase, rámce, bloky
- `host/mostproto.py`: řídicí zprávy MOST 2V5
- `host/synth.py`: syntetický kruh pro testy; nápad podle Oleg-mk/MOST25-to-AUDIO `virtual_most_source` (CERN-OHL-S), kód napsaný znovu
- `host/tests/`: pytest

## Další krok (po první nahrávce)

Když se potvrdí tvar preambule a parity, dá se dekódování biphase přesunout přímo do PIO. Pico by pak posílalo jen 2 řídicí bajty na rámec, tedy nepřetržitý log zpráv bez mezer mezi bursty.
