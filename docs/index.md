---
layout: default
title: "I replaced my Audi Q7's locked Bose amp with a Raspberry Pi"
image: /photos/01_trunk_side_panel_open.jpg
---
# I replaced my Audi Q7's locked Bose amp with a Raspberry Pi

by Roman Martínek

*A beginner's build log: €220 of parts, an iPhone app, and a lot of help from an AI assistant.*

> **Work in progress.** Everything below runs in my car today. Sound from the MMI (radio, navigation) doesn't work yet, there's no microphone for calls, the subwoofer and centre speaker aren't connected, one speaker is silent, and the power switching is still being tuned. I'll update this post as those get fixed.

## The problem

My car is a 2007 Audi Q7 (type 4L) with the factory Bose sound system and MMI 2G. The Bose amplifier sits behind the right-hand trim panel in the trunk, right under the rear window.

![Right side of the trunk with the trim panel off]({{ '/photos/01_trunk_side_panel_open.jpg' | absolute_url }})
*Behind the right trunk trim: fuse panel, MMI units and the spot where the Bose amp sits.*

I bought the car with a fault, and that's why it was cheap: only the left speakers played. I googled it, and after some deeper digging I found it wasn't a hardware fault. It was Audi *Component Protection*. The amp stores the car's VIN, and when the amp and the car don't match, it plays only the left side until a dealer unlocks it online. The point of the lock is to send you to the dealer.

> **Is your amp really dead?** If your car has the navigation module, start route guidance with voice prompts. If the navigation voice comes out of both sides, the amp isn't broken. It's locked by Component Protection.

![Label of the Bose amplifier]({{ '/photos/02_bose_amp_label.jpg' | absolute_url }})
*The locked amp: Bose J525, Audi part number 4L0 035 223 D, made in 2007.*

The obvious fixes all have a catch.

