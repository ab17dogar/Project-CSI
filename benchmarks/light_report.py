#!/usr/bin/env python3
"""What light is your capture missing, and which photo should you take next?

    python3 benchmarks/light_report.py point_cloud.ply --cameras cameras.json --on IMG_012 830 610

For a trained 3D Gaussian capture of a room and a place in it: how bright is
a white matte object there, how dark or bright could it be given everything
the capture does not show, and what should be photographed to settle it?
Here the object stands on what pixel (830, 610) of photo IMG_012 shows; --at X Y Z
gives its center in the capture's own coordinates instead.

    ... --paper-in IMG_031 700 540

A sheet of white paper narrows the answer more than most photos do. Lay it
flat anywhere in the room while you take the photos, and name a pixel of it. If it
is not part of the capture: --paper X Y Z and its color in a photo of the same
exposure, --paper-srgb 212 208 199 (0 to 255, away from 255).

Reads the .ply every 3DGS trainer writes, and the cameras as cameras.json
(reference implementation) or transforms.json (nerfstudio). Writes a report,
report.json and map.png to --out. Method and limits: light_bounds.py and
docs/LIGHT_AWARE_CAPTURE.md. Tested on captures trained from rendered photos,
not yet with a real camera.
"""
import argparse
import json
import subprocess
from dataclasses import dataclass
from pathlib import Path

import numpy as np

from capture_rooms import fuse, scene_xml, write_ply
from light_aware import CELL, FINE, LIMIT, TILE, VOXEL, solid_cells, unknown_points
from light_bounds import (BINARY, LUM, clusters, consistent_light, make_tiles, run_transport, tile_accuracy, tiles, unseen_cells,
                          variation, with_paper)

WIDTH, HEIGHT = 160, 120
CLIPPED = 0.95  # linear radiance from which a photo counts as saturated


def to_linear(v):
    v = np.asarray(v, float)
    return np.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def load_cameras(path):
    """Name, position, and unit right / up / forward with the half extents of
    the image plane at distance 1."""
    data = json.loads(Path(path).read_text())
    out = []
    if isinstance(data, list):  # reference implementation: x right, y down, z forward
        for c in data:
            R = np.array(c["rotation"], float)
            out.append((c["img_name"], np.array(c["position"], float), R[:, 0], -R[:, 1], R[:, 2],
                        0.5 * c["width"] / c["fx"], 0.5 * c["height"] / c["fy"]))
    else:  # nerfstudio: x right, y up, z backward
        for f in data["frames"]:
            get = lambda k, d=None: f.get(k, data.get(k, d))
            M = np.array(f["transform_matrix"], float)
            tx = np.tan(get("camera_angle_x") / 2) if get("fl_x") is None else 0.5 * get("w") / get("fl_x")
            ty = tx * get("h", 3) / get("w", 4) if get("fl_y") is None else 0.5 * get("h") / get("fl_y")
            out.append((Path(f["file_path"]).name, M[:3, 3], M[:3, 0], M[:3, 1], -M[:3, 2], tx, ty))
    return out


def photograph(work, ply, transfer, cameras, threads, size=(WIDTH, HEIGHT)):
    """The capture seen from its own cameras: radiance, points, validity. size: width and height in pixels."""
    W, H = size
    (work / "field.xml").write_text(scene_xml("", f'<GaussianField file="{Path(ply).resolve()}" transfer="{transfer}"/>'))
    cams = np.array([np.concatenate([e, f, r * tx, u * ty]) for _, e, r, u, f, tx, ty in cameras], np.float32)
    cams.astype("<f4").tofile(work / "cams.f32")
    subprocess.run([BINARY, "--photos", str(work / "cams.f32"), "--field", str(work / "field.xml"), "--width", str(W), "--height",
                    str(H), "--threads", str(threads), "--out", str(work / "view")], check=True)
    d = np.fromfile(work / "view_photos.f32", "<f4").reshape(len(cams), H, W, 5).astype(float)
    x = 2 * (np.arange(W) + 0.5) / W - 1
    y = 1 - 2 * (np.arange(H) + 0.5) / H
    views = []
    for c, v in zip(cams.astype(float), d):
        ray = c[3:6] + x[None, :, None] * c[6:9] + y[:, None, None] * c[9:12]
        ray /= np.linalg.norm(ray, axis=-1, keepdims=True)
        # The tool divides by the opacity. A photo, and a path that gets there, sees the product.
        views.append({"rgb": np.maximum(v[..., :3], 0) * v[..., 4:5], "p": c[:3] + v[..., 3:4] * ray, "valid": v[..., 4] > 0.5, "opacity": v[..., 4],
                      "eye": c[:3], "ray": ray})
    return views


