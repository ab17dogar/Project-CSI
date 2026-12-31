#!/usr/bin/env python3
"""The synthetic rooms again, as captures trained by 3D Gaussian Splatting.

    python3 benchmarks/trained_rooms.py room_window            # everything: photos, training, reports
    python3 benchmarks/trained_rooms.py room_window --steps photos          # CPU, about half an hour on 4 cores
    python3 benchmarks/trained_rooms.py room_window --steps train           # NVIDIA GPU
    python3 benchmarks/trained_rooms.py room_window --steps report          # CPU, about ten minutes
    python3 benchmarks/trained_rooms.py room_window --steps noise           # CPU: the sampling study of the first paper
    python3 benchmarks/trained_rooms.py room_window --steps insertion pictures      # CPU: its insertion study

light_aware.py fuses captures without optimization. Real ones are trained,
with floaters, wrong depth on bare walls and colors that change with the
view. Here only the training is real: the photos are path traced, so the truth
is known. Each room is captured eight ways:

  casual       80 photos of the table, as anyone would take them
  complete     160 more, of everything
  ...-hdr      the same with full dynamic range; the others clip at white
  ...-nodepth  without the distances of about 126 points per photo, 1 cm of
               noise, which phones with a depth sensor would give
  ...-plain    plain 3DGS, as most programs train it: no distances, and nothing
               that prepares the capture for a path tracer

The report step asks light_report.py about a white cube at three places, with
and without a sheet of paper, and compares with the path-traced truth.
Results: benchmarks/results/light_trained/<room>.csv, the training's own numbers and
a picture of photos (above) and capture (below) next to it. The noise step compares
ways to sample the light (field_study.py) in the captures of the whole room and looks at
the lights themselves; results: benchmarks/results/trained_mixture. The look step says what these captures
are like, next to the results of the noise step. The insertion step puts
objects into these captures and compares with the path-traced truth (insertion_study.py), and the
pictures step renders them larger, to look at; results: benchmarks/results/trained_insertion. Finished steps are kept, so
an interrupted run continues where it stopped; --folder NAME starts afresh in
captures/<room>/NAME and benchmarks/results/light_NAME, for a rehearsal for example.
"""
import argparse
import csv
import json
import math
import shutil
import subprocess
import sys
from pathlib import Path

import numpy as np

import common
from capture_rooms import OBJECT_CENTER, OBJECT_MATERIALS, OBJECTS, OUT, interior_poses, render_view, scene_xml, write_room

FIELDS = "room capture place paper truth known estimate lo hi accuracy psnr holds".split()
PLACES = {"table": (0.05, 0.9, 0.05), "beside": (1.3, 0.6, 0.9), "corner": (-1.2, 1.3, 1.5)}
FOV, SUBJECT, ROOM = 60.0, 80, 160


def kind(name):
    """The data set a capture is trained on, and how: HDR, for rays, with
    distances, with 3DGS's opacity resets. The resets throw away where the
    first points were: without distances, surfaces ended up 25 and 48 cm off
    with them and 11 and 12 cm without. Light does not decide it: with and
    without resets, casual HDR captures had 0.73 and 1.00 of the window's
    light, but 0.93 and 0.81 of the lamps'."""
    base, *options = name.split("-")
    hdr, plain = "hdr" in options, "plain" in options
    return base + "-hdr" * hdr, {"linear": hdr, "rays": not plain, "depth": 0.0 if plain or "nodepth" in options else 0.2, "resets": plain}


def load_photos(room, folder, name):
    """Each photo brought the same number of first points, in order."""
    from train_gaussians import load_transforms
    frames, points, colors = load_transforms(OUT / room / folder / "photos" / f"{kind(name)[0]}.json")
    each, rest = divmod(len(points), len(frames))
    if rest:
        raise SystemExit("cannot tell which photo saw which point")
    for i, f in enumerate(frames):
        f["samples"] = slice(i * each, (i + 1) * each)
    return frames, points, colors


