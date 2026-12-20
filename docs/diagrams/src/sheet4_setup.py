"""Sheet 4/4: amp settings, XH-M609 setup, gain, troubleshooting, install order."""
import math
from matplotlib.patches import Circle
from common import Sheet, RED, BLACK, ORANGE, BLUE, GREEN, PURPLE, V1, V2

COLS = ["HPF\n(CH1/CH2)", "INPUT\nMODE", "GAIN\nCH1/CH2", "OUTPUT\nL / R", "INPUT\nCH1 / CH2", "INPUT\nCH3 / CH4",
        "GAIN\nCH3/CH4", "BASS\nBOOST", "LPF\n40-250 Hz", "X-OVER", "HPF\n(CH3/CH4)", "LED"]
PX0, PX1 = 50, 2170
CW = (PX1 - PX0) / len(COLS)


def cx(i):
    return PX0 + (i + 0.5) * CW


def knob(s, x, y, frac, active=True):
    col = "#222" if active else "#aaa"
    s.ax.add_patch(Circle((x, y), 46, fc="#f2f2f2", ec=col, lw=2, zorder=4))
    for k in range(11):
        t = math.radians(-135 + 27 * k)
        s.line([(x + 52 * math.sin(t), y - 52 * math.cos(t)), (x + 60 * math.sin(t), y - 60 * math.cos(t))],
               col, lw=1.2, z=4)
    t = math.radians(-135 + 270 * frac)
    s.line([(x, y), (x + 40 * math.sin(t), y - 40 * math.cos(t))], PURPLE if active else "#999", lw=5, z=5)
    s.ax.add_patch(Circle((x, y), 8, fc=PURPLE if active else "#999", ec="none", zorder=6))
    s.txt(x - 52, y + 58, "MIN", 8, color="#555", ha="center")
    s.txt(x + 52, y + 58, "MAX", 8, color="#555", ha="center")


def slide(s, x, y, opts, sel):
    h = 36 * len(opts)
    s.rect(x - 20, y - h / 2, x + 20, y + h / 2, "#e6e6e6", ec="#333", lw=1.5, z=4)
    for k, o in enumerate(opts):
        yy = y - h / 2 + 18 + 36 * k
        if k == sel:
            s.rect(x - 16, yy - 14, x + 16, yy + 14, PURPLE, ec="none", z=5)
        s.txt(x + 30, yy, o, 10, color=PURPLE if k == sel else "#777", weight="bold" if k == sel else "normal")


def rca(s, x, y, labs, used):
    for dx, fc, lab in ((-34, "white", labs[0]), (34, "#d32f2f", labs[1])):
        s.ax.add_patch(Circle((x + dx, y), 22, fc=fc if used else "#ddd", ec="#222", lw=1.5, zorder=4))
        s.ax.add_patch(Circle((x + dx, y), 8, fc="#888", ec="#222", lw=1, zorder=5))
        s.txt(x + dx, y + 40, lab, 9, ha="center")


def panel(s, y0, a, title, knobs, notes):
    s.txt(PX0, y0 - 30, title, 14, weight="bold", color=a["p"])
    s.box(PX0 - 10, y0, PX1 + 10, y0 + 270, fc="#2a2a2a", ec="#111", lw=2, r=6)
    s.box(PX0, y0 + 12, PX1, y0 + 258, fc="#f9f9f9", ec="#ccc", lw=1, r=4)
    yc = y0 + 150
    for i, lab in enumerate(COLS):
        x = cx(i)
        s.txt(x, y0 + 50, lab, 9.5, weight="bold", ha="center")
        k = knobs[i]
        if k[0] == "knob":
            knob(s, x, yc, k[1], k[2])
        elif k[0] == "slide":
            slide(s, x - 18, yc, k[1], k[2])
        elif k[0] == "rca":
            rca(s, x, yc, k[1], k[2])
        else:
            s.ax.add_patch(Circle((x - 20, yc - 25), 14, fc="#2ecc40", ec="#222", lw=1, zorder=4))
            s.ax.add_patch(Circle((x - 20, yc + 25), 14, fc="#e53935", ec="#222", lw=1, zorder=4))
            s.txt(x + 4, yc - 25, "PWR", 9)
            s.txt(x + 4, yc + 25, "PRT", 9)
        txt, col = notes[i]
        s.txt(x, y0 + 318, txt, 9.5, ha="center", va="top", color=col, weight="bold")


