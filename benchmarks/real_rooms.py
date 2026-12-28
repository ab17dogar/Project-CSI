#!/usr/bin/env python3
"""Real rooms: the sampling study of the first paper in captures of photographs.

    python3 benchmarks/real_rooms.py --data DIR                       # everything
    python3 benchmarks/real_rooms.py classroom --steps photos train --device cpu
    python3 benchmarks/real_rooms.py mine --steps train noise        # a room of your own, after own_room.py

Three rooms photographed with exposure series, as linear HDR photos with known
poses, from the data set of EAG-PT (Yang et al., SIGGRAPH 2026, CC BY 4.0):
classroom and conference were recorded for FIPT (Wu, Zhu et al., ICCV 2023),
lectureroom by the authors of EAG-PT. Unpack FR.zip and SelfCaptured.zip from
https://huggingface.co/datasets/XijieYang/EAG-PT into DIR.

  photos   the photos in the format of trained_rooms.py, with the same number of first
           points and distances per photo, from the surface points of the data set.
           1 is white in ordinary photos: a tenth of all pixels is brighter
  train    3DGS from HDR photos, from ordinary ones, and plain (train_gaussians.py)
  noise    field_study.py with the three objects of the synthetic rooms on a table
  pictures the objects in the room, which is relit as in insertion_study.py, and what each method
           gives after the same time (noise_images.py)
"""
import argparse
import json
import math
import subprocess
import sys
from concurrent.futures import ProcessPoolExecutor
from pathlib import Path

import numpy as np

import common
from capture_rooms import OBJECT_MATERIALS, OBJECTS, OUT, scene_xml
from trained_rooms import kind, load_photos, srgb

ROOMS = {"classroom": "FR/classroom", "conference": "FR/conference", "lectureroom": "SelfCaptured/lectureroom"}
# A free spot on a table in the units of the data, the height of the table above the floor (it is 0.74 m, which gives
# the scale), and how far the room is turned about the vertical so that the camera looks from where photos were taken.
SPOTS = {"classroom": ((-0.73, -1.09, 2.85), 1.05, 156), "conference": ((0.701, -0.39, -1.178), 1.0, 240), "lectureroom": ((1.895, -0.44, 2.626), 0.51, 345)}


def read_exr(path):
    """The colors of an OpenEXR file, H x W x 3."""
    import OpenEXR
    with OpenEXR.File(str(path)) as f:
        c = f.channels()
        name = next((n for n in ("RGB", "RGBA") if n in c), None)
        return (c[name].pixels[..., :3] if name else np.stack([c[k].pixels for k in "RGB"], -1)).astype(np.float32)


def seen_points(P, M, camera, size, cell=4):
    """Which of the points P a photo sees, their pixels and distances: those
    not behind the nearest one within a block of 3 x 3 cells."""
    (w, h), q = size, (P - M[:3, 3]) @ M[:3, :3]
    i = np.nonzero(q[:, 2] > 0.05)[0]
    z = q[i, 2]
    x, y = camera["fx"] * q[i, 0] / z + camera["cx"], camera["fy"] * q[i, 1] / z + camera["cy"]
    ok = (x >= 0) & (x < w) & (y >= 0) & (y < h)
    i, x, y, z = i[ok], x[ok], y[ok], z[ok]
    H, W = h // cell + 2, w // cell + 2
    near = np.full((H + 2, W + 2), np.inf)
    a, b = (y / cell).astype(int) + 1, (x / cell).astype(int) + 1
    np.minimum.at(near, (a, b), z)
    front = np.min([near[a + s, b + t] for s in (-1, 0, 1) for t in (-1, 0, 1)], 0)
    ok = z < 1.03 * front + 0.02
    return i[ok], x[ok], y[ok], z[ok]


def convert(job):
    """One photo: HDR, ordinary, and its share of the points."""
    source, out, k, M, camera, white, each, points = job
    im = read_exr(source) / white
    np.save(out / f"p{k:03d}.npy", np.maximum(im, 0).astype(np.float16))
    from PIL import Image
    Image.fromarray((255 * srgb(np.clip(im, 0, 1)) + 0.5).astype(np.uint8)).save(out / f"p{k:03d}.png")
    P = np.load(points)
    i, x, y, _ = seen_points(P, M @ np.diag([1.0, -1.0, -1.0, 1.0]), camera, im.shape[1::-1])
    pick = np.random.default_rng(k).choice(len(i), each, replace=len(i) < each)
    return P[i[pick]], im[y[pick].astype(int), x[pick].astype(int)]


def spot_of(room):
    """Where the objects stand: in SPOTS, or in capture.json for a room of your own."""
    return SPOTS[room] if room in SPOTS else json.loads((OUT / f"real_{room}" / "capture.json").read_text())["spot"]


