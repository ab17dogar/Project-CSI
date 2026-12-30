#!/usr/bin/env python3
"""Synthetic rooms, captured as Gaussians, with ground truth for insertion.

    python3 benchmarks/capture_rooms.py                 # all rooms, as in the paper draft
    python3 benchmarks/capture_rooms.py room_lamps --views 60 --voxel 0.03

Small object scenes do not behave like captures: in a capture *every*
surface emits its captured radiance, and the lamps are a tiny part of it.
Each room here is path traced from cameras inside it, and the pixels are
fused on a voxel grid into one flat Gaussian per occupied voxel (mean
radiance over the views that saw it). No optimization, no GPU: a stand-in
for a trained capture, with known error sources.

Writes captures/<room>/:
  room.xml            the original scene (no inserted objects)
  truth.xml           the original scene with the inserted objects
  hdr.ply, ldr.ply    the capture; ldr clips every view at 1 after exposure,
                      as photographs do
  hdr.xml, ldr.xml    the capture with the inserted objects, same camera
  hdr_empty.xml ...   the capture alone
  views.npz           the captured views (radiance, position, normal)
  capture.json        settings

The room is Lambertian, so the mean over views loses nothing.
"""
import argparse
import json
import math
import subprocess
from pathlib import Path

import numpy as np

import common

C0 = 0.28209479177387814
OUT = common.ROOT / "captures"

# x in [-3, 3], y in [0, 2.8], z in [-2.5, 2.5]; the table stands in the middle.
X, Y, Z = 3.0, 2.8, 2.5
MATERIALS = {
    "wall": (0.72, 0.70, 0.66), "ceiling": (0.8, 0.8, 0.8), "floor": (0.45, 0.32, 0.2),
    "accent": (0.55, 0.12, 0.10), "wood": (0.5, 0.33, 0.18), "sofa": (0.12, 0.22, 0.38),
    "white": (0.75, 0.75, 0.75), "plant": (0.12, 0.35, 0.10),
}


def quad(q, u, v, mat):
    f = lambda tag, p: f'<{tag} x="{p[0]}" y="{p[1]}" z="{p[2]}"/>'
    return f"<Quad>{f('Position', q)}{f('U', u)}{f('V', v)}<Material name=\"{mat}\"/></Quad>"


def box(lo, hi, mat):
    (x0, y0, z0), (x1, y1, z1) = lo, hi
    dx, dy, dz = x1 - x0, y1 - y0, z1 - z0
    return "\n".join([
        quad((x0, y0, z0), (dx, 0, 0), (0, 0, dz), mat), quad((x0, y1, z0), (0, 0, dz), (dx, 0, 0), mat),
        quad((x0, y0, z0), (0, dy, 0), (dx, 0, 0), mat), quad((x0, y0, z1), (dx, 0, 0), (0, dy, 0), mat),
        quad((x0, y0, z0), (0, 0, dz), (0, dy, 0), mat), quad((x1, y0, z0), (0, dy, 0), (0, 0, dz), mat)])


def sphere(c, r, mat):
    return (f'<Sphere><Radius value="{r}"/><Position x="{c[0]}" y="{c[1]}" z="{c[2]}"/>'
            f'<Scale x="1" y="1" z="1"/><Rotation x="0" y="0" z="0"/><Material name="{mat}"/></Sphere>')


SHELL = [
    quad((-X, 0, -Z), (0, 0, 2 * Z), (2 * X, 0, 0), "floor"),
    quad((-X, Y, -Z), (2 * X, 0, 0), (0, 0, 2 * Z), "ceiling"),
    quad((-X, 0, -Z), (2 * X, 0, 0), (0, Y, 0), "wall"),
    quad((-X, 0, Z), (0, Y, 0), (2 * X, 0, 0), "wall"),
    quad((-X, 0, -Z), (0, Y, 0), (0, 0, 2 * Z), "accent"),
    quad((X, 0, -Z), (0, 0, 2 * Z), (0, Y, 0), "wall"),
    # table, sofa, cabinet, plant
    box((-0.7, 0.70, -0.45), (0.7, 0.75, 0.45), "wood"),
    *[box((x - 0.03, 0, z - 0.03), (x + 0.03, 0.70, z + 0.03), "wood") for x in (-0.62, 0.62) for z in (-0.37, 0.37)],
    box((-2.9, 0, -1.0), (-2.1, 0.42, 1.0), "sofa"), box((-2.9, 0.42, -1.0), (-2.65, 0.85, 1.0), "sofa"),
    box((1.9, 0, -2.45), (2.9, 1.1, -2.0), "white"), sphere((2.3, 0.45, 1.8), 0.4, "plant"),
]

