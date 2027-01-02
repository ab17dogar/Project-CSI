#!/usr/bin/env python3
"""What do the walls of real rooms say about light that a few photos miss? For the second paper.

    python3 benchmarks/real_light.py                                  # three rooms
    python3 benchmarks/real_light.py conference --photos 4 --sets 1   # a first look

The rooms of real_rooms.py (--steps photos train --captures complete-hdr, places): HDR photos from all sides, with
poses. The capture trained from all photos says how far away everything is that they show. All photos at these distances
are the truth: the light on the five faces that one sees of a white cube of 20 cm. It hovers over a table, or over one of
the four other places of the first paper, 12 cm above it: the surfaces of all photos together are a layer of several
centimetres, which shades what is in it. A casual capture is a few of the photos that show the place, with full range
(hdr) or white at 1 (clip). From them alone, light_report.py estimates the light on the cube and its range, without and with
a sheet of paper (paper 0 and 1), or with a folded one (--folded, paper 2). No such sheet lay in the rooms: its color is
computed from the truth.

Results: benchmarks/results/light_real/<room>.csv. known (as captured), estimate, lo and hi are relative to the truth;
so is trained, the light in the trained capture itself, a check of the truth. lost is the part of the cube's view in
which no photo shows anything. <room>.json: how much light the truth sends back to the cameras, relative to the photos.
The light that truly arrives at the tiles of the walls is tested, too: accuracy, tail and sheet are the errors that a capture
allows (mean, above the knee, of the paper), and true_mean, true_tail and true_sheet those of the true light, counted in the same way.
With --alone --photos 4 --name light_real_alone, the walls are left out (paper 1: flat, 2: folded).
apart is the distance from the cube to the sheet in metres: 0, or with --apart that to the nearest other place, where it lies then.
one_light is what the sheet can do without the walls: all unseen surfaces send the same light, as much as the sheet asks for; for
a folded one the simplest light that shows its four halves as they are.
"""
import argparse
import csv
import json
import time
from dataclasses import replace

import numpy as np

import common
import light_report
from capture_rooms import OUT, scene_xml, write_ply
from capture_views import load_cameras, photograph
from light_aware import VOXEL
from light_bounds import LUM, RAYS, half_sheet, misfit, no_surfaces, run_transport, tiles
from light_report import ROUGH, analyse, assemble, white_cube
from overlap_study import read_gaussians
from real_rooms import ROOMS, seen_through, spot_of, table_height

FIELDS = "room place photos set kind paper apart truth trained lost known one_light estimate lo hi accuracy tiles holds tail sheet true_mean true_tail true_sheet".split()
SIZE, GAP, ALBEDO = 0.2, 0.12, 0.85  # the cube and its height above the captured surface, in metres; the paper
UP = np.array([0.0, 1.0, 0.0])
AROUND = np.array([(1.0, 0, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1)])  # the halves of a folded sheet, photographed twice, the second time after a quarter turn


def cameras_of(folder, photos):
    """load_cameras, for photos whose middle is not on the optical axis."""
    k = json.loads((photos / "complete-hdr.json").read_text())
    return [(n, e, r, u, f + (tx - k["cx"] / k["fl_x"]) * r - (ty - k["cy"] / k["fl_y"]) * u, tx, ty) for n, e, r, u, f, tx, ty in load_cameras(folder / "cameras.json")]


def in_picture(camera, P):
    """Where the points P are in the picture (-1 to 1 to the right and up), and how far in front of the camera."""
    _, e, r, u, f, tx, ty = camera
    axis, v = f - (f @ r) * r - (f @ u) * u, np.asarray(P, float) - e
    z = v @ axis
    with np.errstate(divide="ignore", invalid="ignore"):
        return (v @ r / z - f @ r) / tx, (v @ u / z - f @ u) / ty, z