def point_at(work, ply, transfer, cameras, path, name, x, y):
    """Where the capture's surface is that pixel (x, y) of a photo shows."""
    data = json.loads(Path(path).read_text())
    size = {c.get("img_name", Path(c.get("file_path", "")).name): (c.get("width"), c.get("height")) for c in (data if isinstance(data, list) else data["frames"])}
    name = next((n for n in size if name in (n, Path(n).stem)), None)
    if name is None:
        raise SystemExit(f"no photo of that name; the first ones are {', '.join(list(size)[:5])}")
    w, h = size[name] if size[name][0] else (data["w"], data["h"])
    _, e, r, u, f, tx, ty = next(c for c in cameras if c[0] == name)
    ray = f + (2 * (float(x) + 0.5) / w - 1) * tx * r + (1 - 2 * (float(y) + 0.5) / h) * ty * u
    ray /= np.linalg.norm(ray)
    v = photograph(work, ply, transfer, [(name, e, r, u, ray, 1e-4, 1e-4)], 1)[0]
    if not v["valid"].any():
        raise SystemExit(f"the capture has no surface at pixel ({x}, {y}) of {name}")
    return np.median(v["p"][v["valid"]], 0)


def add_normals(v, windows=(2, 4, 7)):
    """Per pixel: normal of the plane through its neighbourhood, the smallest
    that is flat, and the point moved onto that plane. Surfaces of trained
    captures are uneven by centimetres, which only larger neighbourhoods
    average out. Pixels without a flat one (edges, clutter, round lamps) are
    no use as probes, but they send light like all others. Their normal is
    a guess: the plane through what is next to them, or toward the camera.
    The windows are for photos of WIDTH x HEIGHT, and grow with them."""
    from scipy.ndimage import uniform_filter
    p = np.where(v["valid"][..., None], v["p"] - v["eye"], 0)
    n, moved, flat = -np.asarray(v["ray"], float), v["p"].astype(float), np.zeros(p.shape[:2], bool)
    windows = [round(w * max(1, (v["valid"].size / (WIDTH * HEIGHT)) ** 0.5)) for w in windows]
    for window in windows:
        size = 2 * window + 1
        ok = uniform_filter(v["valid"].astype(float), size) > 0.999
        mean = np.stack([uniform_filter(p[..., k], size) for k in range(3)], -1)
        C = np.stack([np.stack([uniform_filter(p[..., i] * p[..., j], size) - mean[..., i] * mean[..., j] for j in range(3)], -1)
                      for i in range(3)], -2)
        w, V = np.linalg.eigh(C)
        if window == windows[0]:
            n[ok] = V[ok][..., 0]
        new = ok & ~flat & (w[..., 0] < 0.02 * w[..., 1])
        n[new] = V[new][..., 0]
        moved[new] -= ((p - mean)[new] * n[new]).sum(-1, keepdims=True) * n[new]
        flat |= new
    v["p"], v["flat"], v["n"] = moved, flat, n * np.where((n * v["ray"]).sum(-1, keepdims=True) > 0, -1, 1)


def settle(views):
    """Where a short exposure shows a lamp, what clipped there in the other
    photos no longer counts. It may lie some centimetres beside it."""
    from scipy.spatial import cKDTree
    if not any(v.get("short") for v in views):
        return views
    measured, out = cKDTree(np.concatenate([v["p"][v["valid"]] for v in views if v.get("short")])), []
    for v in views:
        white = v["valid"] & (v["rgb"] >= CLIPPED).any(-1) & (not v.get("short"))
        valid = v["valid"].copy()
        valid[white] = measured.query(v["p"][white], distance_upper_bound=3.5 * VOXEL)[0] == np.inf
        out.append({**v, "valid": valid})
    return out