# name: (emitters [(material, radiance)], geometry, exposure in stops). Each
# room is exposed for its surfaces, so its lamps clip.
ROOMS = {
    "room_lamps": ([("lamp_a", (90, 66, 40)), ("lamp_b", (70, 78, 90))],
                   [sphere((-1.2, 1.7, -1.6), 0.09, "lamp_a"), sphere((1.7, 1.45, 1.3), 0.08, "lamp_b")], 0.6),
    "room_panels": ([("panel", (9, 9, 9))],
                    [quad((x - 0.2, Y - 0.01, z - 0.2), (0.4, 0, 0), (0, 0, 0.4), "panel")
                     for x in (-1.8, 0, 1.8) for z in (-1.2, 1.2)], -0.3),
    "room_window": ([("sky", (7, 8.5, 11))],
                    [quad((X - 0.01, 0.9, -0.9), (0, 0, 1.8), (0, 1.3, 0), "sky")], -0.5),
    # The lamp shines up from an opaque bowl: the objects never see it, only
    # the patch it lights on the ceiling. Exposed so that the patch does not clip.
    "room_uplight": ([("bulb", (120, 105, 80))],
                     [quad((-1.75, 1.85, -1.75), (0, 0, 0.3), (0.3, 0, 0), "bulb"),
                      *[box(lo, hi, "white") for lo, hi in (
                          ((-1.80, 1.80, -1.80), (-1.40, 1.84, -1.40)), ((-1.80, 1.84, -1.80), (-1.77, 2.0, -1.40)),
                          ((-1.43, 1.84, -1.80), (-1.40, 2.0, -1.40)), ((-1.77, 1.84, -1.80), (-1.43, 2.0, -1.77)),
                          ((-1.77, 1.84, -1.43), (-1.43, 2.0, -1.40)), ((-1.62, 0, -1.62), (-1.58, 1.80, -1.58)))]], -1.0),
    # Not convex: a wall hides a cluttered store room with its own lamp from the
    # table. Capturing the store room adds surface but no light on the objects.
    "room_partition": ([("lamp_a", (90, 66, 40)), ("lamp_b", (70, 78, 90))],
                       [box((-3.0, 0, -1.0), (2.2, Y, -0.92), "wall"), sphere((1.7, 1.45, 1.6), 0.08, "lamp_b"),
                        sphere((-1.0, 2.3, -1.75), 0.09, "lamp_a"),
                        *[box((x, y, -2.45), (x + 0.75, y + 0.05, -2.1), "wood") for x in (-2.9, -2.0, -1.1, -0.2) for y in (0.5, 1.0, 1.5, 2.0)],
                        *[box((x, 0, -2.4), (x + 0.4, 0.4, -2.0), m) for x, m in ((-2.8, "sofa"), (-1.9, "accent"), (-1.0, "plant"), (0.0, "white"))],
                        *[box((x, 0, -1.4), (x + 0.3, 0.6, -1.1), m) for x, m in ((-2.5, "white"), (-1.2, "wood"), (0.6, "sofa"))]], 0.6),
    # Control: a uniformly glowing ceiling. BSDF sampling is close to optimal.
    "room_glow": ([("glow", (1.1, 1.1, 1.1))],
                  [quad((-X + 0.02, Y - 0.01, -Z + 0.02), (2 * X - 0.04, 0, 0), (0, 0, 2 * Z - 0.04), "glow")], -0.6),
}


