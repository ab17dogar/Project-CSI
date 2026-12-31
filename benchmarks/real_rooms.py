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
  places   a shorter field_study.py with the objects at four other places of each room, on tables and floors,
           drawn at random from where there is room for them and a free view
  look     what the captures are like: PSNR, and their light as the path tracer sees it
  pictures the objects in the room, which is relit as in insertion_study.py, and what each method
           gives after the same time (noise_images.py); with --dragon the Stanford dragon in their place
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
from capture_rooms import CAMERA, DRAGON, OBJECT_MATERIALS, OBJECT_MIDDLES, OBJECTS, OUT, scene_xml
from trained_rooms import kind, load_photos, srgb

ROOMS = {"classroom": "FR/classroom", "conference": "FR/conference", "lectureroom": "SelfCaptured/lectureroom"}
# A free spot on a table in the units of the data, the height of the table above the floor (it is 0.74 m, which gives
# the scale), and how far the room is turned about the vertical so that the camera looks from where photos were taken.
SPOTS = {"classroom": ((-0.73, -1.09, 2.85), 1.05, 156), "conference": ((0.701, -0.39, -1.178), 1.0, 240), "lectureroom": ((1.895, -0.44, 2.626), 0.51, 345)}
PHOTO = {"classroom": 188, "conference": 17, "lectureroom": 18}  # one that shows the table from about where the objects are looked at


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


def field_xml(room, name, folder=".", place=None):
    """The capture, moved, turned and scaled so that the spot on its table, or another place, is
    where the table of the synthetic rooms is. Objects and camera stay the same."""
    (x, y, z), unit, turn = place or spot_of(room)
    s, a = 0.74 / unit, math.radians(turn)
    at = (-s * (x * math.cos(a) + z * math.sin(a)), 0.75 - s * (y if place else table_height(room)), 0.05 - s * (z * math.cos(a) - x * math.sin(a)))
    return (f'<GaussianField file="{folder}/point_cloud.ply" transfer="{"linear" if kind(name)[1]["linear"] else "srgb"}"><Position x="{at[0]:.5f}" y="{at[1]:.5f}" z="{at[2]:.5f}"/>'
            f'<Scale value="{s:.5f}"/><Rotation x="0" y="{turn}" z="0"/></GaussianField>')


def scenes(room, args):
    """The scene files next to each capture, with the objects, or with the dragon in their place, and without."""
    out, dragon = [], getattr(args, "dragon", False)
    for name in args.captures:
        d = OUT / f"real_{room}" / args.folder / name
        out.append(d / f"real_{room}_{name}{'_dragon' * dragon}.xml")
        out[-1].write_text(scene_xml(OBJECT_MATERIALS, field_xml(room, name) + (DRAGON if dragon else OBJECTS)))
        (d / f"real_{room}_{name}_empty.xml").write_text(scene_xml("", field_xml(room, name)))
    return out


def noise(room, args):
    """As noise_study in trained_rooms.py."""
    files = scenes(room, args)
    subprocess.run([sys.executable, str(Path(__file__).with_name("field_study.py")), *map(str, files), "--white", "1", "--time", str(args.time), "--seeds", str(args.seeds),
                    "--ref-time", str(args.ref_time), "--name", f"{args.name}/{room}", f"--extra=--threads {args.threads}", *["--resume"] * args.resume], check=True)
    from overlap_study import look_at_lights, what_arrives
    lights = {f.parent.name: {**look_at_lights(f), **what_arrives(f)} for f in files}
    (common.RESULTS_DIR / args.name / room / "lights.json").write_text(json.dumps(lights, indent=2) + "\n")


def seen_through(field, camera, points):
    """How much of its light reaches the camera from each of the points through the Gaussians of a capture (means, whitening matrices, opacities), in closed form."""
    mean, whiten, opacity = field
    a, out = np.einsum("nij,nj->ni", whiten, camera - mean), []
    for p in points:
        b = whiten @ (p - camera)
        t = -(a * b).sum(1) / (b * b).sum(1)
        alpha = opacity * np.exp(-0.5 * ((a + t[:, None] * b) ** 2).sum(1))
        out.append(np.prod(1 - alpha[(t > 0) & (t < 1) & (alpha >= 1 / 255)]))
    return np.array(out)


