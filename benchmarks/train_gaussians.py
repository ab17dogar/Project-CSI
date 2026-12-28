#!/usr/bin/env python3
"""Train a 3D Gaussian capture from photos, on an NVIDIA GPU (environment-gpu.yml) or, in hours, on a CPU (--device cpu).

    python3 benchmarks/train_gaussians.py --photos my_photos/ --out captures/my_room     # your own photos
    python3 benchmarks/train_gaussians.py DATASET --out captures/my_room                 # photos with known poses

DATASET holds a transforms.json (nerfstudio's format; also what
make_dataset.py and trained_rooms.py write) or a COLMAP reconstruction
(images/ and sparse/0/). With --photos the poses are found first, by COLMAP.
Distances matter as much as photos: a bare wall looks the same at any depth.
The training uses those of the points COLMAP matched, and depth maps if the
frames of transforms.json name them (depth_file_path: .png in millimetres, or
.npy), as exports from phones with a depth sensor do.
--linear: the photos are linear HDR (.npy or .pfm) and nothing clips.

Writes to --out:
  point_cloud.ply   the capture, in the format of the reference implementation
  cameras.json      the photos' poses, for light_report.py
  training.json     settings and the quality on photos held out from training

Colors are display values (sRGB) for ordinary photos: read the .ply with
transfer="srgb". With --linear they are radiance: transfer="linear".
"""
import argparse
import json
import math
import sys
import time
from pathlib import Path

import numpy as np

C0 = 0.28209479177387814


# --------------------------------------------------------------------------
# Photos and poses
# --------------------------------------------------------------------------

def read_image(path):
    """Float array, H x W x 3: 0 to 1 for ordinary photos, radiance for .npy and .pfm."""
    if path.suffix == ".npy":
        return np.load(path).astype(np.float32)
    if path.suffix == ".pfm":
        from capture_rooms import read_pfm
        return read_pfm(path).astype(np.float32)
    from PIL import Image
    return np.asarray(Image.open(path).convert("RGB"), np.float32) / 255


def read_points(path):
    """Positions and colors (0 to 1) of a .ply point cloud with x y z and red green blue."""
    kinds = {"float": "f4", "float32": "f4", "double": "f8", "float64": "f8", "uchar": "u1", "uint8": "u1", "int": "i4", "short": "i2"}
    with open(path, "rb") as f:
        count, fields, text = 0, [], False
        while (line := f.readline().split()) != [b"end_header"]:
            if line[0] == b"format":
                text = line[1] == b"ascii"
            elif line[0] == b"element" and line[1] == b"vertex":
                count = int(line[2])
            elif line[0] == b"property" and line[1] != b"list":
                fields.append((line[2].decode(), "<" + kinds[line[1].decode()]))
        d = np.genfromtxt(f, dtype=fields, max_rows=count) if text else np.frombuffer(f.read(), np.dtype(fields), count)
    return np.stack([d[k] for k in "xyz"], 1).astype(np.float32), np.stack([d[k] for k in ("red", "green", "blue")], 1).astype(np.float32) / 255


def load_transforms(root):
    path = next((root / n for n in ("transforms_train.json", "transforms.json") if (root / n).is_file()), root)
    data = json.loads(path.read_text())
    root = path.parent
    frames = []
    for f in data["frames"]:
        get = lambda k, d=None: f.get(k, data.get(k, d))
        image = root / f["file_path"]
        if not image.suffix:
            image = next(p for p in (image.with_suffix(s) for s in (".png", ".jpg")) if p.is_file())
        # From x right, y up, z backward to x right, y down, z forward.
        c2w = np.array(f["transform_matrix"], float) @ np.diag([1.0, -1.0, -1.0, 1.0])
        frames.append({"name": image.stem, "path": image, "c2w": c2w, "fx": get("fl_x"), "fy": get("fl_y"), "cx": get("cx"), "cy": get("cy"),
                       "angle_x": get("camera_angle_x"), "depth": root / f["depth_file_path"] if f.get("depth_file_path") else None})
    cloud = next((root / n for n in (data.get("ply_file_path", ""), "points3d.ply", "sparse_pc.ply") if n and (root / n).is_file()), None)
    points, colors = read_points(cloud) if cloud else (np.zeros((0, 3), np.float32), np.zeros((0, 3), np.float32))
    points, colors = add_depth_maps(frames, points, colors, data.get("depth_unit_scale_factor", 1e-3))
    if not len(points):
        sys.exit(f"{path} names neither a point cloud (ply_file_path) nor depth maps (depth_file_path)")
    return frames, points, colors


