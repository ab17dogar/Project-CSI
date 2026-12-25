#!/usr/bin/env python3
"""What light is a capture missing, and which photo should be taken next?

    python3 benchmarks/capture_planning.py room_lamps room_panels room_window

Feasibility study. Captures are planned for novel views: photos point at the
subject. An inserted object is lit by everything *around* it, so a capture
can look complete and still light an object wrongly. Two parts:

views      Start from 4 photos of the table, add photos one at a time, and
           track the error of the inserted objects' appearance against the
           capture made from every photo. Strategies: more photos of the
           subject; random; most newly observed surface (an oracle version
           of next-best-view for reconstruction); and light-aware: the photo
           that sees the most of what is still unknown, weighted by how much
           the objects would respond to light from there.

exposures  All photos taken, but exposed for the walls, so lamps clip. Which
           few photos should be repeated with a short exposure? Random; most
           clipped pixels; light-aware: clipped surface weighted by the
           objects' response.

The missing-light map needs no ground truth. Light transport is linear, so
rendering the objects with every known Gaussian black and a unit
environment behind the capture gives U, the response to unknown light, and
with clipped Gaussians set to 1 it adds C, the response per unit of clipped
radiance. If unknown radiance is at most B, the true appearance lies in
[L, L + (U + C) B], under the capture's own geometry.
"""
import argparse
import csv
import json
import math
import subprocess
import tempfile
from pathlib import Path

import numpy as np

import common
from capture_rooms import (CAMERA, OBJECT_CENTER, OBJECT_MATERIALS, OBJECTS, OUT, fuse, interior_poses, read_pfm,
                           render_view, scene_xml, write_ply)

LUM = np.array([0.2126, 0.7152, 0.0722])
BEST = ["--field-sampler", "tree", "--field-tree", "cost", "--field-compensation", "1", "--field-eval", "single"]
VOXEL, FOV, WIDTH = 0.04, 75.0, 160
TW, TH = 48, 24  # directions around the objects


def texel_directions():
    v, u = np.meshgrid((np.arange(TH) + 0.5) / TH, (np.arange(TW) + 0.5) / TW, indexing="ij")
    th, ph = v * np.pi, u * 2 * np.pi - np.pi
    d = np.stack([np.sin(th) * np.cos(ph), np.cos(th), np.sin(th) * np.sin(ph)], -1).reshape(-1, 3)
    return d, (np.sin(th) * (np.pi / TH) * (2 * np.pi / TW)).reshape(-1)