def is_free(P, tree, field, field_tree, q, turn):
    """Is there room for the objects at the point q of a surface, and does the camera see them there? P: the surface points, in metres."""
    a = math.radians(turn)
    R = np.array([[math.cos(a), 0, math.sin(a)], [0, 1, 0], [-math.sin(a), 0, math.cos(a)]])  # to the scene of field_xml, up to where q comes to lie

    def local(radius):
        return (P[tree.query_ball_point(q[[0, 2]], radius)] - q) @ R.T

    low, high = np.array([-0.58, -0.33]), np.array([0.58, 0.26])  # what the objects cover, with a margin of 2 cm
    near = local(0.7)
    near = near[((near[:, [0, 2]] > low) & (near[:, [0, 2]] < high)).all(1)]
    top, cells = near[np.abs(near[:, 1]) < 0.025], np.array([11, 6])
    held = len(np.unique(((top[:, [0, 2]] - low) / (high - low) * cells).astype(int) @ (1, 100))) / cells.prod()
    if held < 0.9 or ((near[:, 1] > 0.04) & (near[:, 1] < 0.45)).sum() > 0.1 * len(top):
        return False
    origin = np.array([0, 0.75, 0.05])  # where q comes to lie
    camera, middles = np.array(CAMERA[0]) - origin, np.array(OBJECT_MIDDLES) - origin
    beside = local(5.0) - camera
    above = (np.hypot(beside[:, 0], beside[:, 2]) < 0.5) & (beside[:, 1] > 0.3)
    around = np.bincount((np.arctan2(beside[:, 2], beside[:, 0]) / math.pi * 4 + 4).astype(int) % 8, minlength=8)
    if above.sum() < 20 or (around < 100).any():  # not inside the room
        return False
    # The objects from the camera: the middles, and points 10 cm above and beside them
    points = np.concatenate([middles + d for d in ((0, 0, 0), (0, 0.1, 0), (0.1, 0, 0), (-0.1, 0, 0))])
    mean, whiten, opacity = field
    i = field_tree.query_ball_point(q[[0, 2]], 2.5)
    return seen_through((mean[i], whiten[i], opacity[i]), camera @ R + q, points @ R + q).min() > 0.9


def find_places(room, capture, count=4, seed=0):
    """Places for the objects on tables and floors, as in SPOTS: the first free ones of a random order, at least a metre from each other and from the table of the study."""
    from overlap_study import read_gaussians
    from scipy.spatial import cKDTree
    (x, _, z), unit, _ = spot_of(room)
    s = 0.74 / unit
    P = s * np.load(OUT / f"real_{room}" / "trained" / "photos" / "points.npy").astype(float)
    mean, axes, size, opacity, *_ = read_gaussians(capture, placed=False)
    field = s * mean, np.swapaxes(axes, 1, 2) / (s * size)[:, :, None], opacity
    tree, field_tree, rng = cKDTree(P[:, [0, 2]]), cKDTree(field[0][:, [0, 2]]), np.random.default_rng(seed)
    floor = s * table_height(room) - 0.74
    some, taken, out = P[np.abs(P[:, 1] - floor - 0.5) < 0.6], [np.array([s * x, s * z])], []
    for q in some[rng.permutation(len(some))]:
        turn = 15 * int(rng.integers(24))
        if min(np.hypot(*(q[[0, 2]] - t)) for t in taken) > 1 and is_free(P, tree, field, field_tree, q, turn):
            near = P[tree.query_ball_point(q[[0, 2]], 0.3)]
            q[1] = np.median(near[np.abs(near[:, 1] - q[1]) < 0.025, 1])
            taken.append(q[[0, 2]])
            out.append({"above_floor": round(float(q[1] - floor), 3), "place": [(q / s).tolist(), unit, turn]})
            print(f"{room}: {out[-1]}", flush=True)
            if len(out) == count:
                break
    return out


