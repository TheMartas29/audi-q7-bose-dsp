# audi-q7-bose-dsp

Replace the factory Bose amplifier in an Audi Q7 4L (MMI 2G), locked by Component Protection, with a Raspberry Pi DSP,
two cheap 4-channel amps and your phone. The car's own speakers and wiring stay. Nothing is cut.

Author: Roman Martínek ([TheMartas29](https://github.com/TheMartas29))

> **Work in progress.** It plays music every day in one car. Expect rough edges. Not done yet:
> sound from the MMI, a microphone for calls, the subwoofer and centre speaker.

![Final install in the spare-wheel tub](docs/photos/14_final_install_top_view.jpg)

## Signal chain

```
phone --Bluetooth (A2DP music, HFP calls)--> Raspberry Pi Zero 2 W
      --PipeWire DSP, 8 channels: EQ, crossovers, delays--> USB 7.1 sound card
      --RCA--> 2x 4-channel amplifier --> salvaged T32c plug --> factory speakers
zvuCar iOS app --Bluetooth LE--> Pi (volume, EQ, crossovers, time alignment, presets)
```

The MOST fiber ring is closed with an optical loop plug where the Bose amp used to be.
MMI keeps working, MMI sources (radio, nav voice) have no sound.

![Signal chain](docs/diagrams/en_03_signal.png)

## Quick start

1. Download the Pi image from [Releases](https://github.com/TheMartas29/audi-q7-bose-dsp/releases/latest).
2. Write it to a microSD card with [balenaEtcher](https://etcher.balena.io/).
3. Optional: edit `zvukar/settings.txt` on the boot partition (Bluetooth name, Wi-Fi).
4. Boot the Pi, pair your phone with it, play music.
5. Wire it up: [parts list](docs/BOM.md), [diagrams](docs/diagrams/).
6. Fine tuning: build the app from the [zvuCar repo](https://github.com/TheMartas29/zvucar-ios).

Manual install on stock Raspberry Pi OS Lite (64-bit, trixie): see `pi/` and [CLAUDE.md](CLAUDE.md)
(setup order, deploy, tests). Personal settings are env variables (`ZVUKAR_USER`, `BT_NAME`,
`ZVUKAR_WIFI_NETS`, `AP_PSK`), nothing is hard-coded.

## Read more

- Build log article: [docs/index.md](docs/index.md) (also on GitHub Pages)
- BLE protocol: [pi/dsp/PROTOKOL.md](pi/dsp/PROTOKOL.md)
- MOST bus sniffer for a Pico 2 (research): [tools/most_sniffer](tools/most_sniffer)
- Working with an AI coding agent: [CLAUDE.md](CLAUDE.md)

## Repo layout

| folder | what |
|---|---|
| `pi/` | setup scripts and the DSP service (Python, PipeWire filter-chain) |
| `docs/` | article, BOM, diagrams, photos (GitHub Pages source) |
| `tools/ble_test/` | Python BLE test client, mock server, conformance tests |
| `tools/most_sniffer/` | Pico 2 firmware + decoder for passive MOST25 listening |

## Disclaimer

- Not affiliated with, endorsed by or connected to Audi AG, the Volkswagen group or Bose Corporation.
  Audi, Bose, MMI and MOST are trademarks of their owners.
- You work on a 12 V system with high currents at your own risk. Fuse every new feed close to the
  source, never fit a bigger fuse, disconnect the battery before working on the plug.
- No warranty, see the license. Check the pinout of your own car with a meter.
- No Audi service material, no Component Protection bypass in this repo.

## License

- Code: [MIT](LICENSE)
- Docs, diagrams and photos (`docs/`): [CC BY 4.0](LICENSE-docs.md)
