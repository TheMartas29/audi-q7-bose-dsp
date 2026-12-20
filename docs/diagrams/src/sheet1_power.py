"""Sheet 1/4: power and ground, as built."""
from matplotlib.patches import Circle
from common import Sheet, RED, BLACK, ORANGE, BLUE, GREEN, GREY, V1, V2, XH


def draw(out):
    s = Sheet(2222, 1760)
    s.title(1, "power and ground",
            "Audi Q7 4L, Bose amp removed: 2x VEVOR MXAB400.4 + Raspberry Pi. +12 V from pin 1, ground from pin 2, "
            "amps switched on by an XH-M609 voltage switch.")
    s.legend(150, [(RED, "permanent +12 V (pin 1)", False), (BLACK, "ground (pin 2)", False),
                   (ORANGE, "switched +12 V (XH-M609 OUT+)", False), (GREY, "5 V USB cable", False),
                   (BLUE, "signal (sheet 3)", False), (GREEN, "speakers (sheet 2)", False)],
             step=[0, 330, 600, 990, 1260, 1520])

    # ---------------------------------------------------------------- T32c plug
    s.txt(40, 225, "T32c plug from the car (front view, latch on the right)", 13, weight="bold")
    s.box(40, 250, 470, 470, fc="#f4f4f4", ec="#111", lw=3, r=10)
    s.rect(470, 320, 495, 410, "#bbbbbb")
    s.txt(483, 365, "latch", 8, rotation=90, ha="center")
    for i in range(16):
        x = 70 + i * 23 if i < 5 else 90 + i * 23
        s.rect(x, 290, x + 15, 320, "#c8c8c8", ec="#888", lw=1)
    for i in range(13):
        x = 70 + i * 23 if i < 5 else 90 + i * 23
        s.rect(x, 395, x + 15, 425, "#c8c8c8", ec="#888", lw=1)
    s.rect(370, 385, 400, 435, BLACK)
    s.rect(410, 385, 440, 435, RED)
    s.txt(385, 370, "2", 12, weight="bold", ha="center")
    s.txt(425, 370, "1", 12, weight="bold", ha="center", color=RED)
    s.txt(60, 452, "other pins: speakers, sheet 2", 9.5, color="#555")
    s.txt(40, 500, "pin 1 = permanent +12 V (terminal 30),", 11, color=RED)
    s.txt(40, 522, "protected by the original Bose fuse", 11, color=RED)
    s.txt(40, 556, "pin 2 = ground (original Bose ground)", 11)

    # ---------------------------------------------------------------- WAGO A (+12 V)
    s.txt(600, 555, "WAGO A 221-413", 11.5, weight="bold", ha="right")
    s.box(515, 575, 600, 725, fc="#e6e6e6", r=6, lw=2)
    for i, y in enumerate((600, 650, 700)):
        s.rect(538, y - 16, 578, y + 16, "#ffa31a")
        s.txt(558, y, str(i + 1), 11, weight="bold", ha="center")
    s.line([(425, 435), (425, 600), (515, 600)], RED)
    s.dot(515, 600)
    s.txt(437, 478, "red 4 mm², ~0.3 m", 10.5, color=RED)
    # A2 -> VEVOR 1 +12V, A3 -> VEVOR 2 +12V
    s.line([(600, 650), (740, 650), (740, 562)], RED)
    s.line([(600, 700), (1250, 700), (1250, 562)], RED)
    s.dot(600, 650); s.dot(600, 700)
    s.txt(612, 628, "red 4 mm²", 10, color=RED)
    s.txt(1100, 722, "red 4 mm², ~1 m", 10, color=RED, ha="center")

    # ---------------------------------------------------------------- amps
    for (x0, a, sub) in ((680, V1, "dash + front doors"), (1190, V2, "rear doors + D-pillars")):
        s.box(x0, 260, x0 + 430, 560, ec=a["p"], fc=a["bg"], lw=5, r=16)
        s.txt(x0 + 215, 300, a["name"], 17, weight="bold", ha="center")
        s.txt(x0 + 215, 335, "VEVOR MXAB400.4 (class AB, 4 ch)", 11, ha="center", color="#333")
        s.txt(x0 + 215, 362, sub, 11, ha="center", color="#333")
        s.txt(x0 + 215, 392, "power terminals (bottom)", 10, ha="center", color="#555")
        for (dx, lab, col) in ((60, "+12V", RED), (160, "REM", ORANGE), (260, "GND", BLACK)):
            s.rect(x0 + dx - 24, 512, x0 + dx + 24, 556, "#d0d0d0")
            s.ax.add_patch(Circle((x0 + dx, 534), 9, fc="#eee", ec="#333", lw=1.2, zorder=4))
            s.txt(x0 + dx, 488, lab, 12, weight="bold", ha="center", color=col)
        for dx in (325, 380):
            s.rect(x0 + dx - 14, 430, x0 + dx + 14, 500, "#3d85d8")
            s.txt(x0 + dx, 465, "25 A", 8, rotation=90, ha="center", color="white", weight="bold")
        s.txt(x0 + 352, 520, "2x fuse 25 A", 8.5, ha="center", color="#333")
    s.txt(1380, 235, "speaker terminals CH1+ to CH4-: sheet 2", 10, color=GREEN, ha="center")

    # REM jumper VEVOR 1 -> VEVOR 2
    s.line([(840, 562), (840, 610), (1350, 610), (1350, 562)], ORANGE, lw=2.6)
    s.dot(840, 610, ORANGE, r=6)
    s.txt(1100, 596, "REM jumper, 0.75 mm²", 10, color="#c06a00", ha="center")

    # ---------------------------------------------------------------- WAGO B (ground)
    bx = [955, 1005, 1055, 1105, 1155]
    s.box(930, 870, 1180, 940, fc="#e6e6e6", r=6, lw=2)
    for i, x in enumerate(bx):
        s.rect(x - 18, 887, x + 18, 923, "#ffa31a")
        s.txt(x, 905, str(i + 1), 11, weight="bold", ha="center")
    s.txt(1195, 895, "WAGO B 221-415", 11.5, weight="bold")
    s.txt(1195, 920, "(ground, input = pin 2)", 10.5)
    s.line([(385, 435), (385, 905), (930, 905)], BLACK, lw=4.5)
    s.dot(930, 905)
    s.txt(560, 890, "black 4 mm², ~0.5 m (pin 2 to WAGO B)", 10.5, ha="left")
    s.line([(950, 562), (950, 800), (1005, 800), (1005, 870)], BLACK, lw=4.5)
    s.line([(1460, 562), (1460, 820), (1055, 820), (1055, 870)], BLACK, lw=4.5)
    s.dot(1005, 870); s.dot(1055, 870)
    s.txt(962, 770, "black 4 mm²", 10)
    s.txt(1472, 770, "black 4 mm², ~1 m", 10)
    # B4 -> converter -, B5 -> XH-M609 IN-
    s.line([(1105, 940), (1105, 1150), (1010, 1150), (1010, 1262)], BLACK, lw=2.6)
    s.dot(1105, 940)
    s.txt(1118, 1120, "black 2x 0.75 mm²", 10)
    s.txt(1118, 1140, "twisted together", 10)
    s.line([(1155, 940), (1155, 1040)], BLACK, lw=2.6)
    s.arrow(1155, 1052, "down", BLACK, s=9)
    s.dot(1155, 940)
    s.txt(1172, 1010, "black 0.75 mm²", 10)
    s.txt(1172, 1032, "to XH-M609 IN-", 10, weight="bold")

    # ---------------------------------------------------------------- add-a-fuse + XH-M609
    s.txt(40, 1000, "XH-M609 voltage switch (in the trunk)", 14, weight="bold")
    s.txt(40, 1026, "relay NO 10 A, fed from an add-a-fuse (10 A)", 11, color="#444")
    s.box(55, 1065, 140, 1190, fc="#ebebeb", ec="#111", lw=2.5, r=8)
    s.rect(68, 1078, 127, 1118, "#d32f2f")
    s.txt(97, 1098, "10 A", 11, weight="bold", ha="center", color="white")
    s.rect(68, 1134, 127, 1174, "#e8be14")
    s.txt(97, 1146, "original", 8.5, ha="center")
    s.txt(97, 1162, "fuse", 8.5, ha="center")
    s.txt(40, 1210, "add-a-fuse (fuse tap)", 11, weight="bold")
    s.txt(40, 1232, "in a permanent +12 V slot", 10.5, color=RED)
    # board
    s.box(250, 1060, 445, 1180, fc="#19613f", ec="#111", lw=2.5, r=8)
    s.txt(347, 1077, "XH-M609", 11.5, weight="bold", color="white", ha="center")
    s.rect(305, 1090, 390, 1122, "#111", ec="#111")
    s.txt(347, 1106, "13.0", 17, weight="bold", color="#ff4136", ha="center", family="DejaVu Sans Mono")
    for bxx, bt in ((322, "+"), (372, "-")):
        s.ax.add_patch(Circle((bxx, 1146), 10, fc="#e8e8e8", ec="#111", lw=1.5, zorder=4))
        s.txt(bxx, 1146, bt, 12, weight="bold", ha="center")
    s.txt(347, 1168, "2x click + / -", 8.5, color="#cfe8d8", ha="center")
    for (x, y, lab, ha) in ((250, 1095, "IN+", "left"), (250, 1150, "IN-", "left"),
                            (445, 1095, "OUT-", "right"), (445, 1150, "OUT+", "right")):
        s.ax.add_patch(Circle((x, y), 8, fc="#4a9be6", ec="#111", lw=1.5, zorder=5))
        s.txt(x + (14 if ha == "left" else -14), y, lab, 8.5, weight="bold", color="white", ha=ha)
    s.line([(140, 1095), (242, 1095)], RED, lw=3.4)
    s.txt(150, 1078, "2x 0.75 mm²", 8.5, color=RED, weight="bold")
    s.line([(160, 1150), (242, 1150)], BLACK, lw=2.6)
    s.arrow(152, 1150, "left", BLACK, s=8)
    s.txt(150, 1170, "to WAGO B 5", 8.5, weight="bold")
    s.txt(445, 1196, "OUT- not used", 9, color="#666", ha="right")
    # OUT+ -> WAGO C1
    s.line([(453, 1150), (515, 1150)], ORANGE)

    # ---------------------------------------------------------------- WAGO C (switched +12 V)
    s.txt(515, 1105, "WAGO C 221-414", 11.5, weight="bold")
    s.box(515, 1125, 600, 1325, fc="#e6e6e6", r=6, lw=2)
    cy = [1150, 1200, 1250, 1300]
    for i, y in enumerate(cy):
        s.rect(538, y - 16, 578, y + 16, "#ffa31a")
        s.txt(558, y, str(i + 1), 11, weight="bold", ha="center")
    s.dot(515, 1150)
    # C2 -> REM VEVOR 1
    s.line([(600, 1200), (840, 1200), (840, 562)], ORANGE, lw=2.6)
    s.dot(600, 1200)
    s.txt(852, 1000, "orange 0.75 mm²", 10, color="#c06a00")
    s.txt(852, 1020, "to REM VEVOR 1", 10, color="#c06a00")
    # C3 -> converter +
    s.line([(600, 1250), (780, 1250), (780, 1300), (792, 1300)], ORANGE, lw=3.2)
    s.dot(600, 1250)
    s.txt(612, 1272, "2x 0.75 mm²", 9.5, color="#c06a00")
    s.dot(600, 1300, "#bbb")
    s.txt(515, 1345, "port 4: spare (future sub amp,", 9.5, color="#777")
    s.txt(515, 1365, "with its own 10 A fuse)", 9.5, color="#777")

    # ---------------------------------------------------------------- converter + Pi
    s.box(792, 1262, 1030, 1400, ec="#333", fc="#eef6ee", lw=2.5, r=8)
    s.txt(911, 1300, "buck converter", 12.5, weight="bold", ha="center")
    s.txt(911, 1326, "12 V to 5 V, 3 A", 11, ha="center")
    s.txt(805, 1290, "+", 13, weight="bold", color="#c06a00")
    s.txt(1010, 1280, "-", 14, weight="bold", ha="center")
    s.rect(985, 1340, 1030, 1390, "#bbbbbb")
    s.txt(940, 1372, "USB-A", 9.5, ha="center")
    s.line([(1030, 1365), (1250, 1365), (1250, 1520), (1540, 1520), (1540, 1478)], GREY, lw=4)
    s.txt(1395, 1540, "USB-A to micro-USB, 0.5 m, into the PWR port", 10, ha="center")
    s.box(1290, 1270, 1610, 1478, ec="#333", fc="#f9e8ef", lw=2.5, r=8)
    s.txt(1450, 1305, "Raspberry Pi Zero 2 WH", 13, weight="bold", ha="center")
    s.txt(1450, 1335, "Bluetooth + DSP, read-only OS", 10.5, ha="center")
    for (x, lab, fc) in ((1360, "mini\nHDMI", "#ddd"), (1450, "USB", "#ddd"), (1540, "PWR", "#ffd27a")):
        s.rect(x - 20, 1446, x + 20, 1478, fc)
        s.txt(x, 1418, lab, 9.5, weight="bold", ha="center")
    s.txt(1450, 1590, "USB (middle port) = sound card, sheet 3", 10, color=BLUE, ha="center")
    s.txt(1450, 1612, "a read-only OS does not mind a hard power cut", 10, color="#555", ha="center")

    # ---------------------------------------------------------------- settings + warning (bottom left)
    s.box(30, 1270, 470, 1395, ec="#2e7d32", fc="#ecf6ec", lw=2.5, r=8)
    s.lines(46, 1295, [("off below 13.0 V, on above ~13.5 V", {"weight": "bold"}),
                       "double-click +: cut-off 13.0 V, double-click -: 0.5 V",
                       "(holding a button only calibrates the display)",
                       ("sound only while the engine runs", {"color": "#2e7d32", "weight": "bold"})],
            10.5, gap=25)
    s.box(30, 1410, 470, 1530, ec="#ad1457", fc="#fdecf1", lw=3, r=8)
    s.lines(46, 1438, [("the board draws 20 to 120 mA all the time", {"weight": "bold", "color": "#ad1457"}),
                       "(its display). Car parked for more than a week:",
                       "pull the 10 A fuse out of the add-a-fuse.",
                       "Everything else is off with the engine off."], 10.5, gap=26)
    s.box(30, 1545, 760, 1700, ec="#999", fc="white", lw=2, r=8, dashed=True)
    s.lines(46, 1570, [("why a voltage switch?", {"weight": "bold"}),
                       "The Bose amp had no ignition wire (it woke up on the MOST bus).",
                       "The XH-M609 sees the alternator voltage (13.8 to 14.4 V) and switches",
                       "the amps and the Pi on. Engine off, voltage drops, everything turns off.",
                       "A real ignition wire (terminal 15) from the front would also work."],
            10.5, gap=25)

    # ---------------------------------------------------------------- right column
    x0, x1 = 1680, 2190
    y = s.info(x0, 200, x1, "switched +12 V: XH-M609", [
        "Voltage switch board: display, + and - buttons,",
        "relay NO 10 A. Sits in the trunk.",
        ("IN+ from add-a-fuse 10 A (permanent +12 V)", {"color": RED}),
        "IN- to WAGO B port 5 (0.75 mm²), OUT- unused.",
        "Check: IN- and OUT- must be joined on the board.",
        ("OUT+ to WAGO C: REM of both amps + converter", {"color": "#c06a00"}),
        ("off below 13.0 V, on above ~13.5 V", {"color": "#2e7d32", "weight": "bold"}),
    ], ec=ORANGE, fc="#fff6ea", size=11, gap=22)
    y = s.info(x0, y + 18, x1, "ground: one point, pin 2", [
        "Pin 2 is the original Bose ground, same size as pin 1.",
        "WAGO B: GND of both amps (black 4 mm²),",
        "converter -, XH-M609 IN-.",
        "No extra wire to the body: one common point,",
        "no ground loop hum.",
    ], size=11, gap=22)
    y = s.info(x0, y + 18, x1, "never upsize the fuse on pin 1", [
        "The original Bose fuse (about 30 A) protects the",
        "car wire up to pin 1. If it blows, do NOT fit a bigger",
        "one: fire risk. Each VEVOR has its own 2x 25 A.",
    ], ec="#c62828", fc="#fdecec", size=11, gap=22)
    y = s.info(x0, y + 18, x1, "wiring order", [
        "0. Pull the Bose fuse (pin 1), ignition off.",
        "1. All grounds first: WAGO B, pin 2, XH-M609 IN-.",
        "2. Then +12 V: WAGO A, pin 1, add-a-fuse to IN+.",
        "3. XH-M609 OUT+ to WAGO C, REM, converter +.",
        "4. Bose fuse back, set 13.0 V and 0.5 V, start engine.",
    ], size=11, gap=22)
    # current table
    yt = y + 18
    s.box(x0, yt, x1, yt + 230, ec="#1f6fd1", fc="#f3f7ff")
    s.txt(x0 + 18, yt + 30, "current draw", 14, weight="bold")
    s.txt(x0 + 18, yt + 62, "load", 11, weight="bold")
    s.txt(x0 + 245, yt + 62, "from", 11, weight="bold")
    s.txt(x1 - 15, yt + 62, "current", 11, weight="bold", ha="right")
    s.line([(x0 + 10, yt + 76), (x1 - 10, yt + 76)], "#aaa", lw=1)
    rows = [("Raspberry Pi (via converter)", "XH-M609 OUT+", "~0.4 A", False),
            ("REM of both amps", "XH-M609 OUT+", "~0 A", False),
            ("total via add-a-fuse", "fuse 10 A", "~0.8 A", True),
            ("both VEVORs", "pin 1 (Bose fuse)", "with volume", False)]
    for i, (a, b, c, bb) in enumerate(rows):
        yy = yt + 98 + i * 28
        w = "bold" if bb else "normal"
        s.txt(x0 + 18, yy, a, 10.5, weight=w)
        s.txt(x0 + 245, yy, b, 10.5, weight=w)
        s.txt(x1 - 15, yy, c, 10.5, weight=w, ha="right")
    s.txt(x0 + 18, yt + 212, "Total includes the XH-M609 itself (20 to 120 mA).", 10, color="#555")
    y = yt + 230
    # WAGO list
    yw = y + 18
    rows = [("A  WAGO 221-413: permanent +12 V (pin 1)", RED, True),
            ("1   red 4 mm²             from pin 1 (input)", None, False),
            ("2   red 4 mm²             +12V VEVOR 1", None, False),
            ("3   red 4 mm²             +12V VEVOR 2", None, False),
            ("B  WAGO 221-415: ground (pin 2)", BLACK, True),
            ("1   black 4 mm²           from pin 2 (input)", None, False),
            ("2   black 4 mm²           GND VEVOR 1", None, False),
            ("3   black 4 mm²           GND VEVOR 2", None, False),
            ("4   black 2x 0.75 mm²   converter -", None, False),
            ("5   black 0.75 mm²       XH-M609 IN-", None, False),
            ("C  WAGO 221-414: switched +12 V", "#c06a00", True),
            ("1   orange 2x 0.75 mm²  from XH-M609 OUT+", None, False),
            ("2   orange 0.75 mm²      REM VEVOR 1 (jumper to 2)", None, False),
            ("3   orange 2x 0.75 mm²  converter +", None, False),
            ("4   spare                     future sub amp", "#888", False)]
    h = 60 + len(rows) * 21 + 10
    s.box(x0, yw, x1, yw + h, ec="#c9a227", fc="#fffcf2")
    s.txt(x0 + 18, yw + 30, "WAGO lever connectors", 14, weight="bold")
    for i, (t, col, bb) in enumerate(rows):
        s.txt(x0 + 18 + (0 if bb else 12), yw + 62 + i * 21, t, 10, color=col or "#222",
              weight="bold" if bb else "normal")
    print("sheet1 bottom", yw + h)
    s.save(out, "sheet1")