def _patterned():
    """Floor of planks, striped wallpaper, posters and a rug: paint that is
    not uniform. Extra materials and the quads that replace or cover SHELL."""
    rng = np.random.default_rng(3)
    mats, quads = {}, []
    for i in range(6):
        mats[f"plank{i}"] = tuple(np.round(np.array(MATERIALS["floor"]) * (0.65 + 0.14 * i), 3))
    mats["stripe"] = (0.50, 0.42, 0.36)
    for i, c in enumerate(((0.65, 0.60, 0.15), (0.10, 0.15, 0.45), (0.75, 0.30, 0.25), (0.08, 0.08, 0.08))):
        mats[f"poster{i}"] = c
    mats["rug"] = (0.40, 0.08, 0.10)
    for i in range(30):
        quads.append(quad((-X + 0.2 * i, 0.001, -Z), (0, 0, 2 * Z), (0.2, 0, 0), f"plank{rng.integers(6)}"))
    for i in range(10):
        quads.append(quad((-X + 0.6 * i, 0, -Z + 0.001), (0.3, 0, 0), (0, Y, 0), "stripe"))
        quads.append(quad((-X + 0.6 * i, 0, Z - 0.001), (0, Y, 0), (0.3, 0, 0), "stripe"))
    for i, (x, y) in enumerate(((-1.9, 1.1), (-0.4, 1.2), (1.0, 1.0))):
        quads.append(quad((x, y, -Z + 0.004), (0.7, 0, 0), (0, 0.95, 0), f"poster{i}"))
    quads.append(quad((X - 0.004, 1.1, 1.1), (0, 0, 0.7), (0, 0.95, 0), "poster3"))
    quads.append(quad((-1.0, 0.004, -0.9), (0, 0, 1.8), (2.0, 0, 0), "rug"))
    return mats, quads


def _clutter():
    """Chairs, shelves, boxes and a pendant shade, most of them outside the
    photos of the subject: unseen things that block light and reflect it."""
    chair = lambda x, z, m: [box((x - 0.2, 0.42, z - 0.2), (x + 0.2, 0.46, z + 0.2), m), box((x - 0.2, 0.46, z + 0.17), (x + 0.2, 0.88, z + 0.2), m)]
    return {}, [*chair(-0.4, 1.0, "wood"), *chair(0.45, 1.05, "sofa"), *chair(1.25, 0.1, "wood"),
                box((-1.3, 0, 2.1), (-0.3, 2.0, 2.45), "wood"), box((0.6, 0, 2.15), (1.7, 1.2, 2.45), "white"),
                box((2.45, 0, -0.9), (2.95, 1.5, 0.2), "wood"), box((-2.2, 0, -2.4), (-1.5, 0.7, -1.9), "accent"),
                box((-0.8, 0, -2.4), (0.3, 1.8, -2.1), "sofa"), box((-0.15, 2.2, -0.15), (0.15, 2.45, 0.15), "white")]


# Satin walls and a polished floor and table: surfaces that are not diffuse.
GLOSS = {"wall": 0.45, "ceiling": 0.5, "accent": 0.45, "white": 0.4, "floor": 0.25, "wood": 0.25}
VARIANTS = {"patterned": _patterned, "clutter": _clutter, "glossy": lambda: ({}, [])}
CAMERA = ((0.35, 1.35, 1.9), (0.0, 0.88, 0.0), 32)
OBJECT_MATERIALS = """<PBR name="ins_plastic"><Color r="0.75" g="0.75" b="0.72"/><Metallic value="0"/><Roughness value="0.35"/></PBR>
<Lambertian name="ins_clay"><Color r="0.65" g="0.35" b="0.2"/></Lambertian>
<PBR name="ins_metal"><Color r="0.9" g="0.75" b="0.5"/><Metallic value="1"/><Roughness value="0.25"/></PBR>"""
OBJECTS = "\n".join([sphere((-0.36, 0.95, 0.05), 0.2, "ins_plastic"), sphere((0.38, 0.93, -0.08), 0.18, "ins_metal"),
                     box((-0.09, 0.75, 0.05), (0.15, 0.99, 0.29), "ins_clay")])