def draw(out):
    s = Sheet(2222, 3225)
    s.title(4, "amp settings and install order",
            "Signal side of the amps (RCA and knobs), controls left to right as on the amp. "
            "Purple = recommended knob or switch position, a knob turns ~270° (MIN lower left, MAX lower right).")
    s.legend(150, [(RED, "permanent +12 V", False), (BLACK, "ground", False), (ORANGE, "switched +12 V", False),
                   (BLUE, "signal", False), (GREEN, "speakers", False), (PURPLE, "recommended position", False)],
             step=[0, 300, 520, 820, 1040, 1300])

    GR = "#888"
    panel(s, 270, V1, "VEVOR 1  (CH1 dash L 8+/7-, CH2 dash R 4+/3-, CH3 front door L 6+/18-, CH4 front door R 5+/17-)",
          [("knob", 0.2, True), ("slide", ["CH2", "CH4"], 1), ("knob", 0.0, True), ("rca", ["L", "R"], False),
           ("rca", ["CH1", "CH2"], True), ("rca", ["CH3", "CH4"], True), ("knob", 0.0, True),
           ("slide", ["0 dB", "3 dB", "6 dB"], 0), ("knob", 0.5, False), ("slide", ["LPF", "FULL", "HPF"], 1),
           ("knob", 0.1, False), ("led",)],
          [("~150 Hz\n(1/5 from the\nleft stop)", PURPLE), ("CH4", PURPLE), ("start at MIN\n(then see GAIN\nbelow)", PURPLE),
           ("unused", GR), ("from card\nRL / RR", BLUE), ("from card\nFC / LFE", BLUE), ("start at MIN", PURPLE),
           ("0 dB", PURPLE), ("no effect\n(grey)", GR), ("FULL", PURPLE), ("no effect\n(grey)", GR),
           ("PRT red\n= short,\nswitch off", RED)])
    panel(s, 760, V2, "VEVOR 2  (CH1 rear door L 22+/21-, CH2 rear door R 20+/19-, CH3 D-pillar L 14+/13-, CH4 D-pillar R 12+/11-)",
          [("knob", 0.03, True), ("slide", ["CH2", "CH4"], 1), ("knob", 0.0, True), ("rca", ["L", "R"], False),
           ("rca", ["CH1", "CH2"], True), ("rca", ["CH3", "CH4"], True), ("knob", 0.0, True),
           ("slide", ["0 dB", "3 dB", "6 dB"], 0), ("knob", 0.5, False), ("slide", ["LPF", "FULL", "HPF"], 2),
           ("knob", 0.2, True), ("led",)],
          [("~60 Hz\n(almost at the\nleft stop)", PURPLE), ("CH4", PURPLE), ("start at MIN", PURPLE),
           ("unused", GR), ("from card\nFL / FR", BLUE), ("from card\nSL / SR", BLUE), ("start at MIN", PURPLE),
           ("0 dB", PURPLE), ("no effect\n(grey)", GR), ("HPF", PURPLE), ("~150 Hz\n(1/5 from the\nleft stop)", PURPLE),
           ("PRT red\n= short,\nswitch off", RED)])
    s.txt(PX0, 1225, "Why: VEVOR 1 on FULL = the front door woofers play the full range; the dash (CH1/CH2) gets HPF ~150 Hz "
                     "so the small midranges do not get bass.  VEVOR 2 on HPF = rear doors and D-pillars only fill in.",
          10.5, color="#333")
    s.txt(PX0, 1255, "INPUT MODE CH4 = each RCA pair drives its own two channels. Fine tuning (EQ, levels, delays) "
                     "is done in the Pi DSP, not with these knobs.", 10.5, color="#333")

    # ---------------------------------------------------------------- three boxes
    y0, y1 = 1310, 2060
    s.box(50, y0, 730, y1, ec=ORANGE, fc="white", lw=2.5, r=8)
    s.txt(70, y0 + 32, "XH-M609 voltage switch", 15, weight="bold")
    s.box(110, y0 + 70, 330, y0 + 210, fc="#19613f", ec="#111", lw=2, r=8)
    s.rect(150, y0 + 95, 290, y0 + 145, "#111", ec="#111", z=4)
    s.txt(220, y0 + 120, "13.0", 22, weight="bold", color="#ff4136", ha="center", family="DejaVu Sans Mono")
    for bx, bt in ((185, "+"), (255, "-")):
        s.ax.add_patch(Circle((bx, y0 + 178), 15, fc="#e8e8e8", ec="#111", lw=1.5, zorder=5))
        s.txt(bx, y0 + 178, bt, 14, weight="bold", ha="center")
    s.lines(360, y0 + 90, ["IN+  add-a-fuse 10 A", "IN-   ground (WAGO B)", "OUT+ switched WAGO C", "OUT- not used"],
            11, gap=28)
    s.lines(70, y0 + 260, [
        ("1. Start the engine and measure the voltage", {"weight": "bold"}),
        "    (usually 13.8 to 14.4 V while it runs).",
        ("2. Double-click +: cut-off 13.0 V.", {"weight": "bold"}),
        ("3. Double-click -: hysteresis 0.5 V", {"weight": "bold"}),
        "    (turns back on at ~13.5 V). Short presses",
        "    fine-tune, it saves itself a few s later.",
        "    Holding a button calibrates the display only.",
        "Engine off: voltage drops below 13.0 V,",
        "relay opens, amps and Pi turn off.",
        ("Cut-off at least 0.4 V below the running", {"color": PURPLE, "weight": "bold"}),
        ("voltage, but not under 12.8 V.", {"color": PURPLE, "weight": "bold"}),
        ("The board draws 20 to 120 mA all the time:", {"color": RED}),
        ("parked over a week, pull its 10 A fuse.", {"color": RED}),
    ], 11, gap=29)

    s.box(760, y0, 1450, y1, ec=PURPLE, fc="white", lw=2.5, r=8)
    s.txt(780, y0 + 32, "setting the GAIN (amp input level)", 15, weight="bold")
    steps = ["All GAINs at MIN (both amps).",
             "Start the engine, wait ~20 s for the Pi.",
             "Connect the phone over Bluetooth.",
             "Phone volume ~75 %, play a song you know\nwell, with bass and treble.",
             "VEVOR 1 GAIN CH1/CH2 (dash): turn up slowly\nuntil it plays loud but clean.",
             "As soon as you hear distortion (harsh,\nsharp \"s\" sounds), back off a little.",
             "VEVOR 1 GAIN CH3/CH4 (front doors): match\nit so the front sounds even.",
             "VEVOR 2 GAINs (rear doors, D-pillars): only\nenough to fill in the sound.",
             "Fine balance per speaker in the Pi DSP\n(phone app), not with the knobs.",
             "Done: leave the GAINs alone. Volume only\nfrom the phone (above 75 % may distort)."]
    for i, t in enumerate(steps):
        yy = y0 + 90 + i * 66
        s.ax.add_patch(Circle((800, yy), 17, fc=PURPLE, ec="none", zorder=4))
        s.txt(800, yy, str(i + 1), 10, color="white", weight="bold", ha="center")
        s.txt(835, yy, t, 11)

    s.box(1480, y0, 2170, y1, ec=RED, fc="white", lw=2.5, r=8)
    s.txt(1500, y0 + 32, "when something does not work", 15, weight="bold")
    tr = [("No sound at all", "PWR LED on? No: engine running, XH-M609 relay\non, Bose fuse, 25 A fuses, 12 V on REM.\nYes: Pi booted, phone connected, RCA plugged in?"),
          ("Hum or whine", "All minus wires on one WAGO on pin 2.\nRun signal cables away from power wires."),
          ("One side missing", "Swap the L and R RCA plugs. If the fault moves,\nit is in the signal; if not, in the speaker wire\nor the amp channel."),
          ("Wrong speaker plays", "Fix the channel map on the Pi: play a test\ntone on each channel and note who plays."),
          ("Fuse blows", "Short: speaker wire or + touching ground.\nDisconnect all, find it with a multimeter.\nNEVER fit a bigger fuse."),
          ("Weak bass", "One speaker wired backwards cancels the bass.\nCheck + to +. HPF not too high, BASS BOOST 0 dB.")]
    yy = y0 + 80
    for h, t in tr:
        s.txt(1500, yy, h, 12, weight="bold", color=RED)
        s.txt(1500, yy + 22, t, 10.5, va="top", linespacing=1.45)
        yy += 22 + 26 * (t.count("\n") + 1) + 26

    # ---------------------------------------------------------------- install order
    y0 = 2100
    s.box(50, y0, 2170, 3185, ec="#333", fc="white", lw=2.5, r=8)
    s.txt(70, y0 + 34, "install order (tick off as you go)", 15, weight="bold")
    left = [("Measure the speakers at the T32c plug", "multimeter in Ω on each pair (8/7, 4/3, 6/18, 5/17, 22/21, 20/19, 14/13, 12/11).\nUsually 2 to 8 Ω. 0 Ω = short, OL = broken wire. Only then connect."),
            ("Insulate loose wire ends", "any bare or cut wire in the old harness: heat shrink or tape."),
            ("Pull the Bose fuse for the whole job", "(it feeds pin 1), key out of the ignition."),
            ("Mount VEVOR 1 and 2", "right side of the trunk by the plug, high up, upright, terminals DOWN,\ncables with a drip loop (water gets into this corner of the Q7)."),
            ("Ground FIRST: pin 2 to WAGO B to all minus wires", "black 4 mm² to GND of both amps, thin wires to converter - and XH-M609 IN-.\nNo bolt to the body, only pin 2."),
            ("+12 V through WAGO A", "pin 1, red 4 mm² to WAGO A, red 4 mm² to +12V of both amps."),
            ("Switched +12 V", "add-a-fuse 10 A (permanent slot) to XH-M609 IN+. OUT+ to WAGO C,\nthen REM VEVOR 1 (jumper to REM VEVOR 2) and converter +."),
            ("Pi", "converter USB-A to the PWR port, USB port via OTG to the sound card.")]
    right = [("Speakers", "VEVOR 1 and 2 CH1 to CH4 to the T32c pins as on sheet 2.\nAlways + to +. Speaker outputs never to ground or to each other."),
             ("Signal", "4 cables jack to 2x RCA from the sound card into the amp inputs (sheet 3).\nINPUT MODE CH4 on both amps."),
             ("Knobs and switches", "as in the pictures above, all GAINs at MIN."),
             ("First power-up", "Bose fuse back, start the engine. PWR green? Is the Bose fuse OK?\nPRT red = short or overload: switch off, disconnect, find the fault."),
             ("Set the XH-M609", "double-click +: cut-off 13.0 V, double-click -: hysteresis 0.5 V (box above)."),
             ("Check the channel map", "test tone on each channel from the phone app, fix the map on the Pi."),
             ("Set the GAIN", "as in the middle box above."),
             ("Measure the current", "multimeter on mV, probes on the two test points on top of the\nBose fuse (in place). Play loud and read it (table below).")]
    for col, items, x in ((0, left, 80), (1, right, 1130)):
        yy = y0 + 90
        for i, (h, t) in enumerate(items):
            n = i + 1 + col * len(left)
            s.rect(x, yy - 14, x + 28, yy + 14, "white", ec="#333", lw=2)
            s.txt(x + 44, yy, f"{n}. {h}", 12, weight="bold")
            s.txt(x + 44, yy + 22, t, 10.5, va="top", linespacing=1.45)
            yy += 40 + 26 * (t.count("\n") + 1) + 22
        print("install col", col, "ends", yy)
    yb = 3010
    s.box(1130, yb, 2150, yb + 150, ec=ORANGE, fc="#fff6ea", lw=2, r=6)
    s.txt(1150, yb + 28, "Voltage drop across the Bose fuse (~30 A), rough values:", 11, weight="bold")
    for k, (v, c, t) in enumerate((("≈ 20 mV", GREEN, "~1/4 load, OK"), ("≈ 40-50 mV", ORANGE, "~1/2 load, playing loud"),
                                   ("≈ 80 mV", RED, "near the limit, turn GAIN down"))):
        s.txt(1150, yb + 64 + k * 28, v, 11, weight="bold", color=c)
        s.txt(1300, yb + 64 + k * 28, t, 10.5)
    s.save(out, "sheet4")