def lamps(g):
    """The connected surfaces that clipped and may be lamps: per Gaussian, which one, and the part of its pixels that
    clipped. Surfaces that mostly face up, such as tables and floors, are left out: they reflect light but emit none."""
    label = clusters(g["p"], g["share"], 3.5 * VOXEL)
    on = label >= 0
    if on.any():
        up = np.bincount(label[on], (g["probe"] & (g["n"][:, 1] > 0.9))[on]) > 0.5 * np.bincount(label[on])
        label[on] = np.where(up, -1, np.cumsum(~up) - 1)[label[on]]
    return label, np.where(label >= 0, g["share"], 0)


def rebuild(views, clipping):
    """The views as one set of Gaussians: discs where surfaces are flat, small
    balls elsewhere (clutter, round lamps). A rough spot close to a flat
    surface belongs to it and is pressed onto it, or it would stick out and
    cast shadows. Also the part of each one's pixels that clipped, and which
    may serve as probes: only flat surfaces. In a view that is marked as short,
    for a short exposure, nothing clips."""
    from scipy.spatial import cKDTree
    parts = []
    for flat in (True, False):
        some = [{**v, "valid": v["valid"] & (v["flat"] == flat), "n": v["n"] if flat else np.broadcast_to([0.0, 1.0, 0.0], v["n"].shape)} for v in views]
        if not any(v["valid"].any() for v in some):
            continue
        g = fuse(some, VOXEL if flat else 0.5 * VOXEL)
        rgb = np.concatenate([v["rgb"][v["valid"]] for v in some])
        short = np.concatenate([np.full(v["valid"].sum(), not clipping or v.get("short", False)) for v in some])
        clipped = (rgb >= CLIPPED).any(1) & ~short
        share = np.bincount(g["inv"], clipped, len(g["p"])) / g["count"]
        g.update(share=np.where(share < 0.5, 0, share), ball=np.full(len(share), not flat), probe=np.full(len(share), flat))
        keep = np.ones(len(share), bool)
        if parts:
            wall = parts[0]
            tree = cKDTree(wall["p"])
            far, j = tree.query(g["p"])
            height = ((g["p"] - wall["p"][j]) * wall["n"][j]).sum(1)
            near = (far < 2.5 * VOXEL) & (np.abs(height) < 1.5 * VOXEL)
            g["p"][near] -= (height[:, None] * wall["n"][j])[near]
            g["n"][near], g["ball"][near] = wall["n"][j][near], False
            keep = tree.query(g["p"])[0] > 0.6 * VOXEL
        parts.append({k: g[k][keep] for k in ("p", "n", "c", "count", "share", "ball", "probe")})
    return {k: np.concatenate([q[k] for q in parts]) for k in parts[0]}


def same_light(g, views, cameras, work, threads):
    """Cells make small lamps larger. So photograph what was rebuilt, and scale
    each light source to send the light into the photos that it sent before."""
    from scipy.spatial import cKDTree
    lum = g["c"] @ LUM
    source = clusters(g["p"], (lum > 3 * np.median(lum)).astype(float), 3.5 * VOXEL)
    if source.max(initial=-1) < 0:
        return g
    write_ply(work / "state.ply", g, VOXEL)
    tree, sent, mixed = cKDTree(g["p"]), [], any(v.get("short") for v in views)
    for group in (views, photograph(work, work / "state.ply", "linear", cameras, threads, views[0]["valid"].shape[::-1])):
        flux = np.zeros(source.max() + 1)
        for v, own in zip(group, views):
            ok = v["valid"] & own["valid"] if mixed else v["valid"]
            k, rgb = source[tree.query(v["p"][ok])[1]], v["rgb"][ok]
            if mixed and not own.get("short"):
                rgb = np.minimum(rgb, 1)  # as this photo saw it
            flux += np.bincount(k[k >= 0], (rgb @ LUM)[k >= 0], len(flux))
        sent.append(flux)
    scale = np.clip(sent[0] / np.maximum(sent[1], 1e-9), 0.2, 2.0)
    g["c"] = g["c"] * np.where(source >= 0, scale[source], 1.0)[:, None]
    return g


