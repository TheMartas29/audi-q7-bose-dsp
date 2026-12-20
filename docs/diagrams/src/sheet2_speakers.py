"""Sheet 2/4: amp speaker terminals to the pins of the T32c plug."""
from matplotlib.patches import FancyBboxPatch, Rectangle, Circle
from common import Sheet, RED, BLACK, V1, V2, XH, MIC


def draw(out):
    W, H = 2325, 3620
    s = Sheet(W, H)
    ax = s.ax
    s.txt(55, 60, "sheet 2/4: speakers, amp terminals to the pins of the T32c plug", 22, weight="bold")
    s.txt(55, 115, "Each amp terminal gets its own wire to one pin of the T32c plug. Colour = amp, "
                   "darker shade and solid line = +, lighter shade and dashed line = -.", 12)

    lx, ly = 55, 175
    for a, lab in ((V1, "VEVOR 1"), (V2, "VEVOR 2"), (XH, "XH-M311 (optional sub + center)")):
        s.line([(lx, ly), (lx + 60, ly)], a["p"], lw=3.2)
        s.txt(lx + 70, ly, "+", 12, weight="bold", color=a["p"])
        s.line([(lx + 95, ly), (lx + 155, ly)], a["m"], lw=3.2, dashed=True)
        s.txt(lx + 165, ly, "-   " + lab, 12, weight="bold", color=a["p"])
        lx += 520
    lx, ly = 55, 235
    s.line([(lx, ly), (lx + 60, ly)], RED, lw=3.2)
    s.txt(lx + 70, ly, "permanent +12 V (pin 1, sheet 1)", 11.5)
    s.line([(lx + 440, ly), (lx + 500, ly)], BLACK, lw=3.2)
    s.txt(lx + 510, ly, "ground (pin 2, sheet 1)", 11.5)
    px = lx + 860
    s.rect(px, ly - 22, px + 44, ly + 22, "#b5b5b5", z=3)
    s.txt(px + 56, ly, "car mic / diagnostics (not used)", 11.5)
    px += 420
    ax.add_patch(Rectangle((px, ly - 22), 44, 44, fc="white", ec="#555", lw=1.2, hatch="///"))
    s.txt(px + 56, ly, "leave empty", 11.5)

    # ---------------------------------------------------------------- connector
    CX0, CY0, CX1, CY1 = 420, 1120, 2010, 1440
    TOP_Y, BOT_Y, PH = 1205, 1355, 74
    top_small, top_big = [32, 31, 30, 29, 28], [22, 21, 20, 19, 18, 17, 16, 15, 14, 13, 12, 11]
    bot_small, bot_big = [27, 26, 25, 24, 23], [10, 9, 8, 7, 6, 5, 4, 3, 2, 1]
    WIDTH = {1: 120, 2: 120, 3: 92, 4: 92, 5: 92, 15: 92, 16: 92, 17: 92}
    PIN = {}

    def place(row, x0, y, gap=14):
        x = x0
        for p in row:
            w = WIDTH.get(p, 66)
            PIN[p] = (x + w / 2, y, w)
            x += w + gap

    place(top_small, 520, TOP_Y); place(top_big, 960, TOP_Y)
    place(bot_small, 520, BOT_Y); place(bot_big, 960, BOT_Y)

    ROLE = {}
    for amp, pairs in ((V1, [(8, 7), (4, 3), (6, 18), (5, 17)]),
                       (V2, [(22, 21), (20, 19), (14, 13), (12, 11)]),
                       (XH, [(16, 15)])):
        for pp, pm in pairs:
            ROLE[pp] = (amp, "+")
            ROLE[pm] = (amp, "-")

    ax.add_patch(FancyBboxPatch((CX0, CY0), CX1 - CX0, CY1 - CY0, boxstyle="round,pad=0,rounding_size=22",
                                fc="#eeeeee", ec="#111", lw=3, zorder=1))
    ax.add_patch(FancyBboxPatch((CX1, 1215), 48, 130, boxstyle="round,pad=0,rounding_size=8",
                                fc="#cccccc", ec="#333", lw=1.5, zorder=1))
    s.txt(CX1 + 24, 1280, "latch", 8, rotation=90, ha="center")
    s.txt(CX0 + 20, TOP_Y, "top\nrow", 10, color="#444")
    s.txt(CX0 + 20, BOT_Y, "bottom\nrow", 10, color="#444")

    for p, (xc, yc, w) in PIN.items():
        x0, y0 = xc - w / 2, yc - PH / 2
        if p in (1, 2):
            s.rect(x0, y0, x0 + w, y0 + PH, RED if p == 1 else BLACK)
            s.txt(xc, yc - 10, str(p), 13, weight="bold", color="white", ha="center")
            s.txt(xc, yc + 20, "+12 V" if p == 1 else "GND", 8.5, color="white", ha="center")
        elif p in ROLE:
            a, pol = ROLE[p]
            fc = a["p"] if pol == "+" else a["m"]
            fg = "white" if pol == "+" else "#222"
            s.rect(x0, y0, x0 + w, y0 + PH, fc, ls=(0, (4, 3)) if a is XH else "-",
                   ec="#333" if a is not XH else a["p"], lw=1.2 if a is not XH else 2.2)
            s.txt(xc, yc - 10, str(p), 13, weight="bold", color=fg, ha="center")
            s.txt(xc, yc + 20, pol.replace("-", "−"), 12, weight="bold", color=fg, ha="center")
        elif p in (9, 10, 23, 24, 25, 29):
            s.rect(x0, y0, x0 + w, y0 + PH, "#b5b5b5")
            s.txt(xc, yc - 10, str(p), 13, weight="bold", ha="center")
            s.txt(xc, yc + 20, "diag." if p == 29 else "mic", 8, ha="center")
        else:
            ax.add_patch(Rectangle((x0, y0), w, PH, fc="white", ec="#555", lw=1.2, hatch="///", zorder=3))
            s.txt(xc, yc - 10, str(p), 13, weight="bold", ha="center",
                  bbox=dict(boxstyle="square,pad=0.1", fc="white", ec="none"))

    def pin_top(p): return PIN[p][1] - PH / 2
    def pin_bot(p): return PIN[p][1] + PH / 2

    def terminal(x, y, label, color, above=True):
        s.rect(x - 24, y - 16, x + 24, y + 16, "#dddddd", ec="#333", lw=1.5, z=4)
        ax.plot([x - 12, x + 12], [y, y], color="#333", lw=1.5, zorder=5)
        s.txt(x, y + (-36 if above else 36), label, 10.5, color=color, weight="bold", ha="center")

    def amp_box(x0, y0, x1, y1, a, dashed=False):
        s.box(x0, y0, x1, y1, ec=a["p"], fc="#f4f4f4", lw=3, r=18, dashed=dashed)

    s.txt(55, 1180, "T32c PLUG\nfrom the car\n(female, 32 pins)\n\nheld in hand:\nlatch on the\nRIGHT, pins 1\nand 2 bottom right",
          12.5, weight="bold", va="top")
    s.txt(1690, 1535, "9, 10, 23, 24, 25: car mics\n29: diagnostics\nleave them alone.\nThe numbers moulded\ninto the plug always\nwin over this drawing.",
          10, va="top", color="#333")
    for p, col in ((1, RED), (2, BLACK)):
        s.line([(PIN[p][0], pin_bot(p)), (PIN[p][0], pin_bot(p) + 70)], col, lw=4)
    s.txt(1690, pin_bot(2) + 100, "power on pins 1 and 2: sheet 1", 10.5, color="#333", weight="bold")

    # ---------------------------------------------------------------- VEVOR 2 (top)
    V2Y0, V2Y1 = 330, 560
    amp_box(860, V2Y0, 2010, V2Y1, V2)
    s.txt(885, V2Y0 + 38, "VEVOR 2 (MXAB400.4)   speaker terminals", 14, weight="bold")
    v2 = [("CH1+", 22, "+"), ("CH1-", 21, "-"), ("CH2+", 20, "+"), ("CH2-", 19, "-"),
          ("CH3+", 14, "+"), ("CH3-", 13, "-"), ("CH4+", 12, "+"), ("CH4-", 11, "-")]
    for name, p, pol in v2:
        x = PIN[p][0]
        col = V2["p"] if pol == "+" else V2["m"]
        terminal(x, V2Y1, name, V2["p"])
        s.line([(x, V2Y1 + 16), (x, pin_top(p))], col, lw=3.2, dashed=(pol == "-"))
        s.label(x, 640 if pol == "+" else 760, f"{name[:3]} {pol} to pin {p}", V2["p"], rot=90, size=8.5)
    for t, p in (("CH1: rear\ndoor L", 22), ("CH2: rear\ndoor R", 20), ("CH3:\nD-pillar L", 14), ("CH4:\nD-pillar R", 12)):
        s.txt((PIN[p][0] + PIN[p - 1][0]) / 2, V2Y0 + 110, t, 10, ha="center", color="#333")

    # ---------------------------------------------------------------- XH-M311 (optional)
    xp, xm = PIN[16][0], PIN[15][0]
    XY0, XY1 = 640, 850
    XB0 = PIN[19][0] + 35
    amp_box(XB0, XY0, PIN[14][0] - 40, XY1, XH, dashed=True)
    s.txt(XB0 + 25, XY0 + 38, "XH-M311 (optional)", 14, weight="bold")
    s.txt(XB0 + 25, XY0 + 72, "sub in the spare wheel well", 9.5, color="#333")
    s.txt(XB0 + 25, XY0 + 96, "+ center speaker in the dash", 9.5, color="#333")
    s.txt(XB0 + 25, XY0 + 126, "not fitted yet", 9.5, color=XH["p"], weight="bold")
    terminal(xp, XY1, "OUT+", XH["p"])
    terminal(xm, XY1, "OUT-", XH["p"])
    s.line([(xp, XY1 + 16), (xp, pin_top(16))], XH["p"], lw=3.2, dashed=True)
    s.line([(xm, XY1 + 16), (xm, pin_top(15))], XH["m"], lw=3.2, dashed=True)
    s.label(xp, 945, "OUT + to pin 16", XH["p"], rot=90, size=8.5)
    s.label(xm, 945, "OUT - to pin 15", XH["p"], rot=90, size=8.5)

    # ---------------------------------------------------------------- VEVOR 1 (bottom)
    V1Y0, V1Y1 = 2010, 2230
    amp_box(300, V1Y0, 2010, V1Y1, V1)
    s.txt(325, V1Y1 - 38, "VEVOR 1 (MXAB400.4)   speaker terminals", 14, weight="bold")
    v1 = [("CH1+", 8, "+", "CH1: dash L"), ("CH1-", 7, "-", None),
          ("CH2+", 4, "+", "CH2: dash R"), ("CH2-", 3, "-", None),
          ("CH3+", 6, "+", "CH3: front door L"), ("CH3-", 18, "-", None),
          ("CH4+", 5, "+", "CH4: front door R"), ("CH4-", 17, "-", None)]
    tx = [470, 640, 810, 980, 1150, 1320, 1490, 1660]
    lane = {8: 1530, 7: 1580, 4: 1840, 3: 1890, 6: 1630, 5: 1730}
    for (name, p, pol, desc), x in zip(v1, tx):
        col = V1["p"] if pol == "+" else V1["m"]
        terminal(x, V1Y0, name, V1["p"], above=False)
        if desc:
            s.txt(x + 85, V1Y0 + 95, desc, 10.5, ha="center", color="#333")
        if p in (18, 17):
            ly2 = 1960 if p == 18 else 1930
            rx = 2110 if p == 18 else 2160
            top = 1060 if p == 18 else 1030
            s.line([(x, V1Y0 - 16), (x, ly2), (rx, ly2), (rx, top), (PIN[p][0], top), (PIN[p][0], pin_top(p))],
                   col, lw=3.2, dashed=True)
            s.label(rx, 1650 if p == 18 else 1500, f"{name[:3]} - to pin {p}", V1["p"], rot=90, size=8.5)
        else:
            y = lane[p]
            s.line([(PIN[p][0], pin_bot(p)), (PIN[p][0], y), (x, y), (x, V1Y0 - 16)], col, lw=3.2,
                   dashed=(pol == "-"))
            if p in (4, 3):
                s.label(PIN[p][0], 1580 if p == 4 else 1720, f"{name[:3]} {pol} to pin {p}", V1["p"], rot=90, size=8.5)
            else:
                s.label(x, (y + V1Y0) / 2, f"{name[:3]} {pol} to pin {p}", V1["p"], rot=90, size=8.5)

    # ---------------------------------------------------------------- table
    T0 = 2330
    s.txt(40, T0, "Wiring table (each row = 2 wires: + and -)", 15, weight="bold")
    cols = [("amp", 40), ("terminal", 230), ("pin +", 350), ("pin -", 440), ("speaker", 540),
            ("where in the car", 940), ("sound card ch.", 1360), ("amp setting", 1560)]
    rows = [
        (V1, "CH1", "+8", "-7", "dash left: midrange\n+ tweeter", "left end of the dash top\n+ tweeter by the left mirror", "RL", "HPF (CH1/CH2) ~150 Hz,\nGAIN from MIN"),
        (V1, "CH2", "+4", "-3", "dash right: midrange\n+ tweeter", "right end of the dash top\n+ tweeter by the right mirror", "RR", "same HPF as CH1,\nGAIN from MIN"),
        (V1, "CH3", "+6", "-18", "front door left\n(woofer)", "lower part of the\nfront left door", "FC", "X-OVER FULL, BASS BOOST 0 dB,\nGAIN from MIN"),
        (V1, "CH4", "+5", "-17", "front door right\n(woofer)", "lower part of the\nfront right door", "LFE", "X-OVER FULL, BASS BOOST 0 dB,\nGAIN from MIN"),
        (V2, "CH1", "+22", "-21", "rear door left: tweeter\n+ mid-bass", "rear left door", "FL", "HPF (CH1/CH2) ~60 Hz,\nGAIN from MIN"),
        (V2, "CH2", "+20", "-19", "rear door right: tweeter\n+ mid-bass", "rear right door", "FR", "same HPF as CH1,\nGAIN from MIN"),
        (V2, "CH3", "+14", "-13", "D-pillar left", "rear left pillar by the trunk", "SL", "X-OVER HPF, HPF (CH3/CH4)\n~150 Hz, BASS BOOST 0 dB"),
        (V2, "CH4", "+12", "-11", "D-pillar right", "rear right pillar by the trunk", "SR", "X-OVER HPF, HPF (CH3/CH4)\n~150 Hz, BASS BOOST 0 dB"),
        (XH, "OUT", "+16", "-15", "subwoofer + center (center\nhas a series capacitor)", "sub in the spare wheel well,\ncenter in the middle of the dash", "-", "optional, not fitted yet"),
    ]
    hy0, rh = T0 + 40, 76
    s.rect(30, hy0, 2295, hy0 + 50, "#2b2b2b", ec="none", z=1)
    for c, x in cols:
        s.txt(x + 8, hy0 + 25, c, 11, color="white", weight="bold")
    y = hy0 + 50
    for a, sv, pp, pm, rep, kde, ch, flt in rows:
        s.rect(30, y, 2295, y + rh, a["bg"], ec="#cfcfcf", lw=1, z=1)
        s.rect(30, y, 42, y + rh, a["p"], ec="none", z=2)
        cy = y + rh / 2
        s.txt(cols[0][1] + 18, cy, a["name"], 10.5, weight="bold", color=a["p"])
        s.txt(cols[1][1] + 8, cy, sv, 10.5, weight="bold")
        s.txt(cols[2][1] + 8, cy, pp, 13, weight="bold", color=a["p"])
        s.txt(cols[3][1] + 8, cy, pm.replace("-", "−"), 12, weight="bold", color="#333")
        s.txt(cols[4][1] + 8, cy, rep, 9.8)
        s.txt(cols[5][1] + 8, cy, kde, 9.8)
        s.txt(cols[6][1] + 8, cy, ch, 12, weight="bold", color=a["p"])
        s.txt(cols[7][1] + 8, cy, flt, 9.8)
        y += rh
    s.txt(40, y + 28, "Sound card channel = the ALSA channel of the 7.1 USB card (sheet 3) that plays this speaker. "
                      "The Pi maps channels to speakers in software, so check yours with a test tone.",
          10, color="#444")

    # ---------------------------------------------------------------- notes
    N0 = y + 95
    s.txt(40, N0, "Before you start", 15, weight="bold")
    left = ("1. One channel = one pair of speakers = one pair of pins (+ and -).\n"
            "    Never join two channels together.\n"
            "2. Speaker outputs (CH+ and CH-) NEVER go to ground (body, bolt, pin 2)\n"
            "    or to each other. A CH- terminal is not ground.\n"
            "3. Polarity: + terminal to + pin (first number in the table), - to -.\n"
            "    One speaker wired backwards = weak bass (the waves cancel).\n"
            "    Then swap only its two wires.\n"
            "4. Speaker wire 2x 0.75 mm²: the striped core is +. Label both ends\n"
            "    right away with a marker or tape (e.g. \"V2 CH1+\").")
    right = ("5. Check with a multimeter (key out, amps disconnected), range 200 Ω:\n"
             "    probes on the + and - pin of one pair:  2-8 Ω = speaker OK,\n"
             "    OL = open circuit,  ~0 Ω = short (do not connect!).\n"
             "    Pin to ground must read OL. Tweeters and the center have a capacitor,\n"
             "    the meter does not see them, you only measure the other speaker.\n"
             "6. 1.5 V AA battery test: briefly touch + of the battery to the + pin and\n"
             "    - to the - pin. The speaker clicks (cone moves out = polarity right).\n"
             "    A tweeter behind a capacitor does not click, that is normal.\n"
             "7. Tip: cut the male T32c header out of the old Bose amp and push\n"
             "    spade terminals onto its pins. It plugs into the car's plug, so no\n"
             "    factory wire is cut and the car can go back to stock.\n"
             "8. The numbers moulded into the plug always win over this drawing.")
    s.txt(40, N0 + 45, left, 11, va="top", linespacing=1.55)
    s.txt(1120, N0 + 45, right, 11, va="top", linespacing=1.55)
    print("sheet2 notes end ~", N0 + 45 + 12 * 27)
    s.save(out, "sheet2")
