#!/usr/bin/env python3
"""Light-aware capture: experiments on synthetic rooms.

    python3 benchmarks/light_aware.py subject room_lamps room_window   # photos of the subject only
    python3 benchmarks/light_aware.py plan room_partition              # which photo next?
    python3 benchmarks/light_aware.py clipped room_panels              # lamps clip: do the walls tell?

A room (capture_rooms.py) is photographed partly, the photos are fused into
Gaussians, and light_bounds.py works out which light is consistent with them.
Errors are measured against a path-traced image of the true room with the
objects in it, per object. Needs captures/<room>/planning (the photos,
written by capture_planning.py) and captures/<room>/insertion/truth.pfm.
"""
import argparse
import csv
import json
import subprocess
import time
from pathlib import Path

import numpy as np

import common
from capture_planning import room as photo_room
from capture_rooms import CAMERA, OBJECT_MATERIALS, OBJECTS, OUT, fuse, read_pfm, scene_xml, write_ply
from light_bounds import LUM, carver, clusters, consistent_light, make_tiles, run_transport

VOXEL, CELL, TILE = 0.04, 0.6, 0.45
LIMIT = 200.0  # radiance no unknown source exceeds; only matters where no captured surface looks
OBJECTS_AT = {"plastic": (-0.36, 0.95, 0.05), "metal": (0.38, 0.93, -0.08), "clay": (0.03, 0.87, 0.17)}


