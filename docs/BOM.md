# Bill of materials

This is what ended up in the car: an Audi Q7 4L (2007) with MMI 2G, where the Bose amplifier (J525), locked by Component Protection, was replaced by a Raspberry Pi doing the DSP and two cheap 4-channel amplifiers. The phone streams to the Pi over Bluetooth, the Pi drives an 8-channel USB sound card, and the amplifiers feed the original speakers through the original 32-pin connector (T32c).

Prices are what we paid or what the part costs in Central Europe in December 2026, converted at about 25 CZK per EUR. Treat them as rough numbers. Anything marked "(verify)" is something I'm not fully sure about.

## Parts used in the build

| Qty | Part | Model / part number | What it does | Approx. price (EUR) | Where to get it |
|---|---|---|---|---|---|
| 1 | Raspberry Pi Zero 2 WH | Raspberry Pi Zero 2 W with soldered header | Bluetooth receiver (A2DP + hands-free), DSP (PipeWire filters: EQ, crossovers, delays, per-speaker routing), BLE control for the phone app | ~20 (verify) | Raspberry Pi resellers |
| 1 | microSD card, 16 to 32 GB | any branded A1 card | Pi system. The root file system runs read-only (overlay), so cutting power with the engine does not corrupt it | ~6 | electronics store |
| 1 | USB 7.1 sound card | AXAGON ADA-71 (Sound Box 7.1, C-Media CM106, USB ID 0d8c:0102) | 8 real analog outputs, one per speaker pair. Linux names it "ICUSBAUDIO7D" because it uses the same chip as the StarTech card | ~25 (verify) | electronics store / online |
| 1 | USB OTG adapter or cable | micro-USB male to USB-A female (verify the exact cable used) | connects the sound card to the Pi's data port (the middle "USB" port, not "PWR") | ~4 | electronics store |
| 4 | 3.5 mm jack to 2× RCA cable, about 1 m | e.g. Vention 3.5 mm male to 2× RCA male | sound card outputs (FRONT, SIDE, C/SUB, REAR) to the amplifier inputs | ~4 each, ~16 total | electronics store / online |
| 2 | 4-channel class AB car amplifier | VEVOR MXAB400.4 | drives the 8 speaker pairs, one pair per channel. Rated for 2 Ω loads; the Bose speakers are low impedance | ~50 each, ~100 total (one was used, one new) | VEVOR store, marketplaces, second hand |
| 1 | voltage-sensing switch with relay | XH-M609 (6 to 60 V, relay NO 10 A, display) | turns the system on only when the engine runs. Set to switch off below 13.0 V with 0.5 V hysteresis (on at about 13.5 V) | ~4 | AliExpress / local electronics store |
| 1 | add-a-fuse (fuse tap), MINI blade size | generic MINI add-a-fuse | takes constant +12 V from a free slot in the fuse panel in the right side of the trunk, feeds the XH-M609 | ~2 | auto parts store / online |
| 1 | MINI blade fuse 10 A | standard red MINI fuse | protects the switched +12 V line | ~1 (pack of 10 ~2) | auto parts store |
| 1 | step-down converter 12 V to 5 V, 3 A, USB-A output | LaskaKit "step-down měnič 12V 5V 3A USB" (or any similar 3 A buck module) | powers the Pi from the switched +12 V | ~6 | LaskaKit / AliExpress |
| 1 | USB-A to micro-USB cable, 0.5 m | any short, decent quality cable | converter to the Pi's "PWR" port | ~4 | electronics store |
| 1 | WAGO 221-413 (3 ports) | WAGO 221-413 | "+12 V" splitter: pin 1 of T32c to both amplifiers | ~1 | hardware store |
| 1 | WAGO 221-415 (5 ports) | WAGO 221-415 | ground splitter: pin 2 of T32c to both amplifiers, the converter and the XH-M609 | ~1.5 | hardware store |
| 1 | WAGO 221-414 (4 ports) | WAGO 221-414 | switched +12 V: XH-M609 output to both amplifier REM inputs and the converter (one port left free for a future sub amp) | ~1 | hardware store |
| about 2.5 m each | power wire 4 mm², red and black | H07V-K 4 mm² | +12 V and ground from the T32c connector to the amplifiers | ~5 | hardware store |
| about 15 m | speaker wire 2× 0.75 mm² | generic | amplifier outputs to the T32c connector, REM wire, XH-M609 wiring (two cores twisted together where more current flows) | ~8 | hardware store |
| 1 | T32c adapter | made from the original 32-pin male header cut out of the old Bose amp | plugs into the car's own connector, so no factory wiring is cut | 0 if you have the old amp, otherwise a broken donor amp 4L0 035 223 / 4F0 035 223 for ~30 to 60 | your old amp / used parts market |
| 1 | optical MOST loop | Audi 4E0 973 802 or generic MOST bridge plug (verify) | closes the MOST fiber ring where the Bose amp used to sit, so MMI and the rest of the ring keep working (MMI sound is lost) | ~5 to 20 (verify) | used parts / AliExpress / eBay |
| 1 set | heat shrink tubing, zip ties, electrical tape | generic | insulation and cable management | ~5 | hardware store |