def room_frame(views, ups):
    """Rotation to room axes (rows): y up, x and z along the walls. Up is
    where the cameras' tops point on average, corrected to the nearest
    surface that many normals agree on."""
    n = np.concatenate([v["n"][v["flat"]] for v in views])
    up = np.mean(ups, 0)
    up /= np.linalg.norm(up)
    for limit in (30, 15, 8, 4, 4):
        d = n @ up
        near = np.abs(d) > np.cos(np.radians(limit))
        if near.sum() < 100:
            break
        up = (n[near] * np.sign(d[near])[:, None]).mean(0)
        up /= np.linalg.norm(up)
    a = np.cross(up, (1, 0, 0) if abs(up[0]) < 0.9 else (0, 0, 1))
    a /= np.linalg.norm(a)
    b = np.cross(a, up)
    side = n[np.abs(n @ up) < 0.2]
    phi = np.angle(np.exp(4j * np.arctan2(side @ b, side @ a)).sum()) / 4 if len(side) else 0.0
    x = np.cos(phi) * a + np.sin(phi) * b
    return np.stack([x, up, np.cross(x, up)])


@dataclass
class frame:
    """The capture in metres from a corner of the room, y up, x and z along the walls."""
    axes: np.ndarray    # rows, in the capture's own coordinates
    corner: np.ndarray
    unit: float         # metres per unit of the capture

    def move(self, x):
        return (np.asarray(x, float) @ self.axes.T - self.corner) * self.unit

    def back(self, x):
        return (np.asarray(x) / self.unit + self.corner) @ self.axes

    def carry(self, v):
        """A view with normals, moved."""
        v.update(p=self.move(v["p"]), eye=self.move(v["eye"]), n=v["n"] @ self.axes.T)


def fused(views, cameras, work, clipping, threads=4):
    """The views as one set of Gaussians, also in work/state.xml."""
    views = settle(views) if clipping else views
    g = same_light(rebuild(views, clipping), views, cameras, work, threads)
    write_ply(work / "state.ply", g, VOXEL)
    (work / "state.xml").write_text(scene_xml("", '<GaussianField file="state.ply"/>'))
    return g


def assemble(views, cameras, ups, work, clipping, unit=None, threads=4):
    """The views, which move along, as one set of Gaussians in the room's frame, with the cameras there and the
    frame. Unless told the metres per unit, take the room for 2.6 m high."""
    for v in views:
        add_normals(v)
    R = room_frame(views, ups)
    p = np.concatenate([v["p"][v["valid"]] for v in views]) @ R.T
    lo, hi = np.percentile(p, 0.5, 0), np.percentile(p, 99.5, 0)
    room = frame(R, lo, 2.6 / (hi[1] - lo[1]) if unit is None else unit)
    turned = [(n, room.move(e), R @ r, R @ u, R @ f, tx, ty) for n, e, r, u, f, tx, ty in cameras]
    for v in views:
        room.carry(v)
    return fused(views, turned, work, clipping, threads), turned, room


def white_cube(p, half):
    """Its six faces, four receivers each."""
    r, normal = [], []
    for axis in range(3):
        for sign in (-1, 1):
            d = np.zeros(3)
            d[axis] = sign
            u, v = np.roll(d, 1), np.roll(d, 2)
            r += [np.concatenate([p + half * d + 0.5 * half * (i * u + j * v), d]) for i in (-1, 1) for j in (-1, 1)]
            normal.append(d)
    return tiles(np.array(r, np.float32), 4, np.ones((6, 3)), np.arange(6), np.zeros(6, bool), np.repeat(p[None], 6, 0), np.array(normal))


def describe(kind, p, height):
    if kind == "lamp":
        return "the light source"
    if kind == "space":
        return "the open space"
    if p[1] < 0.15:
        return "the floor"
    return "the ceiling" if p[1] > height - 0.15 else "the wall"


