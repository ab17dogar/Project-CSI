#!/usr/bin/env python3
"""A room of your own: from the photos of docs/photo-guide.pdf to captures with known scale and full dynamic range.

    python3 benchmarks/own_room.py PHOTOS --steps check                 # are the photos good? Also for a few test photos
    python3 benchmarks/own_room.py PHOTOS --room mine                   # check, poses, photos
    python3 benchmarks/real_rooms.py mine --steps train noise           # 3DGS and the sampling study of the first paper
    python3 benchmarks/own_room.py PHOTOS --room mine --steps compare   # against the photos of the real objects

PHOTOS holds the folders 1_table, 2_room, 3_lamps, 4_objects and 5_paper with the camera's own files: RAW, or JPEG or
HEIC if there is no RAW. Needs OpenCV, pycolmap and, for RAW, rawpy, for HEIC, pillow-heif.

  check    finds the exposure series and tells what is wrong with them: missing or blurred photos, lamps that are white
           in the darkest one, changed settings, markers that cannot be read. For test photos, in a folder without these
           five: how much brighter than the walls the lamp is, which exposure times it needs, and whether it flickers
  poses    COLMAP on the brightest photo of every series. The marker sheet gives the scale and the world: metres, y up,
           the centre of the sheet at (0, 0.75, 0), x along its long side, z toward its lower edge
  photos   one linear HDR photo per series: the lens and the camera's tone curve and shading are undone, the darker
           photos aligned and merged. 1 is white in the brightest photo of a series. Writes the data sets
           complete(-hdr), rounds 1 to 3, and casual(-hdr), round 1 only, in the format of trained_rooms.py. Also
           paper.json for light_report.py --folded: the light on white paper, flat (the marker sheet) and folded (round 5)
  compare  virtual copies of the real objects in the trained captures, from where round 4 was photographed: the light on
           them, and their shadows. The objects are moved from their crosses to where their outlines are in the photos,
           and get the one color each that fits best. Results: benchmarks/results/real_objects/<room>
"""
import argparse
import json
import math
import re
import shutil
import struct
import sys
from collections import Counter
from concurrent.futures import ProcessPoolExecutor
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from capture_rooms import OUT

ROUNDS = ("1_table", "2_room", "3_lamps", "4_objects", "5_paper")
HEIC = {".heic", ".heif", ".hif"}
RAW, PICTURE = {".dng", ".cr2", ".cr3", ".nef", ".arw", ".raf", ".orf", ".rw2", ".pef", ".srw"}, {".jpg", ".jpeg", ".tif", ".tiff", ".png"} | HEIC
SHEET = json.loads(Path(__file__).with_name("marker_sheet.json").read_text())
TABLE = 0.75       # height of the table in the synthetic rooms, which the sheet's plane gets here too
WORK_WIDTH = 2100  # photos are read at half their size until they are not wider than this


# --------------------------------------------------------------------------
# Files: what the camera wrote down, and linear pixels
# --------------------------------------------------------------------------

def open_picture(path):
    """A photo through Pillow, which needs a plugin for HEIC."""
    from PIL import Image
    if path.suffix.lower() in HEIC:
        try:
            import pillow_heif
        except ImportError:
            raise SystemExit("HEIC photos need the package pillow-heif: pip install pillow-heif") from None
        pillow_heif.register_heif_opener()
    return Image.open(path)


def facts(path):
    """Exposure (seconds at ISO 100 and f/1), time and lens of a photo."""
    if path.suffix.lower() in RAW:
        import rawpy
        with rawpy.imread(str(path)) as r:
            o, size = r.other, (r.sizes.width, r.sizes.height)
        t, iso, f, when = o.shutter_speed, o.iso_speed or 100, o.aperture or 1, o.timestamp
        when, focal35 = when.timestamp() if when else path.stat().st_mtime, focal_in(path)
    else:
        with open_picture(path) as im:
            e, size = im.getexif(), im.size
        i = e.get_ifd(0x8769)
        if 0x829A not in i:
            raise SystemExit(f"{path}: no exposure time in the file. It has to be the camera's own file, not one from a messenger or an editor")
        t, iso, f, focal35 = float(i[0x829A]), i.get(0x8827, 100), float(i.get(0x829D, 1) or 1), i.get(0xA405)
        iso = iso[0] if isinstance(iso, tuple) else iso
        stamp = i.get(0x9003) or e.get(0x0132)
        when = datetime.strptime(stamp, "%Y:%m:%d %H:%M:%S").timestamp() + float("0." + (re.sub(r"\D", "", str(i.get(0x9291, "0"))) or "0")) if stamp else path.stat().st_mtime
    return {"path": path, "seconds": float(t), "iso": float(iso), "exposure": float(t) * float(iso) / 100 / f ** 2, "time": when, "size": size, "focal35": float(focal35) if focal35 else None}


def focal_in(path):
    """The focal length in terms of 35 mm film that a RAW file or the JPEG next to it names, if any."""
    from PIL import Image
    for p in (path, *(path.with_suffix(e) for e in (".jpg", ".JPG", ".jpeg", ".JPEG"))):
        try:
            with Image.open(p) as im:
                f = im.getexif().get_ifd(0x8769).get(0xA405)
            if f:
                return f
        except OSError:
            pass
    return None


def tiff_tags(path, wanted):
    """The bytes of some tags of a TIFF or DNG file, wherever they are."""
    b = path.read_bytes()
    order = {b"II": "<", b"MM": ">"}.get(b[:2])
    if order is None or struct.unpack(order + "H", b[2:4])[0] != 42:
        return {}
    width = {3: 2, 4: 4, 5: 8, 8: 2, 9: 4, 10: 8, 11: 4, 12: 8, 13: 4}
    out, todo, seen = {}, [struct.unpack(order + "I", b[4:8])[0]], set()
    while todo:
        at = todo.pop()
        if at in seen or not 0 < at < len(b) - 2:
            continue
        seen.add(at)
        n = struct.unpack(order + "H", b[at:at + 2])[0]
        for k in range(n):
            entry = b[at + 2 + 12 * k:at + 14 + 12 * k]
            tag, kind, count = struct.unpack(order + "HHI", entry[:8])
            size = width.get(kind, 1) * count
            data = entry[8:8 + size] if size <= 4 else b[(p := struct.unpack(order + "I", entry[8:])[0]):p + size]
            if tag == 330:
                todo += struct.unpack(order + f"{count}I", data)
            if tag in wanted:
                out.setdefault(tag, data)
        todo.append(struct.unpack(order + "I", b[at + 2 + 12 * n:at + 6 + 12 * n])[0])
    return out


