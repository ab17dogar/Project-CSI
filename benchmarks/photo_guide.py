#!/usr/bin/env python3
"""The photo guide for a room of your own: two pages and a marker sheet to print.

    python3 benchmarks/photo_guide.py                # docs/photo-guide.pdf and benchmarks/marker_sheet.json

Needs OpenCV (the pictures of the markers) and Chrome or Chromium (the PDF).
The marker sheet is drawn in millimetres. marker_sheet.json holds its layout for
the program that finds the sheet in the photos: centres of the markers and of
the crosses for the real objects, in mm from its lower left corner."""
import json
import math
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import cv2

# A4 landscape, millimetres from the lower left corner: centres of the markers (id: x, y) and of the crosses.
SIZE, MARKERS = 40.0, {0: (32, 178), 1: (265, 178), 2: (32, 32), 3: (265, 32), 4: (148.5, 32)}
CROSSES = {"A": (85, 88), "B": (148.5, 160), "C": (212, 88)}
ROOF = {"center": (148.5, 128.25), "side": 148.5}  # half a sheet of A4, folded in the middle, stands at 45 degrees if its lower edges are on this square
INK, SOFT, LINE = "#1d2327", "#59636b", "#c9d0d5"
ROUND = {1: "#1f6fb5", 2: "#c2571a", 3: "#2f7d4f", 4: "#7b4aa3", 5: "#9a2f4f"}


def marker(i, x, y, size):
    """One marker as squares; y from the top."""
    bits = cv2.aruco.generateImageMarker(cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50), i, 6) < 128
    s, out = size / 6, []
    for r in range(6):
        c = 0
        while c < 6:  # runs of black squares, so that no gaps show between them
            n = c
            while n < 6 and bits[r, n]:
                n += 1
            if n > c:
                out.append(f'<rect x="{x - size / 2 + c * s:.3f}" y="{y - size / 2 + r * s:.3f}" width="{(n - c) * s:.3f}" height="{s + (0.02 if r < 5 else 0):.3f}"/>')
            c = max(n, c + 1)
    return f'<g fill="#000">{"".join(out)}</g>'


def marker_sheet():
    o = ['<svg class="sheet" viewBox="0 0 297 210" width="297mm" height="210mm">']
    o += [marker(i, x, 210 - y, SIZE) for i, (x, y) in MARKERS.items()]
    for name, (x, y) in CROSSES.items():
        y = 210 - y
        o.append(f'<path d="M{x - 9} {y}H{x + 9}M{x} {y - 9}V{y + 9}" stroke="#000" stroke-width="0.35" fill="none"/>'
                 f'<text x="{x + 12}" y="{y - 6}" font-size="8" font-weight="700">{name}</text>')
    o.append('<path d="M98.5 199.5v5M98.5 202h100M198.5 199.5v5" stroke="#000" stroke-width="0.35" fill="none"/>')
    o += [f'<path d="M{98.5 + 10 * k} 200.8v2.4" stroke="#000" stroke-width="0.25"/>' for k in range(1, 10)]
    (rx, ry), h = ROOF["center"], ROOF["side"] / 2
    o.append('<path d="' + "".join(f"M{rx + i * h:.2f} {210 - ry - j * (h - 7):.2f}v{-7 * j}h{-7 * i}" for i in (-1, 1) for j in (-1, 1)) + '" stroke="#000" stroke-width="0.35" fill="none"/>'
             f'<text x="{rx - h + 2}" y="{210 - ry - h + 6}" font-size="3.4" fill="#444">folded paper</text>')
    o.append('<text x="201" y="203.2" font-size="3.6">must measure 100 mm</text>'
             '<text x="90" y="176" font-size="3.6" text-anchor="middle">Print at 100% (no &#8220;fit to page&#8221;),</text>'
             '<text x="90" y="181.5" font-size="3.6" text-anchor="middle">lay it flat on the table and</text><text x="90" y="187" font-size="3.6" text-anchor="middle">tape down the corners.</text>')
    notes = {"A": "white ball", "B": "box", "C": "silver ball"}
    for name, (x, y) in CROSSES.items():
        o.append(f'<text x="{x + 12}" y="{210 - y - 1.6}" font-size="3.4" fill="#444">{notes[name]}</text>')
    return "".join(o) + "</svg>"