def photos(room, args):
    if room not in ROOMS:
        sys.exit(f"the photos of {room} come from own_room.py")
    d, out = args.data / ROOMS[room], OUT / f"real_{room}" / "trained" / "photos"
    if (out / "complete-hdr.json").is_file():
        return
    from train_gaussians import read_points
    out.mkdir(parents=True, exist_ok=True)
    info = json.loads((d / "transforms.json").read_text())
    frames = info["frames"]
    files = [d / "Radiance-exr" / f"{f['file_name']}.exr" for f in frames]
    with ProcessPoolExecutor(args.threads) as pool:
        light = np.concatenate([x[::3, ::3].mean(-1).ravel() for x in pool.map(read_exr, files, chunksize=8)])
        white = float(np.percentile(light, 90))
        P = read_points(d / "points3d.ply")[0]
        np.save(out / "points.npy", P)
        jobs = [(f, out, k, np.array(fr["transform_matrix"], float), info, white, math.ceil(args.points / len(frames)), out / "points.npy") for k, (f, fr) in enumerate(zip(files, frames))]
        points, colors = (np.concatenate(x) for x in zip(*pool.map(convert, jobs, chunksize=4)))
    for name in ("complete", "complete-hdr"):
        c = np.clip(colors if "hdr" in name else srgb(np.clip(colors, 0, 1)), 0, 1)
        with open(out / f"{name}.ply", "wb") as f:
            f.write((f"ply\nformat binary_little_endian 1.0\nelement vertex {len(points)}\n" + "".join(f"property float {k}\n" for k in "xyz") +
                     "".join(f"property uchar {k}\n" for k in ("red", "green", "blue")) + "end_header\n").encode())
            rec = np.zeros(len(points), [("p", "<f4", 3), ("c", "u1", 3)])
            rec["p"], rec["c"] = points, (255 * c + 0.5).astype(np.uint8)
            f.write(rec.tobytes())
        json.dump({"fl_x": info["fx"], "fl_y": info["fy"], "cx": info["cx"], "cy": info["cy"], "ply_file_path": f"{name}.ply",
                   "frames": [{"file_path": f"p{k:03d}.{'npy' if 'hdr' in name else 'png'}", "transform_matrix": f["transform_matrix"], "photo": f["file_name"]} for k, f in enumerate(frames)]},
                  open(out / f"{name}.json", "w"))
    (OUT / f"real_{room}" / "capture.json").write_text(json.dumps({"room": f"real_{room}", "exposure_stops": -math.log2(white), "photos": len(frames), "source": f"EAG-PT data set, {ROOMS[room]}, CC BY 4.0"}, indent=2) + "\n")
    print(f"{room}: {len(frames)} photos, white is {white:.3f}, the brightest pixel {light.max() / white:.0f} times as bright, "
          f"{100 * light[light > white].sum() / light.sum():.0f}% of the light comes from pixels above white", flush=True)


def train(room, args):
    """As train_all in trained_rooms.py, with a higher threshold for new Gaussians: photographs have so much more
    detail than the rendered photos that 3DGS's own gives several times as many."""
    from train_gaussians import train as train_capture
    for name in args.captures:
        out = OUT / f"real_{room}" / args.folder / name
        if (out / "training.json").is_file():
            continue
        r = train_capture(*load_photos(f"real_{room}", args.folder, name), out, args.iterations, device=args.device, grow=args.grow, **kind(name)[1])
        print(f"{room} {name}: {r['gaussians']:,} Gaussians, PSNR {r['psnr_held_out']:.1f} dB, {r['light_ratio']:.3f} times the light of the photos, {r['seconds']} s", flush=True)


def table_height(room):
    """The height of the table at the spot, from the surface points around it."""
    if room not in SPOTS:
        return json.loads((OUT / f"real_{room}" / "capture.json").read_text())["table"]
    (x, y, z), unit, _ = SPOTS[room]
    P = np.load(OUT / f"real_{room}" / "trained" / "photos" / "points.npy")
    near = P[(np.hypot(P[:, 0] - x, P[:, 2] - z) < 0.5 / 0.74 * unit) & (np.abs(P[:, 1] - y) < 0.08 * unit)]
    return float(np.median(near[:, 1]))