OBJECT_CENTER = (0.0, 0.92, 0.05)
OBJECT_MIDDLES = [(-0.36, 0.95, 0.05), (0.38, 0.93, -0.08), (0.03, 0.87, 0.17)]
# One object with many folds in their place: the Stanford dragon (871,306 triangles, assets/dragon.obj), 75 cm long, of the plastic
DRAGON = ('<Mesh><Position x="-0.02" y="0.9622" z="0.04"/><Scale x="0.75" y="0.75" z="0.75"/><Rotation x="0" y="1.5708" z="0"/><Material name="ins_plastic"/>'
          '<File name="dragon.obj"/></Mesh>')


def scene_xml(materials, objects, width=160, depth=8):
    (e, a, fov) = CAMERA
    return f"""<?xml version="1.0"?>
<!-- Generated by benchmarks/capture_rooms.py. -->
<ItemContainer>
<Config><Width value="{width}"/><Aspect_ratio value="1.3333333"/><Samples_Per_Pixel value="16"/><Max_Depth value="{depth}"/></Config>
<Camera><Look_From x="{e[0]}" y="{e[1]}" z="{e[2]}"/><Look_at x="{a[0]}" y="{a[1]}" z="{a[2]}"/><Up x="0" y="1" z="0"/><FOV angle="{fov}"/></Camera>
<Lights><Sun><Direction x="0" y="1" z="0"/><Intensity value="0"/><Color r="1" g="1" b="1"/></Sun></Lights>
<Materials>
{materials}
</Materials>
<Objects>
{objects}
</Objects>
</ItemContainer>
"""


def room_parts(name):
    """name: a room, or a room and one of VARIANTS, as in room_lamps-glossy."""
    base, _, variant = name.partition("-")
    emitters, geometry, stops = ROOMS[base]
    extra, quads = VARIANTS[variant]() if variant else ({}, [])
    geometry = geometry + quads
    gloss = GLOSS if variant == "glossy" else {}
    color = lambda c: f'<Color r="{c[0]}" g="{c[1]}" b="{c[2]}"/>'
    mats = "\n".join([f'<PBR name="{k}">{color(c)}<Metallic value="0"/><Roughness value="{gloss[k]}"/></PBR>' if k in gloss else
                      f'<Lambertian name="{k}">{color(c)}</Lambertian>' for k, c in {**MATERIALS, **extra}.items()] +
                     [f'<Emissive name="{k}"><Color r="{c[0]}" g="{c[1]}" b="{c[2]}"/><Strength value="1"/></Emissive>'
                      for k, c in emitters])
    return mats, "\n".join(SHELL + geometry), stops


def read_pfm(path):
    with open(path, "rb") as f:
        assert f.readline().strip() == b"PF"
        w, h = map(int, f.readline().split())
        endian = "<" if float(f.readline()) < 0 else ">"
        return np.frombuffer(f.read(), endian + "f4").reshape(h, w, 3)[::-1].astype(np.float64)


def interior_poses(n, seed, room=""):
    """Cameras at free positions inside the room, looking in every direction
    (a Fibonacci sphere), as a person scanning a room covers it."""
    rng = np.random.default_rng(seed)
    i = np.arange(n)
    y = 1 - 2 * (i + 0.5) / n
    phi = math.pi * (3 - math.sqrt(5)) * i
    d = np.stack([np.sqrt(1 - y * y) * np.cos(phi), 0.9 * y, np.sqrt(1 - y * y) * np.sin(phi)], 1)
    poses = []
    while len(poses) < n:
        p = rng.uniform((-1.9, 0.9, -1.8), (1.9, 2.3, 1.8))
        if abs(p[0]) < 0.9 and abs(p[2]) < 0.65 and p[1] < 1.0:
            continue
        if room == "room_partition" and abs(p[2] + 0.96) < 0.2 and p[0] < 2.3:
            continue
        poses.append((p, p + d[len(poses)]))
    return poses