def aim(target, cameras, solid, corner, size):
    """The camera position that sees the target, and how to turn there."""
    best = None
    for name, e, r, u, f, *_ in cameras:
        d = target - e
        dist = np.linalg.norm(d)
        t = np.arange(0.2, dist - 0.3, 0.5 * FINE)
        q = np.floor((e + d / dist * t[:, None] - corner) / size).astype(int)
        q = np.clip(q, 0, np.array(solid.shape) - 1)
        if solid[q[:, 0], q[:, 1], q[:, 2]].any():
            continue
        yaw = np.degrees(np.arctan2(d[0], d[2]) - np.arctan2(f[0], f[2]))
        yaw = (yaw + 180) % 360 - 180
        pitch = np.degrees(np.arcsin(d[1] / dist) - np.arcsin(np.clip(f[1], -1, 1)))
        if best is None or abs(yaw) + abs(pitch) < best[0]:
            best = (abs(yaw) + abs(pitch), name, yaw, pitch)
    if best is None:
        return "not visible from any of your camera positions; walk closer"
    _, name, yaw, pitch = best
    turn = [f"{abs(v):.0f} degrees {a if v > 0 else b}" for v, a, b in ((yaw, "left", "right"), (pitch, "up", "down")) if abs(v) > 5]
    return f"stand where you took {name} and turn " + " and ".join(turn) if turn else f"repeat {name} with a wider view"


def draw_map(path, g, cameras, at, places, height):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    ink, muted, accent = "#0b0b0b", "#6b6a66", "#b8501f"
    fig, ax = plt.subplots(figsize=(6.4, 5.4), dpi=200)
    wall = (g["p"][:, 1] > 0.15) & (g["p"][:, 1] < height - 0.15)
    ax.scatter(g["p"][wall, 0], g["p"][wall, 2], s=0.6, c="#c9c7c0", linewidths=0, rasterized=True)
    e = np.array([c[1] for c in cameras])
    f = np.array([c[4] for c in cameras])
    ax.quiver(e[:, 0], e[:, 2], f[:, 0], f[:, 2], color=muted, scale=26, width=0.003, headwidth=4)
    ax.plot(*at[[0, 2]], marker="s", ms=9, color=ink, mfc="white", mew=1.6)
    ax.annotate("object", at[[0, 2]], xytext=(8, 6), textcoords="offset points", color=ink, fontsize=9)
    for k, q in enumerate(places, 1):
        ax.scatter(*q["p"][[0, 2]], s=80 + 900 * q["share"], color=accent, alpha=0.35, linewidths=0)
        ax.annotate(str(k), q["p"][[0, 2]], ha="center", va="center", color=ink, fontsize=9, fontweight="bold")
    ax.set_aspect("equal")
    ax.invert_yaxis()
    ax.set_xlabel("metres (seen from above)", color=muted, fontsize=8)
    ax.tick_params(colors=muted, labelsize=8, length=0)
    for s in ax.spines.values():
        s.set_visible(False)
    ax.set_title("Where light could hide that would change the object\nnumbers: photograph these first; arrows: your photos", loc="left", fontsize=10,
                 color=ink)
    fig.tight_layout()
    fig.savefig(path)
    plt.close(fig)


