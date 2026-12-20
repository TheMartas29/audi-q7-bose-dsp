# Rychlý start Pi (audi-dsp): hudba co nejdřív po nastartování

Pi Zero 2 W dostane proud až s motorem a při vypnutí motoru ho ztratí natvrdo, proto overlayroot. Cíl: co nejkratší doba od zapnutí motoru po to, kdy hraje hudba z iPhonu (A2DP → DSP → USB karta).

Skript: `pi/setup_fast_boot.sh` (`apply` / `undo` / `status`), testy: `pi/tests/test_setup_fast_boot.py`.

## 1. Výchozí stav (měřeno 20. 12. 2026, jen čtení)

Boot z 13. 12. 21:45 (Pi od té doby běží), Raspberry Pi OS trixie, kernel 6.18.65+rpt-rpi-v8, overlay zapnutý, iPhone hotspot poblíž.

`systemd-analyze`: `Startup finished in 5.062s (kernel) + 15.987s (userspace) = 21.049s`. Tohle ale **nepočítá firmware**. Ten je podle `sudo vclog --msg` dalších **6,9 s** (`arm_loader: Starting ARM` v 6915 ms).

Časová osa od zapnutí proudu (firmware z `vclog`, zbytek je čas kernelu + 6,9 s):

| čas od proudu | událost | zdroj |
|---|---|---|
| 0–1,3 s | bootrom + bootcode.bin, hledání boot oddílu | vclog |
| 1,8 s | čte config.txt, 2× 10 pokusů o HDMI EDID (není připojený displej) | vclog |
| 3,2 s | initramfs8 (12,4 MB) | vclog |
| 4,4 → 6,9 s | **kernel8.img: čtení + rozbalení gzipu ve firmwaru = 2,5 s** | vclog |
| 6,9 s | start kernelu | |
| 6,9 → 9,9 s | kernel do `/init`, z toho ~1,2–1,8 s rozbalení initramfs (40 MB, z toho 13,7 MB `udev/hwdb.bin`) | dmesg |
| 9,9 → 12,4 s | initramfs: SD karta, fsck + mount rootu (0,86 s), overlay, switch root | dmesg |
| 12,9 → 15,7 s | **systemd generátory 2,86 s** (`GeneratorsStart/FinishTimestamp`) | systemctl show |
| 18,7 s | basic.target, startuje bluetoothd | journal |
| 19,5 s | bluetoothd připraven | journal |
| 20,1 → 21,6 s | user@1000 (linger) +1,5 s | journal |
| 21,6 s | pipewire + wireplumber startují | journal |
| **23,5 s** | **WirePlumber zaregistroval A2DP sink v BlueZ** (od teď jde hudba) | journal |
| 23,3 → 27,2 s | **daemon-reload od NetworkManageru: 3,85 s**, PID 1 nic nespouští | journal |
| 24,8 s | zvukar-chain (DSP) běží | journal |
| **25,9 s** | **iPhone připojen** (připojil se sám, agent nemusel) | bt-car-agent |
| 28,0 s | multi-user.target | |

### Největší žrouti času

1. **Firmware rozbaluje gzip kernel 2,5 s** (kernel8.img 10,3 MB gzip → 25,5 MB). Linux by ho rozbalil za 1,07 s, firmware na VPU je pomalejší.
2. **systemd generátory 2,86 s** a znovu při daemon-reloadu. Nejpomalejší je `rpi-swap-generator` (shell, 0,93 s i s teplou cache), přitom swap se nepoužívá (`/proc/swaps` je prázdný, zram „too much memory, limit 0“).
3. **NetworkManager (verze s netplanem od Raspberry Pi) spustí při startu `netplan generate` a `systemctl daemon-reload`**. Reload trvá 3,85 s a mezitím PID 1 nespouští žádné jednotky a generátory berou CPU i SD kartu. NM se tak „startuje“ 8 s (`blame`: 8.011s NetworkManager). Stejný jev popisuje hallard.me u Pi Zero W s trixie.
4. **Initramfs 40 MB**, z toho 13,7 MB `hwdb.bin`. Ten není potřeba k připojení rootu. Firmware ho musí načíst a kernel rozbalit.
5. **fsck rootu v initramfs** (~0,5–0,8 s). Root je ale pod overlayem jen pro čtení, takže fsck nemá co opravit.
6. **WirePlumber** potřebuje ~1,9 s od startu po A2DP endpointy. Mezi tím hledá kamery (v4l2, libcamera chybí → chyba v logu), MIDI a portal.
7. **Časovače s `Persistent=true`** (dpkg-db-backup, e2scrub_all, logrotate, fstrim). S overlayem se jejich razítko nikdy neuloží a Pi nemá RTC, takže „zmeškaný“ běh se spouští při každém startu.
8. Drobnosti na cestě uživatelské session: `gpg-agent-ssh.socket` +203 ms v critical-chain, `filter-chain.service`, `mpris-proxy`.

