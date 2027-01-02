#!/usr/bin/env python3
"""Light-aware capture: experiments on synthetic rooms.

    python3 benchmarks/light_aware.py subject   room_lamps --first      # a first look: four photos, a few minutes
    python3 benchmarks/light_aware.py subject   room_lamps room_window  # photos of the subject only
    python3 benchmarks/light_aware.py plan      room_partition          # which photo next? (--clipped: ordinary photos)
    python3 benchmarks/light_aware.py elsewhere room_panels             # objects anywhere in the room
    python3 benchmarks/light_aware.py stress    room_lamps-patterned    # one assumption broken
    python3 benchmarks/light_aware.py ablation | materials | tolerance | estimates | colors | power  room_uplight
    python3 benchmarks/light_aware.py alone | cap  room_glow            # what the sheet of paper can do without the walls
    python3 benchmarks/light_aware.py example   room_lamps              # what the worst case makes of the white walls
    python3 benchmarks/light_aware.py cost      room_lamps              # seconds, on a machine that does nothing else

A room (capture_rooms.py) is photographed partly, the photos are fused into
Gaussians, and light_bounds.py works out which light is consistent with them.
Brightness is relative to what a perfect capture would give: the objects path
traced in the original room. Photos and references are rendered once and kept
in captures/<room>/planning. Writes benchmarks/results/light_<experiment>/<room>.csv.
"""
import argparse
import csv
import subprocess
from dataclasses import replace
from time import perf_counter

import numpy as np

import common
from capture_planning import room as photo_room
from capture_rooms import (CAMERA, OBJECT_MATERIALS, OBJECTS, OUT, X, Z, fuse, quad, read_pfm, render_view, scene_xml, write_ply,
                           write_room)
from light_bounds import (BINARY, RAYS, SHEET, consistent_light, hull_receivers, in_color, half_sheet, lamps, make_tiles, misfit, one_light, run_transport, same_light, tile_accuracy, tiles, unseen_cells,
                          tolerance, variation, with_paper)

VOXEL, CELL, TILE = 0.04, 0.6, 0.3
FINE = 0.12  # a lamp smaller than this could hide in space counted as seen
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


def camera(pose, fov=75.0, aspect=4 / 3):
    """Of a photo from pose (position, point in the middle), as capture_views.photograph wants it."""
    e, at = (np.asarray(v, float) for v in pose)
    f = (at - e) / np.linalg.norm(at - e)
    r = np.cross(f, (0, 1, 0))
    r /= np.linalg.norm(r)
    t = np.tan(np.radians(fov) / 2)
    return "", e, r, np.cross(r, f), f, t * aspect, t


PAPER_AT = (0.0, 0.7505, 0.05)  # on the table, where the objects will stand
AROUND = np.array([(1.0, 0, 0), (0, 0, 1), (-1, 0, 0), (0, 0, -1)])  # the ways that the halves of a folded sheet face


def paper_radiance(name, spp):
    """One extra photo: the room with a sheet of A4 on the table."""
    cache = OUT / name / "planning" / "paper.npy"
    if not cache.is_file():
        (x, y, z), w, h = PAPER_AT, 0.21, 0.297
        text = (OUT / name / "room.xml").read_text()
        text = text.replace("</Materials>", '<Lambertian name="paper"><Color r="0.85" g="0.85" b="0.85"/></Lambertian>\n</Materials>')
        text = text.replace("</Objects>", quad((x - w / 2, y, z - h / 2), (0, 0, h), (w, 0, 0), "paper") + "\n</Objects>")
        xml = OUT / name / "paper.xml"
        xml.write_text(text)
        v = render_view(common.find_renderer(None), xml, ((0.35, 1.4, 0.9), PAPER_AT), OUT / name / "planning" / "paper", 160, 40, spp, 77)
        on = v["valid"] & (np.abs(v["p"] - PAPER_AT) < (0.45 * w, 2e-3, 0.45 * h)).all(-1)
        np.save(cache, v["rgb"][on].mean(0))
    return np.load(cache)


def folded_radiance(name, spp, threads):
    """Two extra photos: the sheet folded (half_sheet), and after a quarter turn. The path-traced light on its four halves."""
    cache = OUT / name / "planning" / "folded.npy"
    if not cache.is_file():
        faces = [half_sheet(f) for f in AROUND]
        r, work = np.concatenate([np.concatenate([PAPER_AT + p + 0.002 * n, np.tile(n, (len(p), 1))], 1) for p, n in faces]), OUT / name / "planning"
        r.astype("<f4").tofile(work / "folded.f32")
        subprocess.run([str(x) for x in (BINARY, "--reference", OUT / name / "room.xml", "--receivers", work / "folded.f32", "--spp", spp, "--threads", threads,
                                         "--out", work / "folded")], check=True)
        np.save(cache, 0.85 * np.fromfile(work / "folded_reference.f32", "<f4").reshape(len(faces), -1, 3).mean(1))
    return np.load(cache)


def with_contrast(rgb, white, strength=0.5):
    """The radiance that a JPEG seems to show when it is read as plain sRGB,
    although the camera raised its contrast, as most do. Mid-gray gets a slope
    of 1 + strength / 2 on the values of the picture. White stays white."""
    x = np.clip(rgb / white, 0, 1)
    y = np.where(x <= 0.0031308, 12.92 * x, 1.055 * np.maximum(x, 1e-9) ** (1 / 2.4) - 0.055)
    y = y + strength * (y * y * (3 - 2 * y) - y)
    return np.where(rgb < white, white * np.where(y <= 0.04045, y / 12.92, ((y + 0.055) / 1.055) ** 2.4), rgb)