def simulate(g, views, here, work, paper=None, paper_radiance=None, albedo=0.85, size=0.2, rays=512, threads=4, most=900):
    """The light on tiles of the walls (at most `most`), on a white cube at `here` and on a sheet of paper, all in the
    room's frame: what is known of it, and the response to everything unseen or clipped."""
    share, eyes = g["share"], np.array([v["eye"] for v in views])
    hull = (np.minimum(g["p"].min(0), eyes.min(0)) - 0.02, np.maximum(g["p"].max(0), eyes.max(0)) + 0.02)
    refine = int(np.ceil(CELL / FINE))
    unseen = unseen_cells(views, *hull, np.maximum(1, np.round((hull[1] - hull[0]) / CELL)).astype(int) * refine)
    probe = g["probe"]
    T = make_tiles({k: g[k][probe] for k in ("p", "n", "c")}, share[probe], VOXEL, size=TILE, most=most)
    if paper is not None:
        q = np.array(paper, float)
        # Captured surfaces are off by a centimetre or two. The sheet lies on the captured table, not in it.
        on = (np.abs(g["p"] - q)[:, [0, 2]].max(1) < 0.1) & (np.abs(g["p"][:, 1] - q[1]) < 0.12) & (g["n"][:, 1] > 0.9)
        if on.sum() >= 3:
            q[1] = np.percentile(g["p"][on, 1], 80)
        if paper_radiance is None:  # the sheet is part of the capture
            on = (np.linalg.norm(g["p"] - q, axis=1) < 0.09) & (g["n"][:, 1] > 0.95)
            if on.sum() < 5:
                raise SystemExit("no surface facing up at --paper; give its color with --paper-srgb")
            paper_radiance = g["c"][on].mean(0)
        T = with_paper(T, paper_radiance, q, albedo=albedo)
    cl, clipped = lamps(g)
    options = dict(cluster=cl, share=clipped, unseen=unseen, refine=refine, rays=rays, light_samples=64, threads=threads)
    a, _ = run_transport(work / "state.xml", work, hull, CELL, T, **options)
    (work / "cube").mkdir(exist_ok=True)
    b, _ = run_transport(work / "state.xml", work / "cube", hull, CELL, white_cube(here, size / 2), **options)
    limit = np.where((a.response.sum(0) > 1e-9) | (b.response.sum(0) > 1e-9), LIMIT, 0.0)
    return {"tiles": T, "a": a, "b": b, "hull": hull, "refine": refine, "unseen": unseen, "clusters": cl, "g": g, "limit": limit}