### filter-chain.service a zvukar-chain.service

Běží oba. **Nejde o dvojí DSP**: `filter-chain.service` je výchozí balíková služba (globálně zapnutá v `/etc/systemd/user/default.target.wants`). Spouští `/usr/share/pipewire/filter-chain.conf`, a protože `filter-chain.conf.d` neexistuje, nenačte žádný filtr. Je to jen jeden zbytečný proces pipewire. Skutečné DSP je `zvukar-chain.service` (`pipewire -c /run/user/1000/zvukar/chain.conf`). Skript `filter-chain.service` vypne.

### Co už nastavené je (setup_car_mode.sh)

`disable_splash=1`, `boot_delay=0`, `initial_turbo=30`, `quiet loglevel=3`, cloud-init.disabled, maskovaný NetworkManager-wait-online, vypnuté apt/man-db timery, journal v RAM, linger pro `pi`. Netplan generátor je už maskovaný (`/etc/systemd/system-generators/netplan → /dev/null`).

## 2. Plán změn (`pi/setup_fast_boot.sh apply`)

| # | změna | kde | odhad úspory |
|---|---|---|---|
| 1 | kernel8.img rozbalit (firmware načte 25,5 MB bez gunzipu) + hook `/etc/kernel/postinst.d/z90-audi-dsp-unzip-kernel`, aby to přežilo update kernelu | /boot/firmware | **1,0–1,5 s** |
| 2 | `camera_auto_detect=0`, `display_auto_detect=0`, `max_framebuffers=0`, `force_eeprom_read=0`, vypnout `dtoverlay=vc4-kms-v3d` (headless, HDMI zvuk je stejně vypnutý) | config.txt | 0,1–0,5 s (EDID pokusy, I2C, vc4 DRM) |
| 3 | `fsck.mode=skip` (root je pod overlayem jen pro čtení, ext4 žurnál se přehraje i tak), `logo.nologo`, pryč `console=serial0` (UART patří BT, `8250.nr_uarts=0`, konzole stejně neexistuje) | cmdline.txt | 0,2–0,6 s |
| 4 | initramfs bez `hwdb.bin` (hook `/etc/initramfs-tools/hooks/zz-audi-dsp-fastboot`) | initramfs | 0,3–0,6 s |
| 5 | maskovat generátory `rpi-swap-generator`, `zram-generator`, `cloud-init-generator` | /etc/systemd/system-generators | **1,0–1,5 s** při startu + stejně tolik z NM reloadu |
| 6 | vypnout cloud-init jednotky, sshswitch, console-setup, keyboard-setup, udisks2, timery dpkg-db-backup / e2scrub_all / fstrim / logrotate | systemd | 0,2–0,5 s CPU/IO v nejhorší chvíli |
| 7 | NetworkManager: `Nice=10`, `CPUWeight=20`, `IOWeight=20` (drop-in). Na cestě hudby není, ať nebere CPU bluetoothu a PipeWire | NM drop-in | 0,2–0,5 s (méně soupeření o CPU) |
| 8 | globálně vypnout `filter-chain.service`, `mpris-proxy`, gpg/ssh agent sockety | /etc/systemd/user | 0,1–0,3 s v user session |
| 9 | WirePlumber bez v4l2, libcamera, MIDI, portal (`45-audi-dsp-fastboot.conf`) | ~/.config/wireplumber | 0,3–1,0 s do A2DP endpointů |

**Odhad celkem:** A2DP připravené z **23,5 s → asi 18–20 s** od zapnutí proudu, tedy o 3,5–5,5 s dřív. Odhady jsou z měření výše, skutečný přínos ukáže nové měření (bod 4).

Bezpečnost: nic se nemaže. Řádky v config.txt se jen zakomentují prefixem `#audi-dsp-fastboot# `, náš blok je mezi značkami `# >>> / # <<< audi-dsp fastboot`. Změny cmdline a vypnuté jednotky si skript zapisuje (`cmdline.txt.fastboot-state`, `/etc/audi-dsp-fastboot/state`). `undo` vrátí vše, i když mezitím raspi-config přepnul overlay. Když apt nahraje nový kernel bez hooku, je kernel zase gzip. Pi tím jen startuje pomaleji, nerozbije se.

Volby: `UNCOMPRESSED_KERNEL=0`, `SLIM_INITRAMFS=0`.

## 3. Jak to nasadit (zatím NEPOUŠTĚT, na Pi běží jiné testy)

