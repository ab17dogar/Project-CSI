#!/usr/bin/env python3
"""The photo guide for a room of your own: two pages and a marker sheet to print, and pages for bare walls.

    python3 benchmarks/photo_guide.py                # docs/photo-guide.pdf, docs/wall-pages.pdf and benchmarks/marker_sheet.json

Needs OpenCV (the pictures of the markers) and Chrome or Chromium (the guide).
The marker sheet is drawn in millimetres. marker_sheet.json holds its layout for
the program that finds the sheet in the photos: centres of the markers and of
the crosses for the real objects, in mm from its lower left corner.

The wall pages give COLMAP points that it finds again. In a simulation of a phone
3 m away, matched against all pages at once, a page has about 500 such points from
nearly in front and 50 from 50 degrees to the side. A page of text has 13 and 1:
from there, its lines all look alike."""
import json
import math
import random
import shutil
import subprocess
import sys
import tempfile
import zlib
from pathlib import Path

import cv2
import numpy as np

# A4 landscape, millimetres from the lower left corner: centres of the markers (id: x, y) and of the crosses.
SIZE, MARKERS = 40.0, {0: (32, 178), 1: (265, 178), 2: (32, 32), 3: (265, 32), 4: (148.5, 32)}
CROSSES = {"A": (85, 88), "B": (148.5, 160), "C": (212, 88)}
ROOF = {"center": (148.5, 128.25), "side": 148.5}  # half a sheet of A4, folded in the middle, stands at 45 degrees if its lower edges are on this square
WALL_PAGES = 40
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


def wall_page(k, cover=0.24, sizes=(7, 30), margin=10, gap=1.5):
    """A page for a bare wall, as PDF operators in millimetres: random shapes of 7 to 30 mm that do not touch, black on a quarter of the page, different on every page."""
    draw, (w, h), ink, scale = random.Random(1000 + k), (210, 297), 0.0, 2
    full, o = np.zeros((h * scale, w * scale), np.uint8), []

    def disc(x, y, r):  # four curves
        turn = lambda a, t: f"{x + r * (math.cos(a) - t * math.sin(a)):.2f} {y + r * (math.sin(a) + t * math.cos(a)):.2f}"
        return turn(0, 0) + " m " + " ".join(f"{turn(a, 0.5523)} {turn(a + math.pi / 2, -0.5523)} {turn(a + math.pi / 2, 0)} c" for a in (0, math.pi / 2, math.pi, 1.5 * math.pi)) + " h"

    number = (slice(0, int(14 * scale)), slice(0, int(34 * scale)))
    full[number] = 1  # keep this corner free
    for _ in range(30000):
        if ink > cover * w * h:
            break
        size, angle = math.exp(draw.uniform(*map(math.log, sizes))), draw.uniform(0, 2 * math.pi)
        x, y = (draw.uniform(margin + size / 2, side - margin - size / 2) for side in (w, h))
        at = lambda r, a: (x + r * math.cos(a), y + r * math.sin(a))
        kind, mask = draw.choice(("disc", "corners", "bar", "ring")), np.zeros_like(full)
        if kind in ("disc", "ring"):
            r, hole = size / 2, 0.34 * size * (kind == "ring")
            cv2.circle(mask, (round(x * scale), round(y * scale)), round(r * scale), 1, -1)  # nothing inside a ring either
            o.append(disc(x, y, r) + (" " + disc(x, y, hole) if hole else ""))
            area = math.pi * (r * r - hole * hole)
        else:
            if kind == "bar":
                t = math.atan(draw.uniform(0.2, 0.5))
                corners = [at(size / 2, angle + a) for a in (-t, t, math.pi - t, math.pi + t)]
            else:
                n = draw.randint(3, 5)
                corners = [at(size / 2 * draw.uniform(0.75, 1.0), angle + 2 * math.pi * (i + draw.uniform(-0.25, 0.25)) / n) for i in range(n)]
            cv2.fillPoly(mask, [np.round(np.array(corners) * scale).astype(int)], 1)
            o.append(" ".join(f"{a:.2f} {b:.2f} {'l' if i else 'm'}" for i, (a, b) in enumerate(corners)) + " h")
            area = abs(sum(a[0] * b[1] - b[0] * a[1] for a, b in zip(corners, corners[1:] + corners[:1]))) / 2
        near = cv2.dilate(mask, np.ones((int(2 * gap * scale) + 1,) * 2, np.uint8))
        if (full & near).any():
            o.pop()
            continue
        full |= mask
        ink += area
    return f"{72 / 25.4:.6f} 0 0 {72 / 25.4:.6f} 0 0 cm 0 g " + " ".join(o) + f" f* 0.35 g BT /F 4.2 Tf 12 8 Td (wall {k + 1}) Tj ET"