**Total: about 220 EUR (roughly 5,500 CZK)**, not counting tools. The two amplifiers are almost half of it. If you buy the T32c header as a donor amp, add 30 to 60 EUR.

Notes:

- Power comes from pin 1 of the T32c connector (constant +12 V, protected by the original Bose fuse in the trunk fuse panel, 30 A). Do not put a bigger fuse there. Ground comes from pin 2. No new cable from the battery was needed.
- There is no ignition-switched (terminal 15) wire in the trunk of this car. That's why the XH-M609 is used: the system plays only when the engine runs. The XH-M609 draws 20 to 120 mA all the time because of its display, so if the car sits for more than about a week, pull the 10 A fuse from the add-a-fuse.
- The switched line carries about 0.8 A in total (two REM inputs plus the Pi).
- The amplifiers' recommended power wire is 10 AWG (about 5 mm²). 4 mm² works for the short run in the trunk.

## Tools

| Tool | Used for |
|---|---|
| multimeter | finding a usable fuse slot, checking voltages with the engine running, measuring speaker resistance on each T32c pin pair (expect about 2 to 4 Ω), continuity checks |
| small saw or rotary tool (Dremel) | cutting the connector out of the old amp's board |
| wire stripper | everything |
| WAGO lever connectors | joining wires, no soldering needed |
| heat gun or lighter | heat shrink |
| hot glue gun | strain relief on the salvaged connector |
| screwdrivers, trim removal tools | right side trunk panel, amplifier mounting |
| fuse puller | the fuse panel in the trunk |
| a computer with an SD card reader | flashing and setting up the Pi |

## Tried, but not in the final build

These were bought or planned on the way. They are listed so you can skip them.

| Part | Why it's not in the build |
|---|---|
| small USB stereo sound card (generic) | used for the first test with one amp. Only 2 channels, replaced by the ADA-71 |
| USB 2.0 hub (Vention 4-port, Alcor chip) | the Pi Zero 2 has one USB port, and a single-TT hub can't carry an 8-channel full-speed sound card plus a second card reliably. The ADA-71 now plugs in directly (verify that no hub is left in the car) |
| RCA to RCA cable 1 m | only needed while the second amp got its signal from the first amp's pass-through output. With the 8-channel card each amp has its own inputs |
| STM PC4-33 voltage relay (140 A split-charge relay) | was the plan for switching before the XH-M609; replaced by the XH-M609 that was already at hand |
| the free 2-pin connector in the trunk (893 971 632) | looked like an ignition wire, but it is live only with the tailgate open (trunk light). Not usable |
| 10 mm² amplifier wiring kit, Mini-ANL fuse holder, distribution block | not needed once power from pin 1 of T32c was chosen instead of a cable from the battery |

## Planned

- **Subwoofer and center channel** (T32c pins 16+/15−, shared by the spare-wheel sub and the dash center speaker): a small mono class D board XH-M311 (TPA3118, 2 Ω, 8 to 24 V, about 8 EUR), powered from the free WAGO 221-414 port through its own 10 A fuse.
- **Sound from MMI** (navigation prompts, radio, steering wheel volume): needs something that talks MOST and answers as the amplifier in the fiber ring. Work in progress, with a Raspberry Pi Pico 2 used as a MOST sniffer first.
- The right D-pillar speaker doesn't play yet. Speaker or wiring still needs checking.
