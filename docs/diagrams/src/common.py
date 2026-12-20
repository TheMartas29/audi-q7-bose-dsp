"""Shared drawing helpers for the English wiring sheets.

Coordinates are pixels of the final PNG, y grows downwards.
"""
import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib.patches import FancyBboxPatch, Rectangle, Circle, Polygon

DPI = 110
FONT = "DejaVu Sans"

RED = "#d62728"        # permanent +12 V
BLACK = "#111111"      # ground
ORANGE = "#ff8c00"     # switched +12 V
BLUE = "#1f6fd1"       # signal
GREEN = "#2ca02c"      # speakers
GREY = "#777777"       # 5 V USB / unused
PURPLE = "#7b2cbf"     # knob position (sheet 4)

V1 = {"p": "#1e8c2e", "m": "#9fd8a6", "bg": "#eaf6ec", "name": "VEVOR 1"}
V2 = {"p": "#1f5fd1", "m": "#9cbcf0", "bg": "#e9f0fc", "name": "VEVOR 2"}
XH = {"p": "#8a2bb5", "m": "#d3a6ea", "bg": "#f4eafa", "name": "XH-M311"}
MIC = {"p": "#999999", "m": "#cccccc", "bg": "#f2f2f2", "name": "car mic"}


class Sheet:
    def __init__(self, w, h):
        self.W, self.H = w, h
        self.fig = plt.figure(figsize=(w / DPI, h / DPI), dpi=DPI)
        self.ax = self.fig.add_axes([0, 0, 1, 1])
        self.ax.set_xlim(0, w)
        self.ax.set_ylim(h, 0)
        self.ax.axis("off")

    # ------------------------------------------------------------ text
    def txt(self, x, y, s, size=11, **kw):
        kw.setdefault("va", "center")
        kw.setdefault("zorder", 6)
        kw.setdefault("family", FONT)
        return self.ax.text(x, y, s, fontsize=size, **kw)

    def lines(self, x, y, rows, size=11, gap=None, **kw):
        """rows: list of str or (str, dict-of-kwargs)."""
        gap = gap or size * 1.95
        for i, r in enumerate(rows):
            if isinstance(r, tuple):
                s, extra = r
            else:
                s, extra = r, {}
            k = dict(kw)
            k.update(extra)
            if s:
                self.txt(x, y + i * gap, s, size, **k)
        return y + len(rows) * gap

    def title(self, n, s, sub):
        self.txt(40, 50, f"sheet {n}/4: {s}", 22, weight="bold")
        self.txt(40, 98, sub, 12, color="#444")

    def legend(self, y, items, x=40, step=None):
        for i, (col, lab, dashed) in enumerate(items):
            xx = x + (step[i] if isinstance(step, list) else i * (step or 360))
            self.line([(xx, y), (xx + 60, y)], col, lw=4, dashed=dashed)
            self.txt(xx + 72, y, lab, 12)

    # ------------------------------------------------------------ shapes
    def line(self, pts, color, lw=3.4, dashed=False, z=2):
        xs, ys = zip(*pts)
        self.ax.plot(xs, ys, color=color, lw=lw, ls=(0, (6, 4)) if dashed else "-",
                     solid_capstyle="butt", solid_joinstyle="miter", zorder=z)

    def dot(self, x, y, color="#222", r=7, z=5):
        self.ax.add_patch(Circle((x, y), r, fc=color, ec="#222", lw=1, zorder=z))

    def arrow(self, x, y, direction, color, s=12):
        d = {"down": [(x - s, y - s), (x + s, y - s), (x, y + 2)],
             "up": [(x - s, y + s), (x + s, y + s), (x, y - 2)],
             "right": [(x - s, y - s), (x - s, y + s), (x + 2, y)],
             "left": [(x + s, y - s), (x + s, y + s), (x - 2, y)]}[direction]
        self.ax.add_patch(Polygon(d, closed=True, fc=color, ec="none", zorder=4))

    def box(self, x0, y0, x1, y1, ec="#333", fc="#f7f7f7", lw=2.5, r=14, dashed=False, z=1):
        self.ax.add_patch(FancyBboxPatch((x0, y0), x1 - x0, y1 - y0,
                                         boxstyle=f"round,pad=0,rounding_size={r}",
                                         fc=fc, ec=ec, lw=lw, ls=(0, (6, 4)) if dashed else "-", zorder=z))

    def rect(self, x0, y0, x1, y1, fc, ec="#333", lw=1.2, z=3, **kw):
        self.ax.add_patch(Rectangle((x0, y0), x1 - x0, y1 - y0, fc=fc, ec=ec, lw=lw, zorder=z, **kw))

    def info(self, x0, y0, x1, head, rows, ec="#333", fc="#fafafa", size=11.5, gap=None, head_size=14):
        gap = gap or size * 1.95
        h = 62 + len(rows) * gap + 14
        self.box(x0, y0, x1, y0 + h, ec=ec, fc=fc)
        self.txt(x0 + 18, y0 + 30, head, head_size, weight="bold")
        self.lines(x0 + 18, y0 + 66, rows, size, gap=gap)
        return y0 + h

    def label(self, x, y, s, color, rot=0, size=9.5):
        self.ax.text(x, y, s, rotation=rot, fontsize=size, color=color, weight="bold", family=FONT,
                     ha="center", va="center", zorder=7,
                     bbox=dict(boxstyle="round,pad=0.25", fc="white", ec=color, lw=1))

    # ------------------------------------------------------------ checks
    def check(self, name):
        """Report text that leaves the page or overlaps other text."""
        r = self.fig.canvas.get_renderer()
        boxes = []
        for t in self.ax.texts:
            if not t.get_text().strip():
                continue
            bb = t.get_window_extent(r)
            x0, x1 = bb.x0, bb.x1
            y0, y1 = self.H - bb.y1, self.H - bb.y0
            boxes.append((t.get_text().replace("\n", " | ")[:50], x0, y0, x1, y1))
            if x0 < 5 or x1 > self.W - 5 or y0 < 5 or y1 > self.H - 5:
                print(f"[{name}] off page: {boxes[-1]}")
        n = 0
        for i in range(len(boxes)):
            for j in range(i + 1, len(boxes)):
                a, b = boxes[i], boxes[j]
                ox = min(a[3], b[3]) - max(a[1], b[1])
                oy = min(a[4], b[4]) - max(a[2], b[2])
                if ox > 2 and oy > 2:
                    n += 1
                    print(f"[{name}] overlap: '{a[0]}' x '{b[0]}' ({ox:.0f}x{oy:.0f})")
        return n

    def save(self, path, name):
        self.check(name)
        self.fig.savefig(path, dpi=DPI, facecolor="white")
        plt.close(self.fig)
        print("ok", path)
