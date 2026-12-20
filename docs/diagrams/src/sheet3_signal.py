"""Sheet 3/4: signal path, phone to Pi to 7.1 USB sound card to the amp inputs."""
from matplotlib.patches import Circle
from common import Sheet, RED, BLACK, ORANGE, BLUE, GREEN, GREY, V1, V2

PANEL = ["HPF\n(CH1/CH2)", "INPUT\nMODE", "GAIN\nCH1/CH2", "OUTPUT\nL/R", "INPUT\nCH1/CH2", "INPUT\nCH3/CH4",
         "GAIN\nCH3/CH4", "BASS\nBOOST", "LPF", "X-OVER", "HPF\n(CH3/CH4)", "PWR/\nPRT"]
PX0, PX1 = 300, 2180
COLW = (PX1 - PX0) / len(PANEL)


def colx(i):
    return PX0 + (i + 0.5) * COLW


def panel(s, y0, a, title, notes):
    y1 = y0 + 250
    s.txt(PX0, y0 - 28, title, 13.5, weight="bold", color=a["p"])
    s.box(PX0, y0, PX1, y1, ec=a["p"], fc="#2a2a2a", lw=4, r=10)
    for i, lab in enumerate(PANEL):
        x = colx(i)
        if i:
            s.line([(PX0 + i * COLW, y0 + 15), (PX0 + i * COLW, y1 - 15)], "#444", lw=1, z=2)
        s.txt(x, y0 + 40, lab, 9, color="white", weight="bold", ha="center")
        yc = y0 + 125
        if i in (0, 2, 6, 8, 10):
            s.ax.add_patch(Circle((x, yc), 26, fc="#666", ec="#bbb", lw=1.5, zorder=4))
            s.line([(x, yc), (x - 14, yc - 18)], "white", lw=2.5, z=5)
        elif i == 1:
            s.rect(x - 44, yc - 18, x + 44, yc + 18, "#444", ec="#bbb", z=4)
            s.rect(x, yc - 16, x + 42, yc + 16, "#ffd400", ec="none", z=5)
            s.txt(x - 22, yc, "CH2", 8, color="#bbb", ha="center")
            s.txt(x + 21, yc, "CH4", 8, weight="bold", ha="center")
        elif i in (3, 4, 5):
            used = i != 3
            for dx, fc in ((-28, "white"), (28, "#d32f2f")):
                s.ax.add_patch(Circle((x + dx, yc), 21, fc=fc if used else "#888", ec="#ccc", lw=2, zorder=4))
                s.ax.add_patch(Circle((x + dx, yc), 8, fc="#333", ec="none", zorder=5))
        elif i in (7, 9):
            s.rect(x - 11, yc - 30, x + 11, yc + 30, "#555", ec="#bbb", z=4)
            s.rect(x - 9, yc - 6, x + 9, yc + 6, "#eee", ec="none", z=5)
        else:
            s.ax.add_patch(Circle((x - 18, yc), 10, fc="#2ecc40", ec="none", zorder=4))
            s.ax.add_patch(Circle((x + 18, yc), 10, fc="#e53935", ec="none", zorder=4))
        s.txt(x, y0 + 205, notes[i], 9, color="#ffd400" if notes[i] in ("CH4",) else "#cfcfcf", ha="center")
    return y1