def field_xml(room, name, folder="."):
    """The capture, moved, turned and scaled so that the spot on its table is
    where the table of the synthetic rooms is. Objects and camera stay the same."""
    (x, _, z), unit, turn = spot_of(room)
    s, a = 0.74 / unit, math.radians(turn)
    at = (-s * (x * math.cos(a) + z * math.sin(a)), 0.75 - s * table_height(room), 0.05 - s * (z * math.cos(a) - x * math.sin(a)))
    return (f'<GaussianField file="{folder}/point_cloud.ply" transfer="{"linear" if kind(name)[1]["linear"] else "srgb"}"><Position x="{at[0]:.5f}" y="{at[1]:.5f}" z="{at[2]:.5f}"/>'
            f'<Scale value="{s:.5f}"/><Rotation x="0" y="{turn}" z="0"/></GaussianField>')


def scenes(room, args):
    """The scene files next to each capture, with the objects and without."""
    out = []
    for name in args.captures:
        d = OUT / f"real_{room}" / args.folder / name
        out.append(d / f"real_{room}_{name}.xml")
        out[-1].write_text(scene_xml(OBJECT_MATERIALS, field_xml(room, name) + OBJECTS))
        (d / f"real_{room}_{name}_empty.xml").write_text(scene_xml("", field_xml(room, name)))
    return out


def noise(room, args):
    """As noise_study in trained_rooms.py."""
    files = scenes(room, args)
    subprocess.run([sys.executable, str(Path(__file__).with_name("field_study.py")), *map(str, files), "--white", "1", "--time", str(args.time), "--seeds", str(args.seeds),
                    "--ref-time", str(args.ref_time), "--name", f"{args.name}/{room}"], check=True)
    from overlap_study import look_at_lights
    lights = {f.parent.name: look_at_lights(str(f)) for f in files}
    (common.RESULTS_DIR / args.name / room / "lights.json").write_text(json.dumps(lights, indent=2) + "\n")


def pictures(room, args):
    """Pictures to look at: nobody knows what these rooms look like with the objects."""
    from capture_rooms import read_pfm
    from insertion_study import LUM, OURS
    name, renderer = args.captures[0], common.find_renderer(None)
    (scene,), out = scenes(room, argparse.Namespace(captures=[name], folder=args.folder)), common.RESULTS_DIR / args.name / room
    out.mkdir(parents=True, exist_ok=True)
    pfm = scene.with_name("picture.pfm")

    def render(file, *more):
        subprocess.run([str(x) for x in (renderer, "--scene", file, "--width", 400, "--no-denoise", "--quiet", "--out", pfm.with_suffix(".png"), "--pfm", pfm, *OURS, *more)], check=True, capture_output=True)
        return read_pfm(pfm)

    image = render(scene, "--time-budget", 240, "--no-flip")
    render(scene, "--samples", 1, "--geometry-out", pfm.with_name("picture"))
    objects = read_pfm(pfm.with_name("picture_depth.pfm"))[..., 0] > 0
    light = lambda file: np.median([render(file, "--samples", 24, "--seed", 100 + k, "--field-receivers", "--receiver-clear", 0.1) @ LUM for k in range(5)], 0)
    e1, e0 = light(scene), light(scene.with_name(f"{scene.stem}_empty.xml"))
    floor = max(0.02 * float(np.median(e0)), 1e-6)
    relit = np.where(objects[..., None], image, image * ((e1 + floor) / (e0 + floor))[..., None])
    exposure = 0.24 / float(np.median(image @ LUM))
    from PIL import Image
    for label, x in (("objects", image), ("relit", relit)):
        Image.fromarray((255 * srgb(np.clip(x * exposure, 0, 1)) + 0.5).astype(np.uint8)).save(out / f"{label}.png", optimize=True)
    subprocess.run([sys.executable, str(Path(__file__).with_name("noise_images.py")), str(scene), "--white", "1", "--ref-time", "240"], check=True)


STEPS = {"photos": photos, "train": train, "noise": noise, "pictures": pictures}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="*", default=list(ROOMS))
    ap.add_argument("--steps", nargs="+", choices=list(STEPS), default=["photos", "train", "noise"])
    ap.add_argument("--data", type=Path, default=OUT / "eagpt_data")
    ap.add_argument("--captures", nargs="+", default=["complete-hdr", "complete", "complete-plain"])
    ap.add_argument("--iterations", type=int, default=15000)
    ap.add_argument("--points", type=int, default=30000, help="starting points for the training")
    ap.add_argument("--grow", type=float, default=5e-4, help="threshold for new Gaussians (3DGS: 2e-4)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--device", default="cuda", choices=["cuda", "cpu"])
    ap.add_argument("--time", type=float, default=10, help="seconds per render of the noise study")
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--ref-time", type=float, default=600)
    ap.add_argument("--name", default="real_rays")
    args = ap.parse_args()
    args.folder = "trained"
    for step in args.steps:
        for room in args.rooms:
            print(f"== {room}: {step}", flush=True)
            STEPS[step](room, args)


if __name__ == "__main__":
    main()