```bash
ssh audi-dsp 'sudo bash setup_car_mode.sh overlay-off && sudo reboot'
scp pi/setup_fast_boot.sh audi-dsp:
ssh audi-dsp 'sudo bash setup_fast_boot.sh apply && sudo reboot'
# změřit (bod 4), poslechnout hudbu, python3 /opt/zvukar/selftest.py
ssh audi-dsp 'sudo bash setup_car_mode.sh overlay-on && sudo reboot'
```
`update-initramfs` na Zero 2 trvá 1–2 min. Zapnutí overlaye initramfs generuje znovu a hook se použije i tehdy.

Vrácení: overlay-off + reboot, `sudo bash setup_fast_boot.sh undo`, reboot, overlay-on + reboot.

## 4. Měření po změně

```bash
ssh audi-dsp 'systemd-analyze; systemd-analyze blame | head -15; systemd-analyze critical-chain'
ssh audi-dsp 'sudo vclog --msg | grep -vE "EDID error" | grep -E "kernel8|initramfs|Starting ARM"'
ssh audi-dsp 'systemctl show -p GeneratorsStartTimestampMonotonic -p GeneratorsFinishTimestampMonotonic'
ssh audi-dsp 'journalctl -b -o short-monotonic | grep -E "Endpoint registered.*A2DPSink/sbc|connected=True|Started zvukar-chain|Reloading finished"'
```
Hlavní číslo: čas `Endpoint registered ... A2DPSink/sbc` (kernel) + `Starting ARM` (firmware) = od proudu po připravenou hudbu. Měřit 3× studený start (odpojit napájení), ne `reboot`.

## 5. Další kroky (mimo skript, větší zásahy)

- **bt-car-agent:** reconnect hned, jak adaptér dostane A2DP UUID (signál `PropertiesChanged` na `Adapter1.UUIDs`), ne až při dalším 5s ticku. Teď se iPhone připojil sám 2,4 s po endpointech. Když to neudělá, čeká se až 5 s. Python agent startuje 1,8 s.
- **zvukar-chain** startuje 3,2 s po zvukar.py, protože `chain.conf` generuje až zvukar. Kdyby se poslední `chain.conf` uložil na /boot/firmware a chain startoval hned s pipewire, DSP by bylo připravené dřív než telefon.
- **NetworkManager → systemd-networkd + wpa_supplicant** odstraní netplan + daemon-reload úplně (hallard.me: z ~23 s na ~3 s u Pi Zero W). U nás ale `zvukar-wifi-watch` a fallback AP stojí na `nmcli`, takže by se musely přepsat.
- **dbus-broker** místo dbus-daemon (dbus 0,8 s, logind 0,9 s jsou na cestě k user@1000).
- **zvukar-diag** při startu hned remountuje /boot/firmware rw a rotuje logy. Rotaci by šlo odložit o ~20 s.
- Bez initramfs by šlo jen s jiným read-only řešením než overlayroot (např. root `ro` + tmpfs pro /var, /tmp). Ušetřilo by to další ~2–3 s, ale je to velká změna.

## Zdroje

- Raspberry Pi whitepaper RP-010196 „Optimising boot time on Raspberry Pi single-board computers“ (2026): `camera_auto_detect=0`, `display_auto_detect=0`, `max_framebuffers=0` (vypne HDMI I2C/EDID), `force_eeprom_read=0`, `quiet`/`loglevel=3`, menší initramfs, fsck u read-only rootu se může přeskočit. https://pip-assets.raspberrypi.com/categories/685-app-notes-guides-whitepapers/documents/RP-010196-WP-1-Optimising%20boot%20time%20on%20Raspberry%20Pi%20single-board%20computers.pdf
- config.txt dokumentace: https://www.raspberrypi.com/documentation/computers/config_txt.html
- hallard.me, Pi Zero W + trixie Lite: NetworkManager od RPi spouští `netplan generate` + daemon-reload, purge cloud-init, initramfs, 2:34 → 0:35. https://hallard.me/?p=4503
- Launchpad bug 2090848, netplan generate při každém daemon-reloadu: https://lists.snapcraft.io/archives/foundations-bugs/2025-March/534223.html
- systemd.generator(7), generátory běží při startu i při každém daemon-reloadu: https://www.freedesktop.org/software/systemd/man/latest/systemd.generator.html
- systemd.timer(5), `Persistent=`: https://www.freedesktop.org/software/systemd/man/latest/systemd.timer.html
- WirePlumber 0.5, vypínání funkcí profilu (`monitor.v4l2 = disabled` …): https://pipewire.pages.freedesktop.org/wireplumber/daemon/configuration/features.html
- initramfs-tools `init` (ověřeno na Pi, `/usr/share/initramfs-tools/init` ř. 185): `fsck.mode=skip` → `fastboot=y`, fsck rootu se přeskočí.
- Arch wiki Speedup boot: https://wiki.archlinux.org/title/Speedup_boot