def object_rows(work, block=13):
    """Pixels of the objects, grouped into blocks: row per pixel, object per row."""
    from scipy import ndimage
    xml = work / "bare.xml"
    xml.write_text(scene_xml(OBJECT_MATERIALS, OBJECTS))
    g = work / "bare"
    subprocess.run([str(common.ROOT / "build" / "Raytracer"), "--scene", str(xml), "--samples", "1", "--quiet", "--no-denoise",
                    "--out", f"{g}.png", "--geometry-out", str(g)], check=True, capture_output=True)
    z = read_pfm(f"{g}_depth.pfm")[..., 0]
    H, W = z.shape
    e, a = (np.array(v, float) for v in CAMERA[:2])
    w = (e - a) / np.linalg.norm(e - a)
    u = np.cross((0, 1, 0), w)
    u /= np.linalg.norm(u)
    v = np.cross(w, u)
    t = np.tan(np.radians(CAMERA[2]) / 2)
    ray = -w + ((np.arange(W) + 0.5) / W * 2 - 1)[None, :, None] * t * 4 / 3 * u + (1 - (np.arange(H) + 0.5) / H * 2)[:, None, None] * t * v
    p = e + z[..., None] * ray
    near = np.argmin(np.linalg.norm(p[..., None, :] - np.array(list(OBJECTS_AT.values())), axis=-1), -1)
    rows, owner = np.full(z.shape, -1, np.int32), []
    for k in range(len(OBJECTS_AT)):
        m = ndimage.binary_erosion((z > 0) & (near == k))
        y, x = np.nonzero(m)
        nb = max(1, round((x.max() - x.min() + 1) / block)), max(1, round((y.max() - y.min() + 1) / block))
        ix = ((x - x.min()) * nb[0] // (x.max() - x.min() + 1)) + nb[0] * ((y - y.min()) * nb[1] // (y.max() - y.min() + 1))
        for b in np.unique(ix):
            s = ix == b
            if s.sum() >= 0.3 * block * block:
                rows[y[s], x[s]] = len(owner)
                owner.append(k)
    return rows, np.array(owner)


def lamp_scale(g, views, poses, spacing, reach, fov, bright=3.0, sigma=0.62, opacity=0.95):
    """Per Gaussian: factor that makes small bright surfaces send out the light
    the photos recorded. One disc per occupied voxel enlarges a small lamp;
    a trained capture would not, because it is fitted to the photos. For
    each bright cluster: its projected area in the photos over that of its
    discs, cut at half opacity as light_transport does."""
    lum = g["c"] @ LUM
    label = clusters(g["p"], (lum > bright * np.median(lum)).astype(float), reach)
    factor = np.ones(len(lum))
    if label.max() < 0:
        return factor
    seen, drawn = np.zeros(label.max() + 1), np.zeros(label.max() + 1)
    radius = sigma * spacing * np.sqrt(2 * np.log(2 * opacity))
    start = 0
    for v, (eye, at) in zip(views, poses):
        H, W = v["valid"].shape
        idx = np.full((H, W), -1)
        k = v["valid"].sum()
        idx[v["valid"]] = label[g["inv"][start:start + k]]
        start += k
        fwd = (np.asarray(at, float) - eye) / np.linalg.norm(np.asarray(at, float) - eye)
        d = v["p"] - v["eye"]
        dist = np.linalg.norm(d, axis=-1)
        cos = (d @ fwd) / np.maximum(dist, 1e-9)
        dw = (2 * np.tan(np.radians(fov) / 2) / H) ** 2 * cos ** 3
        border = np.zeros((H, W), bool)
        border[[0, -1]] = border[:, [0, -1]] = True
        for c in np.unique(idx[idx >= 0]):
            m = idx == c
            if m.sum() < 6 or (m & border).any():
                continue
            q, nq = g["p"][label == c], g["n"][label == c]
            w = v["eye"] - q.mean(0)
            r = np.linalg.norm(w)
            w /= r
            facing = nq @ w > 0.05
            if not facing.any():
                continue
            # Union of the discs' projections, on a grid.
            a = np.cross(w, (0, 1, 0) if abs(w[1]) < 0.9 else (1, 0, 0))
            a /= np.linalg.norm(a)
            b = np.cross(w, a)
            h = spacing / 8
            x = (q[facing] - q.mean(0)) @ np.stack([a, b], 1)
            nn = nq[facing] @ np.stack([a, b, w], 1)
            lo = x.min(0) - radius
            n = np.ceil((x.max(0) + radius - lo) / h).astype(int) + 1
            grid = np.zeros(n, bool)
            o = np.arange(-int(radius / h) - 1, int(radius / h) + 2)
            ox, oy = (o_.ravel() * h for o_ in np.meshgrid(o, o))
            # A point (ox, oy) of the projection lies on the disc if its lift is within the radius.
            z = -(nn[:, :1] * ox + nn[:, 1:2] * oy) / np.maximum(nn[:, 2:], 1e-3)
            on = ox ** 2 + oy ** 2 + z ** 2 <= radius ** 2
            i = np.floor((x[:, None, :] + np.stack([ox, oy], -1)[None] - lo) / h).astype(int)
            i = i[on]
            i = i[((i >= 0) & (i < n)).all(1)]
            grid[i[:, 0], i[:, 1]] = True
            seen[c] += (dw * dist ** 2)[m].sum()
            drawn[c] += grid.sum() * h * h
    ratio = np.where(drawn > 0, seen / np.maximum(drawn, 1e-12), 1.0)
    factor[label >= 0] = np.clip(ratio, 0.3, 1.2)[label[label >= 0]]
    return factor


class study:
    def __init__(self, name, threads=1, tag=""):
        self.name, self.threads = name, threads
        self.dir = OUT / name / f"light{tag}"
        self.dir.mkdir(parents=True, exist_ok=True)
        r = photo_room(name, common.find_renderer(None), 0.1)
        self.views, self.poses, self.white, self.sees, self.n_subject = r.views, r.poses, r.white, r.sees, r.n_orbit
        self.rows, self.owner = object_rows(self.dir)
        self.names = list(OBJECTS_AT)
        # What a perfect capture would give.
        ref = self.dir / "truth_reference.f32"
        if not ref.is_file():
            self.rows.astype("<i4").tofile(self.dir / "rows.i32")
            subprocess.run([str(x) for x in (common.ROOT / "build" / "light_transport", "--reference", OUT / name / "room.xml", "--scene",
                                             OUT / name / "truth.xml", "--rows", self.dir / "rows.i32", "--spp", 512, "--threads", 4,
                                             "--out", self.dir / "truth")], check=True)
        self.truth = np.fromfile(ref, "<f4").reshape(-1, 3).astype(float)
        self.weight = np.bincount(self.rows[self.rows >= 0]).astype(float)
        p = np.concatenate([v["p"][v["valid"]] for v in self.views])
        self.carver = carver(p.min(0), p.max(0))
        cache = self.dir / "carved.npz"
        if not cache.is_file():
            np.savez_compressed(cache, seen=np.stack([self.carver.photo(v["eye"], v["p"][v["valid"]]) for v in self.views]))
        self.carved = np.load(cache)["seen"]

    def per_object(self, x):
        """Mean over each object's pixels of a per-row quantity."""
        return np.stack([np.average(x[self.owner == k], axis=0, weights=self.weight[self.owner == k])
                         for k in range(len(self.names))])

    def capture(self, photos, clipped=False, short=()):
        """The photos fused into Gaussians. clipped: ordinary photos, whose
        radiance saturates; those in `short` were repeated with a short
        exposure."""
        vs = [self.views[i] for i in photos]
        g = fuse(vs, VOXEL)
        rgb = np.concatenate([v["rgb"][v["valid"]] for v in vs])
        n, inv = len(g["p"]), g["inv"]
        g["share"] = np.zeros(n)
        if clipped:
            fine = np.concatenate([np.full(v["valid"].sum(), i in short) for i, v in zip(photos, vs)])
            over = (rgb >= self.white).any(1)
            share = np.bincount(inv, over, n) / np.bincount(inv, minlength=n)
            resolved = np.bincount(inv, fine, n) > 0
            use = fine | ~(resolved & (share > 0))[inv]
            value = np.where(fine[:, None], rgb, np.minimum(rgb, self.white))
            count = np.bincount(inv[use], minlength=n)
            g["c"] = np.stack([np.bincount(inv[use], value[use][:, k], n) for k in range(3)], 1) / count[:, None]
            g["share"] = share * ~resolved
        g["c"] = g["c"] * lamp_scale(g, vs, [self.poses[i] for i in photos], VOXEL, 3.5 * VOXEL, 75.0)[:, None]
        return g

    def simulate(self, g, photos, rays=1024, spp=96, tile=TILE, cell=CELL, hull_margin=0.02, label="state", seed=1):
        write_ply(self.dir / f"{label}.ply", g, VOXEL)
        field = f'<GaussianField file="{label}.ply"/>'
        (self.dir / f"{label}.xml").write_text(scene_xml("", field))
        (self.dir / f"{label}_objects.xml").write_text(scene_xml(OBJECT_MATERIALS, field + OBJECTS))
        eyes = np.array([self.views[i]["eye"] for i in photos])
        hull = (np.minimum(g["p"].min(0), eyes.min(0)) - hull_margin, np.maximum(g["p"].max(0), eyes.max(0)) + hull_margin)
        n = np.maximum(1, np.round((hull[1] - hull[0]) / cell)).astype(int)
        refine = int(np.ceil(cell / self.carver.fine))
        unseen = self.carver.unseen(self.carved[list(photos)].any(0), *hull, n * refine)
        T = make_tiles(g, g["share"], VOXEL, size=tile)
        cl = clusters(g["p"], g["share"], 3.5 * VOXEL)
        work = self.dir / label
        work.mkdir(exist_ok=True)
        a, b = run_transport(self.dir / f"{label}.xml", work, hull, cell, T, self.dir / f"{label}_objects.xml", self.rows, cl,
                             g["share"], unseen, refine, rays=rays, light_samples=64, spp=spp, threads=self.threads, seed=seed)
        return {"tiles": T, "a": a, "b": b, "hull": hull, "photos": list(photos), "g": g}

    def fit(self, st, channels=(0, 1, 2), slack=0.1, intervals="objects", **kw):
        """Known light only, best fit and intervals, relative numbers left to
        the caller. intervals: None, "objects" (mean over each object) or
        "rows" (every block of pixels)."""
        b = st["b"]
        out = {"known": b.known.copy(), "best": b.known.copy(), "models": {}}
        groups = {"objects": len(self.names), "rows": len(self.owner), None: 0}[intervals]
        lo, hi = np.zeros((groups, 3)), np.zeros((groups, 3))
        for c in channels:
            m = consistent_light(st["tiles"], st["a"], c, LIMIT, slack=slack, **kw)
            out["models"][c] = m
            out["best"][:, c] = b.known[:, c] + b.response[:, c] @ m.x
            G = self.per_object(b.response[:, c]) if intervals == "objects" else b.response[:, c]
            K = self.per_object(b.known[:, c]) if intervals == "objects" else b.known[:, c]
            for k in range(groups):
                l, h, xl, xh = m.extremes(G[k])
                lo[k, c], hi[k, c] = K[k] + l, K[k] + h
                out.setdefault("adversary", {})[(k, c)] = (xl, xh)
        out["lo"], out["hi"] = lo, hi
        return out


# --------------------------------------------------------------------------
# Experiments
# --------------------------------------------------------------------------

def score(s, f, truth=None):
    """Per object: brightness relative to a perfect capture's, and the error
    of the blocks of pixels, for known light only and for the best fit; and
    the certified interval, widened by the capture's own error (the mean
    misfit of the tiles), which missing light does not include."""
    t, w = (s.truth if truth is None else truth) @ LUM, s.weight
    mis = float(np.mean([m.misfit / m.n for m in f["models"].values()]))
    out = []
    for k, name in enumerate(s.names):
        m = s.owner == k
        total = np.sum((t * w)[m])
        r = {"object": name, "misfit": mis}
        for key in ("known", "best"):
            x = f[key] @ LUM
            r[key] = np.sum((x * w)[m]) / total
            r[f"{key}_blocks"] = np.sum((np.abs(x - t) * w)[m]) / total
        if len(f["lo"]) == len(s.names):
            lo, hi = f["lo"][k] @ LUM * (1 - mis), f["hi"][k] @ LUM * (1 + mis)
            mean = total / w[m].sum()
            r.update(lo=lo / mean, hi=hi / mean, holds=int(lo <= mean <= hi))
        elif len(f["lo"]) == len(s.owner):
            lo, hi = f["lo"][m] @ LUM * (1 - mis), f["hi"][m] @ LUM * (1 + mis)
            r.update(width=np.sum((hi - lo) * w[m]) / total, holds=float(np.mean((lo <= t[m]) & (t[m] <= hi))))
        out.append(r)
    return out


def subject_sets(s, n, repeats, seed=0):
    """Photos of the subject: n of them, evenly spread around it."""
    k = s.n_subject
    order = np.argsort([np.arctan2(p[0][2], p[0][0]) for p in s.poses[:k]])
    rng = np.random.default_rng(seed)
    return [sorted(order[(np.arange(n) * k / n + rng.uniform(0, k)).astype(int) % k].tolist()) for _ in range(repeats)]


def run_subject(s, args):
    rows = []
    cases = [(n, i, p) for n, reps in ((2, 3), (4, 3), (8, 2), (24, 1)) for i, p in enumerate(subject_sets(s, n, reps))]
    cases.append(("all", 0, list(range(len(s.views)))))
    for n, i, photos in cases:
        for clipped in (False, True):
            st = s.simulate(s.capture(photos, clipped), photos)
            f = s.fit(st, slack=args.slack)
            for r in score(s, f):
                rows.append({"room": s.name, "photos": n, "set": i, "input": "clipped" if clipped else "hdr", "slack": args.slack, **r})
            g = [r for r in rows[-3:]]
            print(f"{s.name:14s} {str(n):>3s} photos #{i} {'clipped' if clipped else 'hdr':8s}" + " | ".join(
                f"{r['object']} {r['known']:.2f} -> {r['best']:.2f} [{r['lo']:.2f}, {r['hi']:.2f}]{'' if r['holds'] else ' MISSES'}" for r in g), flush=True)
    return rows


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiment", choices=["subject"])
    ap.add_argument("rooms", nargs="+")
    ap.add_argument("--slack", type=float, default=0.05)
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--name", default=None)
    args = ap.parse_args()
    out = common.RESULTS_DIR / (args.name or f"light_{args.experiment}")
    out.mkdir(parents=True, exist_ok=True)
    for name in args.rooms:
        s = study(name, args.threads, f"_{args.experiment}")
        rows = {"subject": run_subject}[args.experiment](s, args)
        with open(out / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