def write_pdf(path, pages):
    """A4 pages from PDF operators. By hand, since a browser turns these shapes into megabytes."""
    objects = ["<< /Type /Catalog /Pages 2 0 R >>", f"<< /Type /Pages /Count {len(pages)} /Kids [{' '.join(f'{4 + 2 * k} 0 R' for k in range(len(pages)))}] >>",
               "<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>"]
    objects = [x.encode() for x in objects]
    for k, page in enumerate(pages):
        data = zlib.compress(page.encode(), 9)
        objects += [f"<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595.276 841.89] /Resources << /Font << /F 3 0 R >> >> /Contents {5 + 2 * k} 0 R >>".encode(),
                    f"<< /Length {len(data)} /Filter /FlateDecode >>\nstream\n".encode() + data + b"\nendstream"]
    out, at = bytearray(b"%PDF-1.4\n%\xe2\xe3\xcf\xd3\n"), []
    for k, x in enumerate(objects):
        at.append(len(out))
        out += f"{k + 1} 0 obj\n".encode() + x + b"\nendobj\n"
    start = len(out)
    out += f"xref\n0 {len(at) + 1}\n0000000000 65535 f \n".encode() + b"".join(f"{a:010d} 00000 n \n".encode() for a in at)
    path.write_bytes(out + f"trailer\n<< /Size {len(at) + 1} /Root 1 0 R >>\nstartxref\n{start}\n%%EOF\n".encode())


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
    return (f'<svg viewBox="0 2 48 27" class="expo"><defs><radialGradient id="wall{k}" cx="0.63" cy="0.4" r="0.75"><stop offset="0" stop-color="{wall}"/><stop offset="1" stop-color="{low}"/></radialGradient>'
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
.page {{ width: 210mm; height: 297mm; padding: 13mm 17mm 12mm; page-break-after: always; position: relative; overflow: hidden }}
.wide {{ page: wide; width: 297mm; height: 210mm; overflow: hidden }}
.sheet {{ display: block; font-family: Inter, sans-serif }}
h1 {{ font: 700 20pt/1.15 "Inter Display", Inter, sans-serif; letter-spacing: -0.01em; margin: 0 0 2mm }}
h2 {{ font: 650 12pt/1.25 "Inter Display", Inter, sans-serif; margin: 5.2mm 0 1.6mm }}
p {{ margin: 0 0 1.8mm }}
.lead {{ color: {SOFT}; font-size: 10pt }}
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
<p class="lead">From these photos I build a 3D copy of your room, place virtual objects in it and compare them with real ones.
Plan one evening: an hour to prepare and an hour and a half for the photos.</p>

<h2>1. What you need</h2>
<ul class="check">
<li><b>A camera with manual mode, or a phone</b> with an app that takes exposure series: Open Camera (Android, free), ProCamera or ProCam (iPhone, paid functions). A tripod, even a small one, makes the photos better.</li>
<li><b>One or two lamps with large closed shades</b>, not dimmed: the ceiling lamp, if its shade is 30 cm wide or more, or round paper lanterns of 40 cm. Smaller shades are too bright, and no bulb may be visible.</li>
<li><b>The marker sheet</b> on page 3, printed at 100%, and four blank sheets of the same white paper.</li>
<li><b>Three real objects to compare with</b>: a matte white ball (polystyrene, 6 to 10 cm, from a craft shop), a mirror-like silver Christmas ball of about the same size, and a plain cardboard box of up to 8 cm.</li>
<li>Tape, and about 30 <b>wall pages</b> (the file wall-pages.pdf), printed in black and white.</li>
</ul>

<h2>2. Prepare the room</h2>
<ul>
<li><b>Wait until it is dark</b>, close the curtains and switch on only the lamps. Daylight would change while you work.</li>
<li><b>Place the table</b> so that at least three sides are free, about a metre beside a ceiling lamp, not right below it. Tape the marker sheet flat onto it, one corner toward the lamp, with a blank sheet underneath, and beside it two blank sheets on top of each other: single paper lets the table shine through. Leave part of the table free.</li>
<li><b>Tape a wall page to every metre of bare wall</b>, high and low, a few to the ceiling, and two or three each to blinds, doors and wardrobes whose pattern repeats. They tell the software where you stood. Use <b>every page only once</b>. Posters are good, too, but pages of text all look alike to it.</li>
<li><b>Cover mirrors</b>, switch off screens and put away everything private. Pictures of this room will be printed in the paper.</li>
<li><b>From the first photo to the last, nothing moves</b>: no lamp, no chair, no curtain. Nobody else is in the pictures.</li>
</ul>

<h2>3. Set the camera</h2>
<p>Manual mode, main lens without zoom, flash off. ISO, focus (about 2 m) and white balance stay <b>fixed</b> the whole evening. Switch off HDR, night mode and filters.
Save <b>RAW</b>, about 15 GB in all. JPEG, 2 GB, works too, but phones brighten parts of it. One <b>series</b> is three photos from the same spot, right after each other:</p>
<div class="expos">
<div>{exposure(0)}<p><b>Photo A, for the walls.</b> Walls bright but not white. Without a tripod 1/30 s or shorter; raise the ISO for that.</p></div>
<div>{exposure(1)}<p><b>Photo B, 8 times shorter</b> (3 stops darker). The room is dark, the lamp may still be white.</p></div>
<div>{exposure(2)}<p><b>Photo C, 64 times shorter</b> (6 stops darker). Nearly black, but the lamp shows its shape.</p></div>
</div>
<div class="expos">
<p><b>Open Camera (Android):</b> Camera2 API, exposure bracketing with 3 images and 3 stops. Choose the photo mode &#8220;Expo&#8221; and set the time of photo B.</p>
<p><b>ProCamera (iPhone):</b> mode M, set ISO and the time of photo B. Switch on EB with 3 photos and drag the outer markers to &#8722;3 and +3 EV.</p>
<p><b>Camera:</b> exposure bracketing (AEB or BKT) with 3 frames, 3 stops apart, around photo B. If yours only offers 2 stops, take 5 frames.</p>
</div>
<div class="note">
<p><b>Test a few days before.</b> Set the lowest ISO. With the lamp and some wall in the picture, take one photo each at 1/30 s, 1/500 s and 1/8000 s, then the last one four more times. Send me these seven files as a ZIP, and I tell you the times for the evening.
Ceiling lamps are several hundred times as bright as the walls, so the steps may have to be 3.5 or 4 stops instead of 3. A weaker bulb does not help: it makes the walls darker, too. If the lamp changes from photo to photo or shows stripes, its bulb flickers: use another one.</p>
</div>
<div class="foot"><span>Photo guide, 2 January 2027</span><span>1 / 3</span></div>
"""

PAGE2 = f"""
<h2 style="margin-top:0">4. Take the photos</h2>
<p>About 180 series, or 550 photos. In the plan, a number shows where you stand in this round, its arrow where the camera looks.</p>
<div class="route">
<div>{plan()}
<h2>Three rules for all rounds</h2>
<ul>
<li><b>Step sideways, do not just turn.</b> Half a step between two photos. Neighbouring photos show about two thirds of the same things.</li>
<li><b>Hold still until the series is finished.</b> Repeat it if a photo is blurred.</li>
<li><b>Keep your shadow off the table</b>, so do not stand or lean between a lamp and the table.</li>
</ul>
</div>
<div>
<div class="round"><i style="background:{ROUND[1]}">1</i><b>The table, 60 series.</b> Walk around it in three circles: camera at chest height, at eye height, and held high looking down. The marker sheet is in nearly every photo.</div>
<div class="round"><i style="background:{ROUND[2]}">2</i><b>The room, 90 series.</b> Move along the walls with your back to them and photograph across the room. At every spot look left, straight and right. Do it once level and once tilted up, so that the ceiling and all corners are covered, and take a few of the floor.</div>
<div class="round"><i style="background:{ROUND[3]}">3</i><b>The lamps, 15 series.</b> Each lamp from all sides you can reach, about 1 m away. A ceiling lamp from a circle around it, looking up.</div>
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
<li>Copy the <b>original files</b> into five folders: <b>1_table, 2_room, 3_lamps, 4_objects, 5_paper</b>.</li>
<li>Do not edit, rename or crop them, and do not send them through a messenger or by e-mail. That shrinks them and deletes the exposure times I need.</li>
<li>Put the folders on your computer, tell me where they are, and give me the values from the table.</li>
</ul>
<div class="note"><p><b>If you are short of time</b>, rounds 1, 3, 4 and 5 matter most. For round 2, 40 series that cover every wall and the ceiling once are the minimum.
Everything has to be done on the same evening, because afterwards the light and the things in the room are never quite the same.</p></div>
<div class="foot"><span>Photo guide, 2 January 2027</span><span>2 / 3</span></div>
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
        subprocess.run([chrome, "--headless", "--no-sandbox", "--disable-gpu", "--no-pdf-header-footer", "--disable-pdf-tagging", f"--print-to-pdf={pdf}", f"file://{tmp}/guide.html"], check=True, capture_output=True)
    write_pdf(pdf.with_name("wall-pages.pdf"), [wall_page(k) for k in range(WALL_PAGES)])
    (here / "marker_sheet.json").write_text(json.dumps({"dictionary": "DICT_4X4_50", "marker_mm": SIZE, "markers": MARKERS, "crosses": CROSSES, "roof": ROOF, "scale_bar_mm": 100}, indent=1) + "\n")
    print(pdf)