class study:
    """A room, photos of it, and the objects to insert."""

    def __init__(self, name, threads=1, tag="", chrome=False):
        self.name, self.threads = name, threads
        if not (OUT / name / "capture.json").is_file():
            write_room(name)
        self.dir = OUT / name / f"light{tag}"
        self.dir.mkdir(parents=True, exist_ok=True)
        r = photo_room(name, common.find_renderer(None), 0.1)
        self.views, self.poses, self.white, self.sees, self.n_subject = r.views, r.poses, r.white, r.sees, r.n_orbit
        self.paper = paper_radiance(name, {"room_uplight": 4096}.get(name, 512))
        # chrome: the metal ball polished to a mirror.
        self.materials = OBJECT_MATERIALS.replace('<Roughness value="0.25"/>', '<Roughness value="0.04"/>') if chrome else OBJECT_MATERIALS
        truth_xml = OUT / name / ("truth_chrome.xml" if chrome else "truth.xml")
        if chrome:
            truth_xml.write_text((OUT / name / "truth.xml").read_text().replace(OBJECT_MATERIALS, self.materials))
        self.rows, self.owner = object_rows(self.dir)
        self.names = list(OBJECTS_AT)
        # What a perfect capture would give.
        ref = OUT / name / "planning" / f"{truth_xml.stem}_reference.f32"
        if not ref.is_file():
            self.rows.astype("<i4").tofile(self.dir / "rows.i32")
            subprocess.run([str(x) for x in (BINARY, "--reference", OUT / name / "room.xml", "--scene",
                                             truth_xml, "--rows", self.dir / "rows.i32", "--spp", 1024, "--threads", 4,
                                             "--out", str(ref)[:-len("_reference.f32")])], check=True)
        self.truth = np.fromfile(ref, "<f4").reshape(-1, 3).astype(float)
        self.weight = np.bincount(self.rows[self.rows >= 0]).astype(float)

    def per_object(self, x):
        """Mean over each object's pixels of a per-row quantity."""
        return np.stack([np.average(x[self.owner == k], axis=0, weights=self.weight[self.owner == k])
                         for k in range(len(self.names))])

    def capture(self, photos, clipped=False, short=(), error=0.0, contrast=False):
        """The photos fused into Gaussians. clipped: ordinary photos, whose
        radiance saturates; those in `short` were repeated with a short
        exposure. error: standard deviation of each photo's exposure, and
        half of it per pixel. contrast: the camera raised the contrast of
        ordinary photos, and nobody undid it."""
        vs = [self.views[i] for i in photos]
        if contrast:
            vs = [{**v, "rgb": with_contrast(v["rgb"], self.white)} for v in vs]
        if error:
            rng = np.random.default_rng(11)
            vs = [{**v, "rgb": v["rgb"] * np.exp(rng.normal(0, error)) * np.maximum(1 + rng.normal(0, error / 2, v["rgb"].shape), 0)}
                  for v in vs]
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
        if clipped:
            vs = [{**v, "rgb": v["rgb"] if i in short else np.minimum(v["rgb"], self.white), "short": i in short} for i, v in zip(photos, vs)]
        return same_light(g, vs, [camera(self.poses[i]) for i in photos], self.dir, self.threads, VOXEL, self.white)

    def simulate(self, g, photos, rays=RAYS, spp=384, tile=TILE, cell=CELL, hull_margin=0.02, label="state", seed=1, short=(), paper=1.0,
                 tiles_at_most=900, folded=False):
        write_ply(self.dir / f"{label}.ply", g, VOXEL)
        field = f'<GaussianField file="{label}.ply"/>'
        (self.dir / f"{label}.xml").write_text(scene_xml("", field))
        (self.dir / f"{label}_objects.xml").write_text(scene_xml(self.materials, field + OBJECTS))
        eyes = np.array([self.views[i]["eye"] for i in photos])
        hull = (np.minimum(g["p"].min(0), eyes.min(0)) - hull_margin, np.maximum(g["p"].max(0), eyes.max(0)) + hull_margin)
        n = np.maximum(1, np.round((hull[1] - hull[0]) / cell)).astype(int)
        refine = int(np.ceil(cell / FINE))
        unseen = unseen_cells([self.views[i] for i in photos], *hull, n * refine)
        sheet = (folded_radiance(self.name, {"room_uplight": 262144}.get(self.name, 32768), self.threads), PAPER_AT, AROUND) if folded else (self.paper * paper, PAPER_AT)
        T = with_paper(make_tiles(g, g["share"], VOXEL, size=tile, most=tiles_at_most), *sheet)
        cl, clipped = lamps(g, 3.5 * VOXEL)
        work = self.dir / label
        work.mkdir(exist_ok=True)
        a, b = run_transport(self.dir / f"{label}.xml", work, hull, cell, T, self.dir / f"{label}_objects.xml", self.rows, cl,
                             clipped, unseen, refine, rays=rays, light_samples=64, spp=spp, threads=self.threads, seed=seed, floor=True)
        return {"tiles": T, "a": a, "b": b, "hull": hull, "photos": list(photos), "g": g, "clusters": cl, "unseen": unseen,
                "refine": refine, "short": list(short), "pixels": [int(self.views[i]["valid"].sum()) for i in photos]}

    def light(self, st, paper=True, channel=1, ranges=True, elsewhere=None, **kw):
        """The objects under the light consistent with the tiles, per object,
        relative to what a perfect capture gives. The range [lo, hi] is
        widened by the capture's own accuracy: known light has errors too.
        elsewhere: responses of other objects that this light is meant for."""
        a, b, T, c = st["a"], st["b"], st["tiles"], channel
        t = self.per_object(self.truth[:, c])
        K, G = self.per_object(b.known[:, c]), self.per_object(b.response[:, c])
        matters = (a.response.sum(0) > 1e-9) | (b.response.sum((0, 1)) > 1e-9)
        if elsewhere is not None:
            matters |= elsewhere.sum(0) > 1e-9
        limit = np.where(matters, LIMIT, 0.0)
        if ("tolerance", c) not in st:
            st["tolerance", c] = tile_accuracy(T, a, st["hull"], st["g"], limit, c)
        tol = st["tolerance", c]
        accuracy = tol.mean
        m = consistent_light(T, a, c, limit, tol, use=None if paper else ~T.known, **kw)
        x = m.estimate(variation(a, st["hull"], st["g"], c))
        out = {"model": m, "accuracy": accuracy, "tolerance": tol, "known": K / t, "estimate": (K + G @ x) / t, "K": K, "G": G, "truth": t, "light": x}
        scale = np.ones(len(K))
        if ranges:
            e = [m.extremes(g) for g in G]
            out["lo"] = np.array([K[k] + v[0] for k, v in enumerate(e)]) / t * (1 - accuracy)
            out["hi"] = np.array([K[k] + v[1] for k, v in enumerate(e)]) / t * (1 + accuracy)
            out["worst"] = [(v[2], v[3]) for v in e]
            inside = np.clip(out["estimate"], out["lo"], out["hi"])  # it may be simpler than the range allows
            scale, out["estimate"] = inside / out["estimate"], inside
        for key, light in (("known_blocks", b.known[:, c]), ("estimate_blocks", (b.known[:, c] + b.response[:, c] @ x) * scale[self.owner])):
            out[key] = self.per_object(np.abs(light - self.truth[:, c])) / t
        return out


# --------------------------------------------------------------------------
# Experiments
# --------------------------------------------------------------------------

def subject_sets(s, n, repeats, seed=0):
    """Photos of the subject: n of them, evenly spread around it."""
    k = s.n_subject
    order = np.argsort([np.arctan2(p[0][2], p[0][0]) for p in s.poses[:k]])
    out = []
    for i in range(repeats):
        start = (i * 7 + seed) % k
        out.append(sorted(order[(np.round(np.arange(n) * k / n).astype(int) + start) % k].tolist()))
    return out