def light_on(points, normals, xml, work, hull, threads, clear=None):
    """Mean light on the points (irradiance over pi), and the part of their view in which there is nothing. clear: as in run_transport."""
    n = len(points)
    one = tiles(np.concatenate([points, np.broadcast_to(normals, points.shape)], 1).astype(np.float32), n, np.ones((1, 3)), np.zeros(1, int), np.zeros(1, bool), np.zeros((1, 3)), np.zeros((1, 3)))
    a, _ = run_transport(xml, work, hull, max(hull[1] - hull[0]), one, rays=1 << 14, light_samples=1024, threads=threads, clear=clear)
    return a.known[0], float(a.response[0].sum())


class real_room:
    """The photos of a room, their cameras, places in it, and all photos together as the truth."""

    def __init__(self, name, threads, work="planning"):
        folder, self.photos = (OUT / f"real_{name}" / "trained" / d for d in ("complete-hdr", "photos"))
        self.name, self.threads, self.ply, self.work = name, threads, folder / "point_cloud.ply", OUT / f"real_{name}" / work
        (self.work / "all").mkdir(parents=True, exist_ok=True)
        self.trained = self.work / "trained.xml"
        self.trained.write_text(scene_xml("", f'<GaussianField file="{self.ply}" transfer="linear"/>'))
        (x, _, z), unit, _ = spot_of(name)
        self.metre = unit / 0.74  # in the units of the photos' poses
        others = common.RESULTS_DIR / "real_places" / name / "places.json"
        others = json.loads(others.read_text()) if others.is_file() else []  # a room of your own has only its table
        self.places = {"table": (x, table_height(name), z), **{f"place{k + 1}": q["place"][0] for k, q in enumerate(others)}}
        self.places = {k: np.array(p, float) for k, p in self.places.items()}
        mean, axes, size, opacity, *_ = read_gaussians(self.trained, placed=False)
        self.field, self.hull = (mean, np.swapaxes(axes, 1, 2) / size[:, :, None], opacity), (mean.min(0) - self.metre, mean.max(0) + self.metre)
        self.cameras = cameras_of(folder, self.photos)
        # All photos, smaller, in the room's frame from here on
        self.views = self.look(range(len(self.cameras)), 4, False)
        g, self.turned, self.frame = assemble(self.views, self.cameras, [c[3] for c in self.cameras], self.work / "all", False, 1 / self.metre, threads, ROUGH)
        self.box = g["p"].min(0) - 1, g["p"].max(0) + 1
        # The truth has to send the light of the photos back to their cameras. Lamps narrower than its discs send too much: scale them.
        state, bright = self.work / "all" / "state.ply", g["c"] @ LUM > 3 * np.median(g["c"] @ LUM)
        photos = np.concatenate([v["rgb"][v["valid"]] for v in self.views]).mean(1)
        write_ply(state, {**g, "c": g["c"] * bright[:, None]}, VOXEL)
        lamps = self.seen(state)
        write_ply(state, g, VOXEL)
        factor = 1 + (photos.sum() - self.seen(state).sum()) / lamps.sum()
        g["c"][bright] *= factor
        write_ply(state, g, VOXEL)
        a, dim = self.seen(state), photos < 0.9
        self.info = {"photos": len(self.cameras), "gaussians": len(g["p"]), "size_m": np.round(self.box[1] - self.box[0] - 2, 1).tolist(), "lamps_scaled": float(factor), "light": float(a.sum() / photos.sum()),
                     "light_of_dim_pixels": float(a[dim].sum() / photos[dim].sum())}

    def seen(self, ply):
        """What the cameras of all photos see of a capture in the room's frame, where the photos show something."""
        views = photograph(self.work / "all", ply, "linear", self.turned, self.threads, self.views[0]["valid"].shape[::-1])
        return np.concatenate([v["solid"][w["valid"]] for v, w in zip(views, self.views)]).mean(1)

    def look(self, chosen, shrink, clip):
        """Some photos at a fraction of their size, as ordinary ones if they are to clip, with the distances of the trained capture."""
        from PIL import Image
        cameras = [self.cameras[k] for k in chosen]
        h, w = np.load(self.photos / f"{cameras[0][0]}.npy", mmap_mode="r").shape[:2]
        views = photograph(self.work, self.ply, "linear", cameras, self.threads, (w // shrink, h // shrink))
        for v, c in zip(views, cameras):
            im = np.load(self.photos / f"{c[0]}.npy").astype(np.float32)
            im = np.minimum(im, 1) if clip else im
            v["rgb"] = np.stack([np.asarray(Image.fromarray(im[..., k]).resize((w // shrink, h // shrink), Image.BOX), float) for k in range(3)], -1)
        return views

    def light(self, points, normals, clear=None):
        """The truth: the light on points in the coordinates of the poses. clear: a point; light from above meets nothing that is captured below its height."""
        return light_on(self.frame.move(points), normals @ self.frame.axes.T, self.work / "all" / "state.xml", self.work / "all", self.box, self.threads,
                        None if clear is None else float(self.frame.move(clear)[1]))

    def would_pass(self, T, tol, frame):
        """Does the true light meet the tolerance of a few photos? The errors that it makes on their tiles. It is measured GAP in front of the
        walls, clear of the layer that all photos together make."""
        corners, normals = T.receivers[:, :3].reshape(-1, T.per_tile, 3), T.receivers[:, 3:] @ (self.frame.axes @ frame.axes.T).T
        on_walls = (T.center[:, None] + corners - corners.mean(1, keepdims=True)).reshape(-1, 3)
        at = np.concatenate([self.frame.move(frame.back(on_walls)) + GAP * normals, normals], 1).astype(np.float32)
        a, _ = run_transport(self.work / "all" / "state.xml", self.work / "all", self.box, max(self.box[1] - self.box[0]), replace(T, receivers=at), rays=RAYS // 2, threads=self.threads)
        e, k = misfit(T, a.known[:, 1]), np.nonzero(T.known)[0]
        return {"tail": tol.tail, "sheet": tol.measured, "true_mean": e.mean(), "true_tail": np.maximum(e - tol.knee, 0).mean(),
                "true_sheet": np.abs(ALBEDO * a.known[k, 1] / T.radiance[k, 1] - 1).max() if len(k) else np.nan}

    def showing(self, p, reach=5.0, margin=0.85):
        """The photos that show the point p: in the picture, at most `reach` metres away, and not hidden."""
        out = []
        for k, c in enumerate(self.cameras):
            x, y, z = in_picture(c, p)
            if z > 0.3 * self.metre and np.linalg.norm(p - c[1]) < reach * self.metre and max(abs(x), abs(y)) < margin and seen_through(self.field, c[1], p[None])[0] > 0.9:
                out.append(k)
        return out

    def middle(self, place):
        """Of a cube that stands there."""
        return self.places[place] + (0.5 * SIZE + GAP) * self.metre * UP

    def paper(self, place, facing=None):
        """The color of a white sheet that lies there, or of the halves of a folded one, from the light above the captured surface, where it no longer
        changes with the height."""
        if facing is not None:
            return np.array([ALBEDO * self.light(self.places[place] + self.metre * (GAP * UP + p), n)[0] for p, n in map(half_sheet, facing)])
        return ALBEDO * self.light(self.places[place] + self.metre * np.array([(i, GAP, j) for i in (-0.05, 0.05) for j in (-0.07, 0.07)]), UP)[0]


def study(name, args):
    room, rows = real_room(name, args.threads, args.work), []
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    (out / f"{name}.json").write_text(json.dumps(room.info, indent=2) + "\n")
    print(name, room.info, flush=True)
    for number, (place, p) in enumerate(room.places.items()):
        if args.places and place not in args.places:
            continue
        far = lambda other: np.linalg.norm(room.places[other] - p) / room.metre
        on = min((k for k in room.places if k != place), key=far) if args.apart else place  # where the sheet lies
        rng, near, paper = np.random.default_rng(number), room.showing(room.middle(place)), room.paper(on, AROUND if args.folded else None)
        print(f"{name} {place}: {len(near)} photos show it, white paper at {on}, {far(on):.1f} m away, would be {np.round(paper[..., 1], 2)}", flush=True)
        for n, s in [(n, s) for n in args.photos for s in range(args.sets) if len(near) >= n]:
            chosen, light = sorted(rng.choice(near, n, replace=False)), None
            if args.only and n not in args.only:
                continue
            for kind in args.kinds:
                start, views = time.time(), room.look(chosen, 2, kind == "clip")
                try:
                    above = p + (GAP - 0.02) * room.metre * UP  # light_report.py leaves 2 cm below the cube
                    r = analyse(room.ply, [room.cameras[k] for k in chosen], above, room.work / "report", "linear", room.places[on], paper, ALBEDO, 1 / room.metre, SIZE,
                                args.threads, standing=True, views=views, clipping=kind == "clip", windows=ROUGH, check=room.would_pass,
                                facing=AROUND if args.folded else None, brief=True)
                except no_surfaces as e:
                    print(f"{name} {place} {n} {s} {kind}: {e}", flush=True)
                    continue
                if light is None:  # on a cube that is turned like the one in the report
                    R, cube = np.array(r["axes"]), white_cube(np.zeros(3), 0.5 * SIZE * room.metre, standing=True).receivers.astype(float)
                    faces = room.middle(place) + cube[:, :3] @ R, cube[:, 3:] @ R
                    light, lost = room.light(*faces)
                    check = light_on(*faces, room.trained, room.work, room.hull, args.threads)[0]
                with_sheet = (2, r) if args.folded else (1, r)
                for paper_is, q in [with_sheet] if args.folded or args.apart else [(0, {**r, **r["without_paper"], "one_light": [np.nan] * 2, "true_sheet": np.nan}), with_sheet]:
                    q = {"room": name, "place": place, "photos": n, "set": s, "kind": kind, "paper": paper_is, "apart": far(on) if paper_is else np.nan, "truth": light[1],
                         "trained": check[1] / light[1], "lost": lost,
                         **{k: q[v][1] / light[1] for k, v in (("known", "as_captured"), ("one_light", "one_light"), ("estimate", "estimate"), ("lo", "darkest"), ("hi", "brightest"))},
                         **{k: q[k] for k in ("accuracy", "tiles", "tail", "sheet", "true_mean", "true_tail", "true_sheet")}}
                    q["holds"] = int(q["lo"] <= 1 <= q["hi"])
                    rows.append(q)
                    print(f"{name} {place} {n} photos, set {s}, {kind:4s}{('      ', ' paper', ' fold ')[paper_is]} own error {q['accuracy']:.3f}: {q['known']:.2f} -> {q['estimate']:.2f} [{q['lo']:.2f}, {q['hi']:.2f}]"
                          f"{'' if q['holds'] else ' MISSES'}  (trained {q['trained']:.2f}, {r['tiles']} tiles, the true light is off by {q['true_mean']:.3f} on them, {time.time() - start:.0f} s)", flush=True)
            write(out / f"{name}.csv", FIELDS, rows)


def without_walls(name, args):
    """What the sheet of paper can do alone (light_real_alone): flat or folded, below the cube or at the nearest other place. Only the sheet has to be
    explained: by the simplest light that shows it as its photos do, and for the range by any light. For the same photos as in the study itself, which
    has found how far each capture is off on its own walls."""
    room, rows = real_room(name, args.threads, args.work), []
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    with open(common.RESULTS_DIR / "light_real" / f"{name}.csv") as f:
        own = {tuple(r[k] for k in ("place", "photos", "set", "kind")): float(r["accuracy"]) for r in csv.DictReader(f) if r["paper"] == "1"}
    for number, (place, p) in enumerate(room.places.items()):
        if args.places and place not in args.places:
            continue
        far = lambda other: np.linalg.norm(room.places[other] - p) / room.metre
        rng, near = np.random.default_rng(number), room.showing(room.middle(place))
        sheets = [(on, facing, room.paper(on, facing)) for on in (place, min((k for k in room.places if k != place), key=far)) for facing in (None, AROUND)]
        for n, s in [(n, s) for n in args.photos for s in range(args.sets) if len(near) >= n]:
            chosen = sorted(rng.choice(near, n, replace=False))
            if args.only and n not in args.only:
                continue
            for kind in args.kinds:
                views, said = room.look(chosen, 2, kind == "clip"), []
                for on, facing, paper in sheets:
                    r = analyse(room.ply, [room.cameras[k] for k in chosen], p + (GAP - 0.02) * room.metre * UP, room.work / "report", "linear", room.places[on], paper, ALBEDO, 1 / room.metre, SIZE,
                                args.threads, standing=True, views=views, clipping=kind == "clip", windows=ROUGH, facing=facing, brief=True, alone=own[place, str(n), str(s), kind])
                    if not said:
                        R, cube = np.array(r["axes"]), white_cube(np.zeros(3), 0.5 * SIZE * room.metre, standing=True).receivers.astype(float)
                        light = room.light(room.middle(place) + cube[:, :3] @ R, cube[:, 3:] @ R)[0]
                    q = {"room": name, "place": place, "photos": n, "set": s, "kind": kind, "paper": 1 if facing is None else 2, "apart": far(on), "truth": light[1], "accuracy": own[place, str(n), str(s), kind],
                         **{k: r[v][1] / light[1] for k, v in (("known", "as_captured"), ("estimate", "estimate"), ("lo", "darkest"), ("hi", "brightest"))}}
                    rows.append({**q, "holds": int(q["lo"] <= 1 <= q["hi"])})
                    said.append(f"{q['estimate']:.2f} [{q['lo']:.2f}, {q['hi']:.2f}]")
                print(f"{name} {place} {n} photos, set {s}, {kind:4s} {q['known']:.2f} -> without the walls " + "; ".join(f"{a} {b}" for a, b in zip(("flat", "folded", "elsewhere, flat", "folded"), said)), flush=True)
            write(out / f"{name}.csv", list(rows[0]), rows)


def write(path, fields, rows):
    with open(path, "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=fields)
        w.writeheader()
        w.writerows({k: f"{v:.5g}" if isinstance(v, float) else v for k, v in q.items()} for q in rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="*", default=list(ROOMS))
    ap.add_argument("--photos", type=int, nargs="+", default=[4, 12])
    ap.add_argument("--only", type=int, nargs="+", help="some of these numbers: the same photos as without this option, computed for these only")
    ap.add_argument("--sets", type=int, default=3, help="random sets of photos for each number of them and each place")
    ap.add_argument("--kinds", nargs="+", default=["hdr", "clip"], choices=["hdr", "clip"], help="photos with full range, ordinary ones")
    ap.add_argument("--apart", action="store_true", help="the sheet of paper lies at the nearest other place, not below the cube")
    ap.add_argument("--folded", action="store_true", help="the sheet of paper is folded and stands like a roof, in two photos")
    ap.add_argument("--alone", action="store_true", help="what the sheet can do without the walls, flat and folded, below the cube and at the nearest other place")
    ap.add_argument("--places", nargs="+", help="some of table, place1, ..., place4 (default: all)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--work", default="planning", help="folder in captures/real_<room> for intermediate files; two runs in one room at the same time need two")
    ap.add_argument("--probes", type=float, default=light_report.PROBES, help="how far in front of the walls their light is measured, in standard deviations of their roughness (0: 1.2 cm)")
    ap.add_argument("--blocks", type=float, default=light_report.BLOCK, help="hold out whole blocks of wall of this size in metres, not single tiles, to find the tolerance")
    ap.add_argument("--name", default="light_real")
    args = ap.parse_args()
    light_report.PROBES, light_report.BLOCK = args.probes, args.blocks
    for room in args.rooms:
        (without_walls if args.alone else study)(room, args)


if __name__ == "__main__":
    main()