def render_view(renderer, scene, pose, stem, width, fov, spp, seed):
    """Radiance, world position and normal of one view's pixels."""
    e, a = (np.asarray(v, float) for v in pose)
    fmt = lambda v: ",".join(repr(float(c)) for c in v)
    subprocess.run([str(c) for c in (renderer, "--scene", scene, "--samples", spp, "--width", width,
                                     "--look-from", fmt(e), "--look-at", fmt(a), "--fov", fov, "--seed", seed,
                                     "--no-denoise", "--quiet", "--out", f"{stem}.png", "--pfm", f"{stem}.pfm",
                                     "--geometry-out", stem)], check=True, capture_output=True)
    rgb, z, n = (read_pfm(f"{stem}{s}.pfm") for s in ("", "_depth", "_normal"))
    for s in (".png", ".pfm", "_depth.pfm", "_normal.pfm"):
        Path(f"{stem}{s}").unlink(missing_ok=True)
    z = z[..., 0]
    w = e - a
    w /= np.linalg.norm(w)
    u = np.cross((0, 1, 0), w)
    u /= np.linalg.norm(u)
    v = np.cross(w, u)
    H, W = z.shape
    t = math.tan(math.radians(fov) / 2)
    xs = ((np.arange(W) + 0.5) / W * 2 - 1) * t * 4 / 3
    ys = (1 - (np.arange(H) + 0.5) / H * 2) * t
    ray = -w + xs[None, :, None] * u + ys[:, None, None] * v
    return {"rgb": rgb, "p": e + z[..., None] * ray, "n": n, "valid": z > 0, "eye": e}


def fuse(views, voxel, clip=None):
    """One Gaussian per occupied (voxel, facing) cell: mean position, normal
    and radiance. clip: exposure factor; radiance saturates at 1 / clip."""
    p = np.concatenate([v["p"][v["valid"]] for v in views])
    n = np.concatenate([v["n"][v["valid"]] for v in views])
    c = np.concatenate([v["rgb"][v["valid"]] for v in views])
    if clip is not None:
        c = np.minimum(c, 1.0 / clip)
    facing = np.argmax(np.abs(n), 1) * 2 + (np.take_along_axis(n, np.argmax(np.abs(n), 1)[:, None], 1)[:, 0] > 0)
    # Cells lie on the surface: snap along the normal by half an offset so
    # flat walls do not straddle two cells.
    key = np.floor(p / voxel + 0.013).astype(np.int64)
    key = np.concatenate([key, facing[:, None]], 1)
    key -= key.min(0)
    dims = key.max(0) + 1
    flat = np.ravel_multi_index(key.T, dims)
    uniq, inv, count = np.unique(flat, return_inverse=True, return_counts=True)
    mean = lambda x: np.stack([np.bincount(inv, x[:, k], len(uniq)) for k in range(3)], 1) / count[:, None]
    P, N, C = mean(p), mean(n), mean(c)
    N /= np.maximum(np.linalg.norm(N, axis=1, keepdims=True), 1e-9)
    return {"p": P, "n": N, "c": C, "count": count, "cell": uniq, "inv": inv}


def write_ply(path, g, voxel, opacity=0.95, overlap=0.62):
    """Discs of the voxel's size along the surface; balls of half of it where g["ball"] says so."""
    n = g["n"]
    a = np.where(np.abs(n[:, :1]) < 0.9, [[1.0, 0, 0]], [[0, 1.0, 0]])
    t1 = np.cross(a, n)
    t1 /= np.linalg.norm(t1, axis=1, keepdims=True)
    t2 = np.cross(n, t1)
    R = np.stack([t1, t2, n], 2)  # columns
    # Quaternion (w, x, y, z), the branch with the largest component.
    m = lambda i, j: R[:, i, j]
    q2 = np.stack([1 + m(0, 0) + m(1, 1) + m(2, 2), 1 + m(0, 0) - m(1, 1) - m(2, 2),
                   1 - m(0, 0) + m(1, 1) - m(2, 2), 1 - m(0, 0) - m(1, 1) + m(2, 2)], 1)
    k = np.argmax(q2, 1)
    d = 2 * np.sqrt(np.maximum(q2[np.arange(len(k)), k], 1e-12))
    A, B, D = m(2, 1) - m(1, 2), m(0, 2) - m(2, 0), m(1, 0) - m(0, 1)
    E, F, G = m(0, 1) + m(1, 0), m(0, 2) + m(2, 0), m(1, 2) + m(2, 1)
    cand = np.stack([np.stack([d * d / 4, A, B, D], 1), np.stack([A, d * d / 4, E, F], 1),
                     np.stack([B, E, d * d / 4, G], 1), np.stack([D, F, G, d * d / 4], 1)], 1)
    q = cand[np.arange(len(k)), k] / d[:, None]
    s = np.tile([overlap * voxel, overlap * voxel, 0.04 * voxel], (len(n), 1))
    if "ball" in g:
        s[g["ball"]] = 0.5 * overlap * voxel
    data = np.concatenate([g["p"], n, (g["c"] - 0.5) / C0, np.full((len(n), 1), math.log(opacity / (1 - opacity))),
                           np.log(s), q], 1).astype("<f4")
    names = "x y z nx ny nz f_dc_0 f_dc_1 f_dc_2 opacity scale_0 scale_1 scale_2 rot_0 rot_1 rot_2 rot_3".split()
    with open(path, "wb") as f:
        f.write((f"ply\nformat binary_little_endian 1.0\nelement vertex {len(n)}\n" +
                 "".join(f"property float {x}\n" for x in names) + "end_header\n").encode())
        f.write(data.tobytes())