def places(room, args):
    """The study again with the objects at other places. Only the methods that matter, half as many seeds, and a shorter reference."""
    out, name = common.RESULTS_DIR / args.places_name / room, args.captures[0]
    out.mkdir(parents=True, exist_ok=True)
    if not (out / "places.json").is_file():
        (out / "places.json").write_text(json.dumps(find_places(room, scenes(room, argparse.Namespace(captures=[name], folder=args.folder))[0]), indent=2) + "\n")
    files = []
    for k, p in enumerate(json.loads((out / "places.json").read_text())):
        files.append(OUT / f"real_{room}" / args.folder / name / f"real_{room}_{name}_place{k + 1}.xml")
        files[-1].write_text(scene_xml(OBJECT_MATERIALS, field_xml(room, name, place=p["place"]) + OBJECTS))
    if args.find_only:
        return
    subprocess.run([sys.executable, str(Path(__file__).with_name("field_study.py")), *map(str, files), "--white", "1", "--time", str(args.time), "--seeds", str(args.seeds // 2),
                    "--ref-time", str(args.ref_time / 2), "--name", f"{args.places_name}/{room}", "--methods", "bsdf", "mis_power", "mis_power_M16", "emitters_ray", "comp_power_ray", "comp_arrival_ray", "map_ray", "mixture"], check=True)


def show(room, args):
    """The room's photo that is shown next to the pictures, cut to their shape."""
    im = np.load(OUT / f"real_{room}" / args.folder / "photos" / f"p{PHOTO[room]:03d}.npy").astype(float)
    h, w = im.shape[:2]
    high, wide = min(h, w * 3 // 4), min(w, h * 4 // 3)
    return im[h - high:, (w - wide) // 2:(w + wide) // 2]  # of upright photos the lower part


def save_picture(x, path):
    from PIL import Image
    Image.fromarray((255 * srgb(np.clip(x, 0, 1)) + 0.5).astype(np.uint8)).save(path, optimize=True)


def pictures(room, args):
    """Pictures to look at: nobody knows what these rooms look like with the objects."""
    from capture_rooms import read_pfm
    from insertion_study import LUM, OURS
    # The light on the capture is wanted with and without the objects, with the same choice of lights: measured where they stand.
    ours = [*OURS, "--field-sampler", "mixture", *(x for p in OBJECT_MIDDLES for x in ("--field-aim-at", ",".join(map(str, p))))]
    name, renderer = args.captures[0], common.find_renderer(None)
    (scene,), out = scenes(room, argparse.Namespace(captures=[name], folder=args.folder, dragon=args.dragon)), common.RESULTS_DIR / args.name / room
    out.mkdir(parents=True, exist_ok=True)
    pfm = scene.with_name("picture.pfm")

    def render(file, *more):
        subprocess.run([str(x) for x in (renderer, "--scene", file, "--width", args.picture_width, "--no-denoise", "--quiet", "--out", pfm.with_suffix(".png"), "--pfm", pfm, *ours, *more)], check=True, capture_output=True)
        return read_pfm(pfm)

    image = render(scene, "--samples", args.picture_samples)
    render(scene, "--samples", 1, "--geometry-out", pfm.with_name("picture"))
    objects = read_pfm(pfm.with_name("picture_depth.pfm"))[..., 0] > 0
    light = lambda file: np.median([render(file, "--samples", args.relight_samples, "--seed", 100 + k, "--field-receivers", "--receiver-clear", 0.1) @ LUM for k in range(5)], 0)
    e1, e0 = light(scene), light(scene.with_name(f"real_{room}_{name}_empty.xml"))
    floor = max(0.02 * float(np.median(e0)), 1e-6)
    relit = np.where(objects[..., None], image, image * ((e1 + floor) / (e0 + floor))[..., None])
    exposure = min(0.24 / float(np.median(image @ LUM)), 0.85 / float(np.percentile(image[objects] @ LUM, 95)))  # a white object stays below white
    np.savez_compressed(scene.with_name(f"{scene.stem}_picture.npz"), image=image.astype(np.float16), relit=relit.astype(np.float16), objects=objects)  # for another exposure
    photo = {"photo": show(room, args)} if room in PHOTO else {}
    for label, x in {**photo, "objects": image, "relit": relit}.items():
        save_picture(x * exposure, out / f"{label}{'_dragon' * (args.dragon and label != 'photo')}.png")
    if not args.only_picture:
        subprocess.run([sys.executable, str(Path(__file__).with_name("noise_images.py")), str(scene), "--white", "1", "--time", str(args.time), "--ref-time", "600"], check=True)


def against_photos(room, name, folder, block=3):
    """The capture as the path tracer sees it, against the photos it was trained on: its light over that of the photos,
    and the mean error away from what is brighter than white. In averages over blocks of pixels."""
    import tempfile
    from train_gaussians import read_image
    d, hdr = OUT / f"real_{room}" / folder / name, kind(name)[1]["linear"]
    frames, _, _ = load_photos(f"real_{room}", folder, name)
    H, W = read_image(frames[0]["path"]).shape[:2]
    cams = []
    for f in frames:
        M, a, b = f["c2w"], (W / 2 - f["cx"]) / f["fx"], (H / 2 - f["cy"]) / f["fy"]  # the middle of the picture need not be on the axis
        cams.append(np.concatenate([M[:3, 3], M[:3, 2] + a * M[:3, 0] + b * M[:3, 1], W / 2 / f["fx"] * M[:3, 0], -H / 2 / f["fy"] * M[:3, 1]]))
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)
        np.array(cams, "<f4").tofile(tmp / "cams.f32")
        (tmp / "field.xml").write_text(scene_xml("", f'<GaussianField file="{d}/point_cloud.ply" transfer="{"linear" if hdr else "srgb"}"/>'))
        subprocess.run([str(x) for x in (common.ROOT / "build" / "light_transport", "--photos", tmp / "cams.f32", "--field", tmp / "field.xml", "--width", W, "--height", H, "--threads", 4, "--out", tmp / "v")],
                       check=True, capture_output=True)
        seen = np.fromfile(tmp / "v_photos.f32", "<f4").reshape(len(frames), H, W, 5)
    mean = lambda x: x[:H // block * block, :W // block * block].reshape(H // block, block, W // block, block, 3).mean((1, 3))
    from scipy.ndimage import maximum_filter
    total, away, brightest = np.zeros(2), np.zeros(2), 0.0
    for f, v in zip(frames, seen):
        im = read_image(f["path"])[..., :3].astype(float)
        im = im if hdr else np.where(im <= 0.04045, im / 12.92, ((im + 0.055) / 1.055) ** 2.4)
        a, b = mean(np.maximum(v[..., :3], 0) * v[..., 4:5]), mean(im)
        far = maximum_filter(b.max(-1), 5) < 0.95
        total += a.sum(), b.sum()
        away += np.abs(a - b)[far].sum(), b[far].sum()
        brightest = max(brightest, float(im.max()))
    return {"light": total[0] / total[1], "error": away[0] / away[1], "brightest": brightest}


def look(room, args):
    """What the captures are like: captures.json next to the results."""
    out = common.RESULTS_DIR / args.name / room
    out.mkdir(parents=True, exist_ok=True)
    path = out / "captures.json"
    info = json.loads(path.read_text()) if path.is_file() else {}
    for name in args.captures:
        training = OUT / f"real_{room}" / args.folder / name / "training.json"
        if training.is_file():
            t = json.loads(training.read_text())
            info[name] = {**{k: t[k] for k in ("photos", "held_out", "gaussians", "psnr_held_out", "light_ratio")}, **against_photos(room, name, args.folder)}
            print(f"{room} {name}: {info[name]}", flush=True)
    info["brightest"] = max(v["brightest"] for v in info.values() if isinstance(v, dict))
    path.write_text(json.dumps(info, indent=2) + "\n")


STEPS = {"photos": photos, "train": train, "noise": noise, "places": places, "look": look, "pictures": pictures}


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
    ap.add_argument("--picture-width", type=int, default=640)
    ap.add_argument("--only-picture", action="store_true", help="pictures: without those of each method after the same time")
    ap.add_argument("--picture-samples", type=int, default=160, help="per pixel, for the picture of the objects")
    ap.add_argument("--relight-samples", type=int, default=40, help="per pixel, for each of the ten pictures of the light that the capture receives")
    ap.add_argument("--dragon", action="store_true", help="pictures: with the Stanford dragon in place of the three objects")
    ap.add_argument("--name", default="real_mixture")
    ap.add_argument("--resume", action="store_true", help="noise: go on with an interrupted study")
    ap.add_argument("--places-name", default="real_places")
    ap.add_argument("--find-only", action="store_true", help="places: only find them")
    args = ap.parse_args()
    if args.dragon and args.steps != ["pictures"]:
        ap.error("--dragon is for --steps pictures; material_study.py --variants dragon measures the noise")
    args.folder = "trained"
    for step in args.steps:
        for room in args.rooms:
            print(f"== {room}: {step}", flush=True)
            STEPS[step](room, args)


if __name__ == "__main__":
    main()