def draw(out):
    s = Sheet(2222, 2330)
    s.title(3, "signal: phone to Raspberry Pi to USB sound card to amps",
            "Bluetooth audio goes into the Pi, the Pi does the DSP and sends 8 channels to a 7.1 USB sound card, "
            "each stereo jack feeds one amp input pair.")
    s.legend(150, [(BLUE, "signal (audio, USB, Bluetooth)", False), (GREY, "5 V power (sheet 1)", False),
                   (GREEN, "speakers (sheet 2)", False)], step=[0, 480, 860])

    # ---------------------------------------------------------------- phone, Pi, OTG
    s.box(40, 240, 230, 460, fc="#ececf0", ec="#333", lw=2, r=22)
    s.txt(135, 300, "phone", 14, weight="bold", ha="center")
    s.txt(135, 345, "music (A2DP)", 10.5, ha="center")
    s.txt(135, 370, "+ calls (HFP)", 10.5, ha="center")
    s.txt(135, 410, "+ app (BLE)", 10.5, ha="center", color="#555")
    s.line([(230, 330), (340, 330)], BLUE, lw=3, dashed=True)
    s.txt(285, 310, "Bluetooth", 10, color=BLUE, weight="bold", ha="center")

    s.box(340, 240, 780, 430, fc="#2e8b57", ec="#1b5e20", lw=2, r=12)
    s.txt(560, 280, "Raspberry Pi Zero 2 WH", 14, weight="bold", color="white", ha="center")
    s.txt(560, 316, "Bluetooth receiver + DSP (PipeWire)", 10.5, color="white", ha="center")
    s.txt(560, 342, "EQ, crossover, delay, gain per speaker", 10.5, color="white", ha="center")
    for x, lab, col in ((420, "mini HDMI\n(unused)", "#555"), (560, "USB\n(middle)", BLUE), (700, "PWR\n(outer)", ORANGE)):
        s.rect(x - 22, 410, x + 22, 440, "#bbbbbb", z=4)
        s.txt(x, 470, lab, 9.5, ha="center", color=col, weight="bold")
    s.line([(700, 495), (700, 540), (830, 540)], GREY, lw=3)
    s.txt(840, 540, "5 V from the buck converter, sheet 1", 10, color="#555")
    s.line([(560, 495), (560, 560)], BLUE, lw=3)
    s.arrow(560, 562, "down", BLUE, s=9)
    s.box(430, 570, 690, 620, fc="#eef3fb", ec=BLUE, lw=2, r=8)
    s.txt(560, 595, "micro-USB OTG adapter", 10.5, weight="bold", ha="center")
    s.line([(560, 620), (560, 670)], BLUE, lw=3)
    s.arrow(560, 672, "down", BLUE, s=9)

    # ---------------------------------------------------------------- sound card
    s.box(340, 680, 1300, 880, fc="#eef3fb", ec=BLUE, lw=2.5, r=10)
    s.txt(370, 715, "AXAGON ADA-71 (7.1 USB sound card, C-Media CM106)", 13, weight="bold")
    s.txt(370, 748, "8 output channels, 4 stereo 3.5 mm jacks + mic input", 10.5, color="#333")
    s.txt(370, 774, "shows up in Linux as \"ICUSBAUDIO7D\"", 10, color="#555")
    jacks = {"FL / FR": 560, "SL / SR": 760, "RL / RR": 960, "FC / LFE": round(colx(5))}
    for lab, x in jacks.items():
        s.ax.add_patch(Circle((x, 840), 17, fc="#cccccc", ec="#222", lw=1.5, zorder=4))
        s.ax.add_patch(Circle((x, 840), 6, fc="#222", ec="none", zorder=5))
        s.txt(x + 28, 840, lab, 10, weight="bold", color=BLUE)
    s.ax.add_patch(Circle((1260, 760), 15, fc="#f48fb1", ec="#222", lw=1.5, zorder=4))
    s.txt(1240, 795, "mic in", 9.5, ha="center")
    s.line([(1275, 760), (1380, 760)], GREY, lw=2.5, dashed=True)
    s.txt(1390, 750, "mic for calls: planned, not fitted", 10, weight="bold")
    s.txt(1390, 772, "(echo cancelling on the Pi is ready)", 10, color="#555")

    # ---------------------------------------------------------------- cables to amps
    s.txt(1390, 830, "4x cable 3.5 mm jack to 2x RCA (white L, red R)", 11, color=BLUE, weight="bold")
    V1Y, V2Y = 1010, 1460

    def ysplit(x, ytop):
        # stereo cable splits into L and R plugs just above the panel inputs
        s.line([(x, ytop - 50), (x, ytop - 34), (x - 28, ytop - 16), (x - 28, ytop)], BLUE, lw=2.6)
        s.line([(x, ytop - 34), (x + 28, ytop - 16), (x + 28, ytop)], BLUE, lw=2.6)
        s.rect(x - 36, ytop - 6, x - 20, ytop + 4, "white", ec="#333", z=4)
        s.rect(x + 20, ytop - 6, x + 36, ytop + 4, "#d32f2f", ec="#333", z=4)

    # VEVOR 1: RL/RR -> IN CH1/CH2, FC/LFE -> IN CH3/CH4
    s.line([(960, 857), (960, 925), (colx(4), 925), (colx(4), V1Y - 50)], BLUE, lw=3)
    s.line([(colx(5), 857), (colx(5), V1Y - 50)], BLUE, lw=3)
    ysplit(colx(4), V1Y); ysplit(colx(5), V1Y)
    s.label(colx(4) - 85, 965, "RL / RR", BLUE)
    s.label(colx(5) + 90, 965, "FC / LFE", BLUE)
    # VEVOR 2: FL/FR -> IN CH1/CH2, SL/SR -> IN CH3/CH4 (around the left side)
    s.line([(560, 857), (560, 890), (220, 890), (220, 1390), (colx(4), 1390), (colx(4), V2Y - 50)], BLUE, lw=3)
    s.line([(760, 857), (760, 905), (250, 905), (250, 1360), (colx(5), 1360), (colx(5), V2Y - 50)], BLUE, lw=3)
    ysplit(colx(4), V2Y); ysplit(colx(5), V2Y)
    s.label(220, 1150, "FL / FR", BLUE, rot=90)
    s.label(250, 1250, "SL / SR", BLUE, rot=90)

    panel(s, V1Y, V1, "VEVOR 1  (dash + front doors)",
          ["~150 Hz", "CH4", "start MIN", "unused", "RL / RR", "FC / LFE", "start MIN", "0 dB", "not used",
           "FULL", "not used", "check"])
    panel(s, V2Y, V2, "VEVOR 2  (rear doors + D-pillars)",
          ["~60 Hz", "CH4", "start MIN", "unused", "FL / FR", "SL / SR", "start MIN", "0 dB", "not used",
           "HPF", "~150 Hz", "check"])
    s.txt(PX0, V1Y + 280, "speaker outputs of each amp go to the T32c plug, sheet 2. INPUT MODE on CH4 = each input pair "
                          "drives its own two channels.", 10, color=GREEN)

    # ---------------------------------------------------------------- info boxes
    y0 = 1790
    s.box(40, y0, 760, y0 + 500, fc="#fffdf3", ec="#c9a227", lw=2.5, r=10)
    s.txt(58, y0 + 30, "channel map (as built)", 14, weight="bold")
    hdr = [("card ch.", 58), ("amp input", 190), ("speaker", 470)]
    for t, x in hdr:
        s.txt(x, y0 + 70, t, 11, weight="bold")
    s.line([(50, y0 + 86), (750, y0 + 86)], "#aaa", lw=1)
    rows = [("RL", V1, "VEVOR 1 IN CH1", "dash L"), ("RR", V1, "VEVOR 1 IN CH2", "dash R"),
            ("FC", V1, "VEVOR 1 IN CH3", "front door L"), ("LFE", V1, "VEVOR 1 IN CH4", "front door R"),
            ("FL", V2, "VEVOR 2 IN CH1", "rear door L"), ("FR", V2, "VEVOR 2 IN CH2", "rear door R"),
            ("SL", V2, "VEVOR 2 IN CH3", "D-pillar L"), ("SR", V2, "VEVOR 2 IN CH4", "D-pillar R")]
    for i, (c, a, inp, spk) in enumerate(rows):
        yy = y0 + 110 + i * 30
        s.txt(58, yy, c, 11, weight="bold", color=a["p"])
        s.txt(190, yy, inp, 11, color=a["p"])
        s.txt(470, yy, spk, 11)
    s.lines(58, y0 + 370, ["The card's jack labels do not always match the Linux",
                           "channel names. Plug in, then play a test tone on each",
                           "channel and write down which speaker plays.",
                           "The map lives on the Pi, so no re-plugging is needed."], 10.5, gap=24, color="#444")

    s.info(790, y0, 1460, "Bluetooth and calls", [
        "The phone pairs with the Pi like with any",
        "car stereo: music over A2DP, calls over HFP.",
        "",
        "No microphone is fitted yet (planned: the",
        "roof mic, pins 10/9/23). The Pi has echo",
        "cancelling for calls ready.",
        "",
        "The Pi starts in ~15 to 20 s after the amps",
        "switch on. Its OS is read-only, so a hard",
        "power cut with the engine is fine.",
    ], fc="#fffdf3", ec="#c9a227", size=11, gap=24)
    s.info(1490, y0, 2190, "signal parts", [
        "1x Raspberry Pi Zero 2 WH",
        "1x micro-USB OTG adapter",
        "1x AXAGON ADA-71 (or any CM106 7.1 card)",
        "4x cable 3.5 mm jack to 2x RCA",
        "1x microSD card (read-only Raspberry Pi OS)",
        "",
        ("Keep signal cables away from the", {"weight": "bold"}),
        ("power wires: less noise.", {"weight": "bold"}),
        "A phone app talks to the Pi over BLE",
        "(EQ, presets, levels, delays, channel map).",
    ], fc="#fffdf3", ec="#c9a227", size=11, gap=24)
    s.save(out, "sheet3")