- **A dealer unlock.** It needs the dealer's diagnostics with an online dealer account (GeKo), so you can't do it yourself, only at an authorised dealer. [This video shows the dealer procedure](https://www.youtube.com/watch?v=6We0K0YVzac). The dealers I asked quoted tens of thousands of Czech crowns, which is hundreds of euros.
- **A used amplifier** from a car breaker. On the Czech used market the cheapest ones start around 3,000 CZK (roughly €120). A used amp is locked to the car it came from, so it needs the same dealer unlock on top.
- **A ready-made MOST interface** (for example Kufatec, about €209) that replaces the amp and gives you analog outputs. You still need amplifiers after it.

What put me off was the price. The unlock is about ten minutes of work with the diagnostics, but dealers charge a lot for it because it counts as a "software flash". I like a challenge, and I don't like paying companies that use a lock like this to get money out of people. So I replaced the amp instead. To be clear, this project doesn't bypass Component Protection; it removes the Audi amp from the system.

I also wanted something I could open, change and rebuild myself. I don't need the radio or the CD player right now, only music from my phone, so I could give up some things the factory system does for a while. I do want them back later, and that's what the MOST work at the end of this post is about.

I have basic electrical knowledge, but I'm an iOS developer and I don't normally do electronics. Claude, an AI assistant, gave me the courage to start and to learn as I went. Without it I wouldn't have tried.

## The idea

The Bose amp talks to the rest of the car over *MOST*, a fiber-optic ring that links the MMI, radio, navigation and amplifier. The MMI sends audio around the ring at full level, and the amplifier applies volume, balance and tone itself. Take the amp out and the ring is broken, so the MMI complains.

The cheap way around it is an *optical loop*: a small plug that closes the ring where the amp used to be. The MMI is happy again, but no sound from the MMI reaches the speakers. That's the trade-off I accepted.

![Optical MOST connector on the MMI unit]({{ '/photos/06_most_optical_connector_mmi.jpg' | absolute_url }})
*The MOST fiber connector (yellow and purple) on the MMI unit.*

Then I built my own sound system behind it:

**iPhone → Bluetooth → Raspberry Pi Zero 2 W (DSP) → USB 7.1 sound card → two 4-channel amplifiers → the car's original 32-pin connector → the original speakers.**

![Signal chain from iPhone to the speakers]({{ '/diagrams/en_03_signal.png' | absolute_url }})
*The whole signal path. Nothing in the car's own wiring is cut.*

The Pi receives music from the phone over Bluetooth. It splits the stereo signal into eight speaker channels and gives each one its own filters, delay and level. The sound card turns those eight channels into analog signals for the amplifiers. The amplifiers plug into the same connector the Bose amp used.

## The hardware

The core parts:

- **Raspberry Pi Zero 2 W.** Bluetooth receiver, DSP and the control server for the phone app.
- **AXAGON ADA-71 USB sound card.** Eight real analog outputs on four 3.5 mm jacks. It uses the C-Media CM106 chip, so Linux sees it under the name of the StarTech card with the same chip. It plugs straight into the Pi's USB port; a hub caused trouble.
- **Two VEVOR MXAB400.4 amplifiers.** Cheap 4-channel class AB amps rated for 2 Ω loads. The Bose speakers have low impedance, so this mattered. One pair of speakers per channel.
- **The original T32c connector,** cut out of the old Bose amp and reused as an adapter.
- **An optical MOST loop** to close the fiber ring.

![First test with one amplifier]({{ '/photos/10_first_test_one_amp.jpg' | absolute_url }})
*First test: one amp and the Pi, powered from the car's connector.*

![Control side of the VEVOR amplifier]({{ '/photos/12_amp_controls.jpg' | absolute_url }})
*The amp's controls: input mode, gain, bass boost and crossover switches.*

![Two amplifiers, the Pi and the sound card in the spare-wheel tub]({{ '/photos/13_two_amps_wiring.jpg' | absolute_url }})
*Everything lives in the spare-wheel tub. WAGO connectors split power and ground.*

![Final install from above]({{ '/photos/14_final_install_top_view.jpg' | absolute_url }})
*The finished install, cables tied down.*

Eight channels cover the dash speakers (left and right), front doors, rear doors and the D-pillars. The ninth pair on the connector drives the subwoofer and the center speaker together, and that one isn't connected yet.

![Where the speakers are and which amp channel drives each]({{ '/diagrams/en_02_speakers.png' | absolute_url }})
*Speaker layout and channel assignment.*

### Power, and the missing ignition wire

Power was the part that took the longest to get right.

The 32-pin connector already carries constant +12 V on pin 1 and ground on pin 2, protected by the original 30 A Bose fuse. Both amplifiers take their power from there, so I didn't need a new cable from the battery.

The hard part was *switching*. A car amp needs a "remote" signal that turns it on with the ignition. The Bose amp never needed one: it woke up when light arrived over the fiber. In the Q7's trunk there is no ignition-switched wire at all. The fuse panel there holds only constant +12 V.

On the way I found a free 2-pin connector in the trunk that measured 12 V when I tested it. I planned the whole wiring around it. Then it turned out it was live only because the tailgate was open while I measured. It feeds the trunk light.

![The free 2-pin connector in the trunk]({{ '/photos/07_trunk_2pin_connector_tailgate.jpg' | absolute_url }})
*Looks like an ignition wire. It's the trunk light.*

The fix is an **XH-M609 voltage switch**. With the engine running, the alternator lifts the voltage above what a resting battery gives. The XH-M609 watches the voltage and closes its relay above a threshold. I set it to switch off below 13.0 V with 0.5 V of hysteresis, so it switches on at about 13.5 V. It takes constant +12 V from an add-a-fuse in the trunk fuse panel and feeds the amps' REM inputs and the Pi's 5 V converter.

![XH-M609 voltage switch board]({{ '/photos/15_xh_m609_board.jpg' | absolute_url }})
*The XH-M609 voltage switch (this one is marked HCW-M635 on the board; it's the same module). Product photo from a seller listing.*

![XH-M609 terminals and buttons]({{ '/diagrams/en_xh_m609.png' | absolute_url }})
*Its terminals and buttons, as I wired them.*

![Power wiring: pin 1, add-a-fuse, XH-M609, WAGO splitters]({{ '/diagrams/en_01_power.png' | absolute_url }})
*How power gets to everything.*

The catch: the system plays only while the engine runs. And the board draws 20 to 120 mA all the time for its display, so if the car stands for more than about a week, I pull the fuse.

### Wiring the connector

No ready-made adapter for this connector exists anymore, so I used the one from the old amp. Insulated spade terminals on the speaker wires push onto its pins, and it plugs into the car's T32c connector. No factory wire is cut, and the car can go back to stock.

![The car's T32c connector, unplugged]({{ '/photos/03_t32c_harness_unplugged.jpg' | absolute_url }})
*The car's 32-pin connector. Every speaker and the amp's power come through it.*

![Insulated spade terminals]({{ '/photos/08_spade_terminals.jpg' | absolute_url }})
*Insulated spade terminals. I squeezed them onto the wires with ordinary pliers.*

![Speaker wires on the pins of the T32c connector]({{ '/photos/09_t32c_connector_wired.jpg' | absolute_url }})
*Every speaker pair on its own pin pair, labeled.*

The pinout came from Audi's workshop documentation; I re-drew it myself. Each speaker pair has a plus and a minus pin, for example pins 8 and 7 for the left dash speaker. Pins 1 and 2 are the wide power pins. The numbers are molded into the plastic. Read them on the part itself and check each pair with a multimeter. The full pin table is in the repo.

The wiring was easier than I expected, even with no experience. I don't own a crimping tool: I squeezed the spade terminals on with ordinary pliers, and everything else is joined with WAGO lever connectors.

## The software

### Bluetooth and DSP on the Pi

The Pi runs Raspberry Pi OS Lite with PipeWire. To the iPhone it looks like a car audio device: music over A2DP, calls over the hands-free profile, with echo cancellation turned on only during a call. The call side is ready in software, but there's no microphone in the car yet. It pairs without a PIN and reconnects to the last phone on its own. The iPhone sends SBC, because Debian doesn't ship an AAC decoder. For car speakers that's good enough. I never heard the original Bose working, so I can't compare. But I've driven a lot of cars, and I haven't heard sound this good in any of them.

The DSP is a PipeWire filter chain. Each of the eight channels gets the same set of blocks:

- input mix,
- high-pass and low-pass filters (Linkwitz-Riley, 4th order),
- three parametric EQ bands,
- bass and treble,
- polarity,
- delay.

On top of that there is volume, balance, fader, a 10-band EQ, loudness and six built-in sound profiles. Every value can change while music plays, without a dropout.

### The zvuCar app

The Pi has no screen, so I control it from an iPhone app I called *zvuCar*. It talks to the Pi over Bluetooth Low Energy, in parallel with the music connection. The link is encrypted, and the Pi remembers the first phone that bonds with it and ignores the rest.

![zvuCar main screen]({{ '/screenshots/01-home.png' | absolute_url }})
*Main screen: volume, balance, fader and presets.*

![zvuCar channel detail]({{ '/screenshots/04-channel-detail.png' | absolute_url }})
*Per-channel settings and the test tone.*

Commands are short JSON messages, split into small packets to fit BLE. Setting the volume looks like this:

*JSON: one command from the app to the Pi*

```json
{"id":2,"cmd":"set","path":"global.volume_db","value":-20}
```

The protocol is documented in English in the repo, with test vectors, so anyone can write their own client. The app is SwiftUI and runs on iOS 15 and later, including a first-generation iPhone SE.

### Small things that make it feel finished

- **Chimes.** The Pi plays a soft chord when it's ready, another when a phone connects and a falling one when it disconnects. Without a screen, that's how I know the system is alive. They can be turned off in the app.
- **Phone priority.** When two phones are in the car, the priority phone wins and only one phone plays at a time. Otherwise a passenger's phone could grab the music.
- **Read-only file system.** The Pi loses power the moment the engine stops, with no shutdown. The root file system runs as a read-only overlay in RAM, so a hard power cut can't corrupt the SD card. Settings are written to the boot partition only when you save.
- **Fast boot.** After the engine starts, the Pi first needed about 23.5 s before it could receive music. Unpacking the kernel ahead of time, a smaller initramfs, skipping file-system checks on the read-only root and switching off services I don't need brought that down to about 17.6 s.

## Mapping the speakers by ear

With eight outputs, two amplifiers and sixteen speaker wires, the question is simple: which output actually reaches which speaker?

The app has a test tone you can send to one channel at a time, and a mapping screen where any channel can be pointed at any output of the sound card. So I sat in the car, played the tone on each channel in turn and listened to where it came from. Where the sound came from the wrong place, I changed the mapping in the app instead of rewiring.

That's how I found out the front and rear were swapped: the two amplifiers were each getting the other's signals. I fixed it in the app, without opening the trunk again.

![zvuCar speaker mapping screen]({{ '/screenshots/03-channels.png' | absolute_url }})
*Mapping: each speaker channel can point at any jack of the sound card.*

## What went wrong

I'm a beginner at car audio, and it shows. One of these cost me a whole wiring plan.

- **The "ignition" wire that was the trunk light.** Described above. Lesson: measure with the tailgate closed, and measure twice under different conditions.
- **The voltage switch's buttons don't do what I thought.** On my XH-M609 board, *holding* plus or minus calibrates the display: it shifts the voltage the board shows, not the threshold. The thresholds are set with a *double-click*. The factory settings were 12.0 V with 2.0 V of hysteresis. Keep that 2 V gap with a 12.4 V lower limit and the switch-on point lands at 14.4 V, which the alternator may never reach, and the system would never turn on.
- **Swapped channels, twice.** The first time, the dash and front-door channels were swapped and bass came out of the dash speakers. I swapped the RCA plugs on the first amp. The second time, front and rear were swapped across the two amps, fixed in the mapping.
- **A test that's not for the car.** The Pi has a self-test that plays tones through every channel and measures the result. It saves my settings, mutes the outputs, runs, then puts everything back. If it gets cut off halfway, for example when the engine stops and the Pi loses power, the restore never runs and the test settings stay. So I run it only on the bench.
- **A USB hub that couldn't keep up.** The Pi Zero 2 has one USB port, so I put a cheap hub on it for the 8-channel card and a second small card. The audio froze. The 8-channel card now plugs in directly, and the subwoofer is still waiting because of it (more under What's next).
- **Changing plans.** I bought a relay for the switching, then used a voltage board I already had. I planned a cable from the battery, then used pin 1 instead. The BOM lists the parts I bought and didn't use, so you can skip them.

## What it cost

The finished build came to about **€220** in parts (roughly 5,500 CZK), not counting tools. The two amplifiers are almost half of it.

| Part | Approx. price |
|---|---|
| Raspberry Pi Zero 2 WH + microSD | ~€26 |
| AXAGON ADA-71 USB 7.1 sound card | ~€25 |
| 2× VEVOR MXAB400.4 amplifiers | ~€100 |
| XH-M609, add-a-fuse, fuse, 5 V converter | ~€13 |
| Cables, WAGO connectors, small parts | ~€45 |
| Optical MOST loop | ~€5 to €20 |
| T32c adapter (from the old amp) | €0 |

If you don't have the old amp to cut the connector from, add €30 to €60 for a broken donor amp. The full parts list, with part numbers and the tools I used, is on GitHub: [BOM](https://github.com/TheMartas29/audi-q7-bose-dsp/blob/main/docs/BOM.md).

## What's next

**Sound from the MMI.** Right now the radio, navigation prompts and the steering-wheel volume do nothing, because the optical loop passes no audio. To get them back, something has to sit in the MOST fiber ring and answer the MMI the way the Bose amp did. It would take the audio off the ring and hand it to the Pi.

That's a research project, and an early one. I'm starting with a Raspberry Pi Pico 2 as a listener on the ring, to see what the MMI actually sends. Later it could become a small board with a MOST chip. This is about receiving audio, not getting around Component Protection. A non-Audi device in the ring carries no Component Protection data, so there is nothing to bypass. Ready-made boxes such as the Kufatec interface already do this commercially, so there's a fallback.

**Subwoofer and centre speaker.** The subwoofer in the spare-wheel well and the centre speaker on the dash share one output on the connector (pins 16 and 15), and nothing drives it yet. The plan was a small mono class D board (XH-M311) fed by a second, small USB sound card, with both cards on a USB hub, because the Pi Zero 2 has only one USB port.

The hub didn't work. Both sound cards are slow USB 1.1 devices, and a USB 2.0 hub has to repack their traffic in a part called a *transaction translator*. My hub had a single one for all its ports. The 8-channel stream plus the second card was more than it and the Pi's USB controller could handle: requests timed out and the audio stream froze. The Raspberry Pi documentation warns about this and recommends a hub with one translator per port (Multi-TT).

So the 8-channel card went straight into the Pi, and the ninth channel lost its sound card. The DSP channel for it is already there. Next I'll try a boot setting that runs the whole USB bus at the slower full speed, so the hub has nothing to translate. If that fails, I'll buy a Multi-TT hub such as the official Raspberry Pi USB 3 hub, or skip USB and use a small DAC on the Pi's pins.

**A microphone for calls.** The Pi already handles calls over Bluetooth hands-free, with echo cancellation, but no microphone is fitted, so calls don't work yet. The car has its own microphone in the roof console, wired to the same 32-pin connector (pins 10, 9 and 23). I still have to measure what type it is and what supply it needs before connecting it to the sound card's mic input.

**A startup pop.** The amps switch on before the Pi and the sound card are up, so the speakers can pop. It's slightly unpleasant. The plan is a delay relay on the amps' REM line, so they come on a few seconds after the sound card.

**The right D-pillar speaker** is silent. Speaker or wiring, I don't know yet. Next step is to measure its resistance on the connector; it should read about 2 to 4 Ω.

## Build your own

If you have a Q7 4L or a similar Audi with a locked or dead Bose amp, you can repeat this.

![Setup steps from SD card to first sound]({{ '/diagrams/en_04_setup.png' | absolute_url }})
*From an empty SD card to music in the car.*

- **Pi image:** download the ready image from [GitHub Releases](https://github.com/TheMartas29/audi-q7-bose-dsp/releases/latest) and write it to a microSD card with balenaEtcher. Then pair your phone.
- **zvuCar app:** source code at [github.com/TheMartas29/zvucar-ios](https://github.com/TheMartas29/zvucar-ios). You build it yourself in Xcode with your own Apple developer account.
- **Everything else:** wiring diagrams, pinout, BOM and the setup scripts are in [github.com/TheMartas29/audi-q7-bose-dsp](https://github.com/TheMartas29/audi-q7-bose-dsp).
- **Working with an AI assistant?** The repo has a `CLAUDE.md` file: a short brief about the project, the hardware and the traps I hit. Give it to your AI session and it starts with the context instead of from zero.

Check your own car before you buy anything. My car is a 2007 with MMI 2G; later cars (MMI 3G) use different amplifiers.

## Support

This build took many evenings and quite a few nights, and everything here is free and open. If it saved you a dealer bill or helped with your own build, a coffee is a kind way to say thanks. It also helps fund the next part: getting the MMI audio back over the MOST fiber.

[![Buy Me a Coffee](https://cdn.buymeacoffee.com/buttons/v2/default-red.png)](https://www.buymeacoffee.com/themartas29)

[buymeacoffee.com/themartas29](https://www.buymeacoffee.com/themartas29)

## Disclaimer

This project is not affiliated with, endorsed by or connected to Audi or Bose. Audi, Bose and MMI are trademarks of their owners. Working on a car's 12 V system can start a fire or damage electronics. Use the right fuses, insulate everything and do it at your own risk.

## Licence

Code is MIT. Text, diagrams and photos are CC BY 4.0.