def srgb(v):
    return np.where(v <= 0.0031308, 12.92 * v, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - 0.055)


def white_of(room):
    return 2.0 ** -json.loads((OUT / room / "capture.json").read_text())["exposure_stops"]


def poses(room, subject, everywhere):
    """Photos of the table from all around it, at changing height and
    distance, then photos in every direction from random places."""
    rng, out = np.random.default_rng(6), []
    for i in range(subject):
        phi = 2 * math.pi * i * 0.381966
        r = rng.uniform(1.15, 1.85)
        e = np.array([r * math.cos(phi), rng.uniform(1.0, 1.9), min(r, 1.75) * math.sin(phi)])
        if room == "room_partition":
            e[2] = max(e[2], -0.75)
        out.append((e, np.array(OBJECT_CENTER) - (0, 0.15, 0) + rng.normal(0, 0.12, 3)))
    return out + interior_poses(everywhere, 11, room)


def take_photos(room, args):
    """Path traces the photos and writes four datasets that share them."""
    d = OUT / room / args.folder / "photos"
    if (d / "complete-hdr.json").is_file():
        return
    from PIL import Image
    d.mkdir(parents=True, exist_ok=True)
    white, renderer = white_of(room), common.find_renderer(None)
    subject, everywhere = args.photos if args.photos else (SUBJECT, ROOM)
    todo = poses(room, subject, everywhere)
    rng, frames, points, colors = np.random.default_rng(7), [], [], []
    for i, pose in enumerate(todo):
        v = render_view(renderer, OUT / room / "room.xml", pose, d / f"v{i}", args.width, FOV, args.spp, 9_000_000 + i)
        rgb = v["rgb"] / white  # 1 is white in the ordinary photos
        np.save(d / f"p{i:03d}.npy", rgb.astype(np.float16))
        Image.fromarray((255 * srgb(np.minimum(rgb, 1)) + 0.5).astype(np.uint8)).save(d / f"p{i:03d}.png")
        e, a = (np.asarray(x, float) for x in pose)
        back = (e - a) / np.linalg.norm(e - a)
        right = np.cross((0, 1, 0), back)
        right /= np.linalg.norm(right)
        M = np.eye(4)
        M[:3] = np.stack([right, np.cross(back, right), back, e], 1)
        frames.append(M.tolist())
        # The first points: a sparse cloud with 1 cm of noise, as a phone or COLMAP gives.
        y, x = np.nonzero(v["valid"])
        k = rng.choice(len(y), min(len(y), args.points // len(todo) + 1), replace=False)
        points.append(v["p"][y[k], x[k]] + rng.normal(0, 0.01, (len(k), 3)))
        colors.append(rgb[y[k], x[k]])
        if (i + 1) % 20 == 0:
            print(f"  {i + 1} of {len(todo)} photos", flush=True)
    points, owner = np.concatenate(points), np.repeat(np.arange(len(points)), [len(p) for p in points])
    colors = np.concatenate(colors)
    for name, count in (("casual", subject), ("complete", len(todo))):
        keep = owner < count
        for kind in ("", "-hdr"):
            c = np.minimum(colors[keep] if kind else srgb(np.minimum(colors[keep], 1)), 1)
            with open(d / f"{name}{kind}.ply", "wb") as f:
                f.write((f"ply\nformat binary_little_endian 1.0\nelement vertex {keep.sum()}\n" + "".join(f"property float {k}\n" for k in "xyz") +
                         "".join(f"property uchar {k}\n" for k in ("red", "green", "blue")) + "end_header\n").encode())
                rec = np.zeros(keep.sum(), [("p", "<f4", 3), ("c", "u1", 3)])
                rec["p"], rec["c"] = points[keep], (255 * c + 0.5).astype(np.uint8)
                f.write(rec.tobytes())
            json.dump({"camera_angle_x": 2 * math.atan(math.tan(math.radians(FOV) / 2) * 4 / 3), "ply_file_path": f"{name}{kind}.ply",
                       "frames": [{"file_path": f"p{i:03d}.{'npy' if kind else 'png'}", "transform_matrix": M} for i, M in enumerate(frames[:count])]},
                      open(d / f"{name}{kind}.json", "w"))


def train_all(room, args):
    from train_gaussians import train
    for name in args.captures:
        out = OUT / room / args.folder / name
        if (out / "training.json").is_file():
            continue
        print(f"{room} {name}: training", flush=True)
        r = train(*load_photos(room, args.folder, name), out, args.iterations, device=args.device, **kind(name)[1])
        print(f"{room} {name}: {r['gaussians']:,} Gaussians, PSNR {r['psnr_held_out'] or r['psnr_trained']:.1f} dB, "
              f"{r['light_ratio']:.3f} times the light of the photos, {r['seconds']} s", flush=True)


def traced_light(room, name, args):
    """The capture as the path tracer sees it, against the photos it was
    trained on: light of everything darker than white (mean, median, error)
    and of what is brighter, opacity, and how far its surfaces are from the
    true ones in metres (median and 90th percentile, over 16 photos)."""
    from capture_views import HEIGHT, WIDTH, load_cameras, photograph, to_linear
    from train_gaussians import read_image
    d, hdr = OUT / room / args.folder / name, kind(name)[1]["linear"]
    (d / "report").mkdir(exist_ok=True)
    frames, _, _ = load_photos(room, args.folder, name)
    views = photograph(d / "report", d / "point_cloud.ply", "linear" if hdr else "srgb", load_cameras(d / "cameras.json"), args.threads)
    seen, photo, bright = [], [], [0.0, 0.0]
    for f, v in zip(frames, views):
        im = read_image(f["path"])[..., :3].astype(float)
        im = im if hdr else to_linear(im)
        y, x = np.arange(HEIGHT) * im.shape[0] // HEIGHT, np.arange(WIDTH) * im.shape[1] // WIDTH
        k = max(1, im.shape[1] // WIDTH)  # mean over the pixel's block
        block = np.mean([im[np.minimum(y + i, im.shape[0] - 1)][:, np.minimum(x + j, im.shape[1] - 1)] for i in range(k) for j in range(k)], 0)
        fine = block.max(-1) < 0.9
        seen.append(v["rgb"][fine].mean(-1))
        photo.append(block[fine].mean(-1))
        bright = [bright[0] + v["rgb"][~fine].sum(), bright[1] + block[~fine].sum()]
    seen, photo, off = np.concatenate(seen), np.concatenate(photo), []
    for i in np.unique(np.linspace(0, len(frames) - 1, 16).astype(int)):
        M = frames[i]["c2w"]
        true = render_view(common.find_renderer(None), OUT / room / "room.xml", (M[:3, 3], M[:3, 3] + M[:3, 2]), d / "report" / "true", WIDTH, FOV, 1, 5)
        both = true["valid"] & views[i]["valid"]
        off.append(np.linalg.norm(views[i]["p"] - true["p"], axis=-1)[both])
    off = np.percentile(np.concatenate(off), (50, 90))
    return {"mean": float(seen.sum() / photo.sum()), "median": float(np.median(seen / np.maximum(photo, 1e-4))),
            "error": float(np.abs(seen - photo).sum() / photo.sum()), "bright": float(bright[0] / max(bright[1], 1e-9)), "opacity": float(np.mean([v["opacity"].mean() for v in views])),
            "off_median_m": float(off[0]), "off_90_m": float(off[1])}


def report_all(room, args):
    from light_aware import PAPER_AT, paper_radiance
    from light_bounds import BINARY, no_surfaces
    from capture_views import load_cameras
    from light_report import analyse, white_cube
    white, work = white_of(room), OUT / room / args.folder
    (OUT / room / "planning").mkdir(exist_ok=True)
    paper = paper_radiance(room, {"room_uplight": 4096}.get(room, 512)) / white
    recv = work / "places.f32"
    np.concatenate([white_cube(np.array(p), 0.1).receivers for p in PLACES.values()]).astype("<f4").tofile(recv)
    subprocess.run([BINARY, "--reference", str(OUT / room / "room.xml"), "--receivers", str(recv), "--spp", str({"room_uplight": 262144}.get(room, 16384)),
                    "--threads", str(args.threads), "--out", str(work / "places")], check=True)
    truth = np.fromfile(work / "places_reference.f32", "<f4").reshape(len(PLACES), -1, 3).mean(1)[:, 1] / white
    rows = []
    trained = {}
    for name in args.captures:
        d = work / name
        psnr = json.loads((d / "training.json").read_text())
        trained[name] = {**psnr, "traced": traced_light(room, name, args)}
        t = trained[name]["traced"]
        print(f"{room} {name}: path traced, the capture has {t['mean']:.3f} times the light of the photos ({t['bright']:.2f} times where they are "
              f"brighter than white), opacity {t['opacity']:.3f}, surfaces off by {100 * t['off_median_m']:.1f} cm (median), "
              f"{100 * t['off_90_m']:.1f} cm (90%)", flush=True)
        for k, (place, at) in enumerate(PLACES.items()):
            for with_paper in (False, True):
                try:
                    r = analyse(d / "point_cloud.ply", load_cameras(d / "cameras.json"), at, d / "report", "linear" if kind(name)[1]["linear"] else "srgb",
                                PAPER_AT if with_paper else None, paper if with_paper else None, unit=1.0, threads=args.threads)
                except no_surfaces as e:  # a failed training: no rows, but the other captures still count
                    trained[name]["report"] = f"failed: {e}"
                    print(f"{room:14s} {name:13s} {place:7s}{' paper' if with_paper else '      '} FAILED: {e}", flush=True)
                    continue
                q = {"room": room, "capture": name, "place": place, "paper": int(with_paper), "truth": truth[k], "known": r["as_captured"][1] / truth[k],
                     "estimate": r["estimate"][1] / truth[k], "lo": r["darkest"][1] / truth[k], "hi": r["brightest"][1] / truth[k],
                     "accuracy": r["accuracy"], "psnr": psnr["psnr_held_out"] or psnr["psnr_trained"]}
                q["holds"] = int(q["lo"] <= 1 <= q["hi"])
                rows.append(q)
                print(f"{room:14s} {name:13s} {place:7s}{' paper' if with_paper else '      '} own error {q['accuracy']:.3f}: {q['known']:.2f} -> {q['estimate']:.2f} "
                      f"[{q['lo']:.2f}, {q['hi']:.2f}]{'' if q['holds'] else ' MISSES'}", flush=True)
    out = common.RESULTS_DIR / (args.reports or f"light_{args.folder}")
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{room}_training.json").write_text(json.dumps(trained, indent=2) + "\n")
    for n in args.captures:
        shutil.copyfile(work / n / "preview.jpg", out / f"{room}_{n}.jpg")
    with open(out / f"{room}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows(rows)


def noise_study(room, args):
    """Paper 1: does compensated light sampling pay off in a trained capture?"""
    scenes = []
    for name in args.captures:
        if name.startswith("complete"):
            transfer = "linear" if kind(name)[1]["linear"] else "srgb"
            xml = OUT / room / args.folder / name / f"{room}_{name}.xml"
            xml.write_text(scene_xml(OBJECT_MATERIALS, f'<GaussianField file="point_cloud.ply" transfer="{transfer}"/>' + OBJECTS))
            scenes.append(str(xml))
    subprocess.run([sys.executable, str(Path(__file__).with_name("field_study.py")), *scenes, "--white", "1", "--time", "10", "--seeds", "10",
                    "--ref-time", "600", "--name", f"{args.name}/{room}", f"--extra=--threads {args.threads}"], check=True)
    from overlap_study import look_at_lights, what_arrives
    lights = {Path(x).parent.name: {**look_at_lights(x), **what_arrives(x)} for x in scenes}
    print(f"{room}: light samples: {lights}", flush=True)
    (common.RESULTS_DIR / args.name / room / "lights.json").write_text(json.dumps(lights, indent=2) + "\n")


def look(room, args):
    """What the captures are like, without the light report: captures.json next to the results of the noise step."""
    out = common.RESULTS_DIR / args.name / room
    out.mkdir(parents=True, exist_ok=True)
    path = out / "captures.json"
    info = json.loads(path.read_text()) if path.is_file() else {}
    for name in args.captures:
        training = OUT / room / args.folder / name / "training.json"
        if training.is_file():
            info[name] = {**json.loads(training.read_text()), "traced": traced_light(room, name, args)}
            print(f"{room} {name}: {info[name]}", flush=True)
    path.write_text(json.dumps(info, indent=2) + "\n")


def insertion(room, args, pictures=False):
    """Paper 1: objects in the trained captures of the whole room, against the path-traced room with the objects."""
    names = [n for n in args.captures if n.startswith("complete")]
    d = OUT / room / args.folder / "insertion"
    d.mkdir(exist_ok=True)
    for f in ("capture.json", "truth.xml", "room.xml"):
        shutil.copyfile(OUT / room / f, d / f)
    for name in names:  # 1 is white in the captures; the gain brings them to the room's own units
        field = f'<GaussianField file="../{name}/point_cloud.ply" transfer="{"linear" if kind(name)[1]["linear"] else "srgb"}" gain="{white_of(room)}"/>'
        (d / f"{name}.xml").write_text(scene_xml(OBJECT_MATERIALS, field + OBJECTS))
        (d / f"{name}_empty.xml").write_text(scene_xml("", field))
    how, where = ["--receiver-spp", "32"], f"{args.folder}_insertion/{room}"
    cases = [f"{n}_field" for n in names] + [f"{n}_envmap" for n in names if n != "complete-plain"]
    if pictures:
        how = ["--width", "400", "--time", "240", "--truth-time", "240", "--receiver-spp", "12", "--pictures"]
        where, cases = where + "/pictures", [c for c in cases if c in ("complete-hdr_field", "complete-hdr_envmap", "complete_field")]
    subprocess.run([sys.executable, str(Path(__file__).with_name("insertion_study.py")), str(d), *how, "--name", where, "--models", *cases], check=True)


def pictures(room, args):
    insertion(room, args, pictures=True)


STEPS = {"photos": take_photos, "train": train_all, "report": report_all, "noise": noise_study, "look": look, "insertion": insertion, "pictures": pictures}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="+")
    ap.add_argument("--steps", nargs="+", choices=list(STEPS), default=["photos", "train", "report"])
    ap.add_argument("--captures", nargs="+", default=[b + o for o in ("", "-hdr", "-nodepth", "-plain") for b in ("casual", "complete")])
    ap.add_argument("--folder", default="trained")
    ap.add_argument("--name", help="noise, look: the folder of their results (default FOLDER_mixture)")
    ap.add_argument("--reports", help="report: the folder of its results (default light_FOLDER)")
    ap.add_argument("--iterations", type=int, default=15000)
    ap.add_argument("--width", type=int, default=640)
    ap.add_argument("--spp", type=int, default=64)
    ap.add_argument("--photos", type=int, nargs=2, help="number of photos of the table and of the rest (default 80 160)")
    ap.add_argument("--points", type=int, default=30000, help="starting points for the training")
    ap.add_argument("--threads", type=int, default=8)
    ap.add_argument("--device", default="cuda", choices=["cuda", "cpu"], help="cpu: needs g++, and about an hour per capture instead of minutes")
    args = ap.parse_args()
    args.name = args.name or f"{args.folder}_mixture"
    for room in args.rooms:
        if not (OUT / room / "capture.json").is_file():
            write_room(room)
        for step in args.steps:
            print(f"== {room}: {step}", flush=True)
            STEPS[step](room, args)


if __name__ == "__main__":
    main()