def add_depth_maps(frames, points, colors, unit, each=400, seed=0):
    """Random pixels of the frames' depth maps (distances along the viewing
    axis, 0 where unknown) as further points, and which photo saw which."""
    rng, p, c, n = np.random.default_rng(seed), [points], [colors], len(points)
    for f in frames:
        if f["depth"] is None:
            continue
        if f["depth"].suffix == ".npy":
            z = np.load(f["depth"]).astype(np.float32)
        else:
            from PIL import Image
            z = np.asarray(Image.open(f["depth"])).astype(np.float32) * unit
        im = read_image(f["path"])[..., :3]
        H, W = im.shape[:2]
        fx = f["fx"] or 0.5 * W / math.tan(f["angle_x"] / 2)
        row, col = np.nonzero(np.isfinite(z) & (z > 0))
        k = rng.choice(len(row), min(each, len(row)), replace=False)
        row, col = row[k], col[k]
        x, y, z = (col + 0.5) * W / z.shape[1], (row + 0.5) * H / z.shape[0], z[row, col]
        q = np.stack([(x - (f["cx"] or W / 2)) / fx * z, (y - (f["cy"] or H / 2)) / (f["fy"] or fx) * z, z], 1)
        p.append((q @ f["c2w"][:3, :3].T + f["c2w"][:3, 3]).astype(np.float32))
        c.append(im[y.astype(int), x.astype(int)])
        f["samples"], n = slice(n, n + len(k)), n + len(k)
    return np.concatenate(p), np.concatenate(c)


def load_colmap(root):
    import pycolmap
    sparse = next((p for p in (root / "sparse" / "0", root / "sparse", root) if list(p.glob("cameras.*"))), None)
    if sparse is None:
        sys.exit(f"{root} has neither a transforms.json nor a COLMAP reconstruction")
    rec = pycolmap.Reconstruction(str(sparse))
    frames, row = [], {i: k for k, i in enumerate(rec.points3D)}
    for im in rec.images.values():
        cam = rec.cameras[im.camera_id]
        if "PINHOLE" not in str(cam.model):
            sys.exit(f"camera model {cam.model}: undistort the photos first (--photos does)")
        pose = im.cam_from_world() if callable(im.cam_from_world) else im.cam_from_world
        w2c = np.vstack([pose.matrix(), [0, 0, 0, 1]])
        K = cam.calibration_matrix()
        frames.append({"name": Path(im.name).stem, "path": root / "images" / im.name, "c2w": np.linalg.inv(w2c), "fx": K[0, 0], "fy": K[1, 1],
                       "cx": K[0, 2], "cy": K[1, 2], "angle_x": None,
                       "samples": np.array([row[p.point3D_id] for p in im.points2D if p.has_point3D()], int)})
    points = list(rec.points3D.values())
    return frames, np.array([p.xyz for p in points], np.float32), np.array([p.color for p in points], np.float32) / 255


