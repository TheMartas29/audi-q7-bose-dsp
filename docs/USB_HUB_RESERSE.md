# druhá zvukovka přes usb rozbočovač: rešerše 2026-12-14

## co se stalo
- Pi Zero 2 W má jediný datový port (dwc_otg). Obě zvukovky (CM106 AXAGON i malá) jsou USB 1.1 full-speed, izochronní.
- Přes USB 2.0 hub (Alcor 058f:6254, **Single-TT**) jede sběrnice v high-speed a každý full-speed paket musí hub překládat ve svém Transaction Translatoru (split transakce). Single-TT = jeden překladač pro všechny porty.
- dwc_otg obsluhuje splity softwarově (FIQ FSM). 8ch 48k = ~768 B/ms = 5 splitů za ms, k tomu malá karta, control a HID. Sdílený TT se zahltí, control požadavek přes TT nedoběhne ("Timed out waiting for FSM NP transfer", dwc_otg_hcd.c) a izochronní tok zamrzne (hw_ptr stojí). Ztracené izochronní pakety = praskání a divné zvuky.
- Oficiální dokumentace RPi: na Zero/1/2/3 "Single TT USB hubs … too many full- or low-speed devices … might behave unreliably. It is recommended to use a Multi TT hub."
  https://github.com/raspberrypi/documentation/blob/develop/documentation/asciidoc/computers/raspberry-pi/usb-bus-on-raspberry-pi.adoc
- **Napájení skoro jistě ne:** enumerace proběhla, zařízení se neodpojovalo, selhala protokolová vrstva. Podpětí vypadá jinak (descriptor read error, disconnect/reset, get_throttled != 0).

## řešení podle pořadí
1. **Zdarma: `dwc_otg.speed=1`** v /boot/firmware/cmdline.txt. Celá sběrnice full-speed, hub nepoužívá TT, žádné splity (stejná situace jako karta napřímo). Pásmo: limit 900 µs/rámec, CM106 8ch ~620 µs + mono karta ~85 µs, vejde se. Zdroj: raspberrypi/linux#2215 (P33M), Volumio hlásí u některých DAC nefunkčnost, takže jen test.
2. Zdarma: `dwc_otg.fiq_enable=0 dwc_otg.fiq_fsm_enable=0` (na 64bit jádře FIQ nemá přínos, raspberrypi/linux#7119), pak `dwc_otg.fiq_fsm_mask=0x7`/`0x1`.
3. Doplňky: WirePlumber bez uspávání (session.suspend-timeout-seconds=0), quantum 1024, odpojit usbhid od CM106, `options snd-usb-audio lowlatency=0`.
4. dwc2 (`dtoverlay=dwc2,dr_mode=host`): v #7119 horší, jen jeden pokus.
5. **Koupit Multi-TT hub:** Raspberry Pi USB 3 Hub (oficiální), čip CYUSB3304, 4 TT (lsusb "TT per port", potvrzeno RPi), USB-C napájení volitelné, 312 Kč skladem botland.cz:
   https://botland.cz/usb-rozbocovace-pro-raspberry-pi/25723-raspberry-pi-usb-3-hub-4portovy-usb-hub-5056561804187.html
   + OTG redukce micro-USB (samec) na USB-A (samice).
   MTT čipy: FE2.1, GL852G, GL3520/GL3523, USB2514B/2517/2534, VL817, CH334/335 (mimo CH334G). Single-TT: FE1.1s (Waveshare USB HUB HAT!), GL850G, Alcor 6254.
   Ověření: `lsusb -v` → bDeviceProtocol 2 "TT per port"; `cat /sys/bus/usb/devices/1-1:1.0/bAlternateSetting` = 1.
6. **I2S DAC na piny** (bez USB): bez pájení v ČR nic skladem (RPi DAC+ přečnívá, Pimoroni DAC SHIM jen UK). GY-PCM5102 LaskaKit 98 Kč chce pájení lišty a můstků (1L 2L 3H 4L, SCK na zem). Nevýhoda: dva nezávislé takty → PipeWire adaptivní převzorkování + konstantní posun ms mezi sub/centrem a ostatními, nutno změřit a vyrovnat delay.

## zemní smyčka (platí pro všechny varianty)
XH-M311 je BTL, výstupy nikdy na zem. Měnič 12→5 V i zesilovače napájet z jednoho bodu (hvězda). Když píská alternátor: oddělovač zemní smyčky v lince nebo izolovaný DC-DC.

## testovací plán v autě
1. Hub bez přídavného napájení, obě karty, `dwc_otg.speed=1`, reboot. Kontrola: `lsusb -t` (12M), `dmesg | grep -iE "fsm|dwc|usb"`, `cat /proc/asound/card*/pcm0p/sub0/status` (hw_ptr roste), poslech 10 min.
2. Když ne: FIQ vypnout (bod 2), znovu.
3. Když ne: vrátit cmdline, objednat RPi USB 3 Hub.
Vrácení: odebrat parametr z cmdline.txt (overlayroot: přes overlayroot-chroot / boot partition).

## jak spustit (pi/usb_hub_test.sh přes tools/usb_hub_test_mac.sh)
Z Macu, Pi dosažitelné jako `audi-dsp` (v autě případně `HOST=10.42.0.1`). Skript se pokaždé nakopíruje do /tmp na Pi a spustí přes sudo; overlay nevadí, /boot/firmware si sám přepne rw a zpět (zámek sdílený se zvukar-save).
```
tools/usb_hub_test_mac.sh status                   # huby (proto 1 = Single TT, 2 = TT per port), karty, hw_ptr, dmesg, služby
tools/usb_hub_test_mac.sh apply speed1 --reboot    # krok 1; bez --reboot jen zapíše a vypíše diff
tools/usb_hub_test_mac.sh status                   # lsusb -t musí ukazovat 12M
tools/usb_hub_test_mac.sh listen 600               # řádek po 10 s (Δ hw_ptr ~480000), na konci VERDICT OK/STALL
tools/usb_hub_test_mac.sh apply speed1+nofiq --reboot   # krok 2 (další varianty: nofiq, mask7, mask1)
tools/usb_hub_test_mac.sh revert --reboot          # zpět na zálohu
tools/usb_hub_test_mac.sh wireplumber-nosuspend on # doplněk: ALSA uzly se neuspávají (zapíše i do spodní vrstvy overlayroot, /media/root-ro)
```
- `apply` mění jen dwc_otg.speed / fiq_enable / fiq_fsm_enable / fiq_fsm_mask, řádek zůstává jeden, kontroluje root= a délku. Záloha `/boot/firmware/cmdline.txt.orig-usbtest` vznikne jednou a nikdy se nepřepíše. Nová varianta nahradí předchozí test parametry.
- `revert` vrátí zálohu přesně; pokud se cmdline mezitím změnil jinak (např. overlay on/off přidal/odebral `overlayroot=tmpfs`), jen odebere test parametry a varuje.
- Wi-Fi/ssh na Zero 2 W jede přes SDIO, ne USB, takže i při rozbitém USB zůstane Pi dosažitelné a jde dát `revert`.
- **Když Pi nenaběhne vůbec:** SD kartu do Macu, otevře se svazek `bootfs`, v `cmdline.txt` smazat slova začínající `dwc_otg.` (vše musí zůstat na jednom řádku), nebo obsah nahradit souborem `cmdline.txt.orig-usbtest`. Vysunout, kartu zpět.
- Testy úprav cmdline: `python3 -m unittest discover -s pi/tests`.
