#!/usr/bin/env python3
"""One MIS weight per Gaussian, or one per ray? The Lamps capture with each lamp made of N overlapping Gaussians.

    python3 benchmarks/capture_rooms.py room_lamps
    python3 benchmarks/overlap_study.py
    python3 benchmarks/overlap_study.py --look SCENE.xml ...   # only look at the lights of any capture

Fusion covers a lamp with discs side by side. Training piles Gaussians up in
the same place. Here only that differs: the lamps' discs are replaced by N
Gaussians of about a lamp's size and of its radiance, on top of each other.
Results: benchmarks/results/overlap (field_study.py), and lights.json there: how
many light-sampled Gaussians the ray of a light sample meets.
"""
import json
import re
import subprocess
import sys
from pathlib import Path

import numpy as np

import common
from capture_rooms import C0, OBJECT_CENTER, OBJECT_MATERIALS, OBJECTS, OUT, ROOMS, scene_xml

LAMPS = [((-1.2, 1.7, -1.6), 0.09), ((1.7, 1.45, 1.3), 0.08)]  # as in capture_rooms.ROOMS
COUNTS = (10, 100, 1000)


def read_gaussians(scene):
    """Means, principal axes (columns), sizes, opacities, luminances and projected areas times opacity of a scene's Gaussians."""
    field = re.search(r"<GaussianField([^>]*)>", Path(scene).read_text())[1]
    raw = (Path(scene).parent / re.search(r'file="([^"]+)"', field)[1]).read_bytes()
    start = raw.index(b"end_header\n") + 11
    names = re.findall(r"property float (\S+)", raw[:start].decode())
    d = np.frombuffer(raw[start:], "<f4").reshape(-1, len(names)).astype(float)
    get = lambda *k: d[:, [names.index(n) for n in k]]
    stored = np.maximum(0, C0 * get("f_dc_0", "f_dc_1", "f_dc_2") + 0.5)
    if 'transfer="srgb"' in field:
        stored = np.where(stored <= 0.04045, stored / 12.92, ((stored + 0.055) / 1.055) ** 2.4)
    radiance, opacity = stored @ (0.2126, 0.7152, 0.0722), np.minimum(0.99, 1 / (1 + np.exp(-get("opacity")[:, 0])))
    size = np.exp(get("scale_0", "scale_1", "scale_2"))
    w, x, y, z = (lambda q: q / np.linalg.norm(q, axis=1, keepdims=True))(get("rot_0", "rot_1", "rot_2", "rot_3")).T
    axes = np.stack([1 - 2 * (y * y + z * z), 2 * (x * y - w * z), 2 * (x * z + w * y), 2 * (x * y + w * z), 1 - 2 * (x * x + z * z), 2 * (y * z - w * x),
                     2 * (x * z - w * y), 2 * (y * z + w * x), 1 - 2 * (x * x + y * y)], 1).reshape(-1, 3, 3)
    return get("x", "y", "z"), axes, size, opacity, radiance, opacity * size.prod(1) * np.sqrt((size ** -2.0).sum(1))


def look_at_lights(scene, rays=1000, seed=0):
    """Light samples (compensated, kappa = 1) taken at the objects, on average:
    per_ray  light-sampled Gaussians on the ray of one; with one weight per
             Gaussian they share what one weight per ray gives to all of them
    useful   share of samples whose ray brings back at least a tenth of the
             radiance they were sent for; the others went to hidden lights
    lit      number of light-sampled Gaussians"""
    mean, axes, size, opacity, radiance, area = read_gaussians(scene)
    power, at = area * np.maximum(0, radiance - (area * radiance).sum() / area.sum()), np.array(OBJECT_CENTER, float)
    rng = np.random.default_rng(seed)
    k = rng.choice(len(mean), rays, p=power / power.sum())
    to = mean[k] + np.einsum("nij,nj->ni", axes[k], size[k] * rng.normal(size=(rays, 3))) - at
    whiten = np.swapaxes(axes, 1, 2) / size[:, :, None]
    a, met, useful = np.einsum("nij,nj->ni", whiten, at - mean), [], []
    for i, v in zip(k, to):
        b = whiten @ v
        t = -(a * b).sum(1) / (b * b).sum(1)
        alpha = opacity * np.exp(-0.5 * ((a + t[:, None] * b) ** 2).sum(1))
        on = np.flatnonzero((t > 0) & (alpha >= 1 / 255))
        on = on[np.argsort(t[on])]
        met.append((power[on] > 0).sum())
        seen = np.cumprod(np.append(1, 1 - alpha[on]))[:-1] * alpha[on]
        useful.append((seen * radiance[on]).sum() >= 0.1 * radiance[i])
    return {"per_ray": float(np.mean(met)), "useful": float(np.mean(useful)), "lit": int((power > 0).sum()), "gaussians": len(mean)}


def main():
    if sys.argv[1:2] == ["--look"]:
        for scene in sys.argv[2:]:
            print(scene, look_at_lights(scene), flush=True)
        return
    raw = (OUT / "room_lamps" / "hdr.ply").read_bytes()
    start = raw.index(b"end_header\n") + 11
    header = raw[:start].decode()
    count = int(header.split("element vertex ")[1].split()[0])
    g = np.frombuffer(raw[start:], "<f4").reshape(count, -1)
    # Columns: position, normal, color, opacity, scale, rotation (capture_rooms.write_ply).
    rest = g[(C0 * g[:, 6:9] + 0.5) @ (0.2126, 0.7152, 0.0722) < 10]
    rng, scenes = np.random.default_rng(3), [OUT / "room_lamps" / "hdr.xml"]
    for n in COUNTS:
        parts = [rest]
        for (center, radius), (_, radiance) in zip(LAMPS, ROOMS["room_lamps"][0]):
            opacity = rng.uniform(0.3, 0.95, (n, 1))
            parts.append(np.concatenate([
                np.array(center) + rng.normal(0, 0.15 * radius, (n, 3)), np.zeros((n, 3)), np.tile((np.array(radiance) - 0.5) / C0, (n, 1)),
                np.log(opacity / (1 - opacity)), np.log(radius * rng.uniform(0.35, 0.6, (n, 3))), rng.normal(size=(n, 4))], 1))
        out = OUT / "overlap" / f"lamps_{n}"
        out.mkdir(parents=True, exist_ok=True)
        data = np.concatenate(parts).astype("<f4")
        (out / "hdr.ply").write_bytes(header.replace(f"element vertex {count}", f"element vertex {len(data)}").encode() + data.tobytes())
        (out / "hdr.xml").write_text(scene_xml(OBJECT_MATERIALS, '<GaussianField file="hdr.ply" transfer="linear"/>' + OBJECTS))
        scenes.append(out / "hdr.xml")
    subprocess.run([sys.executable, str(Path(__file__).with_name("field_study.py")), *map(str, scenes), "--name", "overlap", "--seeds", "16", "--ref-time", "60",
                    "--white", "1", "--methods", "bsdf", "mis_power", "emitters", "comp_power", "mis_power_ray", "emitters_ray", "comp_power_ray"], check=True)
    lights = {s.parent.name: look_at_lights(s) for s in scenes}
    (common.RESULTS_DIR / "overlap" / "lights.json").write_text(json.dumps(lights, indent=2) + "\n")


if __name__ == "__main__":
    main()