def table(s, r, **key):
    return [{"room": s.name, **key, "object": name, "accuracy": r["accuracy"],
             **{q: r[q][k] for q in ("known", "estimate", "known_blocks", "estimate_blocks", "lo", "hi") if q in r},
             **({"holds": int(r["lo"][k] <= 1 <= r["hi"][k])} if "lo" in r else {})} for k, name in enumerate(s.names)]


def show(rows, head):
    print(head + " | ".join(f"{r['object']} {r['known']:.2f} -> {r['estimate']:.2f}" +
                            (f" [{r['lo']:.2f}, {r['hi']:.2f}]{'' if r['holds'] else ' MISSES'}" if "lo" in r else "") for r in rows), flush=True)


def subject_cases(s):
    """Number of photos, number of the set, and the photos: 2 to 24 of the subject, and all."""
    return [(n, i, p) for n, reps in ((2, 1), (4, 3), (8, 1), (24, 1)) for i, p in enumerate(subject_sets(s, n, reps))] + [(len(s.views), 0, list(range(len(s.views))))]


def run_subject(s, args):
    """E1: what do the walls add to a few photos of the subject?"""
    rows = []
    for n, i, photos in [c for c in subject_cases(s) if not args.first or c[:2] == (4, 0)]:
        for clipped in (False, True):
            st = s.simulate(s.capture(photos, clipped), photos)
            for paper in (False, True):
                r = table(s, s.light(st, paper), photos=n, set=i, input="clipped" if clipped else "hdr", paper=int(paper))
                rows += r
                show(r, f"{s.name:14s} {n:3d} photos #{i} {'clipped' if clipped else 'hdr':8s}{'paper' if paper else '':6s}{r[0]['accuracy']:.3f}  ")
    return rows


# --------------------------------------------------------------------------
# Which photo next?
# --------------------------------------------------------------------------