def write_unit_hdr(path):
    """A constant environment of radiance 1 (Radiance RGBE, flat)."""
    with open(path, "wb") as f:
        f.write(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y 4 +X 8\n" + bytes([128, 128, 128, 129]) * 32)


def subset(views, idx):
    return [views[i] for i in idx]


class room:
    def __init__(self, name, renderer, seconds):
        self.name, self.renderer, self.seconds = name, renderer, seconds
        self.dir = OUT / name / "planning"
        self.dir.mkdir(parents=True, exist_ok=True)
        info = json.loads((OUT / name / "capture.json").read_text())
        self.white = 2.0 ** -info["exposure_stops"]
        c = np.array(OBJECT_CENTER)
        # Photos of the subject: an orbit around the table.
        self.poses = []
        for i in range(24):
            phi = 2 * math.pi * (i * 0.381966)
            e = np.array([1.7 * math.cos(phi), 1.25 + 0.35 * math.sin(2.4 * i), 1.6 * math.sin(phi)])
            if name == "room_partition":
                e[2] = max(e[2], -0.75)
            self.poses.append((e, c - (0, 0.15, 0)))
        self.n_orbit = len(self.poses)
        self.poses += interior_poses(60, 1, name)
        spp = {"room_uplight": 512}.get(name, 32)  # indirect light only: slow to converge
        cache = self.dir / f"views_{spp}spp.npz"
        keys = ("rgb", "p", "n", "valid", "eye")
        if not cache.is_file():
            views = [render_view(renderer, OUT / name / "room.xml", pose, self.dir / f"v{i}", WIDTH, FOV, spp, 8_000_000 + i)
                     for i, pose in enumerate(self.poses)]
            np.savez(cache, **{f"{k}_{i}": v[k] for i, v in enumerate(views) for k in v})
        z = np.load(cache)
        self.views = [{k: z[f"{k}_{i}"] for k in keys} for i in range(len(self.poses))]
        if not (self.dir / "unit.hdr").is_file():
            write_unit_hdr(self.dir / "unit.hdr")
        # Which pixels show the objects, and their response to each direction:
        # a cosine lobe around the normal plus a glossy lobe around the mirror
        # direction. Rough, and all the planner needs.
        with tempfile.TemporaryDirectory(dir=self.dir) as tmp:  # several experiments may share a room
            (Path(tmp) / "bare.xml").write_text(scene_xml(OBJECT_MATERIALS, OBJECTS))
            subprocess.run([str(x) for x in (renderer, "--scene", f"{tmp}/bare.xml", "--samples", 1, "--quiet", "--no-denoise",
                                             "--out", f"{tmp}/g.png", "--geometry-out", f"{tmp}/g")], check=True, capture_output=True)
            depth, normal = read_pfm(f"{tmp}/g_depth.pfm")[..., 0], read_pfm(f"{tmp}/g_normal.pfm")
        self.mask = depth > 0
        N = normal[self.mask]
        view = np.array(CAMERA[1]) - np.array(CAMERA[0])
        view /= np.linalg.norm(view)
        mirror = view - 2 * (N @ view)[:, None] * N
        self.w, self.dw = texel_directions()
        self.importance = (np.maximum(N @ self.w.T, 0) / math.pi +
                           0.5 * 21 / (2 * math.pi) * np.maximum(mirror @ self.w.T, 0) ** 20).mean(0) * self.dw

    def render(self, g, label, env=False, seconds=None):
        write_ply(self.dir / f"{label}.ply", g, VOXEL)
        xml = scene_xml(OBJECT_MATERIALS, f'<GaussianField file="{label}.ply"/>' + OBJECTS)
        if env:
            xml = xml.replace("</ItemContainer>", '<Environment hdri="unit.hdr"/></ItemContainer>')
        (self.dir / f"{label}.xml").write_text(xml)
        subprocess.run([str(x) for x in (self.renderer, "--scene", self.dir / f"{label}.xml", "--time-budget", seconds or self.seconds,
                                         "--no-denoise", "--quiet", "--no-flip", "--seed", 5, "--out", self.dir / f"{label}.png",
                                         "--pfm", self.dir / f"{label}.pfm", *BEST)], check=True, capture_output=True)
        return read_pfm(self.dir / f"{label}.pfm") @ LUM

    def blocks(self, img, size=8):
        """Object luminance averaged over blocks: appearance, not noise."""
        h, w = (s // size * size for s in img.shape)
        cut = lambda x: x[:h, :w].reshape(h // size, size, w // size, size).sum((1, 3))
        m = cut(self.mask.astype(float))
        keep = m > 0.5 * size * size
        return (cut(img * self.mask)[keep] / m[keep])

    def unknown(self, g):
        """Fraction of each direction from the objects that ends nowhere."""
        v = g["p"] - np.array(OBJECT_CENTER)
        r = np.linalg.norm(v, axis=1)
        keep = r > 0.35
        v, r, n = v[keep] / r[keep, None], r[keep], g["n"][keep]
        solid = VOXEL ** 2 * np.abs((v * n).sum(1)) / r ** 2
        i = np.clip((np.arccos(np.clip(v[:, 1], -1, 1)) / np.pi * TH).astype(int), 0, TH - 1)
        j = np.clip(((np.arctan2(v[:, 2], v[:, 0]) + np.pi) / (2 * np.pi) * TW).astype(int), 0, TW - 1)
        return 1 - np.minimum(np.bincount(i * TW + j, solid, TW * TH) / self.dw / 0.8, 1)

    def sees(self, pose, points):
        e, a = (np.asarray(x, float) for x in pose)
        f = (a - e) / np.linalg.norm(a - e)
        right = np.cross(f, (0, 1, 0))
        right /= np.linalg.norm(right)
        up = np.cross(right, f)
        d = points - e
        z = d @ f
        t = math.tan(math.radians(FOV) / 2)
        return (z > 0.05) & (np.abs(d @ right) < z * t * 4 / 3) & (np.abs(d @ up) < z * t)

    def gain(self, i, hole, bounds):
        """Response-weighted unknown directions photo i would look at, the
        unknown surface assumed on the bounds of what has been seen."""
        lo, hi = bounds
        c = np.array(OBJECT_CENTER)
        with np.errstate(divide="ignore"):
            t = np.where(self.w > 0, (hi - c) / self.w, np.where(self.w < 0, (lo - c) / self.w, np.inf)).min(1)
        return float((self.importance * hole * self.sees(self.poses[i], c + t[:, None] * self.w)).sum())


def interval(est, margin, truth, noise=0.05):
    """Does [est, est + margin] hold the truth? Per block of object pixels, up
    to a relative tolerance for Monte Carlo noise. looseness: width of the
    interval over the light that is really missing."""
    ok = (truth >= est * (1 - noise)) & (truth <= (est + margin) * (1 + noise))
    return {"covered": float(ok.mean()), "margin": float(margin.mean() / truth.mean()),
            "looseness": float(margin.sum() / max((truth - est).sum(), 1e-9))}


def max_excess(r):
    """The largest luminance clipping removed: B of the bound for exposures."""
    return max(float(((v["rgb"] - np.minimum(v["rgb"], r.white)) @ LUM).max()) for v in r.views)


def plan_views(r, steps, rng, rows):
    full = r.blocks(r.render(fuse(r.views, VOXEL), "full", seconds=4 * r.seconds))
    start = [0, 6, 12, 18]
    interior = list(range(r.n_orbit, len(r.views)))
    all_cells = fuse(r.views, VOXEL)

    offsets = np.concatenate([[0], np.cumsum([v["valid"].sum() for v in r.views])])
    cells = [set(np.unique(all_cells["inv"][offsets[i]:offsets[i + 1]])) for i in range(len(r.views))]
    runs = [("subject", 0), ("random", 0), ("random", 1), ("random", 2), ("surface", 0), ("light", 0)]
    for strategy, rep in runs:
        chosen = list(start)
        order = {"subject": [i for i in range(r.n_orbit) if i not in start], "random": list(rng.permutation(interior))}.get(strategy)
        for k in range(steps + 1):
            g = fuse(subset(r.views, chosen), VOXEL)
            est = r.blocks(r.render(g, "partial"))
            u = r.blocks(r.render({**g, "c": np.zeros_like(g["c"])}, "missing", env=True))
            rows.append({"room": r.name, "strategy": strategy, "rep": rep, "photos": len(chosen),
                         "error": float(np.abs(est - full).mean() / full.mean()), "missing": float(u.mean()),
                         "missing_light": float((full - est).mean() / full.mean()),
                         **interval(est, u * max(float((v["rgb"] @ LUM).max()) for v in r.views), full),
                         "surface": len(set().union(*[cells[i] for i in chosen])) / len(all_cells["p"])})
            if k == steps:
                break
            left = [i for i in range(len(r.views)) if i not in chosen]
            if order is not None:
                chosen.append(int(order[k]))
            elif strategy == "surface":
                seen = set().union(*[cells[i] for i in chosen])
                chosen.append(max(left, key=lambda i: len(cells[i] - seen)))
            else:
                hole, b = r.unknown(g), (g["p"].min(0), g["p"].max(0))
                chosen.append(max(left, key=lambda i: r.gain(i, hole, b)))
        sel = [x for x in rows if x["room"] == r.name and x["strategy"] == strategy and x["rep"] == rep]
        print(f"{r.name:12s} {strategy:8s} error " + " ".join(f"{x['error']:.2f}" for x in sel) +
              " | U " + " ".join(f"{x['missing']:.2f}" for x in sel), flush=True)


def plan_exposures(r, budget, rng, rows):
    p_all = [v["rgb"][v["valid"]] for v in r.views]
    full = fuse(r.views, VOXEL)
    truth = r.blocks(r.render(full, "full", seconds=4 * r.seconds))
    bound = max_excess(r)
    inv, n = full["inv"], len(full["p"])
    offsets = np.concatenate([[0], np.cumsum([len(x) for x in p_all])])
    rgb = np.concatenate(p_all)
    ldr = np.minimum(rgb, r.white)
    clipped = (rgb >= r.white).any(1)
    # Share of a cell's pixels that clip. Its lost radiance is at most this
    # share times B, and a stray noisy pixel does not make a cell a lamp.
    share = np.bincount(inv, clipped, n) / np.bincount(inv, minlength=n)

    def capture(bracketed):
        """Short exposures give the true radiance of the cells they see.
        Other cells keep the mean of all their pixels, clipped ones included:
        using only the unclipped ones would be biased dark."""
        short = np.zeros(len(rgb), bool)
        for i in bracketed:
            short[offsets[i]:offsets[i + 1]] = True
        resolved = np.bincount(inv, short, n) > 0
        use = short | ~(resolved & (share > 0))[inv]
        value = np.where(short[:, None], rgb, ldr)
        cnt = np.bincount(inv[use], minlength=n)
        return np.stack([np.bincount(inv[use], value[use][:, k], n) for k in range(3)], 1) / cnt[:, None], ~resolved

    # The light-aware score of a clipped cell: the objects' response to its
    # direction times its solid angle.
    v = full["p"] - np.array(OBJECT_CENTER)
    dist = np.linalg.norm(v, axis=1)
    w = v / dist[:, None]
    i = np.clip((np.arccos(np.clip(w[:, 1], -1, 1)) / np.pi * TH).astype(int), 0, TH - 1)
    j = np.clip(((np.arctan2(w[:, 2], w[:, 0]) + np.pi) / (2 * np.pi) * TW).astype(int), 0, TW - 1)
    score = (r.importance / r.dw)[i * TW + j] * np.abs((w * full["n"]).sum(1)) / dist ** 2
    cells = [np.unique(inv[offsets[k]:offsets[k + 1]][clipped[offsets[k]:offsets[k + 1]]]) for k in range(len(p_all))]
    counts = [int(clipped[offsets[k]:offsets[k + 1]].sum()) for k in range(len(p_all))]
    for strategy, rep in [("random", 0), ("random", 1), ("random", 2), ("clipped pixels", 0), ("light", 0)]:
        chosen, order = [], list(rng.permutation(len(p_all)))
        for k in range(budget + 1):
            c, still = capture(chosen)
            est = r.blocks(r.render({**full, "c": c}, "bracket"))
            resp = r.blocks(r.render({**full, "c": np.repeat((still * share)[:, None], 3, 1)}, "clipresp"))
            rows.append({"room": r.name, "strategy": strategy, "rep": rep, "short_exposures": k,
                         "error": float(np.abs(est - truth).mean() / truth.mean()), "clip_response": float(resp.mean()),
                         **interval(est, resp * bound, truth)})
            if k == budget:
                break
            left = [x for x in range(len(p_all)) if x not in chosen]
            if strategy == "random":
                chosen.append(int(order[k]))
            elif strategy == "clipped pixels":
                chosen.append(max(left, key=lambda x: counts[x]))
            else:
                chosen.append(max(left, key=lambda x: float((score * still * share)[cells[x]].sum())))
        sel = [x for x in rows if x["room"] == r.name and x["strategy"] == strategy and x["rep"] == rep]
        print(f"{r.name:12s} exposures, {strategy:14s} error " + " ".join(f"{x['error']:.2f}" for x in sel) +
              " | C " + " ".join(f"{x['clip_response']:.4f}" for x in sel), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="*", default=["room_lamps", "room_panels", "room_window", "room_uplight", "room_partition"])
    ap.add_argument("--steps", type=int, default=8)
    ap.add_argument("--budget", type=int, default=4)
    ap.add_argument("--time", type=float, default=0.6)
    ap.add_argument("--part", choices=["views", "exposures", "both"], default="both")
    ap.add_argument("--name", default="capture_planning")
    ap.add_argument("--bin")
    args = ap.parse_args()
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    renderer = common.find_renderer(args.bin)
    views, exposures = [], []
    for name in args.rooms:
        r = room(name, renderer, args.time)
        rng = np.random.default_rng(4)
        if args.part != "exposures":
            plan_views(r, args.steps, rng, views)
        if args.part != "views":
            plan_exposures(r, args.budget, rng, exposures)
    for fname, rows in (("views.csv", views), ("exposures.csv", exposures)):
        if rows:
            with open(out / fname, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(rows[0]))
                w.writeheader()
                w.writerows(rows)


if __name__ == "__main__":
    main()
