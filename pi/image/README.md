# zvukar Raspberry Pi image

A ready-to-flash image for a **Raspberry Pi Zero 2 W** that turns it into the
zvukar car audio unit:

- Bluetooth speaker (A2DP sink) and hands-free kit (HFP) for your phone
- PipeWire DSP (crossovers, EQ, delay per channel) controlled from the zvukar
  iOS app over Bluetooth LE
- start-up chimes, automatic reconnect, priority phone
- read-only root file system, so cutting the power with the ignition is safe
- fast boot tweaks

It is stock Raspberry Pi OS Lite (64-bit, trixie) with the zvukar packages and
files added. The first boot runs the same setup scripts as a manual install
(`pi/setup_*.sh`), offline.

## Quick start

1. Download `zvukar-pi-zero2w-<version>.img.xz` from the
   [Releases](../../../../releases) page. Check it (optional):
   `sha256sum -c zvukar-pi-zero2w-<version>.img.xz.sha256`
2. Write it to a microSD card (8 GB or more) with
   [balenaEtcher](https://etcher.balena.io/) or
   [Raspberry Pi Imager](https://www.raspberrypi.com/software/)
   ("Use custom"). No need to unpack the `.xz`.
3. Optional: open the small `bootfs` partition on your computer and edit
   `zvukar/settings.txt` (Bluetooth name, Wi-Fi, SSH, see below).
4. Put the card in the Pi, connect the USB sound card(s), power it **from a
   stable supply, not the car**, and wait. The first boot takes about
   5 minutes: the green LED blinks like a heartbeat while it works, then the
   Pi reboots by itself.
5. When you hear the *ready* chime (or after ~1 minute), pair your phone with
   **"zvukar DSP"** and play music. Open the zvukar app to tune the sound.

No network, keyboard or screen is needed at any point.

If the green LED stays on solid and the Pi does not reboot, the setup failed:
read `zvukar/firstboot.log` on the boot partition. The setup starts again on
the next boot until it finishes. Do not cut the power during the first boot
(it rebuilds the initramfs).

## Settings (`zvukar/settings.txt` on the boot partition)

The file is read at every boot. Edit it on any computer, plain `KEY=value`
lines, `#` starts a comment.

| key | default | what it does |
|---|---|---|
| `BT_NAME` | `zvukar DSP` | Bluetooth name shown on the phone |
| `WIFI_SSID`, `WIFI_PSK` | empty | join this Wi-Fi network (home Wi-Fi, phone hotspot) |
| `WIFI_COUNTRY` | empty | two-letter country code for the Wi-Fi driver (`CZ`, `DE`, `US`...) |
| `HOTSPOT_SSID`, `HOTSPOT_PSK` | `zvukar`, empty | own hotspot when the network above is not around; password 8+ characters; Pi is `10.42.0.1` |
| `SSH` | `0` | `1` starts the SSH server |
| `SSH_KEY` | empty | public key for user `pi`, one per line, repeat the key for more |
| `PASSWORD_HASH` | empty | password for user `pi`, made with `openssl passwd -6` |
| `HOSTNAME` | `zvukar` | network name (`zvukar.local`), first boot only |
| `ECHO_CANCEL` | `1` | echo cancellation for calls, first boot only |
| `READ_ONLY` | `1` | read-only root after setup, first boot only. `0` = writable (development) |

Notes:

- **No Wi-Fi set = Wi-Fi radio off.** Wi-Fi and Bluetooth share one radio on
  the Zero 2 W; Bluetooth audio is cleanest without Wi-Fi. Wi-Fi is not needed
  for music or the app.
- Wi-Fi passwords are stored in plain text on the card, like with Raspberry Pi
  Imager. Anyone holding the card can read them.
- Settings are applied in memory at each boot. Remove a line and it is gone at
  the next boot.

### Logging in

There is no default password. The user `pi` is locked and SSH is off until you
choose a way in:

- **SSH key** (recommended): `SSH=1` and `SSH_KEY=ssh-ed25519 AAAA... you@laptop`
- **Password**: `SSH=1` and `PASSWORD_HASH=` with the output of
  `openssl passwd -6` (run it on your computer, type the password twice)
- **Raspberry Pi Imager customisation** (user, password, Wi-Fi, SSH) also
  works: write the image with Imager, choose "Use custom", then "Edit
  settings". It is applied by cloud-init on the first boot, before the zvukar
  setup. Your own user gets sudo; the audio stack still runs as `pi`.

Then `ssh pi@zvukar.local` (or `ssh pi@10.42.0.1` on the hotspot).

### Changing things on the Pi (read-only mode)

The root file system is read-only (overlay): any change is lost at power-off.
Sound settings from the app survive, they are saved to the boot partition.
To change the system for good:

```bash
sudo bash /opt/zvukar-setup/setup_car_mode.sh overlay-off && sudo reboot
# ... change things, e.g. sudo apt update && sudo apt upgrade ...
sudo bash /opt/zvukar-setup/setup_car_mode.sh overlay-on && sudo reboot
```

## Hardware

Raspberry Pi Zero 2 W, a USB sound card (StarTech ICUSBAUDIO7D 7.1 for the
full car setup, any class-compliant USB card works for stereo), a 5 V 2.5 A+
supply. Wiring and the car side: see the main [README](../../README.md).

Other Pi models with 64-bit Raspberry Pi OS should work, but only the
Zero 2 W is tested.

## What is in the image

| | |
|---|---|
| base | Raspberry Pi OS Lite arm64 trixie, pinned with its sha256 in [`config.env`](config.env) |
| packages | PipeWire, WirePlumber, BlueZ, python3-dbus/gi, overlayroot... (`PACKAGES` in `config.env`), preinstalled so the first boot is offline |
| `/opt/zvukar-setup` | copies of `pi/setup_*.sh` and `pi/dsp/` from this repo |
| `zvukar-firstboot.service` | first boot: runs `setup_bt_audio.sh`, `setup_dsp.sh`, `setup_car_mode.sh` (no hotspot), `setup_fast_boot.sh apply`, turns on the read-only overlay, reboots |
| `zvukar-bootcfg-early.service`, `zvukar-bootcfg.service` | every boot: apply `settings.txt` (Bluetooth name, Wi-Fi, hotspot, SSH, login) |
| `userconfig.service` | disabled (it would rename `pi`); Imager customisation via cloud-init still works |

Not in the image: Wi-Fi networks, SSH host keys (made on first boot),
SSH keys, passwords, paired phones, the owner's sound settings. The build fails
if any of them is found ([`validate_rootfs.sh`](validate_rootfs.sh)).

## Building the image

### GitHub Actions (recommended)

[`.github/workflows/pi-image.yml`](../../.github/workflows/pi-image.yml) builds
on GitHub's arm64 runner (`ubuntu-24.04-arm`, free for public repositories):

- **Actions → pi image → Run workflow**: image as a workflow artifact
- **push a tag `image-v1.0`**: image and `.sha256` attached to a GitHub
  Release of that tag

```bash
git tag image-v1.0 && git push origin image-v1.0
```

A build takes roughly 15-25 minutes (download, apt, xz compression).

### Locally

On Linux (Debian/Ubuntu), as root. On an x86_64 machine install
`qemu-user-static` first (it registers the arm64 binfmt handler); on an arm64
machine (Raspberry Pi 4/5) it runs natively.

```bash
sudo apt install xz-utils fdisk e2fsprogs curl qemu-user-static
sudo pi/image/build.sh                    # -> pi/image/out/*.img.xz + .sha256
sudo pi/image/build.sh --version 1.0 --out /tmp/img --keep   # keep the raw .img
```

### Checks without building

```bash
bash pi/image/tests/run_all.sh   # shellcheck, config dry run, settings parser tests
```

`check_config.sh` also verifies that every package the setup scripts would
`apt-get install` is preinstalled (otherwise the offline first boot would fail).

### Updating the base image

Take the newest `*-raspios-trixie-arm64-lite.img.xz` and its `.sha256` from
<https://downloads.raspberrypi.com/raspios_lite_arm64/images/>, put both into
`config.env`, run the checks, build, and test the first boot on a real Pi.

## Why it is built this way

Options considered:

| | verdict |
|---|---|
| **stock image + chroot + first-boot script** (this) | Same OS as a normal Raspberry Pi OS Lite install. The image only adds packages and files; the real setup is the same `pi/setup_*.sh` scripts used and tested on the car, so there is one source of truth. Builds in ~15-25 min, natively on GitHub's arm64 runners. Cost: the first boot takes ~5 minutes. |
| [rpi-image-gen](https://github.com/raspberrypi/rpi-image-gen) | Official (2025+) and the better tool for a fully declarative appliance image. But it builds its own Debian-based image (not Raspberry Pi OS Lite), officially only on arm64 Debian hosts, and the setup scripts (user services, linger, BlueZ D-Bus, overlay via raspi-config) would have to be rewritten as layers and hooks and kept in sync. Worth it if the runtime setup moves into packages. |
| [pi-gen](https://github.com/RPi-Distro/pi-gen) | Builds Raspberry Pi OS itself. A custom stage would work, but a full build is slow (about an hour or more) and means following upstream pi-gen. |
| [CustomPiOS](https://github.com/guysoft/CustomPiOS) | The same idea as this (modify a stock image in a chroot), plus a framework to learn and depend on. Our build is one ~150-line script. |
| Raspberry Pi Imager customisation only | Cannot install packages or run the setup offline. Still supported on top of this image. |