def unknown_points(st, seed=0):
    """Points standing for each unknown: on its hull patch, in the unseen
    cells of its voxel, on its clipped surface. Returns points and owners."""
    a, (lo, hi), rng = st["a"], st["hull"], np.random.default_rng(seed)
    n = np.array(a.grid)
    size = (hi - lo) / n
    P, owner = [], []
    offset = 0
    for f in range(6):
        ax = f // 2
        b, c = (ax + 1) % 3, (ax + 2) % 3
        v, u = np.meshgrid(np.arange(n[c]), np.arange(n[b]), indexing="ij")
        for du in (0.25, 0.75):
            for dv in (0.25, 0.75):
                q = np.empty((u.size, 3))
                q[:, ax] = (hi if f % 2 else lo)[ax]
                q[:, b] = lo[b] + (u.ravel() + du) * size[b]
                q[:, c] = lo[c] + (v.ravel() + dv) * size[c]
                P.append(q)
                owner.append(offset + np.arange(u.size))
        offset += u.size
    m = n * st["refine"]
    cell = np.nonzero(st["unseen"])[0]
    i = np.stack([cell % m[0], cell // m[0] % m[1], cell // (m[0] * m[1])], 1)
    v = i // st["refine"]
    P.append(lo + (i + 0.5) * (hi - lo) / m)
    owner.append(offset + (v[:, 2] * n[1] + v[:, 1]) * n[0] + v[:, 0])
    offset += a.voxels
    k = np.nonzero(st["clusters"] >= 0)[0]
    P.append(st["g"]["p"][k])
    owner.append(offset + st["clusters"][k])
    P, owner = np.concatenate(P), np.concatenate(owner)
    # At most 12 points each.
    order = np.lexsort((rng.random(len(P)), owner))
    rank = np.arange(len(P)) - np.searchsorted(owner[order], owner[order])
    keep = order[rank < 12]
    return P[keep], owner[keep]


def solid_cells(st):
    """The fine grid, with the cells that hold a captured surface."""
    lo, hi = st["hull"]
    n = np.array(st["a"].grid) * st["refine"]
    size = (hi - lo) / n
    i = np.clip(np.floor((st["g"]["p"] - lo) / size).astype(int), 0, n - 1)
    solid = np.zeros(n, bool)
    solid[i[:, 0], i[:, 1], i[:, 2]] = True
    return solid, lo, size


def seen_share(s, st, poses):
    """(poses, unknowns): share of each unknown that a photo from the pose
    would show, as far as the current capture can tell: inside the picture
    and not behind a captured surface."""
    P, owner = unknown_points(st)
    X = st["a"].response.shape[1]
    total = np.maximum(np.bincount(owner, minlength=X), 1)
    solid, lo, size = solid_cells(st)
    out = np.zeros((len(poses), X))
    for v, pose in enumerate(poses):
        ok = np.nonzero(s.sees(pose, P))[0]
        e = np.asarray(pose[0], float)
        d = P[ok] - e
        r = np.linalg.norm(d, axis=1)
        t = np.arange(0.2, r.max(initial=0.0), 0.5 * FINE)
        q = np.floor((e + d[:, None] / r[:, None, None] * t[None, :, None] - lo) / size).astype(int)
        q = np.clip(q, 0, np.array(solid.shape) - 1)
        blocked = (solid[q[..., 0], q[..., 1], q[..., 2]] & (t[None] < r[:, None] - 0.3)).any(1)
        out[v] = np.bincount(owner[ok[~blocked]], minlength=X) / total
    return out


def new_surface(s, photos, v):
    """Oracle for the reconstruction baseline: how much surface not in the
    photos yet does photo v show?"""
    key = lambda i: np.unique(np.floor(s.views[i]["p"][s.views[i]["valid"]] / 0.1).astype(np.int64) @ np.array([1, 1000, 1000000]))
    have = np.unique(np.concatenate([key(i) for i in photos]))
    return len(np.setdiff1d(key(v), have))


def worst_case(r):
    """Per unknown: how far the darkest and the brightest consistent light
    differ there, in what they do to the objects (relative to their estimate)."""
    base = r["K"] + r["G"] @ r["model"].x
    return sum(r["G"][k] * np.abs(hi - lo) / base[k] for k, (lo, hi) in enumerate(r["worst"]))


def cluster_share(st):
    """(photos, unknowns): share of each clipped surface that a photo shows."""
    a, g, cl = st["a"], st["g"], st["clusters"]
    out = np.zeros((len(st["photos"]), a.response.shape[1]))
    total = np.maximum(np.bincount(cl[cl >= 0], minlength=a.clusters), 1)
    start = 0
    for i, n in enumerate(st["pixels"]):
        k = np.unique(g["inv"][start:start + n])
        start += n
        k = k[cl[k] >= 0]
        out[i, a.patches + a.voxels:] = np.bincount(cl[k], minlength=a.clusters) / total
    return out


def looseness(r, revealed):
    """How far the average object could still vary, hi / lo, if those
    unknowns were known."""
    base = r["K"] + r["G"] @ r["model"].x
    lo, hi = r["model"].extremes((r["G"] / base[:, None]).mean(0), revealed)[:2]
    known = (r["K"] / base).mean()
    return (known + hi) / (known + lo)


def next_action(s, st, r, strategy, rng, order, clipped):
    """("photo", pose) or ("short", photo already taken): what to do next."""
    rest = [v for v in range(len(s.poses)) if v not in st["photos"]]
    if strategy == "random":
        return "photo", int(rng.choice(rest))
    if strategy == "subject":
        return "photo", next(v for v in order if v not in st["photos"])
    if strategy == "bracket" and st["photos"][-1] not in st["short"] and len(st["photos"]) > 4:
        return "short", st["photos"][-1]  # every new photo in two exposures
    if strategy in ("surface", "bracket"):
        return "photo", max(rest, key=lambda v: new_surface(s, st["photos"], v))
    actions, share = [("photo", v) for v in rest], seen_share(s, st, [s.poses[v] for v in rest])
    share[:, st["a"].patches + st["a"].voxels:] = 0  # a normal photo does not resolve what clipped
    if clipped:
        again = [k for k, v in enumerate(st["photos"]) if v not in st["short"]]
        actions += [("short", st["photos"][k]) for k in again]
        share = np.concatenate([share, cluster_share(st)[again]])
    if strategy == "response":  # where light would matter, whatever the walls say
        return actions[int(np.argmax(share @ (r["G"] / r["K"][:, None]).sum(0)))]
    score = share @ worst_case(r)
    if strategy == "worst case":
        return actions[int(np.argmax(score))]
    best = np.argsort(-score)[:10]  # look ahead: the worst case moves elsewhere
    return actions[min(best, key=lambda k: looseness(r, np.nonzero((share[k] > 0.5) & (r["model"].limit > 0))[0]))]


def run_plan(s, args):
    """E2: start from 4 photos of the subject and a sheet of paper, add one
    photo at a time. With --clipped, repeating a photo with a short exposure
    is an alternative to a new photo."""
    rows = []
    for start in args.starts:
        first = subject_sets(s, 4, start + 1)[start]
        st0 = s.simulate(s.capture(first, args.clipped), first, tiles_at_most=400)
        r0 = s.light(st0)
        for strategy in args.strategies:
            rng = np.random.default_rng([start, 5])
            order = subject_sets(s, 24, 1)[0]
            order = [order[(k * 7 + 3 * start) % 24] for k in range(24)]
            st, r = st0, r0
            for step in range(args.steps + 1):
                kind, v = "start", -1
                if step:
                    kind, v = next_action(s, st, r, strategy, rng, order, args.clipped)
                    photos, short = st["photos"] + [v] * (kind == "photo"), st["short"] + [v] * (kind == "short")
                    st = s.simulate(s.capture(photos, args.clipped, short), photos, short=short, tiles_at_most=400)
                    r = s.light(st)
                q = table(s, r, start=start, strategy=strategy, added=step, action=kind, pose=v, input="clipped" if args.clipped else "hdr")
                rows += q
                show(q, f"{s.name[5:]:9s} #{start} {strategy:10s} +{step} {kind:5s} {v:2d} {r['accuracy']:.3f}  ")
    return rows


# --------------------------------------------------------------------------
# Elsewhere, and when the assumptions break
# --------------------------------------------------------------------------

def mixed_set(s, extra):
    """4 photos of the subject and `extra` from all over the room."""
    n = len(s.poses) - s.n_subject
    return subject_sets(s, 4, 1)[0] + [s.n_subject + (7 * k + 3) % n for k in range(extra)]


def cubes(s, photos, n, seed=2, half=0.1):
    """Places for a white matte cube in space the photos looked through: its
    faces as tiles of 4 receivers, 6 per cube."""
    rng = np.random.default_rng(seed)
    lo, hi = np.array((-2.6, 0.2, -2.1)), np.array((2.6, 2.3, 2.1))
    n_cells = np.ceil((hi - lo + 0.6) / FINE).astype(int)
    seen = ~unseen_cells([s.views[i] for i in photos], lo - 0.3, hi + 0.3, n_cells).reshape(n_cells[::-1]).transpose(2, 1, 0)
    fine = (hi - lo + 0.6) / n_cells
    places = []
    while len(places) < n:
        p = rng.uniform(lo, hi)
        a, b = (np.floor((p + d - lo + 0.3) / fine).astype(int) for d in (-1.3 * half, 1.3 * half))
        if seen[a[0]:b[0] + 1, a[1]:b[1] + 1, a[2]:b[2] + 1].all() and all(np.linalg.norm(p - q) > 0.5 for q in places):
            places.append(p)
    r, normal = [], []
    for p in places:
        for axis in range(3):
            for sign in (-1, 1):
                d = np.zeros(3)
                d[axis] = sign
                u, v = np.roll(d, 1), np.roll(d, 2)
                r += [np.concatenate([p + half * d + 0.5 * half * (i * u + j * v), d]) for i in (-1, 1) for j in (-1, 1)]
                normal.append(d)
    k = len(normal)
    return np.array(places), tiles(np.array(r, np.float32), 4, np.ones((k, 3)), np.arange(k), np.zeros(k, bool), np.repeat(places, 6, 0),
                                   np.array(normal))


def run_elsewhere(s, args):
    """E3: objects anywhere in the room, the sheet of paper on the table."""
    rows = []
    for photos in (subject_sets(s, 4, 1)[0], mixed_set(s, 8)):
        places, C = cubes(s, photos, args.cubes)
        recv = s.dir / "cubes.f32"
        C.receivers.astype("<f4").tofile(recv)
        subprocess.run([str(x) for x in (BINARY, "--reference", OUT / s.name / "room.xml", "--receivers", recv, "--spp", 8192,
                                         "--threads", s.threads, "--out", s.dir / "cubes")], check=True)
        truth = np.fromfile(s.dir / "cubes_reference.f32", "<f4").reshape(args.cubes, -1, 3).mean(1)[:, 1]
        for clipped in (False, True):
            st = s.simulate(s.capture(photos, clipped), photos, spp=16)
            work = s.dir / "cubes_state"
            work.mkdir(exist_ok=True)
            b, _ = run_transport(s.dir / "state.xml", work, st["hull"], CELL, C, cluster=st["clusters"], share=st["g"]["share"],
                                 unseen=st["unseen"], refine=st["refine"], rays=4 * RAYS, light_samples=256, threads=s.threads)
            K, G = b.known[:, 1].reshape(args.cubes, 6).mean(1), b.response.reshape(args.cubes, 6, -1).mean(1)
            for paper in (False, True):
                r = s.light(st, paper, ranges=False, elsewhere=G)
                m, acc = r["model"], r["accuracy"]
                for k in range(args.cubes):
                    lo, hi = (K[k] + v for v in m.extremes(G[k])[:2])
                    lo, hi = lo * (1 - acc), hi * (1 + acc)
                    q = {"room": s.name, "photos": len(photos), "input": "clipped" if clipped else "hdr", "paper": int(paper), "cube": k,
                         "distance": np.linalg.norm(places[k] - PAPER_AT), "accuracy": acc, "known": K[k] / truth[k],
                         "estimate": np.clip(K[k] + G[k] @ r["light"], lo, hi) / truth[k], "lo": lo / truth[k], "hi": hi / truth[k]}
                    rows.append({**q, "holds": int(q["lo"] <= 1 <= q["hi"])})
                e = rows[-args.cubes:]
                med = lambda key: np.median([v[key] for v in e])
                print(f"{s.name:14s} {len(photos):2d} photos {'clipped' if clipped else 'hdr':8s}{'paper' if paper else '':6s} median known {med('known'):.2f} "
                      f"estimate {med('estimate'):.2f} [{med('lo'):.2f}, {med('hi'):.2f}], holds {sum(v['holds'] for v in e)}/{args.cubes}", flush=True)
    return rows


def run_stress(s, args):
    """E4: one assumption broken at a time. Rooms with a suffix (-patterned,
    -glossy, -clutter) break one by themselves."""
    rows = []
    cases = {"as assumed" if "-" not in s.name else s.name.split("-")[1]: ({}, {})}
    if "-" not in s.name:
        cases.update({"photo exposures 10% off": ({"error": 0.1}, {}), "room 0.5 m smaller than assumed": ({}, {"hull_margin": 0.5}),
                      "paper 10% darker than assumed": ({}, {"paper": 0.9}),
                      "camera raised the contrast": ({"contrast": True}, {"paper": with_contrast(s.paper, s.white) / s.paper})})
    for case, (a, b) in cases.items():
        for photos in (subject_sets(s, 4, 1)[0], mixed_set(s, 8)):
            for clipped in (False, True)["contrast" in a:]:  # with full range there is no such curve
                st = s.simulate(s.capture(photos, clipped, **a), photos, **b)
                r = table(s, s.light(st), case=case, photos=len(photos), input="clipped" if clipped else "hdr")
                rows += r
                show(r, f"{s.name[5:]:16s} {case:32s} {len(photos):2d} {'clipped' if clipped else 'hdr':8s}{r[0]['accuracy']:.3f}  ")
    return rows


def run_materials(s, args):
    """E5: does a mirror need more photos than a matte object? The range of
    every block of pixels instead of the object's mean."""
    rows = []
    for chrome in (False, True):
        s = study(s.name, args.threads, "_materials", chrome)
        for photos in (subject_sets(s, 4, 1)[0], mixed_set(s, 8), mixed_set(s, 26)):
            st = s.simulate(s.capture(photos), photos, spp=256, tiles_at_most=400)
            r = s.light(st, ranges=False)
            m, acc, b, w = r["model"], r["accuracy"], st["b"], s.weight
            for k in ([1] if chrome else range(3)):
                rng, est = [], []
                for i in np.nonzero(s.owner == k)[0]:
                    lo, hi = m.extremes(b.response[i, 1])[:2]
                    rng.append(((b.known[i, 1] + lo) * (1 - acc), (b.known[i, 1] + hi) * (1 + acc)))
                    est.append(np.clip(b.known[i, 1] + b.response[i, 1] @ r["light"], *rng[-1]))
                lo, hi = np.array(rng).T
                t, v, est = s.truth[s.owner == k, 1], w[s.owner == k], np.array(est)
                rows.append({"room": s.name, "photos": len(photos), "object": "chrome" if chrome else s.names[k], "blocks": len(t), "accuracy": acc,
                             "known_error": np.sum(np.abs(b.known[s.owner == k, 1] - t) * v) / np.sum(t * v),
                             "estimate_error": np.sum(np.abs(est - t) * v) / np.sum(t * v),
                             "median_ratio": np.median(hi / lo), "within_1.5": np.average(hi < 1.5 * lo, weights=v),
                             "holds": np.average((lo <= t) & (t <= hi), weights=v)})
                q = rows[-1]
                print(f"{s.name:14s} {len(photos):2d} photos {q['object']:8s} error {q['known_error']:.2f} -> {q['estimate_error']:.2f}, median hi/lo "
                      f"{q['median_ratio']:.2f}, within 1.5: {q['within_1.5']:.2f}, holds {q['holds']:.2f}", flush=True)
    return rows


def best_fit(m):
    """The light that explains the tiles best, whatever it looks like: the
    smallest error for which any light exists that shows the sheet of paper
    as it is, like the estimate."""
    from scipy.sparse import csr_matrix
    none, budget, off = (csr_matrix(np.zeros((1, m.X))), np.zeros(1), np.zeros(1)), 0.001, SHEET
    within = lambda mean: tolerance(mean, measured=off, nominal=True)
    while m.simplest(none, passes=1, budget=within(10.0)) is None:
        off *= 2
    while m.simplest(none, passes=1, budget=within(budget)) is None:
        budget *= 1.15
    m.simplest(none, passes=2, budget=within(1.02 * budget))
    return m.x


def run_ablation(s, args):
    """E6: simpler ways to complete the light, the parts of the method, and
    the sizes of its patches and tiles. 4 photos of the subject."""
    rows = []
    for i, photos in enumerate(subject_sets(s, 4, 3)):
        for clipped in (False, True):
            key = dict(set=i, input="clipped" if clipped else "hdr")
            g = s.capture(photos, clipped)
            st = s.simulate(g, photos)
            a, b, T = st["a"], st["b"], st["tiles"]
            full = s.light(st)
            K, G, t = full["K"], full["G"], full["truth"]

            def add(method, r):
                q = table(s, r, **key, method=method)
                for v in q:
                    v.setdefault("lo", ""), v.setdefault("hi", ""), v.setdefault("holds", "")
                rows.extend(q)
                show(table(s, r), f"{s.name[5:]:9s} #{i} {key['input']:8s}{method:28s}{r['accuracy']:.3f}  ")

            def plain(x):
                e = b.known[:, 1] + b.response[:, 1] @ x
                return {**full, "estimate": (K + G @ x) / t, "estimate_blocks": s.per_object(np.abs(e - s.truth[:, 1])) / t}

            def without_range(r):
                return {k: v for k, v in r.items() if k not in ("lo", "hi")}

            add("ours", full)
            add("ours, no paper", s.light(st, paper=False))
            fill = np.zeros(a.response.shape[1])
            fill[:a.patches] = np.average(g["c"][:, 1])
            add("unseen = mean of the seen", without_range(plain(fill)))
            add("unseen = what the sheet asks for", without_range(plain(one_light(T, a))))
            m = consistent_light(T, a, 1, full["model"].limit, full["tolerance"])
            add("best fit", without_range(plain(best_fit(m))))
            add("every tile its own paint", s.light(st, uniform_paint=False))
            for name, kw in (("ours, sheet folded", {"folded": True}), ("patches 0.4 m", {"cell": 0.4}), ("patches 0.9 m", {"cell": 0.9}), ("tiles 0.45 m", {"tile": 0.45})):
                add(name, s.light(s.simulate(g, photos, label="size", **kw)))
    return rows


def run_tolerance(s, args):
    """E7: does the true light meet the tolerance a partial capture sets
    itself? The light that truly arrives at its tiles is path traced in the
    room; each paint gets the albedo that suits it best (misfit)."""
    rows = []
    spp = {"room_uplight": 131072}.get(s.name, 4096)  # indirect light only: noise would pass for error
    last = None
    for n, reps in ((4, 3), (8, 1)):
        for i, photos in enumerate(subject_sets(s, n, reps)):
            for clipped in (False, True):
                st = s.simulate(s.capture(photos, clipped), photos, spp=16)
                T, tol = st["tiles"], s.light(st, ranges=False)["tolerance"]
                if last is None or not np.array_equal(last, T.receivers):
                    last, recv = T.receivers, s.dir / "tiles.f32"
                    last.astype("<f4").tofile(recv)
                    subprocess.run([str(x) for x in (BINARY, "--reference", OUT / s.name / "room.xml", "--receivers", recv, "--spp", spp,
                                                     "--threads", s.threads, "--out", s.dir / "tiles")], check=True)
                t = np.fromfile(s.dir / "tiles_reference.f32", "<f4").reshape(len(T.segment), -1, 3).mean(1)[:, 1].astype(float)
                e, sheet = misfit(T, t), np.nonzero(T.known)[0][0]
                rows.append({"room": s.name, "photos": n, "set": i, "input": "clipped" if clipped else "hdr", "tiles": len(e),
                             "mean": tol.mean, "true_mean": e.mean(), "knee": tol.knee, "tail": tol.tail,
                             "true_tail": np.maximum(e - tol.knee, 0).mean(), "paper": tol.measured,
                             "true_paper": abs(0.85 * t[sheet] / T.radiance[sheet, 1] - 1)})
                q = rows[-1]
                print(f"{s.name:14s} {n} photos #{i} {q['input']:8s} allowed / true light: mean {q['mean']:.3f} / {q['true_mean']:.3f}, tail "
                      f"{q['tail']:.4f} / {q['true_tail']:.4f}, paper {q['paper']:.3f} / {q['true_paper']:.3f}", flush=True)
    return rows


def run_estimates(s, args):
    """E8: how closely does the simplest light have to fit? Within the whole tolerance, as closely as the light that predicts other
    tiles best, or less closely as long as it predicts them as well within one, two or three standard errors. The captures of E1."""
    rows = []
    for n, i, photos in subject_cases(s):
        for clipped in (False, True):
            st = s.simulate(s.capture(photos, clipped), photos)
            first = s.light(st)
            lo, hi, limit, tol = first["lo"], first["hi"], first["model"].limit, first["tolerance"]
            rules = {"tolerance": replace(tol, fit=np.inf, simple=None)}
            for k, word in enumerate(("best", "one", "two", "three")):
                rules[word] = tile_accuracy(st["tiles"], st["a"], st["hull"], st["g"], limit, simpler=k)
            q = [{"room": s.name, "photos": n, "set": i, "input": "clipped" if clipped else "hdr", "object": o, "known": first["known"][k]} for k, o in enumerate(s.names)]
            for word, rule in rules.items():
                st["tolerance", 1] = rule
                e = np.clip(s.light(st, ranges=False)["estimate"], lo, hi)
                for k, r in enumerate(q):
                    r[f"estimate_{word}"] = e[k]
            rows += q
            print(f"{s.name:14s} {n:3d} photos #{i} {'clipped' if clipped else 'hdr':8s}" + "  ".join(f"{k[9:] or k} {np.mean([r[k] for r in q]):.2f}" for k in q[0] if k.startswith(("known", "estimate"))), flush=True)
    return rows


def run_colors(s, args):
    """E9: do the objects have the right color? Everything else here is about green. Red and blue linked to the green light
    (in_color), and every channel alone. Four photos of the subject, and a sheet of paper."""
    rows = []
    for i, photos in enumerate(subject_sets(s, 4, 3)):
        for clipped in (False, True):
            st = s.simulate(s.capture(photos, clipped), photos)
            T, a, hull, g = (st[k] for k in ("tiles", "a", "hull", "g"))
            K, G, t = (s.per_object(v) for v in (st["b"].known, st["b"].response, s.truth))
            limit = np.where((a.response.sum(0) > 1e-9) | (G.sum((0, 1)) > 1e-9), LIMIT, 0.0)
            tol = tile_accuracy(T, a, hull, g, limit)
            linked = in_color(T, a, hull, g, limit, tol)[0]
            alone = [linked[1] if c == 1 else consistent_light(T, a, c, limit, tol).estimate(variation(a, hull, g, c)) for c in range(3)]
            kind, off = "clipped" if clipped else "hdr", []
            for light, X in (("captured", 0 * linked), ("alone", alone), ("linked", linked)):
                e = (K + np.einsum("kcu,cu->kc", G, X)) / t
                rows += [{"room": s.name, "photos": 4, "set": i, "input": kind, "object": o, "light": light, "red": e[k, 0], "green": e[k, 1], "blue": e[k, 2]} for k, o in enumerate(s.names)]
                off.append(f"{light} {100 * np.abs(e[:, [0, 2]] / e[:, 1:2] - 1).max(1).mean():.1f}%")
            print(f"{s.name:14s} 4 photos #{i} {kind:8s} color off by: " + ", ".join(off), flush=True)
    return rows


def run_power(s, args, rho=0.7):
    """E10: another notion of simple light. Unseen surfaces reflect 70% of the light that reaches them, any number of times, what
    they send beyond that comes from lamps, and hidden lamps have as little power as possible. There are none in the floor. The captures of E6."""
    from scipy.sparse import eye
    rows = []
    for i, photos in enumerate(subject_sets(s, 4, 3)):
        for clipped in (False, True):
            st = s.simulate(s.capture(photos, clipped), photos)
            a, T, hull, g = (st[k] for k in ("a", "tiles", "hull", "g"))
            K, G, t = (s.per_object(v) for v in (st["b"].known[:, 1], st["b"].response[:, 1], s.truth[:, 1]))
            h, _ = run_transport(s.dir / "state.xml", s.dir / "state", hull, CELL, hull_receivers(hull, a.grid), None, None, *lamps(g, 3.5 * VOXEL), st["unseen"], st["refine"],
                                 threads=s.threads)
            # In terms of what the lamps send, y, the light is x = x0 + M y.
            matters, p = (a.response.sum(0) > 1e-9) | (G.sum(0) > 1e-9), a.patches
            on, H, M, x0 = matters[:p], h.response * matters, np.eye(len(matters)), np.zeros(len(matters))
            H[~on] = 0
            again = np.linalg.inv(np.eye(p) - rho * H[:, :p])
            M[:p, :p], M[:p, p:], x0[:p] = again, rho * again @ H[:, p:], rho * again @ (h.known[:, 1] * on)
            lamp = replace(a, known=a.known + (a.response @ x0)[:, None], response=a.response @ M, floor=None)
            power = np.concatenate([np.ones(p), np.full(a.voxels, 4 * ((hull[1] - hull[0]) / a.grid).mean()), np.full(a.clusters, 0.05)])  # as in variation(): a lamp in space shines to all sides
            edges, limit = (eye(len(power), format="csr"), np.zeros(len(power)), power), np.where(matters, LIMIT, 0.0)
            shines = limit.copy()
            shines[a.floor[0]] = 0
            tol = tile_accuracy(T, lamp, hull, g, shines, edges=edges)
            e, m = consistent_light(T, lamp, 1, shines, tol), consistent_light(T, a, 1, limit, tol)
            x = x0 + M @ e.estimate(edges)
            m.level, m.slack, m.x = e.level, e.slack, x0 + M @ e.x
            ends = np.array([m.extremes(v)[:2] for v in G])
            r = {"known": K / t, "lo": (K + ends[:, 0]) / t * (1 - tol.mean), "hi": (K + ends[:, 1]) / t * (1 + tol.mean), "accuracy": tol.mean}
            r["estimate"] = np.clip((K + G @ x) / t, r["lo"], r["hi"])
            kind = "clipped" if clipped else "hdr"
            rows += table(s, r, set=i, input=kind, method="least power of hidden lamps")
            show(table(s, r), f"{s.name[5:]:9s} #{i} {kind:8s}least power  {tol.mean:.3f}  ")
    return rows


def run_example(s, args, albedo=0.7):
    """E11: the example of Sec. 3.5 in the paper. The brightest light that the walls allow explains bright walls by dark paint: the albedo it
    gives the white walls, 0.7 in truth, and how many times the true light falls on them. Four photos of the subject."""
    rows, photos = [], subject_sets(s, 4, 3)[0]
    for clipped in (False, True):
        st = s.simulate(s.capture(photos, clipped), photos)
        T, a = st["tiles"], st["a"]
        white = (np.abs(T.normal[:, 1]) < 0.1) & ((np.abs(T.center[:, 2]) > Z - 0.05) | (T.center[:, 0] > X - 0.05)) & ~T.suspect & ~T.known
        for paper in (False, True):
            worst = s.light(st, paper=paper)["worst"]
            light = [np.mean((a.known[white, 1] + a.response[white] @ x) * albedo / T.radiance[white, 1]) for _, x in worst]
            rows += [{"room": s.name, "photos": 4, "set": 0, "input": "clipped" if clipped else "hdr", "paper": int(paper), "object": o, "tiles": int(white.sum()), "light": v, "albedo": albedo / v}
                     for o, v in zip(s.names, light)]
            print(f"{s.name:14s} {rows[-1]['input']:8s}{'with' if paper else 'without'} paper: {white.sum()} tiles of the white walls could have albedo {albedo / np.mean(light):.2f} under {np.mean(light):.1f} times the light", flush=True)
    return rows


def run_cost(s, args):
    """E12: seconds on one core to simulate a capture state, to find its tolerance, the estimate and the ranges of the three objects, and
    to choose the next photo. Four photos of the subject and a sheet of paper, with all tiles and with the 400 of the planner."""
    rows, photos = [], subject_sets(s, 4, 3)[0]
    for clipped in (False, True):
        g = s.capture(photos, clipped)
        for most in (900, 400):
            at = [perf_counter()]
            st = s.simulate(g, photos, tiles_at_most=most)
            at.append(perf_counter())
            r = s.light(st)
            at.append(perf_counter())
            next_action(s, st, r, "look ahead", None, None, clipped)
            at.append(perf_counter())
            rows.append({"room": s.name, "photos": 4, "set": 0, "input": "clipped" if clipped else "hdr", "tiles": len(st["tiles"].segment), "unknowns": int((r["model"].limit > 0).sum()),
                         **dict(zip(("simulate", "solve", "choose"), np.diff(at)))})
            q = rows[-1]
            print(f"{s.name:14s} {q['input']:8s}{q['tiles']} tiles, {q['unknowns']} unknowns: simulate {q['simulate']:.1f} s, solve {q['solve']:.1f} s, choose the next photo {q['choose']:.1f} s", flush=True)
    return rows


def run_alone(s, args):
    """E13: what do the walls add to the sheet of paper? Without them only the sheet has to be explained, flat or folded: by the simplest light
    that shows it as its photos do (alone), or for a flat one by the same light from everywhere (uniform). Four photos of the subject. The
    objects on the table, whose estimate from walls and sheet E6 has, and for the first set of photos white cubes anywhere in the room, with the walls, too."""
    rows, t = [], s.per_object(s.truth[:, 1])
    for i, photos in enumerate(subject_sets(s, 4, 3)):
        if i == 0:
            places, C = cubes(s, photos, args.cubes)
            C.receivers.astype("<f4").tofile(s.dir / "cubes.f32")
            subprocess.run([str(x) for x in (BINARY, "--reference", OUT / s.name / "room.xml", "--receivers", s.dir / "cubes.f32", "--spp", 8192,
                                             "--threads", s.threads, "--out", s.dir / "cubes")], check=True)
            there = np.fromfile(s.dir / "cubes_reference.f32", "<f4").reshape(args.cubes, -1, 3).mean(1)[:, 1]
        for clipped in (False, True):
            g, far = s.capture(photos, clipped), None
            for folded in (False, True):
                st = s.simulate(g, photos, folded=folded)
                a, b, T, hull = st["a"], st["b"], st["tiles"], st["hull"]
                groups = [(s.names, np.zeros(len(t)), s.per_object(b.known[:, 1]), s.per_object(b.response[:, 1]), t)]
                if i == 0:
                    if far is None:
                        (s.dir / "cubes_state").mkdir(exist_ok=True)
                        q, _ = run_transport(s.dir / "state.xml", s.dir / "cubes_state", hull, CELL, C, cluster=st["clusters"], share=g["share"], unseen=st["unseen"],
                                             refine=st["refine"], rays=4 * RAYS, light_samples=256, threads=s.threads)
                        far = [f"cube {k}" for k in range(args.cubes)], np.linalg.norm(places - PAPER_AT, axis=1), q.known[:, 1].reshape(args.cubes, 6).mean(1), q.response.reshape(args.cubes, 6, -1).mean(1), there
                    groups.append(far)
                matters = (a.response.sum(0) > 1e-9) | np.any([G.sum(0) > 1e-9 for _, _, _, G, _ in groups], 0)
                limit, edges = np.where(matters, LIMIT, 0.0), variation(a, hull, g, 1)
                tol = tile_accuracy(T, a, hull, g, limit)
                sheet = consistent_light(T, a, 1, limit, tolerance(1.0, measured=tol.measured, fit=1.0), use=T.known)
                lights = {"alone": (sheet, sheet.estimate(edges))}
                if not folded:
                    lights["uniform"] = None, one_light(T, a)
                if i == 0:
                    both = consistent_light(T, a, 1, limit, tol)
                    lights["walls"] = both, both.estimate(edges)
                for method, (m, x) in lights.items():
                    for names, distance, K, G, true in groups[method == "walls":]:
                        for k, name in enumerate(names):
                            r = {"room": s.name, "set": i, "input": "clipped" if clipped else "hdr", "sheet": "folded" if folded else "flat", "method": method, "object": name,
                                 "distance": distance[k], "accuracy": tol.mean, "known": K[k] / true[k], "estimate": (K[k] + G[k] @ x) / true[k], "lo": "", "hi": "", "holds": ""}
                            if m is not None:
                                lo, hi = m.extremes(G[k])[:2]
                                r.update(lo=(K[k] + lo) / true[k] * (1 - tol.mean), hi=(K[k] + hi) / true[k] * (1 + tol.mean))
                                r.update(estimate=np.clip(r["estimate"], r["lo"], r["hi"]), holds=int(r["lo"] <= 1 <= r["hi"]))
                            rows.append(r)
                        q = rows[-len(names):]
                        print(f"{s.name:14s} #{i} {q[0]['input']:8s}{q[0]['sheet']:7s}{method:8s}{'cubes' if len(names) > 3 else 'objects':8s}off by {100 * np.mean([abs(r['estimate'] - 1) for r in q]):5.1f}%"
                              + ("" if m is None else f", range {np.exp(np.mean([np.log(r['hi'] / r['lo']) for r in q])):.2f}, holds {sum(r['holds'] for r in q)}/{len(q)}"), flush=True)
    return rows


def run_cap(s, args):
    """E14: does it matter that no unknown source is brighter than LIMIT? The range of the objects with a quarter of this cap, with the cap itself
    and with four times as much, from walls and sheet and from the sheet alone, flat and folded. The first four photos of the subject."""
    rows, photos, t = [], subject_sets(s, 4, 3)[0], s.per_object(s.truth[:, 1])
    for clipped in (False, True):
        g = s.capture(photos, clipped)
        for folded in (False, True):
            st = s.simulate(g, photos, folded=folded)
            a, b, T, hull = st["a"], st["b"], st["tiles"], st["hull"]
            K, G, edges = s.per_object(b.known[:, 1]), s.per_object(b.response[:, 1]), variation(a, hull, g, 1)
            matters = (a.response.sum(0) > 1e-9) | (G.sum(0) > 1e-9)
            tol = tile_accuracy(T, a, hull, g, np.where(matters, LIMIT, 0.0))
            for method, use, allowed in (("alone", T.known, tolerance(1.0, measured=tol.measured, fit=1.0)), ("walls", None, tol)):
                said = []
                for cap in (LIMIT / 4, LIMIT, 4 * LIMIT):
                    m = consistent_light(T, a, 1, np.where(matters, cap, 0.0), allowed, use=use)
                    m.estimate(edges)
                    ends = np.array([m.extremes(v)[:2] for v in G])
                    lo, hi = (K + ends[:, 0]) / t * (1 - tol.mean), (K + ends[:, 1]) / t * (1 + tol.mean)
                    rows += [{"room": s.name, "set": 0, "input": "clipped" if clipped else "hdr", "sheet": "folded" if folded else "flat", "method": method, "cap": cap, "object": o,
                              "accuracy": tol.mean, "lo": lo[k], "hi": hi[k], "holds": int(lo[k] <= 1 <= hi[k])} for k, o in enumerate(s.names)]
                    said.append(f"{np.exp(np.log(hi / lo).mean()):.2f}")
                q = rows[-1]
                print(f"{s.name:14s} {q['input']:8s}{q['sheet']:7s}{method:6s} range with a cap of {LIMIT / 4:.0f}, {LIMIT:.0f}, {4 * LIMIT:.0f}: " + ", ".join(said), flush=True)
    return rows


EXPERIMENTS = {"subject": run_subject, "plan": run_plan, "elsewhere": run_elsewhere, "stress": run_stress, "ablation": run_ablation,
               "materials": run_materials, "tolerance": run_tolerance, "estimates": run_estimates, "colors": run_colors, "power": run_power,
               "example": run_example, "cost": run_cost, "alone": run_alone, "cap": run_cap}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("experiment", choices=list(EXPERIMENTS))
    ap.add_argument("rooms", nargs="+")
    ap.add_argument("--threads", type=int, default=1)
    ap.add_argument("--name", default=None)
    ap.add_argument("--first", action="store_true", help="subject: only the first set of four photos, into results/first_look")
    ap.add_argument("--clipped", action="store_true", help="plan: ordinary photos, whose lamps clip")
    ap.add_argument("--cubes", type=int, default=12, help="elsewhere, alone: number of places")
    ap.add_argument("--steps", type=int, default=6)
    ap.add_argument("--starts", type=int, nargs="+", default=[0, 1], help="plan: which sets of 4 photos to start from")
    ap.add_argument("--strategies", nargs="+", default=["subject", "random", "surface", "response", "look ahead"])
    args = ap.parse_args()
    if args.first and args.experiment != "subject":
        ap.error("--first is for the experiment subject")
    kind = {True: "_clipped", False: "_hdr"}[args.clipped] if args.experiment == "plan" else ""
    args.name = args.name or ("first_look" if args.first else None)
    out = common.RESULTS_DIR / (args.name or f"light_{args.experiment}{kind}")
    out.mkdir(parents=True, exist_ok=True)
    for name in args.rooms:
        s = study(name, args.threads, f"_{args.name or args.experiment}")
        rows = EXPERIMENTS[args.experiment](s, args)
        with open(out / f"{name}.csv", "w", newline="") as f:
            w = csv.DictWriter(f, fieldnames=list(rows[0]))
            w.writeheader()
            w.writerows(rows)


if __name__ == "__main__":
    main()
