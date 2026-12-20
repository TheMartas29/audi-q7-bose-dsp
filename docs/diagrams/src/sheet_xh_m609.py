"""XH-M609 voltage switch, front view. Our own drawing, there is no free photo of the board.

Illustration only, not to scale. Terminal positions as on our board (sheet 1).
"""
from matplotlib.patches import Circle
from common import Sheet, RED, BLACK, ORANGE, GREY

PCB = "#19613f"


def draw(path):
    s = Sheet(1600, 1000)
    s.txt(40, 50, "XH-M609 voltage switch", 22, weight="bold")
    s.txt(40, 96, "front view, our own drawing, not to scale. Check the labels printed on your board.", 12, color="#444")

    # board
    bx0, by0, bx1, by1 = 470, 220, 1130, 780
    s.box(bx0, by0, bx1, by1, fc=PCB, ec="#111", lw=3, r=14)
    for hx, hy in ((bx0 + 28, by0 + 28), (bx1 - 28, by0 + 28), (bx0 + 28, by1 - 28), (bx1 - 28, by1 - 28)):
        s.ax.add_patch(Circle((hx, hy), 11, fc="white", ec="#0d3b25", lw=2, zorder=3))
    s.txt(640, by0 + 40, "XH-M609", 15, weight="bold", color="white")

    # 4-digit display
    s.rect(640, 300, 960, 420, "#111", ec="#000", lw=2, z=4)
    s.txt(800, 362, " 13.0", 56, weight="bold", color="#ff4136", ha="center", family="DejaVu Sans Mono", zorder=7)

    # buttons
    for bx, bt in ((720, "+"), (880, "-")):
        s.rect(bx - 38, 470, bx + 38, 546, "#2b2b2b", ec="#111", lw=2, z=4)
        s.ax.add_patch(Circle((bx, 508), 24, fc="#e8e8e8", ec="#111", lw=2, zorder=5))
        s.txt(bx, 508, bt, 22, weight="bold", ha="center")

    # relay
    s.rect(705, 600, 895, 740, "#1f6fd1", ec="#0b3d7a", lw=2, z=4)
    s.txt(800, 650, "relay", 14, weight="bold", color="white", ha="center")
    s.txt(800, 684, "10 A", 12, color="white", ha="center")
    s.txt(800, 712, "NO contact", 11, color="#dce9fb", ha="center")

    # screw terminals
    for (x, y, lab, side) in ((bx0, 330, "IN+", "l"), (bx0, 450, "IN-", "l"),
                              (bx1, 330, "OUT-", "r"), (bx1, 450, "OUT+", "r")):
        x0 = x - 6 if side == "l" else x - 64
        s.rect(x0, y - 34, x0 + 70, y + 34, "#4a9be6", ec="#111", lw=2, z=5)
        s.ax.add_patch(Circle((x0 + 35, y), 17, fc="#cfd8dc", ec="#111", lw=1.5, zorder=6))
        s.line([(x0 + 24, y - 11), (x0 + 46, y + 11)], "#555", lw=2.5, z=7)
        s.txt(x0 + 35 + (62 if side == "l" else -62), y, lab, 13, weight="bold", color="white",
              ha="left" if side == "l" else "right")

    # wires and callouts, left side
    s.line([(120, 330), (bx0 - 6, 330)], RED, lw=5)
    s.lines(40, 268, [("IN+", {"weight": "bold", "color": RED}), "+12 V, always on (add-a-fuse 10 A)"], 12, gap=26)
    s.line([(120, 450), (bx0 - 6, 450)], BLACK, lw=4)
    s.lines(40, 494, [("IN-", {"weight": "bold"}), "ground"], 12, gap=26)

    # right side
    s.line([(bx1 + 6, 450), (1480, 450)], ORANGE, lw=5)
    s.lines(1190, 494, [("OUT+", {"weight": "bold", "color": ORANGE}), "switched +12 V to the amps' REM",
                        "and the 5 V converter for the Pi"], 12, gap=26)
    s.line([(bx1 + 6, 330), (1300, 330)], GREY, lw=3, dashed=True)
    s.lines(1190, 268, [("OUT-", {"weight": "bold", "color": GREY}), "not used"], 12, gap=26)

    # callouts for display, buttons, relay
    s.line([(800, 300), (800, 172)], "#444", lw=1.5)
    s.txt(812, 160, "display: the voltage the board measures", 11.5, color="#333")
    s.line([(640, 508), (560, 508), (560, 838)], "#444", lw=1.5)
    s.lines(40, 860, [("+ and - buttons", {"weight": "bold"}),
                      "double-click: set the thresholds",
                      "short press: change the value",
                      "hold: calibrates the display, not the threshold"], 12, gap=28)
    s.line([(895, 670), (980, 670), (980, 838)], "#444", lw=1.5)
    s.lines(860, 860, [("relay", {"weight": "bold"}),
                       "closes above the switch-on voltage (cut-off + hysteresis),",
                       "opens below the cut-off. Mine: 13.0 V cut-off, 0.5 V hysteresis."], 12, gap=28)
    s.save(path, "xh_m609")
