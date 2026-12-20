"""Build the English wiring sheets and one combined PDF.

Run: python3 docs/diagrams/src/gen_en.py
"""
import os, sys
HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
OUT = os.path.dirname(HERE)
import sheet1_power, sheet2_speakers, sheet3_signal, sheet4_setup, sheet_xh_m609
from PIL import Image

NAMES = ["en_01_power.png", "en_02_speakers.png", "en_03_signal.png", "en_04_setup.png"]
only = sys.argv[1:]
for mod, name in zip((sheet1_power, sheet2_speakers, sheet3_signal, sheet4_setup), NAMES):
    if not only or name[3:5] in only:
        mod.draw(os.path.join(OUT, name))
if not only or "xh" in only:
    sheet_xh_m609.draw(os.path.join(OUT, "en_xh_m609.png"))
pages = [Image.open(os.path.join(OUT, n)).convert("RGB") for n in NAMES if os.path.exists(os.path.join(OUT, n))]
if len(pages) == 4:
    pages[0].save(os.path.join(OUT, "en_wiring_diagrams.pdf"), save_all=True, append_images=pages[1:], resolution=110)
    print("ok pdf")
