#!/usr/bin/env python3
"""What do the walls of real rooms say about light that a few photos miss? For the second paper.

    python3 benchmarks/real_light.py                                  # three rooms
    python3 benchmarks/real_light.py conference --photos 4 --sets 1   # a first look

The rooms of real_rooms.py (--steps photos train --captures complete-hdr, places): HDR photos from all sides, with
poses. The capture trained from all photos says how far away everything is that they show. All photos at these distances
are the truth: the light on a white cube of 20 cm that stands on a table, or at one of the four other places of the
first paper. A casual capture is a few of the photos that show the place, with full range (hdr) or white at 1 (clip).
From them alone, light_report.py estimates the light on the cube and its range, with and without a sheet of paper. No
such sheet lay in the rooms: its color is computed from the truth.

Results: benchmarks/results/light_real/<room>.csv. known (as captured), estimate, lo and hi are relative to the truth;
so is trained, the light in the trained capture itself, a check of the truth. lost is the part of the cube's view in
which no photo shows anything. <room>.json: does the truth send the light of the photos back to their cameras?
"""
import argparse
import csv
import json
import time

import numpy as np

import common
from capture_rooms import OUT, scene_xml
from light_bounds import no_surfaces, run_transport, tiles
from light_report import analyse, assemble, load_cameras, photograph, white_cube
from overlap_study import read_gaussians
from real_rooms import ROOMS, seen_through, spot_of, table_height

FIELDS = "room place photos set kind paper truth trained lost known estimate lo hi accuracy tiles holds".split()
SIZE, GAP, ALBEDO = 0.2, 0.02, 0.85  # the cube as light_report.py places it, in metres; the paper
UP = np.array([0.0, 1.0, 0.0])


def cameras_of(folder, photos):
    """load_cameras, for photos whose middle is not on the optical axis."""
    k = json.loads((photos / "complete-hdr.json").read_text())
    return [(n, e, r, u, f + (tx - k["cx"] / k["fl_x"]) * r - (ty - k["cy"] / k["fl_y"]) * u, tx, ty) for n, e, r, u, f, tx, ty in load_cameras(folder / "cameras.json")]