def write_room(name):
    """The scene files and exposure of a room, without capturing it."""
    d = OUT / name
    d.mkdir(parents=True, exist_ok=True)
    mats, objs, stops = room_parts(name)
    (d / "room.xml").write_text(scene_xml(mats, objs))
    (d / "truth.xml").write_text(scene_xml(mats + OBJECT_MATERIALS, objs + OBJECTS))
    if not (d / "capture.json").is_file():
        (d / "capture.json").write_text(json.dumps({"room": name, "exposure_stops": stops}))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="*", default=list(ROOMS))
    ap.add_argument("--views", type=int, default=60)
    ap.add_argument("--view-width", type=int, default=160)
    ap.add_argument("--view-fov", type=float, default=75.0)
    ap.add_argument("--spp", type=int, help="per view pixel (default 32, room_uplight 1024: indirect "
                    "light only, and its noise would pass for bright Gaussians)")
    ap.add_argument("--voxel", type=float, default=0.03, help="Gaussian spacing in metres")
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("--bin")
    args = ap.parse_args()
    renderer = common.find_renderer(args.bin)
    for name in args.rooms:
        d = OUT / name
        d.mkdir(parents=True, exist_ok=True)
        mats, objs, stops = room_parts(name)
        spp = args.spp or {"room_uplight": 1024}.get(name, 32)
        (d / "room.xml").write_text(scene_xml(mats, objs))
        (d / "truth.xml").write_text(scene_xml(mats + OBJECT_MATERIALS, objs + OBJECTS))
        poses = interior_poses(args.views, args.seed, name)
        views = [render_view(renderer, d / "room.xml", pose, d / f"v{i}", args.view_width, args.view_fov,
                             spp, 7_000_000 + i) for i, pose in enumerate(poses)]
        np.savez_compressed(d / "views.npz", **{f"{k}_{i}": v[k].astype(np.float32) if k != "valid" else v[k]
                                                for i, v in enumerate(views) for k in v})
        info = {}
        for kind, clip in (("hdr", None), ("ldr", 2.0 ** stops)):
            g = fuse(views, args.voxel, clip)
            write_ply(d / f"{kind}.ply", g, args.voxel)
            field = f'<GaussianField file="{kind}.ply"/>'
            (d / f"{kind}.xml").write_text(scene_xml(OBJECT_MATERIALS, field + OBJECTS))
            (d / f"{kind}_empty.xml").write_text(scene_xml("", field))
            lum = g["c"] @ (0.2126, 0.7152, 0.0722)
            info[kind] = {"gaussians": len(lum), "median_radiance": float(np.median(lum)), "max_radiance": float(lum.max())}
        (d / "capture.json").write_text(json.dumps({**vars(args), "spp": spp, "room": name, "exposure_stops": stops, **info,
                                                    "renderer_commit": common.git_commit()}, indent=2, default=str))
        print(name, info, flush=True)


if __name__ == "__main__":
    main()