def eye(x, y, to, n, r=2.55, arrow=5.5):
    """Where to stand: a dot with the number of the round, and the direction of view."""
    a = math.atan2(to[1] - y, to[0] - x)
    c, s = math.cos(a), math.sin(a)
    x1, y1, x2, y2 = x + c * r, y + s * r, x + c * (r + arrow), y + s * (r + arrow)
    head = "".join(f'L{x2 - 1.7 * math.cos(a + k):.2f} {y2 - 1.7 * math.sin(a + k):.2f}' + (f'M{x2:.2f} {y2:.2f}' if k < 0 else "") for k in (-0.5, 0.5))
    return (f'<path d="M{x1:.2f} {y1:.2f}L{x2:.2f} {y2:.2f}{head}" stroke="{ROUND[n]}" stroke-width="0.55" fill="none"/>'
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{r}" fill="{ROUND[n]}"/><text x="{x:.2f}" y="{y + 1.15:.2f}" class="n">{n}</text>')


def lamp(x, y):
    return (f'<circle cx="{x}" cy="{y}" r="4.2" fill="#fbe3a2" stroke="#b98a1e" stroke-width="0.5"/>'
            f'<text x="{x}" y="{y + 1}" class="l">lamp</text>')


def plan():
    """The room from above with the four rounds."""
    w, h = 118, 92
    t, o = (w / 2, h / 2), [f'<svg viewBox="-3 -3 {w + 6} {h + 6}" class="plan">',
                            f'<rect x="0" y="0" width="{w}" height="{h}" fill="#fff" stroke="{INK}" stroke-width="1.3"/>',
                            f'<rect x="{w / 2 - 15}" y="{h / 2 - 9}" width="30" height="18" rx="1" fill="#efe3d3" stroke="#a8875c" stroke-width="0.5"/>',
                            f'<rect x="{w / 2 - 12}" y="{h / 2 - 5.2}" width="14.8" height="10.4" fill="#fff" stroke="#666" stroke-width="0.35"/>',
                            f'<text x="{w / 2 - 4.6}" y="{h / 2 + 1}" class="l">markers</text>', f'<text x="{w / 2 + 8.8}" y="{h / 2 + 1}" class="l">free</text>']
    lamps = [(13, 14), (w - 14, h - 15)]
    o += [lamp(*p) for p in lamps]
    for k in range(12):  # the table
        a = 2 * math.pi * k / 12 + 0.26
        o.append(eye(t[0] + 29 * math.cos(a), t[1] + 22.5 * math.sin(a), t, 1))
    # The room: back to the wall, three directions each.
    for x, y, d in ((32, 5, (0, 1)), (59, 5, (0, 1)), (86, 5, (0, 1)), (32, h - 5, (0, -1)), (59, h - 5, (0, -1)), (86, h - 5, (0, -1)), (5, 46, (1, 0)), (w - 5, 46, (-1, 0)),
                    (5, 78, (1, -0.7)), (w - 5, 14, (-1, 0.7))):
        for turn in (-0.62, 0.62, 0):
            c, s = math.cos(turn), math.sin(turn)
            o.append(eye(x, y, (x + d[0] * c - d[1] * s, y + d[0] * s + d[1] * c), 2, arrow=4.4))
    for (x, y), angles in zip(lamps, ((0.2, 1.35), (3.35, 4.5))):
        o += [eye(x + 11.5 * math.cos(a), y + 11.5 * math.sin(a), (x, y), 3, arrow=2.8) for a in angles]
    return "".join(o) + "</svg>"


def exposure(k):
    """What the wall and the lamp look like in photo A, B and C."""
    wall, low, table = [("#e9dcc6", "#b9aa94", "#a07d55"), ("#4f4a42", "#2c2925", "#30261b"), ("#171512", "#0c0b0a", "#0e0b08")][k]
    shade = ["#ffffff", "#ffffff", "url(#shade)"][k]
    return (f'<svg viewBox="0 0 48 32" class="expo"><defs><radialGradient id="wall{k}" cx="0.63" cy="0.4" r="0.75"><stop offset="0" stop-color="{wall}"/><stop offset="1" stop-color="{low}"/></radialGradient>'
            '<radialGradient id="shade" cx="0.5" cy="0.52" r="0.55"><stop offset="0" stop-color="#fff1c9"/><stop offset="0.6" stop-color="#e2ad5c"/><stop offset="1" stop-color="#9a6426"/></radialGradient></defs>'
            f'<rect width="48" height="32" fill="url(#wall{k})"/><rect y="25" width="48" height="7" fill="{table}"/>'
            f'<rect x="5" y="5" width="9" height="12" fill="{["#7f93a8", "#262b31", "#0e0f11"][k]}"/><path d="M6.5 8h6M6.5 10h6M6.5 12h4" stroke="{["#dfe6ec", "#59636b", "#1a1c1f"][k]}" stroke-width="0.7"/>'
            f'<path d="M30.4 17v8.4" stroke="{["#5b4a36", "#1d1812", "#080706"][k]}" stroke-width="1"/><circle cx="30.4" cy="12.6" r="5.6" fill="{shade}"/></svg>')


STYLE = f"""
@page {{ size: A4 portrait; margin: 0 }}
@page wide {{ size: A4 landscape; margin: 0 }}
* {{ box-sizing: border-box }}
html {{ -webkit-print-color-adjust: exact; print-color-adjust: exact }}
body {{ margin: 0; font: 400 9.4pt/1.42 Inter, "DejaVu Sans", sans-serif; color: {INK} }}
.page {{ width: 210mm; height: 297mm; padding: 15mm 17mm 12mm; page-break-after: always; position: relative; overflow: hidden }}
.wide {{ page: wide; width: 297mm; height: 210mm; overflow: hidden }}
.sheet {{ display: block; font-family: Inter, sans-serif }}
h1 {{ font: 700 20pt/1.15 "Inter Display", Inter, sans-serif; letter-spacing: -0.01em; margin: 0 0 2mm }}
h2 {{ font: 650 12pt/1.25 "Inter Display", Inter, sans-serif; margin: 5.2mm 0 1.6mm }}
p {{ margin: 0 0 1.8mm }}
.lead {{ color: {SOFT}; font-size: 10pt; max-width: 150mm }}
ul {{ margin: 0; padding: 0; list-style: none }}
li {{ margin: 0 0 1.25mm; padding-left: 5.4mm; position: relative }}
li::before {{ content: ""; position: absolute; left: 0.6mm; top: 0.62em; width: 1.3mm; height: 1.3mm; border-radius: 50%; background: {SOFT} }}
.check li::before {{ left: 0; top: 0.22em; width: 3mm; height: 3mm; border-radius: 0.6mm; border: 0.3mm solid {INK}; background: none }}
b {{ font-weight: 650 }}
.expos {{ display: grid; grid-template-columns: repeat(3, 1fr); gap: 5mm; margin: 2.4mm 0 2.6mm }}
.expo {{ width: 100%; display: block; border-radius: 1mm }}
.expos p {{ margin: 1.4mm 0 0; font-size: 8.8pt; line-height: 1.36 }}
.two {{ display: grid; grid-template-columns: 1fr 1fr; gap: 0 9mm }}
.route {{ display: grid; grid-template-columns: 82mm 1fr; gap: 0 7mm; align-items: start }}
.plan {{ width: 100%; display: block }}
.n {{ font: 700 3.1px Inter, sans-serif; fill: #fff; text-anchor: middle }}
.l {{ font: 500 2.6px Inter, sans-serif; fill: {INK}; text-anchor: middle }}
.round {{ padding-left: 7.4mm; position: relative; margin: 0 0 2.2mm }}
.round i {{ position: absolute; left: 0; top: 0.35mm; width: 5mm; height: 5mm; border-radius: 50%; color: #fff; font: 700 8pt/5mm Inter, sans-serif; text-align: center }}
.note {{ border: 0.25mm solid {LINE}; border-radius: 1.2mm; padding: 2.4mm 3.4mm; margin-top: 2.6mm; font-size: 8.9pt }}
.note p:last-child {{ margin: 0 }}
.foot {{ position: absolute; bottom: 8mm; left: 17mm; right: 17mm; color: {SOFT}; font-size: 7.8pt; display: flex; justify-content: space-between }}
"""

PAGE1 = f"""
<h1>Photo guide for your room</h1>
<p class="lead">From these photos I build a 3D copy of your room, place virtual objects in it and compare them with photos of real objects.
Plan one evening: about an hour to prepare and an hour and a half to take the photos.</p>

<h2>1. What you need</h2>
<ul class="check">
<li><b>A camera with manual mode, or a phone</b> with an app that takes exposure series: Open Camera (Android, free), ProCam 8 or ProCamera (iPhone, paid functions). A tripod, even a small one, makes the photos better.</li>
<li><b>Two lamps with large closed shades</b>, not dimmed, for example round paper lanterns of 40 cm. The bulb must not be visible from anywhere. Small shades are too bright for the photos.</li>
<li><b>The marker sheet</b> on page 3, printed at 100%, and four blank sheets of the same white paper.</li>
<li><b>Three real objects to compare with</b>: a matte white ball (polystyrene, 6 to 10 cm, from a craft shop), a mirror-like silver Christmas ball of about the same size, and a plain cardboard box of up to 8 cm.</li>
<li>Tape, and posters or printed pages for bare walls.</li>
</ul>

<h2>2. Prepare the room</h2>
<ul>
<li><b>Wait until it is dark</b>, close the curtains and switch on only the lamps. Daylight would change while you work.</li>
<li><b>Place the table</b> so that you can walk around it. Tape the marker sheet flat onto it with a blank sheet underneath, and beside it two blank sheets on top of each other. Paper must always lie double, or the table shines through. Leave part of the table free.</li>
<li><b>Give every bare wall some detail</b>: posters, or a printed page about every half metre, also a few on the ceiling if you can. The software finds out where you stood from such detail. All pages must be <b>different</b>: the same page in two places leads it astray.</li>
<li><b>Cover mirrors</b>, switch off screens and put away everything private. Pictures of this room will be printed in the paper.</li>
<li><b>From the first photo to the last, nothing moves</b>: no lamp, no chair, no curtain. Nobody else is in the pictures.</li>
</ul>

<h2>3. Set the camera</h2>
<p>Manual mode, main lens without zoom, flash off. ISO, focus (about 2 m) and white balance stay <b>fixed</b> the whole evening. Switch off HDR, night mode and filters.
Save RAW and JPEG, about 15 GB in all, or only JPEG, about 2 GB. One <b>series</b> is three photos from the same spot, right after each other:</p>
<div class="expos">
<div>{exposure(0)}<p><b>Photo A, for the walls.</b> Walls bright but not white. Without a tripod 1/30 s or shorter; raise the ISO for that.</p></div>
<div>{exposure(1)}<p><b>Photo B, 8 times shorter</b> (3 stops darker). The room is dark, the lamp may still be white.</p></div>
<div>{exposure(2)}<p><b>Photo C, 64 times shorter</b> (6 stops darker). Nearly black, but the lamp shows its shape.</p></div>
</div>
<div class="two">
<p><b>Open Camera:</b> in the settings choose Camera2 API, 3 images and 3 stops for exposure bracketing. Then use the photo mode &#8220;Expo&#8221; and set the exposure time of photo B. The app adds A and C.</p>
<p><b>Camera:</b> exposure bracketing (AEB or BKT) with 3 frames, 3 stops apart, around photo B. If yours only offers 1.5 or 2 stops, take 5 frames.</p>
</div>
<div class="note">
<p><b>Test before you start.</b> Take one series with a lamp in the picture. If the lamp is plain white in photo C, take all photos 2 or 4 times shorter, or use a larger shade.
A weaker bulb does not help, because it makes the walls darker too. Then take photo C five times. If the lamp changes or shows stripes, its bulb flickers: use another one.</p>
</div>
<div class="foot"><span>Photo guide, 1 January 2027</span><span>1 / 3</span></div>
"""

PAGE2 = f"""
<h2 style="margin-top:0">4. Take the photos</h2>
<p>About 180 series, which makes 550 photos. The numbers in the plan show where you stand in each round, the arrows where the camera looks.</p>
<div class="route">
<div>{plan()}
<h2>Three rules for all rounds</h2>
<ul>
<li><b>Step sideways, do not just turn.</b> Half a step between two photos. Neighbouring photos show about two thirds of the same things.</li>
<li><b>Hold still until the series is finished.</b> Repeat it if a photo is blurred.</li>
<li><b>Keep your shadow off the table</b>, so do not stand between a lamp and the table.</li>
</ul>
</div>
<div>
<div class="round"><i style="background:{ROUND[1]}">1</i><b>The table, 60 series.</b> Walk around it in three circles: camera at chest height, at eye height, and held high looking down. The marker sheet is in nearly every photo.</div>
<div class="round"><i style="background:{ROUND[2]}">2</i><b>The room, 90 series.</b> Move along the walls with your back to them and photograph across the room. At every spot look left, straight and right. Do it once level and once tilted up, so that the ceiling and all corners are covered, and take a few of the floor.</div>
<div class="round"><i style="background:{ROUND[3]}">3</i><b>The lamps, 15 series.</b> Each lamp from all sides you can reach, about 1 m away.</div>
<div class="round"><i style="background:{ROUND[4]}">4</i><b>The real objects, 12 series.</b> White ball on cross A, box on B, silver ball on C; a small loop of tape underneath keeps the balls in place. Everything else stays as it is. Take 12 spots around the table, close enough that the objects are large in the picture.</div>
<div class="round" style="margin-bottom:0"><i style="background:{ROUND[5]}">5</i><b>The folded paper, 4 series.</b> Put the objects away. Cut the last blank sheet in half, lay the halves on top of each other, fold both in the middle and stand them on the marker sheet like a roof, the lower edges on the four corner marks. One series from each side, looking down steeply. Turn it by a quarter, and two more.</div>
</div>
</div>

<h2>5. Check before you tidy up</h2>
<div class="two">
<ul class="check">
<li>Zoom into ten photos: they are sharp.</li>
<li>Every spot has photos A, B and C.</li>
<li>The lamp is not plain white in any photo C.</li>
</ul>
<ul class="check">
<li>Rounds 1 to 3 have at least 150 series.</li>
<li>Round 4 has 12, with all three objects on their crosses, and round 5 has 4.</li>
<li>The table is filled in below.</li>
</ul>
</div>
<table style="width:100%;border-collapse:collapse;margin-top:3mm;font-size:9pt">
{"".join(f'<tr><td style="border-bottom:0.2mm solid {LINE};padding:2.1mm 0">{a}</td><td style="border-bottom:0.2mm solid {LINE};width:24mm;color:{SOFT};text-align:right">{b}</td><td style="width:9mm"></td><td style="border-bottom:0.2mm solid {LINE};padding:2.1mm 0">{c}</td><td style="border-bottom:0.2mm solid {LINE};width:24mm;color:{SOFT};text-align:right">{d}</td></tr>'
  for a, b, c, d in (("Diameter of the white ball", "mm", "Width, depth and height of the box", "mm"),
                     ("Diameter of the silver ball", "mm", "Scale on the printed marker sheet", "mm"),
                     ("Camera or phone, and app", "", "Exposure times of A, B and C, and ISO", "")))}
</table>

<h2>6. Hand over the photos</h2>
<ul>
<li>Copy the <b>original files</b> into five folders: <b>1_table, 2_room, 3_lamps, 4_objects, 5_paper</b>. The test photos are not needed.</li>
<li>Do not edit, rename or crop them, and do not send them through a messenger or by e-mail. That shrinks them and deletes the exposure times I need.</li>
<li>Put the folders on your computer, tell me where they are, and give me the values from the table above.</li>
</ul>
<div class="note"><p><b>If you are short of time</b>, rounds 1, 3, 4 and 5 matter most. For round 2, 40 series that cover every wall and the ceiling once are the minimum.
Everything has to be done on the same evening, because afterwards the light and the things in the room are never quite the same.</p></div>
<div class="foot"><span>Photo guide, 1 January 2027</span><span>2 / 3</span></div>
"""

if __name__ == "__main__":
    html = (f'<!doctype html><html lang="en"><meta charset="utf-8"><title>Photo guide for your room</title><style>{STYLE}</style>'
            f'<div class="page">{PAGE1}</div><div class="page">{PAGE2}</div><div class="wide">{marker_sheet()}</div></html>')
    chrome = next((c for c in ("chromium", "chromium-browser", "google-chrome", "chrome", "/opt/pw-browsers/chromium") if shutil.which(c)), None)
    if chrome is None:
        sys.exit("needs Chrome or Chromium to write the PDF")
    here = Path(__file__).resolve().parent
    pdf = here.parent / "docs" / "photo-guide.pdf"
    with tempfile.TemporaryDirectory() as tmp:
        (Path(tmp) / "guide.html").write_text(html)
        subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer", f"--print-to-pdf={pdf}", f"file://{tmp}/guide.html"], check=True, capture_output=True)
    (here / "marker_sheet.json").write_text(json.dumps({"dictionary": "DICT_4X4_50", "marker_mm": SIZE, "markers": MARKERS, "crosses": CROSSES, "roof": ROOF, "scale_bar_mm": 100}, indent=1) + "\n")
    print(pdf)