def shading(path, height, width):
    """What a DNG says about its lens's dark corners: a gain per pixel of the mosaic. Up to 4 in phones."""
    gain = np.ones((height, width), np.float32)
    for data in tiff_tags(path, {51009, 51022}).values():  # OpcodeList2 and 3
        count, at = struct.unpack(">I", data[:4])[0], 4
        for _ in range(count):
            kind, _, _, size = struct.unpack(">4I", data[at:at + 16])
            body, at = data[at + 16:at + 16 + size], at + 16 + size
            if kind == 9:  # GainMap
                top, left, bottom, right, _, _, row, col, mv, mh = struct.unpack(">10I", body[:40])
                sv, sh, ov, oh = struct.unpack(">4d", body[40:72])
                planes = struct.unpack(">I", body[72:76])[0]
                g = np.frombuffer(body, ">f4", mv * mh * planes, 76).reshape(mv, mh, planes)[..., 0].astype(np.float32)
                y, x = np.arange(top, min(bottom, height), row), np.arange(left, min(right, width), col)
                v = (((y + 0.5) / height - ov) / sv).astype(np.float32) if mv > 1 else np.zeros(len(y), np.float32)
                u = (((x + 0.5) / width - oh) / sh).astype(np.float32) if mh > 1 else np.zeros(len(x), np.float32)
                gain[np.ix_(y, x)] *= cv2.remap(g, np.repeat(u[None], len(y), 0), np.repeat(v[:, None], len(x), 1), cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            elif kind == 3:  # FixVignetteRadial
                *k, cx, cy = struct.unpack(">7d", body[:56])
                x, y = (np.arange(width) + 0.5) / width - cx, (np.arange(height) + 0.5) / height - cy
                far = np.hypot(max(cx, 1 - cx) * width, max(cy, 1 - cy) * height)
                r2 = ((x[None] * width) ** 2 + (y[:, None] * height) ** 2) / far ** 2
                gain *= (1 + r2 * (k[0] + r2 * (k[1] + r2 * (k[2] + r2 * (k[3] + r2 * k[4]))))).astype(np.float32)
    return gain


def read_raw(path, balance=None):
    """Half-size linear picture in the camera's colors, 1 is white, which pixels clip, the colors' gains and their matrix to sRGB."""
    import rawpy
    with rawpy.imread(str(path)) as r:
        balance = np.array(balance if balance is not None else r.camera_whitebalance[:3], float)
        balance = balance / balance[1] if balance[1] > 0 else np.array([2.0, 1.0, 1.6])
        if r.raw_type != rawpy.RawType.Flat or r.raw_pattern is None or r.raw_pattern.shape != (2, 2):  # not a Bayer sensor: LibRaw does it
            im = r.postprocess(gamma=(1, 1), no_auto_bright=True, use_camera_wb=False, user_wb=[*balance, balance[1]], output_bps=16, user_flip=0, half_size=True).astype(np.float32) / 65535
            return im, im.max(-1) > 0.98, np.ones(3), np.eye(3), balance
        m = r.raw_image_visible.astype(np.float32)
        h, w = (s // 2 * 2 for s in m.shape)
        m, colors, black = m[:h, :w], r.raw_colors_visible[:2, :2], r.black_level_per_channel
        white = min([r.white_level] + [x for x in (r.camera_white_level_per_channel or []) if x])
        matrix, xyz = np.array(r.color_matrix, float)[:3, :3], np.array(r.rgb_xyz_matrix, float)[:3]
        if path.suffix.lower() != ".dng" and np.abs(xyz).sum() > 0.1:  # not in the file, but LibRaw knows the camera; as in dcraw
            cam = xyz @ [[0.412453, 0.357580, 0.180423], [0.212671, 0.715160, 0.072169], [0.019334, 0.119193, 0.950227]]
            matrix = np.linalg.inv(cam / cam.sum(1, keepdims=True))
        gain = shading(path, h, w)
        out, clip, seen = np.zeros((h // 2, w // 2, 3), np.float32), np.zeros((h // 2, w // 2), bool), np.zeros(3)
        for i in range(2):
            for j in range(2):
                c = int(colors[i, j])
                raw, c = m[i::2, j::2], min(c, 3) if c < 3 else 1
                clip |= raw >= black[int(colors[i, j])] + 0.985 * (white - black[int(colors[i, j])])
                out[..., c] += (raw - black[int(colors[i, j])]) / (white - black[int(colors[i, j])]) * gain[i::2, j::2]
                seen[c] += 1
    return out / seen, clip, balance, matrix if abs(matrix).sum() > 0.1 else np.eye(3), balance


class Camera:
    """Reads photos as linear light: the same treatment for all of them."""

    def __init__(self, raw, curve=None, balance=None):
        self.raw, self.curve, self.balance = raw, curve, balance

    def linear(self, path):
        """H x W x 3 linear sRGB, 1 is white, and which pixels clip."""
        if self.raw:
            im, clip, gains, matrix, _ = read_raw(path, self.balance)
            im = im * gains.astype(np.float32) @ matrix.T.astype(np.float32)
        else:
            code = read_picture(path)
            clip = (code >= 250).any(-1)
            im = np.interp(np.arange(256), np.arange(256), self.curve).astype(np.float32)[code]
        while im.shape[1] > WORK_WIDTH and im.shape[0] > WORK_WIDTH // 2:
            h, w = (s // 2 * 2 for s in im.shape[:2])
            im = im[:h, :w].reshape(h // 2, 2, w // 2, 2, 3).mean((1, 3))
            clip = clip[:h, :w].reshape(h // 2, 2, w // 2, 2).any((1, 3))
        return im, clip

    def picture(self, path):
        """An ordinary 8-bit picture of a photo, upright or not as the sensor saw it."""
        if not self.raw:
            return read_picture(path)
        im, _ = self.linear(path)
        return (255 * to_srgb(np.clip(im / max(np.percentile(im, 97), 1e-6) * 0.9, 0, 1)) + 0.5).astype(np.uint8)


def read_picture(path):
    """8-bit RGB as the sensor saw it, upright or not."""
    if path.suffix.lower() in HEIC:
        with open_picture(path) as im:  # comes upright, and the file says how it was turned
            turns = {3: 2, 6: 1, 8: 3}.get(im.info.get("original_orientation"), 0)
            return np.ascontiguousarray(np.rot90(np.asarray(im.convert("RGB")), turns))
    im = cv2.imread(str(path), cv2.IMREAD_COLOR | cv2.IMREAD_IGNORE_ORIENTATION)
    if im is None:
        raise SystemExit(f"cannot read {path}")
    return im[..., ::-1]


def to_srgb(v):
    return np.where(v <= 0.0031308, 12.92 * v, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - 0.055)


# --------------------------------------------------------------------------
# Series, and what can be wrong with them
# --------------------------------------------------------------------------

def find_series(root):
    """{round: [series]}, a series being the facts of its photos, brightest first; and whether they are RAW."""
    folders = {r: next((p for p in root.iterdir() if p.is_dir() and p.name.lower().startswith(r[0])), None) for r in ROUNDS} if root.is_dir() else {}
    files = {r: sorted(p for p in d.rglob("*") if p.suffix.lower() in RAW | PICTURE and not p.name.startswith(".")) for r, d in folders.items() if d}
    if not any(files.values()):  # a few test photos, in no folders
        files = {ROUNDS[0]: sorted(p for p in root.rglob("*") if p.suffix.lower() in RAW | PICTURE and not p.name.startswith("."))}
    other = Counter(p.suffix.lower() for p in root.rglob("*") if p.is_file() and p.suffix.lower() not in RAW | PICTURE and p.suffix)
    if other:
        print("Files that are not read: " + ", ".join(f"{n} {k}" for k, n in other.items()), flush=True)
    if not any(files.values()):
        raise SystemExit(f"no RAW, JPEG or HEIC photos in {root}")
    count = lambda kinds: sum(p.suffix.lower() in kinds for f in files.values() for p in f)
    raw = count(RAW) > 0.9 * count(PICTURE)
    out = {}
    for r, paths in files.items():
        todo = sorted((facts(p) for p in paths if p.suffix.lower() in (RAW if raw else PICTURE)), key=lambda f: (f["time"], f["path"].name))
        series = []
        for f in todo:
            same = series and any(abs(math.log2(f["exposure"] / g["exposure"])) < 0.3 for g in series[-1])
            if not series or same or f["time"] - series[-1][-1]["time"] > 8 + 2 * f["seconds"]:
                series.append([])
            series[-1].append(f)
        out[r] = [sorted(s, key=lambda f: -f["exposure"]) for s in series]
    return out, raw


def sharpness(gray):
    """Fine detail against coarser detail, so that a bare wall does not count as blurred."""
    small = cv2.resize(gray, None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA)
    return cv2.Laplacian(gray, cv2.CV_32F).var() / max(cv2.Laplacian(small, cv2.CV_32F).var(), 1e-6)


def find_markers(gray):
    """{id: 4 x 2 corners in pixels, the first pixel's centre at (0.5, 0.5)}."""
    p = cv2.aruco.DetectorParameters()
    p.cornerRefinementMethod, p.cornerRefinementWinSize = cv2.aruco.CORNER_REFINE_SUBPIX, 4
    corners, ids, _ = cv2.aruco.ArucoDetector(cv2.aruco.getPredefinedDictionary(getattr(cv2.aruco, SHEET["dictionary"])), p).detectMarkers(gray)
    found = {} if ids is None else {int(i): c[0] + 0.5 for i, c in zip(ids.ravel(), corners)}
    return {i: c for i, c in found.items() if str(i) in SHEET["markers"]}


def look(job):
    """One series: sharpness, light, clipping and markers."""
    series, camera = job
    im = camera.picture(series[0]["path"])
    gray = cv2.cvtColor(im, cv2.COLOR_RGB2GRAY)
    first, clip = camera.linear(series[0]["path"])
    last, clipped = camera.linear(series[-1]["path"])
    n, _, stats, _ = cv2.connectedComponentsWithStats(clipped.astype(np.uint8))
    blob = max(stats[1:, cv2.CC_STAT_AREA]) if n > 1 else 0
    return {"sharp": float(sharpness(gray.astype(np.float32))), "median": float(np.median(first.mean(-1)[~clip])) if (~clip).any() else 1.0, "white": float(clip.mean()),
            "blob": blob / clipped.size, "markers": len(find_markers(gray))}


TIMES = (30, 40, 50, 60, 80, 100, 125, 160, 200, 250, 320, 400, 500, 640, 800, 1000, 1250, 1600, 2000, 2500, 3200, 4000, 5000, 6400, 8000)  # as cameras name them: 1/30 s, ...


def seconds(t):
    """An exposure time as a camera shows it."""
    near = min(TIMES, key=lambda n: abs(math.log(n * t)))
    return f"1/{near if abs(math.log2(near * t)) < 0.25 else 1 / t:.0f} s" if t < 0.4 else f"{t:.1f} s"


def setting(exposure, like):
    """Time and ISO for an exposure, with the ISO of the photo `like` unless the time got shorter than the 1/8000 s of most cameras."""
    t, iso = exposure * like["seconds"] / like["exposure"], like["iso"]
    return seconds(t) if t > 1 / 8800 else f"1/8000 s with ISO {8000 * t * iso:.0f}"


def lamp_test(photos, camera):
    """Test photos from one spot with the lamp and some wall in the picture, brightest first: how much brighter than the wall the lamp is,
    which exposure times both need, and, from several photos with the shortest one, whether the lamp flickers."""
    def lamp(light):  # the largest part of the picture that is at least a third as bright as its brightest spot
        g = cv2.GaussianBlur(light, (0, 0), 2)
        _, label, stats, _ = cv2.connectedComponentsWithStats((g > g.max() / 3).astype(np.uint8))
        return label == 1 + np.argmax(stats[1:, cv2.CC_STAT_AREA])

    a, c = photos[0], photos[-1]
    first, white = camera.linear(a["path"])
    wall = float(np.median(first.mean(-1)[~white])) / a["exposure"]
    shots = []
    for f in (f for f in photos if abs(math.log2(f["exposure"] / c["exposure"])) < 0.3):
        im, clip = camera.linear(f["path"])
        light = im.mean(-1)
        where = lamp(light)
        rows = np.flatnonzero(where.sum(1) > 0.5 * where.sum(1).max())
        shots.append({"bright": float(np.percentile(light[where], 99)) / f["exposure"], "mean": float(light[where].mean()) / f["exposure"], "white": float(clip[where].mean()), "share": float(where.mean()),
                      "rows": np.array([light[y][where[y]].mean() for y in rows]) / f["exposure"]})
    print(f"Test photos at ISO {a['iso']:.0f}: {', '.join(seconds(f['seconds']) for f in photos)}. In the longest one the wall has {100 * wall * a['exposure']:.0f}% of white; the lamp covers {100 * np.median([s['share'] for s in shots]):.1f}% of the picture")
    if max(s["white"] for s in shots) > 0.01:
        return print(f"Found:\n  - The lamp is plain white even in the darkest photo, so it is more than {1 / wall / c['exposure']:.0f} times as bright as the wall. Take one more with a quarter of the light ({setting(c['exposure'] / 4, c)}), and one with a quarter of that ({setting(c['exposure'] / 16, c)}) if the camera can.")
    bright = max(s["bright"] for s in shots)
    print(f"The lamp is about {float(f'{bright / wall:.2g}'):.0f} times as bright as the wall ({math.log2(bright / wall):.1f} stops)")
    for span in (6, 7, 8):  # stops from photo A to photo C: the lamp at 70% of white in C, the wall not brighter than 45% in A
        last = min(0.7 / bright, 0.45 / wall / 2 ** span)
        if wall * last * 2 ** span > 0.12:
            break
    print(f"Exposure times at ISO {a['iso']:.0f}: A {setting(last * 2 ** span, a)}, B {setting(last * 2 ** (span / 2), a)}, C {setting(last, a)} ({span / 2:g} stops apart). Then the wall has {100 * wall * last * 2 ** span:.0f}% of white in A, the lamp {100 * bright * last:.0f}% in C")
    trouble = []
    if last * a["seconds"] / a["exposure"] < 1 / 8800:
        trouble.append(f"Photo C would be shorter than most cameras can: take all photos with ISO {8000 * last * a['seconds'] / a['exposure'] * a['iso']:.0f} and make them longer by the same factor.")
    if wall * last * 2 ** span < 0.05:
        trouble.append("The walls stay very dark in A: a lamp with a larger shade would be better.")
    if len(shots) > 1:
        mean = np.array([s["mean"] for s in shots])
        n = min(len(s["rows"]) for s in shots)
        rows = np.log(np.stack([cv2.resize(s["rows"][:, None].astype(np.float32), (1, n), interpolation=cv2.INTER_AREA)[:, 0] for s in shots]))
        rows -= rows.mean(1, keepdims=True)
        change, stripes = np.ptp(mean) / mean.mean(), float(np.sqrt(((rows - rows.mean(0)) ** 2).mean() * len(shots) / (len(shots) - 1)))
        print(f"In {len(shots)} photos with the shortest time the lamp's brightness changes by {100 * change:.0f}%, and by {100 * stripes:.0f}% from line to line")
        if change > 0.05 or stripes > 0.03:
            trouble.append("The lamp flickers. Use another bulb, or take photo C several times at every spot of round 3.")
    print("\n".join(["Found:"] + [f"  - {t}" for t in trouble]) if trouble else "The lamp can be used.", flush=True)


def check(args):
    """Prints what is wrong with the photos. Returns the series and the camera."""
    rounds, raw = find_series(args.photos)
    every = [s for r in rounds.values() for s in r]
    camera = Camera(raw)
    if raw:
        camera.balance = read_raw(every[len(every) // 2][0]["path"])[-1]
    if not any(p.is_dir() and p.name[:1] in "12345" for p in args.photos.iterdir()):  # test photos
        if not raw:
            camera.curve = srgb_curve()  # one series is not enough to find the camera's own, least of all under a lamp that flickers
        lamp_test(sorted((f for s in every for f in s), key=lambda f: -f["exposure"]), camera)
        if Counter(len(s) for s in every)[max(map(len, every))] < 3:
            return rounds, camera
    usual = Counter(len(s) for s in every).most_common(1)[0][0]
    stops = lambda s: tuple(round(math.log2(s[0]["exposure"] / f["exposure"]), 1) for f in s)
    whole = [s for s in every if len(s) == usual]
    plan = Counter(stops(s) for s in whole).most_common(1)[0][0]
    if not raw:
        camera.curve = tone_curve([s for s in whole if stops(s) == plan]) if usual > 1 else None
        if camera.curve is None:
            camera.curve = srgb_curve()
    trouble = []
    print(f"{sum(len(s) for s in every)} {'RAW' if raw else 'JPEG'} photos in {len(every)} series of {usual}; the darker ones {', '.join(f'{x:g}' for x in plan[1:]) or 'missing'} stops below the first")
    if usual < 3:
        trouble.append("There are fewer than three exposures per spot.")
    elif plan[-1] < 5:
        trouble.append(f"The darkest photo is only {2 ** plan[-1]:.0f} times darker than the brightest one. 64 times is needed for the lamps.")
    for r, series in rounds.items():
        short = [s for s in series if len(s) != usual]
        if short:
            trouble.append(f"{r}: {len(short)} series are not complete, the first is {short[0][0]['path'].name} with {len(short[0])} photos. They are left out.")
        if len({round(math.log2(s[0]['exposure']), 1) for s in series}) > 1:
            trouble.append(f"{r}: the exposure of photo A changes. That is allowed, but was probably not meant.")
    if len({s[0]["iso"] for s in every}) > 1:
        trouble.append(f"The ISO changes: {sorted({s[0]['iso'] for s in every})}.")
    with ProcessPoolExecutor(args.threads) as pool:
        seen = dict(zip([s[0]["path"] for s in whole], pool.map(look, [(s, camera) for s in whole])))
    typical = float(np.median([v["sharp"] for v in seen.values()]))
    for r, series in rounds.items():
        s = [x for x in series if len(x) == usual]
        if not s:
            continue
        v = [seen[x[0]["path"]] for x in s]
        blurred = [x[0]["path"].name for x, y in zip(s, v) if y["sharp"] < 0.4 * typical]
        lamps = [x[-1]["path"].name for x, y in zip(s, v) if y["blob"] > 2e-5]
        print(f"  {r}: {len(s)} series, median brightness of the photo for the walls {np.median([y['median'] for y in v]):.2f} of white, {100 * np.mean([y['white'] for y in v]):.1f}% of it white; "
              f"{sum(y['markers'] >= 3 for y in v)} with at least three markers")
        if blurred:
            trouble.append(f"{r}: {len(blurred)} photos look blurred: {', '.join(blurred[:5])}{' ...' if len(blurred) > 5 else ''}")
        if lamps:
            trouble.append(f"{r}: a lamp is plain white even in the darkest photo of {len(lamps)} series, for example {lamps[0]}. Make all photos of a series 2 to 4 times darker, or use a larger shade.")
        if np.median([y["median"] for y in v]) < 0.03:
            trouble.append(f"{r}: the photos for the walls are very dark.")
        if r != ROUNDS[2] and np.mean([y["white"] for y in v]) > 0.15:
            trouble.append(f"{r}: much of the photos for the walls is white. Make them darker.")
    table = [seen[x[0]["path"]]["markers"] for r in (ROUNDS[0], ROUNDS[3]) for x in rounds.get(r, []) if x[0]["path"] in seen]
    if table and np.mean([m >= 3 for m in table]) < 0.5:
        trouble.append("The markers can be read in fewer than half of the photos of the table: go closer, or print the sheet larger.")
    print("\n".join(["Found:"] + [f"  - {t}" for t in trouble]) if trouble else "Nothing is wrong with the photos.", flush=True)
    return {r: [x for x in s if len(x) == usual] for r, s in rounds.items()}, camera


def srgb_curve():
    c = np.arange(256) / 255
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


def tone_curve(series, most=60, blocks=120, smooth=1e3):
    """The camera's curve from 8-bit code to light (Debevec and Malik 1997), 1 at code 255. Uses smooth parts of the
    photos of each series only, where a hand that moves a little does not matter. What is smooth is the difference to
    sRGB: exposures a factor of 8 apart say nothing about waves of that period, and the curve itself bends too much."""
    rng = np.random.default_rng(0)
    pick = [series[i] for i in np.unique(np.linspace(0, len(series) - 1, most).astype(int))]
    Z, D = [], []
    for s in pick:
        code = [cv2.resize(read_picture(f["path"]), None, fx=0.5, fy=0.5, interpolation=cv2.INTER_AREA).astype(np.float32) for f in s]
        h, w = (n // 16 * 16 for n in code[0].shape[:2])
        tiles = [c[:h, :w].reshape(h // 16, 16, w // 16, 16, 3) for c in code]
        mean, dev = np.stack([t.mean((1, 3)) for t in tiles], -1), np.stack([t.std((1, 3)) for t in tiles], -1)   # rows, columns, colors, photos
        flat = (dev[..., 0] < 4) & (dev[..., 1] < 4)
        flat = np.argwhere(flat & (mean[..., 0] < 252) & (mean[..., 0] > 6) | flat & (mean[..., 1] > 40) & (mean[..., 1] < 245))
        if len(flat):
            # as many from the bright blocks as from the dark ones
            q = mean[flat[:, 0], flat[:, 1], flat[:, 2]]
            order = np.argsort(q[:, 1])
            k = order[np.unique(np.linspace(0, len(order) - 1, blocks).astype(int))]
            Z.append(q[k])
            D.append(np.repeat([[math.log(f["exposure"] / s[0]["exposure"]) for f in s]], len(k), 0))
    if not Z or sum(map(len, Z)) < 200:
        return None
    Z, D = np.concatenate(Z), np.concatenate(D)
    use = (Z > 2) & (Z < 250)
    w = np.where(use, np.minimum(Z, 255 - Z).clip(1, 60) / 60, 0)
    lo = np.clip(Z.astype(int), 0, 254)
    f = Z - lo
    base = np.log(np.maximum(srgb_curve(), 1e-4))
    D = D - (base[lo] * (1 - f) + base[lo + 1] * f)  # now g is the difference to sRGB
    for _ in range(5):  # robust: weights from the residuals
        # minimize over g and one brightness per block: sum of w (g(z) - log exposure - brightness)^2, brightness eliminated
        A, b = np.zeros((256, 256)), np.zeros(256)
        rows = np.repeat(np.arange(len(Z))[:, None], Z.shape[1], 1)
        J = np.zeros((len(Z), 256))
        for c, v in ((lo, 1 - f), (lo + 1, f)):
            np.add.at(J, (rows, c), w * v)
        W = np.maximum(w.sum(1), 1e-9)
        for (c1, v1) in ((lo, 1 - f), (lo + 1, f)):
            for (c2, v2) in ((lo, 1 - f), (lo + 1, f)):
                np.add.at(A, (c1, c2), w * v1 * v2)
            np.add.at(b, c1, w * v1 * D)
        A -= (J / W[:, None]).T @ J
        b -= J.T @ ((w * D).sum(1) / W)
        S = np.zeros((254, 256))
        i = np.arange(254)
        S[i, i], S[i, i + 1], S[i, i + 2] = 1, -2, 1
        A += smooth * len(Z) / 256 * S.T @ S
        A[128, 128] += 1e6 * len(Z)
        g = np.linalg.solve(A, b)
        value = g[lo] * (1 - f) + g[lo + 1] * f - D
        r = np.where(use, value - (np.where(use, w, 0) * value).sum(1, keepdims=True) / W[:, None], 0)
        scale = 1.5 * np.median(np.abs(r[use])) + 1e-3
        w = np.where(use, np.minimum(Z, 255 - Z).clip(1, 60) / 60 / (1 + (r / (2 * scale)) ** 2), 0)
    curve = np.maximum.accumulate(np.exp(g + base - g[255]))
    curve[0] = 0
    return curve


# --------------------------------------------------------------------------
# Where the photos were taken, in metres
# --------------------------------------------------------------------------

def rigid(im):
    pose = im.cam_from_world() if callable(im.cam_from_world) else im.cam_from_world
    return pose.matrix()


def name_of(series):
    """A name for a series that tells its round: the round's number and the first photo's name."""
    return f"{series['round'][0]}_{Path(series['files'][0]['path']).stem}"


def save_picture(job):
    camera, path, out = job
    cv2.imwrite(str(out), camera.picture(path)[..., ::-1], [cv2.IMWRITE_JPEG_QUALITY, 96])


def colmap(series, camera, work, threads):
    """COLMAP on photo A of every series: the reconstruction, one lens for all."""
    import pycolmap
    images, sparse, db = work / "images", work / "sparse", work / "database.db"
    if not (sparse / "cameras.bin").is_file():
        for d in (images, sparse):
            d.mkdir(parents=True, exist_ok=True)
        todo = [(camera, s["files"][0]["path"], images / f"{name_of(s)}.jpg") for s in series]
        with ProcessPoolExecutor(threads) as pool:
            list(pool.map(save_picture, [t for t in todo if not t[2].is_file()]))
        h, w = cv2.imread(str(todo[0][2])).shape[:2]
        focal = next((s["files"][0]["focal35"] / 43.27 * math.hypot(w, h) for s in series if s["files"][0]["focal35"]), None)  # else COLMAP guesses
        db.unlink(missing_ok=True)
        reader = pycolmap.ImageReaderOptions(camera_model="OPENCV", camera_params=f"{focal},{focal},{w / 2},{h / 2},0,0,0,0" if focal else "")
        find = pycolmap.FeatureExtractionOptions(max_image_size=2000, num_threads=threads)
        find.sift.max_num_features, find.sift.peak_threshold = 6000, 0.004
        print("COLMAP: features ...", flush=True)
        pycolmap.extract_features(db, images, camera_mode=pycolmap.CameraMode.SINGLE, reader_options=reader, extraction_options=find)
        print("COLMAP: matches ...", flush=True)
        pycolmap.match_exhaustive(db, matching_options=pycolmap.FeatureMatchingOptions(num_threads=threads))
        print("COLMAP: poses ...", flush=True)
        (work / "maps").mkdir(exist_ok=True)
        maps = pycolmap.incremental_mapping(db, images, work / "maps", options=pycolmap.IncrementalPipelineOptions(num_threads=threads, random_seed=1))
        if not maps:
            raise SystemExit("COLMAP found no poses: the photos need more overlap and more visible detail")
        best = max(maps.values(), key=lambda m: m.num_reg_images())
        # Once more with the principal point free: phones do not have it in the middle.
        pycolmap.bundle_adjustment(best, pycolmap.BundleAdjustmentOptions(refine_principal_point=True))
        best.write(sparse)
    return pycolmap.Reconstruction(sparse)


def through_lens(cam, X, w2c):
    """Pixels of the points X, N x 3, and their depths; the first pixel's centre is at (0.5, 0.5)."""
    fx, fy, cx, cy, k1, k2, p1, p2 = cam
    q = X @ w2c[:, :3].T + w2c[:, 3]
    x, y = q[:, 0] / q[:, 2], q[:, 1] / q[:, 2]
    r2 = x * x + y * y
    d = 1 + r2 * (k1 + r2 * k2)
    return np.stack([fx * (x * d + 2 * p1 * x * y + p2 * (r2 + 2 * x * x)) + cx, fy * (y * d + 2 * p2 * x * y + p1 * (r2 + 2 * y * y)) + cy], 1), q[:, 2]


def on_table(xy_mm):
    """Points of the marker sheet, in mm from its lower left corner, in the world."""
    x, y = np.atleast_2d(np.asarray(xy_mm, float)).T
    return np.stack([(x - 148.5) / 1000, np.full(len(x), TABLE), (105 - y) / 1000], 1)


def marker_corners():
    h = SHEET["marker_mm"] / 2
    return {int(i): on_table([(x - h, y + h), (x + h, y + h), (x + h, y - h), (x - h, y - h)]) for i, (x, y) in SHEET["markers"].items()}


def fit_sheet(rec, images, threads):
    """Scale, rotation and shift from COLMAP's world to metres, from the corners of the markers in all photos."""
    from scipy.optimize import least_squares
    from scipy.spatial.transform import Rotation
    cam = np.array(next(iter(rec.cameras.values())).params)
    ims = [im for im in rec.images.values() if im.has_pose]
    with ProcessPoolExecutor(threads) as pool:
        found = list(pool.map(markers_in, [images / im.name for im in ims]))
    where, seen = marker_corners(), []
    K = np.array([[cam[0], 0, cam[2] - 0.5], [0, cam[1], cam[3] - 0.5], [0, 0, 1]])
    for im, marks in zip(ims, found):
        w2c = rigid(im)
        for i, c in marks.items():
            for k in range(4):
                seen.append((i, k, w2c, c[k]))
    by = {}
    for i, k, w2c, c in seen:
        by.setdefault((i, k), []).append((w2c, c))
    X, Y = [], []
    for (i, k), views in by.items():  # each corner in COLMAP's world
        if len(views) < 3:
            continue
        pts = cv2.undistortPoints(np.array([c for _, c in views], np.float64).reshape(-1, 1, 2) - 0.5, K, cam[4:8]).reshape(-1, 2)
        P = [w for w, _ in views]
        keep, x = np.ones(len(P), bool), None
        for _ in range(6):
            A = np.concatenate([[p[0] * P[j][2] - P[j][0], p[1] * P[j][2] - P[j][1]] for j, p in enumerate(pts) if keep[j]])
            v = np.linalg.svd(A)[2][-1]
            x = v[:3] / v[3]
            off = np.array([np.linalg.norm(through_lens(cam, x[None], w)[0][0] - c) for w, c in views])
            new = off < max(3.0, 2.5 * np.median(off))
            if new.sum() < 3 or (new == keep).all():
                break
            keep = new
        X.append(x)
        Y.append(where[i][k])
    if len(X) < 8:
        raise SystemExit("The marker sheet was found in too few photos to tell the scale.")
    X, Y = np.array(X), np.array(Y)
    keep = np.ones(len(X), bool)
    for _ in range(5):  # the similarity between both (Umeyama 1991), without corners that do not fit
        a, b = X[keep] - X[keep].mean(0), Y[keep] - Y[keep].mean(0)
        U, D, Vt = np.linalg.svd(b.T @ a)
        F = np.diag([1, 1, np.sign(np.linalg.det(U @ Vt))])
        R = U @ F @ Vt
        s = (D * np.diag(F)).sum() / (a ** 2).sum()
        t = Y[keep].mean(0) - s * R @ X[keep].mean(0)
        off = np.linalg.norm(s * X @ R.T + t - Y, axis=1)
        keep = off < max(0.002, 3 * np.median(off))
    # Then all corners in all photos at once: their distance in pixels.
    obs = [(i, k, w, c) for i, k, w, c in seen]
    P, C, Z = np.array([w for *_, w, _ in obs]), np.array([c for *_, c in obs]), np.array([where[i][k] for i, k, _, _ in obs])

    def residual(p):
        x = (Z - p[4:7]) @ Rotation.from_rotvec(p[1:4]).as_matrix() / math.exp(p[0])   # into COLMAP's world
        q = np.einsum("nij,nj->ni", P[:, :, :3], x) + P[:, :, 3]
        return (through_lens(cam, q, np.eye(3, 4))[0] - C).ravel()

    fit = least_squares(residual, np.concatenate([[math.log(s)], Rotation.from_matrix(R).as_rotvec(), t]), loss="soft_l1", f_scale=0.5)
    off = np.linalg.norm(residual(fit.x).reshape(-1, 2), axis=1)
    p, sd = fit.x, np.sqrt(np.diag(np.linalg.inv(fit.jac.T @ fit.jac)) * np.median(off) ** 2)
    print(f"Marker sheet: {len(obs)} corners in {len({id(w) for *_, w, _ in obs})} photos, off by {np.median(off):.2f} pixels (median); scale known to {100 * 2 * sd[0]:.2f}%", flush=True)
    return math.exp(p[0]), Rotation.from_rotvec(p[1:4]).as_matrix(), p[4:7]


def markers_in(path):
    return find_markers(cv2.imread(str(path), cv2.IMREAD_GRAYSCALE))


def poses(args, rounds, camera):
    """Where every series was taken: work/poses.json."""
    out = args.work / "poses.json"
    if out.is_file():
        return json.loads(out.read_text())
    series = [{"round": r, "files": s} for r, x in rounds.items() for s in x]
    rec = colmap(series, camera, args.work / "colmap", args.threads)
    s, R, t = fit_sheet(rec, args.work / "colmap" / "images", args.threads)
    s *= args.bar / SHEET["scale_bar_mm"]
    t = t * [args.bar / SHEET["scale_bar_mm"], 1, args.bar / SHEET["scale_bar_mm"]]
    cam, names = next(iter(rec.cameras.values())), {im.name: im for im in rec.images.values() if im.has_pose}
    points = {i: s * R @ p.xyz + t for i, p in rec.points3D.items() if p.error < 2 and p.track.length() >= 3}
    result = {"lens": [float(x) for x in cam.params], "width": cam.width, "height": cam.height, "photos": []}
    np.savez_compressed(args.work / "points.npz", ids=np.array(list(points)), points=np.array(list(points.values()), np.float32))
    row = {i: k for k, i in enumerate(points)}
    for x in series:
        im = names.get(f"{name_of(x)}.jpg")
        if im is None:
            continue
        w2c = rigid(im)
        c2w = np.eye(4)
        c2w[:3, :3], c2w[:3, 3] = R @ w2c[:, :3].T, s * R @ (-w2c[:, :3].T @ w2c[:, 3]) + t
        marks = [(row[p.point3D_id], *p.xy) for p in im.points2D if p.has_point3D() and p.point3D_id in row]
        np.savez_compressed(args.work / "colmap" / f"{name_of(x)}.npz", points=np.array([m[0] for m in marks], np.int32), pixels=np.array([m[1:] for m in marks], np.float32))
        result["photos"].append({"name": name_of(x), "round": x["round"], "c2w": c2w.tolist(),
                                 "files": [{"path": str(f["path"]), "exposure": f["exposure"]} for f in x["files"]]})
    for r in ROUNDS:
        there, placed = sum(x["round"] == r for x in series), sum(p["round"] == r for p in result["photos"])
        if there:
            print(f"  {r}: {placed} of {there} series placed", flush=True)
    height = [p["c2w"][1][3] for p in result["photos"]]
    print(f"The camera was {min(height):.2f} to {max(height):.2f} m high if the table is {TABLE} m, and {rec.compute_mean_reprojection_error():.2f} pixels off on average", flush=True)
    out.write_text(json.dumps(result))
    return result


# --------------------------------------------------------------------------
# One HDR photo per series
# --------------------------------------------------------------------------

class Pinhole:
    """The view that every photo is turned into: no distortion, the principal point in the middle, no empty corners.
    With aim, a rotation of the photo's camera, and focal it is a detail of the photo, seen from the same place."""

    def __init__(self, lens, size, width, aim=None, focal=None):
        self.lens, self.size, self.aim = np.array(lens, float), size, aim  # the lens at the size COLMAP saw
        self.w, self.h = width, int(round(width * size[1] / size[0] / 8)) * 8
        if focal:
            self.f = focal
            return
        lo, hi = 0.5, 3.0  # the focal length in units of the photo's own: the smallest that shows nothing beyond the photo
        for _ in range(40):
            mid = (lo + hi) / 2
            self.f = mid * self.lens[0] * width / size[0]
            edge = np.concatenate([np.stack([np.linspace(0, self.w, 50), np.full(50, y)], 1) for y in (0, self.h)] + [np.stack([np.full(50, x), np.linspace(0, self.h, 50)], 1) for x in (0, self.w)])
            p = self.source(edge)
            inside = (p > 0.5).all() and (p[:, 0] < size[0] - 0.5).all() and (p[:, 1] < size[1] - 0.5).all()
            lo, hi = (lo, mid) if inside else (mid, hi)
        self.f = hi * self.lens[0] * width / size[0]

    def source(self, p, turn=None):
        """Where the photo shows what this view shows at p; turn: how the camera was turned against the first photo of the series."""
        X = np.concatenate([(p - [self.w / 2, self.h / 2]) / self.f, np.ones((len(p), 1))], 1)
        if turn is not None:
            X = X @ turn
        if self.aim is not None:
            X = X @ self.aim.T
        return through_lens(self.lens, X, np.eye(3, 4))[0]

    def maps(self, k, size, corners, turn=None, step=16):
        """cv2.remap's maps for a view k times as large, from a photo of this size, and the light that the lens lets
        through there. Computed at every 16th pixel: between them all three are straight to 0.01 pixels."""
        h, w = int(self.h * k), int(self.w * k)
        y, x = np.mgrid[0:h + step:step, 0:w + step:step]
        p = self.source(np.stack([(x.ravel() + 0.5) / k, (y.ravel() + 0.5) / k], 1), turn)
        coarse = np.stack([p[:, 0] * size[0] / self.size[0] - 0.5, p[:, 1] * size[1] / self.size[1] - 0.5, dark_corners(p, self.size, corners)], 1)
        u, v = np.meshgrid(np.arange(w, dtype=np.float32) / step, np.arange(h, dtype=np.float32) / step)
        return cv2.split(cv2.remap(coarse.reshape(*x.shape, 3).astype(np.float32), u, v, cv2.INTER_LINEAR))


def dark_corners(p, size, k):
    """How much of the light the lens lets through at p."""
    r2 = ((p[..., 0] - size[0] / 2) ** 2 + (p[..., 1] - size[1] / 2) ** 2) / (size[0] ** 2 / 4 + size[1] ** 2 / 4)
    return np.exp(r2 * (k[0] + r2 * (k[1] + r2 * k[2])))


def at_points(job):
    """The light of a photo at the points that COLMAP matched in it."""
    camera, path, marks, size = job
    im, clip = camera.linear(path)
    p = marks * [im.shape[1] / size[0], im.shape[0] / size[1]] - 0.5
    x, y = (p[:, i].astype(np.float32).reshape(-1, 1) for i in (0, 1))
    look = lambda a: cv2.remap(a, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE).reshape(len(p), -1)
    return look(cv2.GaussianBlur(im, (0, 0), 2.0)), look(cv2.dilate(clip.astype(np.float32), np.ones((5, 5))))[:, 0] > 0


def lens_shading(P, camera, args):
    """What the camera leaves of its lens's dark corners, from points that many photos show at different places: the
    same point is as bright everywhere (Goldman and Chen 2005). Also how much the brightness changes between photos."""
    size, jobs, tracks, where = (P["width"], P["height"]), [], [], []
    photos = [p for p in P["photos"] if p["round"] != ROUNDS[3]]
    for p in photos:
        d = np.load(args.work / "colmap" / f"{p['name']}.npz")
        jobs.append((camera, Path(p["files"][0]["path"]), d["pixels"].astype(float), size))
        tracks.append(d["points"])
        where.append(d["pixels"])
    with ProcessPoolExecutor(args.threads) as pool:
        got = list(pool.map(at_points, jobs))
    photo = np.repeat(np.arange(len(tracks)), [len(t) for t in tracks])
    t, xy, light, clip = np.concatenate(tracks), np.concatenate(where).astype(float), np.concatenate([g[0] for g in got]), np.concatenate([g[1] for g in got])
    ok = ~clip & (light.min(1) > 0.01) & (light.max(1) < 0.9)
    t, xy, photo, v = t[ok], xy[ok], photo[ok], np.log(light[ok])
    many = np.bincount(t, minlength=t.max() + 1)[t] >= 4
    t, xy, photo, v = t[many], xy[many], photo[many], v[many]
    t = np.unique(t, return_inverse=True)[1]
    r2 = ((xy - np.array(size) / 2) ** 2).sum(1) / (size[0] ** 2 / 4 + size[1] ** 2 / 4)
    B, w, y = np.stack([r2, r2 ** 2, r2 ** 3], 1), np.ones(len(t)), v.mean(1)
    mean = lambda a: (np.bincount(t, w * a) / np.maximum(np.bincount(t, w), 1e-9))[t]
    for _ in range(12):
        C, z = B - np.stack([mean(b) for b in B.T], 1), y - mean(y)
        k = np.linalg.solve((C * w[:, None]).T @ C + 1e-3 * len(t) * np.diag([1e-4, 1e-3, 1e-2]), (C * w[:, None]).T @ z)
        r = z - C @ k
        w = 1 / (1 + (r / (1.5 * np.median(np.abs(r)) + 1e-4)) ** 2)
    rest = v - B @ k[:, None] - np.stack([mean(a - B @ k) for a in v.T], 1)
    drift = np.array([np.median(rest[photo == i], 0) if (photo == i).sum() > 30 else np.full(3, np.nan) for i in range(len(photos))])
    level, color = np.nanstd(drift.mean(1)), np.nanstd(drift - drift.mean(1, keepdims=True))
    print(f"Corners: {100 * (1 - dark_corners(np.zeros(2), size, k)):.0f}% darker than the middle. From photo to photo the brightness changes by {100 * level:.1f}% and the color by {100 * color:.1f}%", flush=True)
    if level > 0.05 or color > 0.03:
        print("  - That is much: was the exposure or the white balance automatic, or does a lamp flicker?", flush=True)
    return k.tolist()


def turn_of(w):
    return cv2.Rodrigues(np.asarray(w, float))[0]


def align(ref, ref_ok, im, im_ok, f, start=np.zeros(3)):
    """How much the camera turned between two photos of a series, from their light on the same scale: rotation vector,
    and the brightness of the second against the first. A hand moves too little within a series to see more than that."""
    w, gain = np.array(start, float), 0.0
    floor = 0.04 * float(np.median(ref[ref_ok])) if ref_ok.any() else 0.01
    for k in (8, 4, 2):
        small = lambda a: cv2.resize(a, (a.shape[1] // k, a.shape[0] // k), interpolation=cv2.INTER_AREA)
        a, b, ma, mb = small(ref), small(im), small(ref_ok.astype(np.float32)) > 0.99, small(im_ok.astype(np.float32))
        a, b = np.log(np.maximum(a, 0) + floor), np.log(np.maximum(b, 0) + floor)
        h, wd = a.shape
        y, x = np.mgrid[0:h, 0:wd]
        rays = np.stack([(x + 0.5 - wd / 2) * k / f, (y + 0.5 - h / 2) * k / f, np.ones((h, wd))], -1).reshape(-1, 3)

        def warp(v):
            q = rays @ turn_of(v)
            return (q[:, 0] / q[:, 2] * f / k + wd / 2 - 0.5).reshape(h, wd).astype(np.float32), (q[:, 1] / q[:, 2] * f / k + h / 2 - 0.5).reshape(h, wd).astype(np.float32)

        gx, gy = cv2.Sobel(a, cv2.CV_32F, 1, 0, scale=1 / 8), cv2.Sobel(a, cv2.CV_32F, 0, 1, scale=1 / 8)
        for _ in range(12):
            u, v = warp(w)
            r = cv2.remap(b, u, v, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) - a - gain
            ok = ma & (cv2.remap(mb, u, v, cv2.INTER_LINEAR, borderValue=0) > 0.99)
            if ok.sum() < 200:
                break
            J = [gx * (du - u) / 1e-4 + gy * (dv - v) / 1e-4 for du, dv in (warp(w + 1e-4 * e) for e in np.eye(3))]
            J = np.stack([j[ok] for j in J] + [-np.ones(ok.sum())], 1).astype(float)
            r = r[ok].astype(float)
            W = 1 / (1 + (r / (2 * np.median(np.abs(r)) + 1e-3)) ** 2)
            step = np.linalg.solve((J * W[:, None]).T @ J + 1e-6 * np.eye(4), -(J * W[:, None]).T @ r)
            w, gain = w + step[:3], gain + step[3]
            if np.abs(step[:3]).max() * f / k < 0.01:
                break
    return w, math.exp(gain)


def merge(job):
    """One series as an HDR photo and an ordinary one through the pinhole, both in units of the first photo's white."""
    camera, view, photo, corners, unit, scale, k = job
    light, weight, turn, report, before = 0, 0, np.zeros(3), [], None
    small = 800 / view.w                                                    # the photos are aligned at this size
    shrink = lambda a: cv2.resize(a, (int(view.w * small), int(view.h * small)), interpolation=cv2.INTER_AREA)
    for j, f in enumerate(photo["files"]):
        im, clip = camera.linear(Path(f["path"]))
        size, clip = im.shape[1::-1], cv2.dilate(clip.astype(np.float32), np.ones((3, 3)))
        e = scale[j] * photo["files"][0]["exposure"] / unit                 # brightness against the first photo of a usual series

        def through(k, turn):
            x, y, light = view.maps(k, size, corners, turn_of(turn))
            got = cv2.remap(im, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            return got / light[..., None], cv2.remap(clip, x, y, cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE) < 0.01

        if j:
            got, ok = through(small, turn)
            step, gain = align(*before, got.mean(-1) / e, ok, view.f * small)
            if np.linalg.norm(step) < math.radians(3):
                turn = cv2.Rodrigues(turn_of(step) @ turn_of(turn))[0].ravel()
            report.append([math.degrees(np.linalg.norm(turn)), gain])
        got, ok = through(k, turn)
        before = shrink(got.mean(-1)) / e, shrink(ok.astype(np.float32)) > 0.99
        x, top = got / e, got.max(-1)
        if j == 0:
            plain = np.where(ok[..., None], x, np.maximum(x, 1 / e))
        w = e * e / (np.maximum(top, 0) / 5000 + 4e-7)                      # photons, and a little noise of its own
        if j + 1 < len(photo["files"]):
            w = w * np.clip((0.95 - top) / 0.15, 0, 1) * ok
        light, weight = light + x * w[..., None], weight + w
    out = light / np.maximum(weight, 1e-12)[..., None]
    halve = lambda a: a.reshape(a.shape[0] // k, k, a.shape[1] // k, k, -1).mean((1, 3))
    return halve(np.maximum(out, 0)).astype(np.float32), halve(np.clip(plain, 0, 1)).astype(np.float32), 1 - float(ok.mean()), report


def close_up(lens, size, c2w, radius=0.17, width=800):
    """The part of a photo around the real objects, upright, as a pinhole; and its pose."""
    d = on_table(np.mean(list(SHEET["crosses"].values()), 0))[0] + (0, 0.03, 0) - c2w[:3, 3]
    z = d / np.linalg.norm(d)
    x = np.cross(z, (0, 1, 0)) / np.linalg.norm(np.cross(z, (0, 1, 0)))
    R = np.stack([x, np.cross(z, x), z], 1)                                  # right, down, forward
    M = np.eye(4)
    M[:3, :3], M[:3, 3] = R, c2w[:3, 3]
    h = round(width * size[1] / size[0] / 2)                                 # half the height
    return Pinhole(lens, size, width, c2w[:3, :3].T @ R, h * math.sqrt(d @ d - radius ** 2) / radius), M


def lamp_points(poses, images, view, points):
    """Points on the surface of everything far brighter than white, and for each photo which of them it sees.
    COLMAP finds nothing on an evenly white lamp, and a training that starts without points there leaves the lamp out
    and shows the wall behind it. A place belongs to a lamp if nearly all photos with a view of it see it bright."""
    from scipy import ndimage
    k, brightest = 2, max(float(im.max()) for im in images)
    level = max(3.0, 0.05 * brightest)
    shapes = [im.reshape(view.h // k, k, view.w // k, k, 3).mean((1, 3)).max(-1) > level for im in images]
    wide = [cv2.dilate(m.astype(np.uint8), np.ones((3, 3))) > 0 for m in shapes]
    use = [i for i, m in enumerate(shapes) if m.any()]
    if len(use) < 5:
        return np.zeros((0, 3)), [np.zeros(0, int)] * len(images)
    M = np.array(poses)

    def look(i, X):
        """Pixels and depths of X in photo i, and which are in the picture."""
        q = (X - M[i, :3, 3]) @ M[i, :3, :3]
        z = np.where(q[:, 2] > 0.1, q[:, 2], np.nan)
        with np.errstate(invalid="ignore"):
            u, v = np.floor((view.f * q[:, 0] / z + view.w / 2) / k), np.floor((view.f * q[:, 1] / z + view.h / 2) / k)
        ok = (u >= 1) & (v >= 1) & (u < view.w // k - 1) & (v < view.h // k - 1)
        return np.nan_to_num(u).astype(int), np.nan_to_num(v).astype(int), q[:, 2], ok

    def agreement(X, shapes):
        """The share of the photos with a view of X that see it bright; 0 if they are few or all look from one side."""
        seen, bright, way = np.zeros(len(X)), np.zeros(len(X)), np.zeros((len(X), 3))
        for i in range(len(images)):
            u, v, _, ok = look(i, X)
            hit = ok.copy()
            hit[ok] = shapes[i][v[ok], u[ok]]
            d = X[hit] - M[i, :3, 3]
            seen, bright = seen + ok, bright + hit
            way[hit] += d / np.linalg.norm(d, axis=1, keepdims=True)
        return np.where((bright >= 6) & (np.linalg.norm(way, axis=1) < 0.97 * bright), bright / np.maximum(seen, 1), 0)

    lo, hi = np.percentile(points, 1, axis=0) - 0.4, np.percentile(points, 99, axis=0) + 0.4
    step = max(0.05, float(np.max(hi - lo)) / 160)
    axes = [np.arange(a, b, step) for a, b in zip(lo, hi)]
    found = agreement(np.stack(np.meshgrid(*axes, indexing="ij"), -1).reshape(-1, 3), wide).reshape([len(a) for a in axes])
    part, n = ndimage.label(found > 0.6, np.ones((3, 3, 3)))
    near, fine = np.stack(np.meshgrid(*[np.arange(-4, 4)] * 3, indexing="ij"), -1).reshape(-1, 3) + 0.5, step / 4   # finer, and one cell around
    X = []
    for i in range(1, n + 1):  # furniture hides a lamp from some photos, but from the same ones everywhere: nearly as many as the most must agree
        c = lo + np.argwhere(part == i) * step
        c = np.unique(np.round((c[:, None] + near * fine).reshape(-1, 3) / fine).astype(int), axis=0)
        share = agreement(c * fine, shapes)
        X.append(c[share > max(0.5, 0.93 * share.max())])
    X = np.unique(np.concatenate(X), axis=0) if X else np.zeros((0, 3), int)
    if not len(X):
        return np.zeros((0, 3)), [np.zeros(0, int)] * len(images)
    whole = {tuple(x) for x in X}
    edge = np.array([any((a + i, b + j, c + n) not in whole for i, j, n in ((1, 0, 0), (-1, 0, 0), (0, 1, 0), (0, -1, 0), (0, 0, 1), (0, 0, -1))) for a, b, c in X])
    X = X[edge] * fine
    sees = []
    for i in range(len(images)):  # the front of the lamps
        u, v, z, ok = look(i, X)
        ok[ok] = shapes[i][v[ok], u[ok]]
        front = np.full(((view.h // k) // 4 + 3, (view.w // k) // 4 + 3), np.inf)
        j = np.nonzero(ok)[0]
        np.minimum.at(front, (v[j] // 4 + 1, u[j] // 4 + 1), z[j])
        close = np.min([front[v[j] // 4 + 1 + a, u[j] // 4 + 1 + b] for a in (-1, 0, 1) for b in (-1, 0, 1)], 0)
        sees.append(j[z[j] < close + 2.5 * fine])
    print(f"Lamps: {n} brighter than {level:.0f} times white, {len(X)} points on their surfaces, seen in {sum(len(s) > 0 for s in sees)} photos", flush=True)
    return X, sees


def photos(args, P, camera):
    """The data sets for the training, and the HDR photos of the real objects."""
    from PIL import Image
    room = OUT / f"real_{args.room}"
    d = room / "trained" / "photos"
    d.mkdir(parents=True, exist_ok=True)
    (room / "objects").mkdir(exist_ok=True)
    size = (P["width"], P["height"])
    corners = lens_shading(P, camera, args)
    view = Pinhole(P["lens"], size, args.width)
    unit = float(np.median([p["files"][0]["exposure"] for p in P["photos"]]))
    steps = [float(np.median([p["files"][j]["exposure"] / p["files"][0]["exposure"] for p in P["photos"]])) for j in range(len(P["photos"][0]["files"]))]
    train, objects, roof = ([p for p in P["photos"] if p["round"] in r] for r in (ROUNDS[:3], ROUNDS[3:4], ROUNDS[4:]))
    # How far apart the exposures really are: a first pass over some series, whose photos should agree in brightness.
    some = train[::max(1, len(train) // 24)]
    with ProcessPoolExecutor(args.threads) as pool:
        got = list(pool.map(merge, [(camera, view, p, corners, unit, steps, 2) for p in some]))
        gains = np.median([[g for _, g in r[3]] for r in got], 0)
        real = [1.0] + (np.array(steps[1:]) * np.cumprod(gains)).tolist()
        print("Exposures below the first photo: " + ", ".join(f"{1 / b:.2f} times (the camera says {1 / a:.2f})" for a, b in zip(steps[1:], real[1:])), flush=True)
        done = list(pool.map(merge, [(camera, view, p, corners, unit, real, 2) for p in train]))
        near = [close_up(P["lens"], size, np.array(p["c2w"])) for p in objects + roof]
        fixed = list(pool.map(merge, [(camera, v, p, corners, unit, real, 2) for (v, _), p in zip(near, objects + roof)]))
    turns = np.array([[a for a, _ in r[3]] for r in done])
    spread = np.array([[g for _, g in r[3]] for r in done])
    print(f"The camera turned by {np.median(turns.max(1)):.2f} degrees within a series (median), at most {turns.max():.2f}; brightness of the darker photos within {100 * np.std(np.log(spread)):.1f}%", flush=True)
    lost = [p["name"] for p, r in zip(train, done) if r[2] > 1e-5]
    if lost:
        print(f"  - white even in the darkest photo of {len(lost)} series: their lamps are brighter than the capture will be", flush=True)
    data = np.load(args.work / "points.npz")
    each, rng = math.ceil(args.points / len(train)), np.random.default_rng(0)
    points, colors, frames = [], [], []
    lamps, sees = lamp_points([p["c2w"] for p in train], [r[0] for r in done], view, data["points"])
    for i, (p, (hdr, plain, _, _)) in enumerate(zip(train, done)):
        np.save(d / f"p{i:03d}.npy", hdr.astype(np.float16))
        Image.fromarray((255 * to_srgb(plain) + 0.5).astype(np.uint8)).save(d / f"p{i:03d}.png")
        c2w = np.array(p["c2w"])
        frames.append({"transform_matrix": (c2w @ np.diag([1.0, -1.0, -1.0, 1.0])).tolist(), "photo": p["name"]})
        X = data["points"][np.load(args.work / "colmap" / f"{p['name']}.npz")["points"]].astype(float)
        q = (X - c2w[:3, 3]) @ c2w[:3, :3]
        u, v = view.f * q[:, 0] / q[:, 2] + view.w / 2, view.f * q[:, 1] / q[:, 2] + view.h / 2
        ok = np.nonzero((q[:, 2] > 0.05) & (u >= 0) & (u < view.w) & (v >= 0) & (v < view.h))[0]
        extra = rng.choice(sees[i], min(len(sees[i]), each // 4), replace=False) if len(sees[i]) else np.zeros(0, int)
        k = ok[rng.choice(len(ok), each - len(extra), replace=len(ok) < each - len(extra))]
        points.append(np.concatenate([X[k], lamps[extra]]))
        colors.append(np.concatenate([hdr[v[k].astype(int), u[k].astype(int)], np.ones((len(extra), 3), np.float32)]))
    first = sum(p["round"] == ROUNDS[0] for p in train)
    for name, n in (("complete", len(train)), ("casual", first)):
        for hdr in (False, True):
            c = np.concatenate(colors[:n])
            write_points(d / f"{name}{'-hdr' * hdr}.ply", np.concatenate(points[:n]), np.clip(c if hdr else to_srgb(np.clip(c, 0, 1)), 0, 1))
            (d / f"{name}{'-hdr' * hdr}.json").write_text(json.dumps({
                "fl_x": view.f, "fl_y": view.f, "cx": view.w / 2, "cy": view.h / 2, "ply_file_path": f"{name}{'-hdr' * hdr}.ply",
                "frames": [{"file_path": f"p{i:03d}.{'npy' if hdr else 'png'}", **f} for i, f in enumerate(frames[:n])]}))
    np.save(d / "points.npy", np.unique(data["points"], axis=0))
    for i, (p, (hdr, *_)) in enumerate(zip(objects, fixed)):
        np.save(room / "objects" / f"o{i:02d}.npy", hdr.astype(np.float16))
    for i, (hdr, *_) in enumerate(fixed[len(objects):]):  # the folded sheet, for a figure
        np.save(room / "objects" / f"folded{i:02d}.npy", hdr.astype(np.float16))
    about = lambda name, v, c2w, p: {"file": name, "width": v.w, "height": v.h, "focal": v.f, "c2w": np.asarray(c2w).tolist(), "photo": p["name"]}
    (room / "objects" / "photos.json").write_text(json.dumps([about(f"o{i:02d}.npy", *v, p) for i, (p, v) in enumerate(zip(objects, near))]))
    table = [(about(f"p{i:03d}.npy", view, p["c2w"], p), r[0]) for i, (p, r) in enumerate(zip(train, done)) if p["round"] == ROUNDS[0]]
    light_on_paper(room / "paper.json", table, [(about("", *v, p), r[0]) for p, v, r in zip(roof, near[len(objects):], fixed[len(objects):])])
    bright = max(float(r[0].max()) for r in done)
    (room / "capture.json").write_text(json.dumps({"room": f"real_{args.room}", "exposure_stops": 0, "photos": len(train), "source": "own photos", "spot": [[0.0, TABLE, 0.05], 0.74, 0], "table": TABLE,
                                                   "exposures": real, "corners": corners, "brightest": bright}, indent=2) + "\n")
    print(f"{len(train)} photos of the room and {len(objects)} of the objects, {view.w} x {view.h}; the brightest pixel is {bright:.0f} times white", flush=True)


def into(view, X):
    """Pixels of the points X in a pinhole photo."""
    M = np.array(view["c2w"])
    q = (X - M[:3, 3]) @ M[:3, :3]
    return np.stack([view["focal"] * q[:, 0] / q[:, 2] + view["width"] / 2, view["focal"] * q[:, 1] / q[:, 2] + view["height"] / 2], 1)


def half_of_roof(facing, inner=0.7, n=15):
    """Points on the inner part of the half of the folded paper that faces this way, and its normal. Its lower edges are on
    the square of the marker sheet, so it stands at 45 degrees."""
    c, h, up = on_table(SHEET["roof"]["center"])[0], SHEET["roof"]["side"] / 2000, np.array([0.0, 1.0, 0.0])
    a, b = (v.reshape(-1, 1) * inner for v in np.meshgrid(np.linspace(-1, 1, n), np.linspace(-1, 1, n)))
    return c + h / 2 * ((1 + b) * facing + (1 - b) * up) + h * a * np.cross(up, facing), (facing + up) * 0.5 ** 0.5


def color_at(view, image, X, normal, least):
    """Median color of a matte surface at the points X, and how much it varies there. None if the photo does not show all
    of them, or if the surface is turned away: its normal and the direction to the camera have a cosine below `least`."""
    way, p = np.array(view["c2w"])[:3, 3] - X.mean(0), into(view, X)
    if way @ normal < least * np.linalg.norm(way) or (p < 1).any() or (p > (view["width"] - 1, view["height"] - 1)).any():
        return None
    c = cv2.remap(image.astype(np.float32), *np.float32(p.T - 0.5), cv2.INTER_LINEAR).reshape(-1, 3)
    m = np.median(c, 0)
    return m, float(np.abs(c / np.maximum(m, 1e-6) - 1).mean())


def light_on_paper(path, table, roof):
    """The color of white paper, lying and folded, from HDR photos (view, image) of round 1 and of round 5."""
    blank = on_table([(x, y) for x in np.linspace(122, 195, 12) for y in np.linspace(62, 143, 12)])  # the middle of the marker sheet
    flat = [c[0] for v, im in table if (c := color_at(v, im, blank, (0, 1, 0), 0.5))]
    out = {"flat": {"center": blank.mean(0).tolist(), "color": np.median(flat, 0).tolist()}} if flat else {}
    if flat:
        print(f"White paper on the table: {np.round(out['flat']['color'], 3)} in {len(flat)} photos, which agree to {100 * np.std(np.array(flat)[:, 1]) / np.median(flat, 0)[1]:.1f}%", flush=True)
    if len(roof) > 1:
        around = np.array([(1.0, 0, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1)])
        seen = [[color_at(v, im, *half_of_roof(f), 0.25) for f in around] for v, im in roof]
        # The fold runs one way in the first photos and across in the others. Seen the wrong way, a half is not evenly bright.
        uneven = np.array([[np.mean([c[1] for c in (s[k], s[k + 2]) if c] or [1.0]) for k in (0, 1)] for s in seen])
        n = len(roof)
        cost, turned, first = min((sum(uneven[i, (first + (i >= turned)) % 2] for i in range(n)), turned, first) for turned in range(1, n) for first in (0, 1))
        colors = [[seen[i][k][0] for i in range(n) if (first + (i >= turned)) % 2 == k % 2 and seen[i][k]] for k in range(4)]
        if all(colors):
            out["folded"] = {"center": on_table(SHEET["roof"]["center"])[0].tolist(), "facing": around.tolist(), "color": [np.mean(c, 0).tolist() for c in colors]}
            print(f"Folded, its halves: {', '.join(f'{np.mean(c, 0)[1]:.3f}' for c in colors)} (green; to +x, +z, -x, -z), even to {100 * cost / n:.1f}%; turned after photo {turned}", flush=True)
        else:
            print("Some half of the folded paper is in no photo of round 5: one series from each side, and again after a quarter turn", flush=True)
    path.write_text(json.dumps(out, indent=1) + "\n")


def write_points(path, points, colors):
    rec = np.zeros(len(points), [("p", "<f4", 3), ("c", "u1", 3)])
    rec["p"], rec["c"] = points, (255 * colors + 0.5).astype(np.uint8)
    with open(path, "wb") as f:
        f.write((f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\n" + "".join(f"property float {k}\n" for k in "xyz") +
                 "".join(f"property uchar {k}\n" for k in ("red", "green", "blue")) + "end_header\n").encode())
        f.write(rec.tobytes())


# --------------------------------------------------------------------------
# Virtual objects against the real ones
# --------------------------------------------------------------------------

class Objects:
    """The white ball on cross A, the box on B and the silver ball on C, in metres; the box stands on its first two sizes."""

    def __init__(self, balls, box):
        self.r, self.box = (balls[0] / 2000, balls[1] / 2000), np.array(box) / 1000
        a, b, c = (on_table(SHEET["crosses"][k])[0] for k in "ABC")
        self.p = np.array([a[0], a[2], b[0], b[2], 0.0, c[0], c[2]])         # x and z of each, and how the box is turned
        self.color = np.array([[0.8, 0.8, 0.8], [0.5, 0.4, 0.3], [0.85, 0.85, 0.85]])

    def balls(self, p):
        return [(np.array([p[0], TABLE + self.r[0], p[1]]), self.r[0]), (np.array([p[5], TABLE + self.r[1], p[6]]), self.r[1])]

    def box_frame(self, p):
        c, s = math.cos(p[4]), math.sin(p[4])
        return np.array([p[2], TABLE + self.box[2] / 2, p[3]]), np.array([[c, 0, s], [0, 1, 0], [-s, 0, c]]), np.array([self.box[0], self.box[2], self.box[1]]) / 2

    def middles(self):
        (a, _), (c, _) = self.balls(self.p)
        return a, self.box_frame(self.p)[0], c

    def seen(self, eye, d, p=None):
        """What rays from the eye meet: 0 nothing, 1 the white ball, 2 the box, 3 the silver ball."""
        p = self.p if p is None else p
        best, which = np.full(len(d), np.inf), np.zeros(len(d), int)
        for (c, r), i in zip(self.balls(p), (1, 3)):
            b, dd = d @ (eye - c), (d * d).sum(1)
            disc = b * b - dd * ((eye - c) @ (eye - c) - r * r)
            t = np.where(disc > 0, (-b - np.sqrt(np.maximum(disc, 0))) / dd, np.inf)
            which, best = np.where((t > 0) & (t < best), i, which), np.where((t > 0) & (t < best), t, best)
        c, R, half = self.box_frame(p)
        o, q = (eye - c) @ R, d @ R
        with np.errstate(divide="ignore", invalid="ignore"):
            a, b = (-half - o) / q, (half - o) / q
        near, far = np.minimum(a, b).max(1), np.maximum(a, b).min(1)
        return np.where((near < far) & (near > 0) & (near < best), 2, which)

    def outline(self, i, eye, p, corners_of=None):
        """Points on the outline of object i as the eye sees it. corners_of: other parameters that decide which corners
        of the box are on it, to compare outlines point by point."""
        if i != 2:
            c, r = self.balls(p)[i // 2]
            v = c - eye
            far = np.linalg.norm(v)
            v, u = v / far, np.cross(v, (0, 1, 0))
            u /= np.linalg.norm(u)
            a = np.arange(0, 2 * math.pi, math.pi / 40)[:, None]
            return c - v * r * r / far + r * math.sqrt(1 - (r / far) ** 2) * (np.cos(a) * u + np.sin(a) * np.cross(u, v))
        signs = np.array([[x, y, z] for x in (-1, 1) for y in (-1, 1) for z in (-1, 1)])
        corners, base = (c + signs * half @ R.T for c, R, half in (self.box_frame(q) for q in (p, p if corners_of is None else corners_of)))
        flat = (base - eye) / np.linalg.norm(base.mean(0) - eye)
        n = flat.mean(0) / np.linalg.norm(flat.mean(0))
        u = np.cross(n, (0, 1, 0)) / np.linalg.norm(np.cross(n, (0, 1, 0)))
        xy = np.stack([flat @ u, flat @ np.cross(n, u)], 1) / (flat @ n)[:, None]
        hull = cv2.convexHull(xy.astype(np.float32), returnPoints=False).ravel()
        t = np.linspace(0, 1, 20, endpoint=False)[:, None]
        return np.concatenate([corners[a] * (1 - t) + corners[b] * t for a, b in zip(hull, np.roll(hull, -1))])

    def xml(self):
        """Materials and geometry for the renderer."""
        from capture_rooms import sphere
        color = lambda c: '<Color r="{:.4f}" g="{:.4f}" b="{:.4f}"/>'.format(*np.clip(c, 0.01, 0.98))
        mats = (f'<Lambertian name="own_white">{color(self.color[0])}</Lambertian><Lambertian name="own_box">{color(self.color[1])}</Lambertian>'
                f'<PBR name="own_silver">{color(self.color[2])}<Metallic value="1"/><Roughness value="0.05"/></PBR>')
        (a, ra), (c, rc) = self.balls(self.p)
        m, R, half = self.box_frame(self.p)
        P = lambda tag, v: '<{} x="{:.6f}" y="{:.6f}" z="{:.6f}"/>'.format(tag, *v)
        faces = []
        for k in range(3):
            for side in (-1, 1):
                u, v, n = (np.eye(3)[(k + j) % 3] for j in (1, 2, 0))
                if side < 0:
                    u, v = v, u
                q = m + R @ (side * half[k] * n - half * u - half * v)
                faces.append(f'<Quad>{P("Position", q)}{P("U", R @ (2 * half * u))}{P("V", R @ (2 * half * v))}<Material name="own_box"/></Quad>')
        return mats, "\n".join([sphere(a, ra, "own_white"), sphere(c, rc, "own_silver"), *faces])


def pixel_rays(view, k=1):
    """Eye and directions of the pixels of a picture k times smaller than a photo of the objects."""
    w, h, M = view["width"] // k, view["height"] // k, np.array(view["c2w"])
    y, x = np.mgrid[0:h, 0:w]
    d = np.stack([(x + 0.5 - w / 2) * k / view["focal"], (y + 0.5 - h / 2) * k / view["focal"], np.ones((h, w))], -1).reshape(-1, 3)
    return M[:3, 3], d @ M[:3, :3].T, (h, w)


def place(objects, views, images):
    """Moves the objects from their crosses to where their outlines are in the photos."""
    logs = [cv2.GaussianBlur(np.log(np.maximum(im.mean(-1), 0) + 0.02 * float(im.mean())).astype(np.float32), (0, 0), 1.2) for im in images]

    def fit(start):
        """The positions that fit best from this one, and how far the outlines are off."""
        objects.p = start.copy()
        for turn in range(25):
            A, b = offsets(turn)
            w = 1 / (1 + (b / (1.5 * np.median(np.abs(b)) + 0.2)) ** 2)
            step = np.linalg.solve((A * w[:, None]).T @ A + np.eye(7), (A * w[:, None]).T @ b)
            objects.p = objects.p + np.clip(step, -limit, limit)
            if turn > 6 and np.abs(step).max() < 2e-5:
                break
        return objects.p, np.abs(offsets(turn)[1])

    limit, steps = np.array([0.01] * 4 + [0.15] + [0.01] * 2), np.arange(-9, 9.01, 0.5)

    def offsets(turn):
        """How far outside its outline each object's edge is in the photos, and how the parameters move the outlines."""
        J, r = [], []
        for view, L in zip(views, logs):
            eye = np.array(view["c2w"])[:3, 3]
            for i in (1, 2, 3):
                p = into(view, objects.outline(i, eye, objects.p))
                t = np.roll(p, -1, 0) - np.roll(p, 1, 0)
                n = np.stack([t[:, 1], -t[:, 0]], 1) / np.maximum(np.linalg.norm(t, axis=1, keepdims=True), 1e-9)
                n *= np.sign(((p - p.mean(0)) * n).sum(1, keepdims=True))   # outward
                M = np.array(view["c2w"])
                ray = lambda q: np.concatenate([(q - [view["width"] / 2, view["height"] / 2]) / view["focal"], np.ones((len(q), 1))], 1) @ M[:3, :3].T
                free = (objects.seen(eye, ray(p + 3 * n)) == 0) & (objects.seen(eye, ray(p - 3 * n)) == i)
                free &= (p > 12).all(1) & (p[:, 0] < view["width"] - 12) & (p[:, 1] < view["height"] - 12)
                if free.sum() < 5:
                    continue
                q = p[free, None] + n[free, None] * steps[:, None]
                line = cv2.remap(L, (q[..., 0] - 0.5).astype(np.float32), (q[..., 1] - 0.5).astype(np.float32), cv2.INTER_LINEAR)
                edge = np.abs(np.gradient(line, axis=1)) * np.exp(-steps ** 2 / (2 * (6 if turn < 5 else 3) ** 2))
                k = edge[:, 1:-1].argmax(1) + 1
                sure = np.nonzero(edge.max(1) > 0.02)[0]
                e0, e1, e2 = (edge[sure, k[sure] + d] for d in (-1, 0, 1))
                off = steps[k[sure]] + 0.25 * (e0 - e2) / np.minimum(e0 - 2 * e1 + e2, -1e-9)
                col = []
                for j in range(7):
                    q2 = objects.p.copy()
                    q2[j] += 1e-4
                    col.append(((into(view, objects.outline(i, eye, q2, objects.p)) - p) * n).sum(1)[free][sure] / 1e-4)
                J.append(np.stack(col, 1))
                r.append(off)
        return np.concatenate(J), np.concatenate(r)

    start = objects.p.copy()                                                # the box may stand at any angle
    tries = [fit(start + np.array([0, 0, 0, 0, t, 0, 0])) for t in np.radians((0, -25, 25, 45))]
    objects.p, off = min(tries, key=lambda t: np.minimum(t[1], 3).mean())
    a, b, c = (on_table(SHEET["crosses"][k])[0][[0, 2]] for k in "ABC")
    away = [1000 * np.linalg.norm(objects.p[i] - x) for i, x in ((slice(0, 2), a), (slice(2, 4), b), (slice(5, 7), c))]
    print(f"The objects stand {away[0]:.1f}, {away[1]:.1f} and {away[2]:.1f} mm from their crosses, the box turned by {math.degrees(objects.p[4]):.1f} degrees; "
          f"their outlines are off by {np.median(off):.2f} pixels (median of {len(off)})", flush=True)
    return objects


def compare(args):
    """Renders the objects into the captures from where the photos of the real ones were taken, and measures both."""
    import csv
    import subprocess
    import common
    from capture_rooms import read_pfm, scene_xml
    from insertion_study import LUM, OURS, block_mean
    from real_rooms import field_xml
    from trained_rooms import kind
    room, work = OUT / f"real_{args.room}", OUT / f"real_{args.room}" / "objects"
    views = json.loads((work / "photos.json").read_text())
    images = [np.load(work / v["file"]).astype(np.float32) for v in views]
    objects, renderer, k = place(Objects(args.balls, args.box), views, images), common.find_renderer(None), 2
    small = [im.reshape(im.shape[0] // k, k, im.shape[1] // k, k, 3).mean((1, 3)) for im in images]
    seen, table = [], []
    for v in views:
        eye, d, shape = pixel_rays(v, k)
        seen.append(objects.seen(eye, d).reshape(shape))
        q = eye + d * ((TABLE - eye[1]) / d[:, 1])[:, None]                 # the table under the pixel
        centres = np.array([objects.p[:2], objects.p[2:4], objects.p[5:7]])
        table.append((np.min([np.hypot(q[:, 0] - c[0], q[:, 2] - c[1]) for c in centres], 0) < 0.10).reshape(shape) & (seen[-1] == 0))
    inside = [cv2.erode((s == i).astype(np.uint8), np.ones((5, 5))) > 0 for s in seen for i in (1, 2, 3)]
    inside = [inside[3 * n:3 * n + 3] for n in range(len(views))]
    out = common.RESULTS_DIR / "real_objects" / args.room
    out.mkdir(parents=True, exist_ok=True)
    fmt = lambda x: ",".join(f"{float(c):.7f}" for c in x)
    # Lights by what arrives where the objects stand, with them and without
    ours = [*OURS, "--field-sampler", "arrival", *(x for c in objects.middles() for x in ("--field-aim-at", fmt(c)))]

    def render(scene, view, extra, label, k=k):
        M, f = np.array(view["c2w"]), view["focal"]
        pfm = work / f"{label}.pfm"
        subprocess.run([str(x) for x in (renderer, "--scene", scene, "--width", view["width"] // k, "--look-from", fmt(M[:3, 3]), "--look-at", fmt(M[:3, 3] + M[:3, 2]), "--up", fmt(-M[:3, 1]),
                                         "--fov", 2 * math.degrees(math.atan(view["height"] / 2 / f)), "--no-denoise", "--quiet", "--out", work / f"{label}.png", "--pfm", pfm, *ours, *extra)],
                       check=True, capture_output=True)
        return read_pfm(pfm)

    def write(name):
        """The capture with the objects and without."""
        mats, geometry = objects.xml()
        field = field_xml(args.room, name, str(room / "trained" / name))
        aspect = lambda x: x.replace('<Aspect_ratio value="1.3333333"/>', f'<Aspect_ratio value="{views[0]["width"] / views[0]["height"]:.7f}"/>')
        for tag, xml in (("with", scene_xml(mats, field + geometry)), ("without", scene_xml("", field))):
            (work / f"{name}_{tag}.xml").write_text(aspect(xml))
        return work / f"{name}_with.xml", work / f"{name}_without.xml"

    def relit(scene, empty, view, seen):
        """How much more light the capture receives with the objects than without, as in insertion_study.py. At half
        the resolution, where it is seen past the objects."""
        light = lambda x: np.median([render(x, view, ("--field-receivers", "--receiver-clear", 0.1, "--samples", 16, "--seed", 100 + j), "e", 2 * k) @ LUM for j in range(5)], 0)
        e1, e0 = light(scene), light(empty)
        floor = max(0.02 * float(np.median(e0)), 1e-6)
        free = (seen.reshape(e0.shape[0], 2, e0.shape[1], 2) == 0).all((1, 3)).astype(np.float32)
        up = lambda a: cv2.resize(a.astype(np.float32), seen.shape[::-1], interpolation=cv2.INTER_LINEAR)
        weight = up(free)
        return np.where(weight > 0.05, up((e1 + floor) / (e0 + floor) * free) / np.maximum(weight, 0.05), 1)

    rows, shown = [], {}
    for name in args.captures:
        if name == args.captures[0]:  # the objects' colors are not known: those that fit best in the first capture
            for _ in range(2):
                scene, _ = write(name)
                fast = [render(scene, v, ("--samples", 32, "--seed", 5), "fit", 2 * k) for v in views]
                half = lambda x: x.reshape(x.shape[0] // 2, 2, x.shape[1] // 2, 2, -1).mean((1, 3))
                for i in range(3):
                    a, b = (np.concatenate([x[half(m[i].astype(float))[..., 0] == 1] for x, m in zip(y, inside)]) for y in ([half(x) for x in small], fast))
                    ok = a.max(1) < np.percentile(a.max(1), 95)              # without highlights
                    objects.color[i] = np.clip(objects.color[i] * a[ok].sum(0) / b[ok].sum(0), 0.01, 0.98)
            print("Colors that fit: " + "; ".join(f"{n} {', '.join(f'{c:.2f}' for c in x)}" for n, x in zip(("white ball", "box", "silver ball"), objects.color)), flush=True)
            (work / "placed.json").write_text(json.dumps({"materials": objects.xml()[0], "geometry": objects.xml()[1], "views": views}))  # for own_light.py
            np.savez_compressed(work / "seen.npz", *(s.astype(np.uint8) for s in seen))
        scene, empty = write(name)
        for n, v in enumerate(views):
            image, bare = (render(x, v, ("--time-budget", args.time, "--no-flip", "--seed", 11), "image") for x in (scene, empty))
            ratio = relit(scene, empty, v, seen[n])
            whole = np.where((seen[n] > 0)[..., None], image, image * ratio[..., None])
            shown.setdefault(n, {"photo": small[n]})[name] = whole
            for i, what in enumerate(("white ball", "box", "silver ball")):
                (a, m), (b, _) = block_mean(whole, inside[n][i]), block_mean(small[n], inside[n][i])
                if m.sum() < 5:
                    continue
                rows.append({"capture": name, "photo": n, "part": what, "brightness": float(a[m].sum() / b[m].sum()), "error": float(((a - b) ** 2 / (b ** 2 + 0.01)).mean(-1)[m].mean()), "pixels": int(inside[n][i].sum())})
            m = table[n]
            real = (small[n] @ LUM)[m] / np.maximum((bare @ LUM)[m], 1e-6)   # what the real objects did to the table
            for what, x in (("table, relit", ratio[m]), ("table, as captured", np.ones(m.sum()))):
                rows.append({"capture": name, "photo": n, "part": what, "brightness": float(x.sum() / real.sum()), "error": float(np.median(np.abs(x - real))), "pixels": int(m.sum())})
        for what in dict.fromkeys(r["part"] for r in rows):
            r = [x for x in rows if x["capture"] == name and x["part"] == what]
            print(f"{name:14s} {what:18s} {np.average([x['brightness'] for x in r], weights=[x['pixels'] for x in r]):.2f} times as bright as in the photos, "
                  f"{'median error of the ratio' if 'table' in what else 'relMSE of 4x4 blocks'} {np.average([x['error'] for x in r], weights=[x['pixels'] for x in r]):.4f}", flush=True)
    with open(out / "table.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    level = 0.6 / float(np.median(np.concatenate([im[s == 1].max(-1) for im, s in zip(small, seen)])))
    for n in args.show:
        strip = np.concatenate([shown[n][x] for x in ("photo", *args.captures)], 1)
        cv2.imwrite(str(out / f"objects_{n:02d}.png"), (255 * to_srgb(np.clip(strip * level, 0, 1)) + 0.5).astype(np.uint8)[..., ::-1])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("photos", type=Path)
    ap.add_argument("--room", default="mine")
    ap.add_argument("--steps", nargs="+", choices=("check", "poses", "photos", "compare"), default=["check", "poses", "photos"])
    ap.add_argument("--bar", type=float, default=100.0, help="what the 100 mm scale on the printed marker sheet really measures, in mm")
    ap.add_argument("--width", type=int, default=800, help="of the photos for the training")
    ap.add_argument("--points", type=int, default=30000, help="starting points for the training")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--balls", type=float, nargs=2, default=(80, 80), help="diameters of the white and of the silver ball, in mm")
    ap.add_argument("--box", type=float, nargs=3, default=(70, 70, 70), help="width, depth and height of the box, in mm")
    ap.add_argument("--captures", nargs="+", default=["complete-hdr", "complete"], help="for compare; the colors of the objects are fitted in the first")
    ap.add_argument("--time", type=float, default=15, help="seconds per render of compare")
    ap.add_argument("--show", type=int, nargs="*", default=[0, 4, 8], help="photos of the objects to save pictures of")
    args = ap.parse_args()
    args.work = OUT / f"real_{args.room}" / "poses"
    args.work.mkdir(parents=True, exist_ok=True)
    cv2.setNumThreads(1)
    if args.steps == ["compare"]:
        return compare(args)
    rounds, camera = check(args)
    if "poses" in args.steps or "photos" in args.steps:
        P = poses(args, rounds, camera)
        if "photos" in args.steps:
            photos(args, P, camera)
    if "compare" in args.steps:
        compare(args)


if __name__ == "__main__":
    main()