def analyse(ply, cameras, at, work, transfer="srgb", paper=None, paper_radiance=None, albedo=0.85, unit=None, size=0.2, threads=4,
            photos=60, rays=512, standing=False, views=None, clipping=None):
    """The whole pipeline. Returns the report as a dictionary. standing: `at`
    is on the surface that carries the object, not its center. views: what
    photograph gives, for all cameras, but with pixels of your own; clipping:
    whether these are white at 1."""
    work.mkdir(parents=True, exist_ok=True)
    chosen = [cameras[int(i)] for i in np.unique(np.linspace(0, len(cameras) - 1, min(photos, len(cameras))).round())]
    views = [dict(v) for v in views or photograph(work, ply, transfer, chosen, threads)]
    g, turned, room = assemble(views, chosen, [c[3] for c in cameras], work, transfer == "srgb" if clipping is None else clipping, unit, threads)
    here = room.move(at) + (0, (0.5 * size + 0.02) * standing, 0)
    st = simulate(g, views, here, work, None if paper is None else room.move(paper), paper_radiance, albedo, size, rays, threads)
    T, a, b, hull, limit = (st[k] for k in ("tiles", "a", "b", "hull", "limit"))
    K, G = b.known.mean(0), b.response.mean(0)
    tol = tile_accuracy(T, a, hull, g, limit)
    accuracy = tol.mean
    known, best, low, high = np.zeros(3), np.zeros(3), np.zeros(3), np.zeros(3)
    for c in range(3):
        m = consistent_light(T, a, c, limit, tol)
        x = m.estimate(variation(a, hull, g, c))
        dark, bright, x0, x1 = m.extremes(G)
        known[c], best[c] = K[c], K[c] + G @ x
        low[c], high[c] = (K[c] + dark) * (1 - accuracy), (K[c] + bright) * (1 + accuracy)
        if c == 1:
            model, doubt = m, G * np.abs(x1 - x0)
    # The places that matter, and what settling them would leave.
    P, owner = unknown_points(st)
    height = hull[1][1]
    solid = solid_cells(st)
    order = [j for j in np.argsort(-doubt)[:5] if doubt[j] > 0.03 * doubt.sum()]
    places = []
    for j in order:
        kind = "surface" if j < a.patches else "space" if j < a.patches + a.voxels else "lamp"
        q = P[owner == j].mean(0)
        places.append({"kind": kind, "p": q, "share": float(doubt[j] / doubt.sum()), "capture_position": room.back(q).tolist(),
                       "advice": f"{'take a short exposure of' if kind == 'lamp' else 'photograph'} {describe(kind, q, height)} at "
                                 f"({', '.join(f'{v:.2f}' for v in room.back(q))}): {aim(q, turned, *solid)}"})
    after = model.extremes(G, order) if order else (0.0, 0.0)
    draw_map(work / "map.png", g, turned, here, places, height)
    return {"gaussians_fused": len(g["p"]), "photos_used": len(chosen), "room_m": (hull[1] - hull[0]).round(2).tolist(), "metres_per_unit": room.unit,
            "scale_guessed": unit is None, "axes": room.axes.round(6).tolist(), "accuracy": accuracy, "tiles": len(T.segment), "clipped_lamps": int(st["clusters"].max(initial=-1) + 1),
            "paper": paper is not None, "as_captured": known.tolist(), "estimate": best.tolist(), "darkest": low.tolist(),
            "brightest": high.tolist(), "places": [{k: v for k, v in q.items() if k != "p"} for q in places],
            "range_after": [(K[1] + after[0]) * (1 - accuracy), (K[1] + after[1]) * (1 + accuracy)]}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("ply")
    ap.add_argument("--cameras", required=True)
    ap.add_argument("--on", nargs=3, metavar=("PHOTO", "X", "Y"), help="the object stands on what this pixel of a photo shows")
    ap.add_argument("--at", type=float, nargs=3, metavar=("X", "Y", "Z"), help="its center, in capture coordinates")
    ap.add_argument("--size", type=float, default=0.2, help="its size in metres")
    ap.add_argument("--transfer", choices=["srgb", "linear"], default="srgb", help="linear: trained on linear HDR images, nothing clips")
    ap.add_argument("--unit", type=float, help="metres per capture unit (default: the room is taken to be 2.6 m high)")
    ap.add_argument("--paper-in", nargs=3, metavar=("PHOTO", "X", "Y"), help="a pixel near the middle of a sheet of white paper lying flat")
    ap.add_argument("--paper", type=float, nargs=3, metavar=("X", "Y", "Z"), help="its center, in capture coordinates")
    ap.add_argument("--paper-srgb", type=float, nargs=3, help="its color in the photo, 0 to 255 (default: as captured)")
    ap.add_argument("--paper-albedo", type=float, default=0.85)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--out", type=Path, default=Path("light_report"))
    args = ap.parse_args()
    if args.paper_srgb and max(args.paper_srgb) > 250:
        raise SystemExit("the paper is overexposed; take a darker photo and scale its color to the exposure of the others")
    if (args.on is None) == (args.at is None):
        ap.error("say where the object will be: either --on PHOTO X Y or --at X Y Z")
    color = to_linear(np.array(args.paper_srgb) / 255) if args.paper_srgb else None
    cameras = load_cameras(args.cameras)
    args.out.mkdir(parents=True, exist_ok=True)
    find = lambda pixel: point_at(args.out, args.ply, args.transfer, cameras, args.cameras, *pixel)
    r = analyse(args.ply, cameras, find(args.on) if args.on else args.at, args.out, args.transfer, find(args.paper_in) if args.paper_in else args.paper,
                color, args.paper_albedo, args.unit, args.size, args.threads, standing=args.on is not None)
    (args.out / "report.json").write_text(json.dumps(r, indent=2))
    lum = lambda key: float(np.dot(r[key], LUM))
    print(f"Room {' x '.join(f'{v:.1f}' for v in r['room_m'])} m{' (scale guessed)' if r['scale_guessed'] else ''}, "
          f"{r['tiles']} wall tiles, {r['clipped_lamps']} overexposed light source(s).")
    print(f"What the capture shows explains its own walls to within {100 * r['accuracy']:.0f}%.")
    print(f"A white matte object there (1 = white in your photos): {lum('as_captured'):.3f} as captured, {lum('estimate'):.3f} estimated, "
          f"anything from {lum('darkest'):.3f} to {lum('brightest'):.3f} is possible.")
    if not r["paper"]:
        print("No paper was given: a sheet of white paper in one photo would narrow this the most.")
    if r["places"]:
        print("To settle it:")
        for k, q in enumerate(r["places"], 1):
            print(f"  {k}. {q['advice']}")
        print(f"If those hold no surprise, the range (green) shrinks from [{r['darkest'][1]:.3f}, {r['brightest'][1]:.3f}] "
              f"to [{r['range_after'][0]:.3f}, {r['range_after'][1]:.3f}].")
    print(f"Map: {args.out / 'map.png'}")


if __name__ == "__main__":
    main()