def find_poses(photos, out, video):
    """COLMAP: from a folder of photos to undistorted images with poses."""
    import pycolmap
    work = out / "colmap"
    if list((work / "sparse").glob("cameras.*")):
        return work
    work.mkdir(parents=True, exist_ok=True)
    db = work / "database.db"
    print("COLMAP: features and matches ...", flush=True)
    pycolmap.extract_features(db, photos, camera_mode=pycolmap.CameraMode.SINGLE)
    pycolmap.match_sequential(db) if video else pycolmap.match_exhaustive(db)
    print("COLMAP: poses ...", flush=True)
    (work / "maps").mkdir(exist_ok=True)
    maps = pycolmap.incremental_mapping(db, photos, work / "maps")
    if not maps:
        sys.exit("COLMAP found no poses: the photos need more overlap and visible detail")
    best = max(maps.values(), key=lambda m: m.num_reg_images())
    total = len([p for p in Path(photos).iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png")])
    print(f"COLMAP placed {best.num_reg_images()} of {total} photos", flush=True)
    best.write(str(work / "maps"))
    pycolmap.undistort_images(work, work / "maps", photos)
    return work


# --------------------------------------------------------------------------
# Training
# --------------------------------------------------------------------------

class curve:
    """The scale on which HDR photos are compared and colors are learned: a
    logarithm, as differences in the dark would not count otherwise. The
    walls get the range from 0 to 1 that 3DGS is tuned for (1 is 8 times the
    median), and lamps go beyond."""

    def __init__(self, images):
        lum = np.concatenate([im[::7, ::7].mean(-1).ravel() for im in images])
        self.k = 0.5 * float(np.median(lum[lum > 0]))
        self.top = math.log1p(16)
        self.brightest = self.encode(np.max([im.reshape(-1, im.shape[-1]).max(0) for im in images], 0))

    def encode(self, x):
        return np.log1p(np.maximum(x, 0) / self.k) / self.top

    def encode_torch(self, x):
        return (x.clamp_min(0) / self.k).log1p() / self.top

    def decode_torch(self, y):
        return self.k * (y.clamp_min(0) * self.top).expm1()


def linear_of_srgb(v):
    import torch
    v = v.clamp_min(0)
    return torch.where(v <= 0.04045, v / 12.92, ((v + 0.055) / 1.055) ** 2.4)


def sh_basis(d):
    """Spherical harmonics 1 to 8 of N x 3 directions, with the order and signs of the files 3DGS writes."""
    import torch
    x, y, z = torch.nn.functional.normalize(d, dim=-1).unbind(-1)
    a, b = 0.4886025119029199, 1.0925484305920792
    return torch.stack([-a * y, a * z, -a * x, b * x * y, -b * y * z, 0.31539156525252005 * (3 * z * z - 1), -b * x * z, 0.5 * b * (x * x - y * y)], -1)


def cpu_library():
    """splat_cpu.cpp, compiled when it is first needed or has changed."""
    import ctypes
    import subprocess
    source = Path(__file__).with_name("splat_cpu.cpp")
    lib = source.parents[1] / "build" / "splat_cpu.so"
    if not lib.is_file() or lib.stat().st_mtime < source.stat().st_mtime:
        lib.parent.mkdir(exist_ok=True)
        subprocess.run(["g++", "-O3", "-march=native", "-ffast-math", "-fopenmp", "-std=c++17", "-shared", "-fPIC", str(source), "-o", str(lib)], check=True)
    return ctypes.CDLL(str(lib))


def composite_on_cpu(shape, opacity, color, box, size, camera, behind):
    """Pictures of sorted Gaussians, H x W x C, and their opacity, H x W x 1 (splat_cpu.cpp)."""
    import ctypes
    import torch
    lib, (w, h), rays = cpu_library(), size, shape.shape[1] == 12
    at = lambda x: None if x is None else ctypes.c_void_p(x.data_ptr())

    class composite(torch.autograd.Function):
        @staticmethod
        def forward(ctx, shape, opacity, color):
            image, opaque = torch.empty(h, w, color.shape[1]), torch.empty(h, w)
            lib.splat_forward(len(shape), w, h, color.shape[1], rays, at(box), at(shape), at(opacity), at(color), at(camera), at(behind), at(image), at(opaque))
            ctx.save_for_backward(shape, opacity, color)
            return image, opaque[..., None]

        @staticmethod
        def backward(ctx, by_image, by_opaque):
            saved = ctx.saved_tensors
            out = [torch.empty_like(x) for x in saved]
            by = [torch.zeros(h, w, saved[2].shape[1]) if by_image is None else by_image.contiguous(), torch.zeros(h, w) if by_opaque is None else by_opaque.contiguous()]
            lib.splat_backward(len(box), w, h, saved[2].shape[1], rays, at(box), *(at(x) for x in saved), at(camera), at(behind), *(at(x) for x in by), *(at(x) for x in out))
            return tuple(out)

    return composite.apply(shape.contiguous(), opacity.contiguous(), color.contiguous())


def blur_on_cpu(v, g):
    """1 x C x H x W weighted by g along both axes, where g fits in: a separable convolution (splat_cpu.cpp)."""
    import ctypes
    import torch
    lib, (c, h, w), m = cpu_library(), v.shape[1:], len(g)
    at = lambda x: ctypes.c_void_p(x.data_ptr())

    class blur(torch.autograd.Function):
        @staticmethod
        def forward(ctx, v):
            out, v = torch.empty(1, c, h - m + 1, w - m + 1), v.contiguous()
            lib.blur_forward(c, h, w, m, at(g), at(v), at(out))
            return out

        @staticmethod
        def backward(ctx, by):
            out, by = torch.empty(1, c, h, w), by.contiguous()
            lib.blur_backward(c, h, w, m, at(g), at(by), at(out))
            return out

    return blur.apply(v)


def splat_on_cpu(means, quats, scales, opacities, colors, viewmats, Ks, width, height, sh_degree, backgrounds=None, with_eval3d=False, **_):
    """gsplat's rasterization without CUDA: the same projection, limits and
    order (ProjectionEWA3DGSFused.cu, persp_proj in Utils.cuh), with
    splat_cpu.cpp for the pixels."""
    import torch
    from gsplat.cuda._torch_impl import _eval_sh_bases_fast
    from gsplat.utils import normalized_quat_to_rotmat
    R, t, K = viewmats[0, :3, :3], viewmats[0, :3, 3], Ks[0]
    p = means @ R.T + t
    z = p[:, 2]
    zc = torch.where(z > 0.01, z, torch.ones_like(z))
    xy = torch.stack([K[0, 0] * p[:, 0] / zc + K[0, 2], K[1, 1] * p[:, 1] / zc + K[1, 2]], 1)[None]

    def slopes(q, z):
        """How a point near q moves on the screen, 2 x 3. Beside the picture as at its edge: a Gaussian there would else smear across all of it."""
        (fx, cx), (fy, cy), zero = (K[0, 0], K[0, 2]), (K[1, 1], K[1, 2]), torch.zeros_like(z)
        x = (q[:, 0] / z).clamp(-cx / fx - 0.15 * width / fx, (width - cx) / fx + 0.15 * width / fx)
        y = (q[:, 1] / z).clamp(-cy / fy - 0.15 * height / fy, (height - cy) / fy + 0.15 * height / fy)
        return torch.stack([fx / z, zero, -fx * x / z, zero, fy / z, -fy * y / z], 1).reshape(-1, 2, 3)

    with torch.no_grad():  # which Gaussians show, where, and in which order
        G = normalized_quat_to_rotmat(torch.nn.functional.normalize(quats, dim=-1))
        s2 = ((slopes(p, zc) @ R @ G * scales[:, None, :]) ** 2).sum(-1) + 0.3
        extend = (2 * (opacities * 255).clamp_min(1).log()).sqrt().clamp_max(3.33)
        radii = torch.ceil(extend[:, None] * s2.sqrt())
        lo, hi = xy[0] - radii, xy[0] + radii
        seen = (z > 0.01) & (opacities >= 1 / 255) & (radii > 0).any(1) & (hi > 0).all(1) & (lo[:, 0] < width) & (lo[:, 1] < height)
        radii = radii * seen[:, None]
        if with_eval3d:  # and not beside the picture: each edge of it is a plane through the camera
            half = R @ G * scales[:, None, :]
            for edge in ((K[0, 0], 0, K[0, 2]), (-K[0, 0], 0, width - K[0, 2]), (0, K[1, 1], K[1, 2]), (0, -K[1, 1], height - K[1, 2])):
                n = torch.tensor([float(x) for x in edge])
                seen = seen & (p @ n + extend * (n @ half).norm(dim=-1) > 0)
        order = torch.nonzero(seen)[:, 0]
        order = order[torch.argsort(z[order], stable=True)]
        box = [lo[order], hi[order]]
        if with_eval3d:
            # The outline of the ellipsoid that counts, k standard deviations C: s is on its left or right end if the plane
            # x = s z touches it, (x - s z)^2 = k^2 (Cxx - 2 s Cxz + s^2 Czz); likewise for y. All pixels if it reaches the camera.
            c, k2 = p[order], extend[order] ** 2
            C = half[order] @ half[order].transpose(1, 2)
            near = c[:, 2] ** 2 - k2 * C[:, 2, 2]
            for i, (focus, middle) in enumerate(((K[0, 0], K[0, 2]), (K[1, 1], K[1, 2]))):
                b = c[:, i] * c[:, 2] - k2 * C[:, i, 2]
                root = (b * b - near * (c[:, i] ** 2 - k2 * C[:, i, i])).clamp_min(0).sqrt()
                for end, sign, all_of_it in ((box[0], -1, -1e6), (box[1], 1, 1e6)):
                    end[:, i] = torch.where(near > 1e-4 * c[:, 2] ** 2, (b + sign * root) / near * focus + middle, torch.full_like(b, all_of_it))
        box = torch.cat([box[0].floor(), box[1].ceil()], 1).nan_to_num(0)
        box = torch.stack([box[:, 0].clamp(0, width - 1), box[:, 1].clamp(0, height - 1), box[:, 2].clamp(1, width), box[:, 3].clamp(1, height)], 1).to(torch.int32).contiguous()
    m, S = means[order], scales[order]
    G = normalized_quat_to_rotmat(torch.nn.functional.normalize(quats[order], dim=-1))
    if with_eval3d:  # the response along each pixel's ray, not of the projected Gaussian
        eye = -t @ R
        shape = torch.cat([(G.transpose(1, 2) @ R.T / S[:, :, None]).reshape(-1, 9), torch.einsum("nji,nj->ni", G, eye - m) / S], 1)
    else:
        M = slopes(p[order], z[order]) @ R @ G * S[:, None, :]
        a, b, d = (M[:, 0] ** 2).sum(1) + 0.3, (M[:, 0] * M[:, 1]).sum(1), (M[:, 1] ** 2).sum(1) + 0.3
        det = (a * d - b * b).clamp_min(1e-12)
        shape = torch.stack([xy[0, order, 0], xy[0, order, 1], d / det, -b / det, a / det], 1)
    if sh_degree is None:
        rgb = colors[order]
    else:
        n = (sh_degree + 1) ** 2
        rgb = ((_eval_sh_bases_fast(n, torch.nn.functional.normalize(m - (-t @ R), dim=-1))[..., None] * colors[order, :n]).sum(1) + 0.5).clamp_min(0)
    camera = torch.stack([K[0, 0], K[1, 1], K[0, 2], K[1, 2]]).contiguous()
    image, opaque = composite_on_cpu(shape, opacities[order], rgb, box, (width, height), camera, None if backgrounds is None else backgrounds[0].contiguous())
    info = {"means2d": xy, "radii": radii[None], "gaussian_ids": None, "width": width, "height": height, "n_cameras": 1}
    return image[None], opaque[None], info


def ssim(a, b):
    """Structural similarity of two 1 x 3 x H x W images."""
    import torch
    x = torch.arange(11, device=a.device) - 5.0
    g = torch.exp(-x ** 2 / (2 * 1.5 ** 2))
    if a.device.type == "cpu":  # the same in two steps, which is faster there
        blur = lambda v: blur_on_cpu(v, g / g.sum())
    else:
        g = (g[:, None] * g[None] / g.sum() ** 2).expand(3, 1, 11, 11)
        blur = lambda v: torch.nn.functional.conv2d(v, g, groups=3)
    ma, mb = blur(a), blur(b)
    va, vb, vab = blur(a * a) - ma ** 2, blur(b * b) - mb ** 2, blur(a * b) - ma * mb
    return (((2 * ma * mb + 0.01 ** 2) * (2 * vab + 0.03 ** 2)) / ((ma ** 2 + mb ** 2 + 0.01 ** 2) * (va + vb + 0.03 ** 2))).mean()


def preview(pairs, path):
    """Photos above, the capture from the same places below."""
    from PIL import Image
    step = max(1, pairs[0][0].shape[1] // 320)
    pairs = [p for p in pairs if p[0].shape == pairs[0][0].shape]
    sheet = np.concatenate([np.concatenate([np.clip(p[k][::step, ::step], 0, 1) for p in pairs], 1) for k in (0, 1)], 0)
    Image.fromarray((255 * sheet + 0.5).astype(np.uint8)).save(path, quality=85)


def train(frames, points, colors, out, iterations=15000, linear=False, rays=True, sh_degree=2, most=1_500_000, device="cuda", hold_out=8, seed=0,
          resets=True, depth=0.2, grow=2e-4):
    """rays: a path tracer follows rays through the Gaussians, whereas 3DGS
    draws an approximation of each on the screen, and what was trained for one
    looks different in the other. So the second half of the training, after
    the last Gaussian was added, evaluates them along rays (gsplat's 3DGUT
    mode), and random backgrounds make sure that dark walls become dark and not
    transparent. Without: plain 3DGS, as most programs do it. resets: make
    everything nearly transparent now and then, as 3DGS does against floaters.
    depth: weight of the distances to the points a photo saw, where they are
    known (frames[i]["samples"], a slice of points). A bare wall looks the same
    at any distance, so without them it ends up anywhere. grow: how large the
    error on the screen must be to add a Gaussian there; 3DGS has 2e-4, and more
    gives a smaller capture."""
    import torch
    from gsplat import DefaultStrategy, export_splats, rasterization
    if device == "cuda" and not torch.cuda.is_available():
        sys.exit("PyTorch sees no NVIDIA GPU. Check `nvidia-smi`, and that the environment is the one of environment-gpu.yml")
    render = rasterization if device == "cuda" else splat_on_cpu
    if device == "cuda":
        torch.cuda.reset_peak_memory_stats()
    torch.manual_seed(seed)
    rng = np.random.default_rng(seed)
    out.mkdir(parents=True, exist_ok=True)

    images = [read_image(f["path"])[..., :3] for f in frames]
    tone = curve(images) if linear else None
    views = []
    for f, im in zip(frames, images):
        h, w = im.shape[:2]
        fx = f["fx"] or 0.5 * w / math.tan(f["angle_x"] / 2)
        K = [[fx, 0, f["cx"] or w / 2], [0, f["fy"] or fx, f["cy"] or h / 2], [0, 0, 1]]
        views.append({"image": torch.tensor(tone.encode(im) if linear else im, dtype=torch.float32), "K": torch.tensor(K, dtype=torch.float32, device=device)[None],
                      "w2c": torch.tensor(np.linalg.inv(f["c2w"]), dtype=torch.float32, device=device)[None], "size": (w, h),
                      "eye": torch.tensor(f["c2w"][:3, 3], dtype=torch.float32, device=device)})
        if rays and depth and f.get("samples") is not None:
            q = (points[f["samples"]] - f["c2w"][:3, 3]) @ f["c2w"][:3, :3]
            x, y = K[0][0] * q[:, 0] / q[:, 2] + K[0][2], K[1][1] * q[:, 1] / q[:, 2] + K[1][2]
            ok = (q[:, 2] > 0.05) & (x >= 0) & (x < w) & (y >= 0) & (y < h)
            if ok.any():
                views[-1]["samples"] = [torch.tensor(a[ok], device=device) for a in (y.astype(np.int64), x.astype(np.int64), q[:, 2].astype(np.float32))]
    test = list(range(hold_out // 2, len(views), hold_out)) if hold_out and len(views) >= 2 * hold_out else []
    used = [i for i in range(len(views)) if i not in test]
    centers = np.array([f["c2w"][:3, 3] for f in frames])
    scale = 1.1 * float(np.linalg.norm(centers - centers.mean(0), axis=1).max())

    from scipy.spatial import cKDTree
    gap = np.clip(cKDTree(points).query(points, 4)[0][:, 1:].mean(1), 1e-4 * scale, 0.1 * scale)
    if linear:
        colors = tone.encode(colors)
    n = len(points)
    P = torch.nn.ParameterDict({k: torch.nn.Parameter(torch.tensor(v, dtype=torch.float32, device=device)) for k, v in {
        "means": points, "scales": np.log(gap)[:, None].repeat(3, 1), "quats": rng.normal(size=(n, 4)), "opacities": np.full(n, math.log(0.1 / 0.9)),
        "sh0": ((colors - 0.5) / C0)[:, None], "shN": np.zeros((n, (sh_degree + 1) ** 2 - 1, 3))}.items()})
    rate = {"means": 1.6e-4 * scale, "scales": 5e-3, "quats": 1e-3, "opacities": 5e-2, "sh0": 2.5e-3, "shN": 1.25e-4}
    opt = {k: torch.optim.Adam([{"params": P[k], "lr": rate[k], "name": k}], eps=1e-15) for k in P}
    decay = [torch.optim.lr_scheduler.ExponentialLR(opt["means"], 0.01 ** (1 / iterations))]
    if linear:  # lamps start at white, as the first points know no more, and have far to go on the logarithmic scale; at the end small steps matter
        opt["sh0"].param_groups[0]["lr"] *= 8
        decay.append(torch.optim.lr_scheduler.ExponentialLR(opt["sh0"], 0.03 ** (1 / iterations)))
        limit = torch.tensor((tone.brightest - 0.5) / C0, dtype=torch.float32, device=device)
    strategy = DefaultStrategy(refine_stop_iter=iterations // 2, grow_grad2d=grow, **({} if resets else {"reset_every": 10 * iterations}))
    strategy.check_sanity(P, opt)
    state = strategy.initialize_state(scene_scale=scale)

    def splat(v, colors, degree, exact=rays, behind=None):
        w, h = v["size"]
        return render(P["means"], torch.nn.functional.normalize(P["quats"], dim=-1), torch.exp(P["scales"]), torch.sigmoid(P["opacities"]), colors,
                      v["w2c"], v["K"], w, h, sh_degree=degree, packed=False, backgrounds=behind,
                      **({"with_ut": True, "with_eval3d": True} if exact else {}))

    def color(v, degree):
        """The color each Gaussian shows to a camera: sRGB, or light in HDR
        captures, where the harmonics scale the decoded color, so that the
        coefficients in the file say exactly the same."""
        y, m = 0.5 + C0 * P["sh0"][:, 0], (degree + 1) ** 2 - 1
        s = (sh_basis(P["means"].detach() - v["eye"])[:, :m, None] * P["shN"][:, :m]).sum(1)
        return tone.decode_torch(y) * (1 + s).clamp_min(0) if linear else (y + s).clamp_min(0)

    def light(v, degree):
        """The same as light, which is what the renderer blends."""
        return color(v, degree) if linear else linear_of_srgb(color(v, degree))

    def picture(v, degree, exact=rays, behind=None):
        """Ordinary photos: 3DGS as usual, which blends their sRGB values. HDR:
        the renderer blends light, so light is blended here too and only the
        result goes to the logarithmic scale."""
        if not rays:
            return splat(v, torch.cat([P["sh0"], P["shN"]], 1), degree, exact, behind)
        z = P["means"] @ v["w2c"][0, 2, :3] + v["w2c"][0, 2, 3]
        if behind is not None:
            behind = torch.cat([tone.decode_torch(behind) if linear else behind, torch.zeros_like(behind[:, :1])], 1)
        seen, opaque, info = splat(v, torch.cat([color(v, degree), z[:, None]], 1), None, exact, behind)
        info["distance"] = seen[0, ..., 3] / opaque[0, ..., 0].clamp_min(1e-6)
        return tone.encode_torch(seen[..., :3]) if linear else seen[..., :3], opaque, info

    began, queue, average = time.time(), [], None
    for step in range(iterations):
        queue = queue or rng.permutation(used).tolist()
        v = views[queue.pop()]
        exact = rays and step >= iterations // 2
        seen, _, info = picture(v, min(step // 1000, sh_degree), exact, torch.rand(1, 3, device=device) if rays else None)
        if not exact:
            strategy.step_pre_backward(P, opt, state, step, info)
        want = v["image"].to(device)[None]
        loss = 0.8 * (seen - want).abs().mean() + 0.2 * (1 - ssim(seen.permute(0, 3, 1, 2), want.permute(0, 3, 1, 2)))
        if "samples" in v:
            y, x, z = v["samples"]
            loss = loss + depth * (info["distance"][y, x] / z - 1).abs().clamp_max(1).mean()
        loss.backward()
        for o in opt.values():
            o.step()
            o.zero_grad(set_to_none=True)
        if linear:  # nothing is brighter than the brightest pixel of all photos
            with torch.no_grad():
                P["sh0"].copy_(torch.minimum(P["sh0"], limit))
        for d in decay:
            d.step()
        if len(P["means"]) > most:
            strategy.refine_stop_iter = 0
        if not exact:
            strategy.step_post_backward(P, opt, state, step, info, packed=False)
        average = loss.item() if average is None else 0.99 * average + 0.01 * loss.item()
        if (step + 1) % 1000 == 0 or step + 1 == iterations:
            print(f"  {step + 1:6d} of {iterations}, loss {average:.4f}, {len(P['means']):,} Gaussians, {time.time() - began:.0f} s", flush=True)

    with torch.no_grad():
        error = lambda i: float(((picture(views[i], sh_degree)[0][0].clamp(0, 1) - views[i]["image"].to(device).clamp(0, 1)) ** 2).mean())
        psnr = {k: float(np.mean([-10 * math.log10(max(error(i), 1e-12)) for i in idx])) if idx else None for k, idx in (("held_out", test), ("trained", used[::8]))}
        # The capture's light against the photos'. Ordinary captures blend sRGB values in training but light when rendered.
        ratio, solid = [], []
        for i in test or used[::8]:
            (lit, opaque, _), photo = splat(views[i], light(views[i], sh_degree), None), views[i]["image"].to(device)
            solid.append(float(opaque.mean()))
            ratio.append(float(lit.mean() / (tone.decode_torch(photo) if linear else linear_of_srgb(photo)).mean()))
        shown = (test or used)[::max(1, len(test or used) // 4)][:4]
        preview([(views[i]["image"].numpy(), picture(views[i], sh_degree)[0][0].cpu().numpy()) for i in shown], out / "preview.jpg")
        sh0, shN = P["sh0"].detach(), P["shN"].detach()
        if linear:
            base = tone.decode_torch(0.5 + C0 * sh0)
            sh0, shN = (base - 0.5) / C0, base * shN
        export_splats(P["means"].detach(), P["scales"].detach(), P["quats"].detach(), P["opacities"].detach(), sh0, shN,
                      format="ply", save_to=str(out / "point_cloud.ply"))
    json.dump([{"id": i, "img_name": f["name"], "width": v["size"][0], "height": v["size"][1], "position": f["c2w"][:3, 3].tolist(),
                "rotation": f["c2w"][:3, :3].tolist(), "fx": float(v["K"][0, 0, 0]), "fy": float(v["K"][0, 1, 1])}
               for i, (f, v) in enumerate(zip(frames, views))], open(out / "cameras.json", "w"))
    result = {"photos": len(used), "held_out": len(test), "iterations": iterations, "gaussians": len(P["means"]), "psnr_held_out": psnr["held_out"],
              "psnr_trained": psnr["trained"], "light_ratio": float(np.mean(ratio)), "opacity": float(np.mean(solid)), "rays": rays, "linear": linear, "resets": resets,
              "depth_samples": sum(len(v["samples"][0]) for v in views if "samples" in v), "seconds": round(time.time() - began), "device": device,
              "gpu": torch.cuda.get_device_name() if device == "cuda" else None,
              "gpu_memory_gb": round(torch.cuda.max_memory_reserved() / 1e9, 2) if device == "cuda" else None}
    json.dump(result, open(out / "training.json", "w"), indent=2)
    return result


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("dataset", nargs="?", type=Path)
    ap.add_argument("--photos", type=Path, help="a folder of photos without poses")
    ap.add_argument("--video", action="store_true", help="the photos are frames of a video, in order")
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--linear", action="store_true")
    ap.add_argument("--plain", action="store_true", help="plain 3DGS as in most programs: with opacity resets, without distances, and without the second half that prepares the capture for path tracing")
    ap.add_argument("--iterations", type=int, default=15000)
    ap.add_argument("--device", default="cuda", choices=["cuda", "cpu"], help="cpu: needs g++, and hours instead of minutes")
    args = ap.parse_args()
    if (args.dataset is None) == (args.photos is None):
        ap.error("give either DATASET or --photos")
    root = args.dataset or find_poses(args.photos, args.out, args.video)
    has_transforms = root.suffix == ".json" or any((root / n).is_file() for n in ("transforms_train.json", "transforms.json"))
    frames, points, colors = (load_transforms if has_transforms else load_colmap)(root)
    print(f"{len(frames)} photos, {len(points):,} points", flush=True)
    # As in the experiments (trained_rooms.py): only plain 3DGS has opacity resets, which forget where the first points were.
    print(json.dumps(train(frames, points, colors, args.out, args.iterations, args.linear, not args.plain, device=args.device, resets=args.plain), indent=2))


if __name__ == "__main__":
    main()