def look(ply, cameras, photos, work, shrink, clip, threads):
    """The photos at a fraction of their size, as ordinary ones if they are to clip, with the distances of the capture."""
    from PIL import Image
    h, w = np.load(photos / f"{cameras[0][0]}.npy", mmap_mode="r").shape[:2]
    views = photograph(work, ply, "linear", cameras, threads, (w // shrink, h // shrink))
    for v, c in zip(views, cameras):
        im = np.load(photos / f"{c[0]}.npy").astype(np.float32)
        im = np.minimum(im, 1) if clip else im
        v["rgb"] = np.stack([np.asarray(Image.fromarray(im[..., k]).resize((w // shrink, h // shrink), Image.BOX), float) for k in range(3)], -1)
    return views


def showing(field, cameras, p, metre, reach=5.0, margin=0.85):
    """The cameras that show the point p: in the picture, at most `reach` metres away, and not hidden."""
    out = []
    for k, (_, e, r, u, f, tx, ty) in enumerate(cameras):
        axis, v = f - (f @ r) * r - (f @ u) * u, p - e
        z = v @ axis
        if z > 0.3 * metre and np.linalg.norm(v) < reach * metre and max(abs(v @ r / z - f @ r) / tx, abs(v @ u / z - f @ u) / ty) < margin and seen_through(field, e, p[None])[0] > 0.9:
            out.append(k)
    return out


def light_on(points, normals, xml, work, hull, threads):
    """Mean light on the points (irradiance over pi), and the part of their view in which there is nothing."""
    n = len(points)
    one = tiles(np.concatenate([points, np.broadcast_to(normals, points.shape)], 1).astype(np.float32), n, np.ones((1, 3)), np.zeros(1, int), np.zeros(1, bool), np.zeros((1, 3)), np.zeros((1, 3)))
    a, _ = run_transport(xml, work, hull, max(hull[1] - hull[0]), one, rays=1 << 14, light_samples=1024, threads=threads)
    return a.known[0], float(a.response[0].sum())


def study(room, args):
    folder, photos = (OUT / f"real_{room}" / "trained" / d for d in ("complete-hdr", "photos"))
    ply, work = folder / "point_cloud.ply", OUT / f"real_{room}" / "planning"
    (work / "all").mkdir(parents=True, exist_ok=True)
    trained = work / "trained.xml"
    trained.write_text(scene_xml("", f'<GaussianField file="{ply}" transfer="linear"/>'))
    (x, _, z), unit, _ = spot_of(room)
    metre = unit / 0.74  # in the units of the photos' poses
    others = json.loads((common.RESULTS_DIR / "real_places" / room / "places.json").read_text())
    places = {"table": (x, table_height(room), z), **{f"place{k + 1}": q["place"][0] for k, q in enumerate(others)}}
    mean, axes, size, opacity, *_ = read_gaussians(trained, placed=False)
    field, hull = (mean, np.swapaxes(axes, 1, 2) / size[:, :, None], opacity), (mean.min(0) - metre, mean.max(0) + metre)
    cameras, rows = cameras_of(folder, photos), []
    views = look(ply, cameras, photos, work, 4, False, args.threads)
    g, turned, whole = assemble(views, cameras, [c[3] for c in cameras], work / "all", False, 1 / metre, args.threads)
    box = g["p"].min(0) - 1, g["p"].max(0) + 1
    # Does the truth send the light of the photos back to their cameras?
    seen = photograph(work / "all", work / "all" / "state.ply", "linear", turned, args.threads, views[0]["valid"].shape[::-1])
    a, b = (np.concatenate([v["rgb"][w["valid"]] for v, w in zip(x, views)]).mean(1) for x in (seen, views))
    dim = b < 0.9
    info = {"photos": len(cameras), "gaussians": len(g["p"]), "size_m": np.round(box[1] - box[0] - 2, 1).tolist(), "light": float(a.sum() / b.sum()),
            "light_of_lamps": float(a[~dim].sum() / b[~dim].sum()), "error": float(np.abs(a - b)[dim].sum() / b[dim].sum())}
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{room}.json").write_text(json.dumps(info, indent=2) + "\n")
    print(room, info, flush=True)
    truth = lambda points, normals: light_on(whole.move(points), normals @ whole.axes.T, work / "all" / "state.xml", work / "all", box, args.threads)
    for number, (place, p) in enumerate(places.items()):
        if args.places and place not in args.places:
            continue
        p, rng = np.array(p, float), np.random.default_rng(number)
        middle = p + (0.5 * SIZE + GAP) * metre * UP
        near = showing(field, cameras, middle, metre)
        sheet = p + metre * np.array([(i, 0.05, j) for i in (-0.05, 0.05) for j in (-0.07, 0.07)])
        paper = ALBEDO * truth(sheet, UP)[0]
        print(f"{room} {place}: {len(near)} photos show it, white paper there would be {paper[1]:.2f}", flush=True)
        for n, s in [(n, s) for n in args.photos for s in range(args.sets) if len(near) >= n]:
            some, light = [cameras[k] for k in sorted(rng.choice(near, n, replace=False))], None
            for kind, with_paper in [(k, w) for k in ("hdr", "clip") for w in (0, 1)]:
                start = time.time()
                if not with_paper:
                    views = look(ply, some, photos, work, 2, kind == "clip", args.threads)
                try:
                    r = analyse(ply, some, p, work / "report", "linear", p if with_paper else None, paper if with_paper else None, ALBEDO, 1 / metre, SIZE, args.threads,
                                standing=True, views=views, clipping=kind == "clip")
                except no_surfaces as e:
                    print(f"{room} {place} {n} {s} {kind}: {e}", flush=True)
                    continue
                if light is None:  # on a cube that is turned like the one in the report
                    R, cube = np.array(r["axes"]), white_cube(np.zeros(3), 0.5 * SIZE * metre).receivers.astype(float)
                    faces = middle + cube[:, :3] @ R, cube[:, 3:] @ R
                    light, lost = truth(*faces)
                    check = light_on(*faces, trained, work, hull, args.threads)[0]
                q = {"room": room, "place": place, "photos": n, "set": s, "kind": kind, "paper": with_paper, "truth": light[1], "trained": check[1] / light[1], "lost": lost,
                     **{k: r[name][1] / light[1] for k, name in (("known", "as_captured"), ("estimate", "estimate"), ("lo", "darkest"), ("hi", "brightest"))},
                     "accuracy": r["accuracy"], "tiles": r["tiles"]}
                q["holds"] = int(q["lo"] <= 1 <= q["hi"])
                rows.append(q)
                print(f"{room} {place} {n} photos, set {s}, {kind:4s}{' paper' if with_paper else '      '} own error {q['accuracy']:.3f}: {q['known']:.2f} -> {q['estimate']:.2f} [{q['lo']:.2f}, {q['hi']:.2f}]"
                      f"{'' if q['holds'] else ' MISSES'}  (trained {q['trained']:.2f}, {r['tiles']} tiles, {time.time() - start:.0f} s)", flush=True)
            write(room, rows, args)


def write(room, rows, args):
    with open(common.RESULTS_DIR / args.name / f"{room}.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=FIELDS)
        w.writeheader()
        w.writerows({k: f"{v:.5g}" if isinstance(v, float) else v for k, v in q.items()} for q in rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="*", default=list(ROOMS))
    ap.add_argument("--photos", type=int, nargs="+", default=[4, 12])
    ap.add_argument("--sets", type=int, default=3, help="random sets of photos for each number of them and each place")
    ap.add_argument("--places", nargs="+", help="some of table, place1, ..., place4 (default: all)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--name", default="light_real")
    args = ap.parse_args()
    for room in args.rooms:
        study(room, args)


if __name__ == "__main__":
    main()
