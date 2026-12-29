#!/usr/bin/env python3
"""One MIS weight per Gaussian, or one per ray? The Lamps capture with each lamp made of N overlapping Gaussians.

    python3 benchmarks/capture_rooms.py room_lamps
    python3 benchmarks/overlap_study.py
    python3 benchmarks/overlap_study.py --look SCENE.xml ...   # only look at the lights of any capture, on an idle machine
    python3 benchmarks/overlap_study.py --look --name rooms_mixture SCENE.xml ...   # and save it as lights.json of that study
    python3 benchmarks/overlap_study.py --densities            # only the densities below, for lamps made before

Fusion covers a lamp with discs side by side. Training piles Gaussians up in
the same place. Here only that differs: the lamps' discs are replaced by N
Gaussians of about a lamp's size and of its radiance, on top of each other.
Results: benchmarks/results/overlap (field_study.py), and lights.json there: how
many light-sampled Gaussians the ray of a light sample meets. The densities of
all directions across a lamp of 1000 Gaussians go to benchmarks/results/ray_densities.
"""
import csv
import json
import math
import re
import subprocess
import sys
import tempfile
from pathlib import Path

import numpy as np
from scipy.special import erfc

import common
from capture_rooms import C0, OBJECT_CENTER, OBJECT_MATERIALS, OBJECTS, OUT, ROOMS, scene_xml

LAMPS = [((-1.2, 1.7, -1.6), 0.09), ((1.7, 1.45, 1.3), 0.08)]  # as in capture_rooms.ROOMS
COUNTS = (10, 100, 1000)


def placement(scene):
    """How a scene places its capture: a point p of the file is at position + scale * turn @ p."""
    field = re.search(r"<GaussianField[^>]*[^/]>.*?</GaussianField>", Path(scene).read_text(), re.S)
    get = lambda tag, names, default: ([float(re.search(rf'\b{n}="([^"]+)"', m[0])[1]) for n in names] if field and (m := re.search(rf"<{tag}\b[^>]*>", field[0])) else default)
    x, y, z = np.radians(get("Rotation", "xyz", [0, 0, 0]))
    assert x == z == 0, "only turns about the vertical"
    return np.array(get("Position", "xyz", [0, 0, 0])), get("Scale", ["value"], [1])[0], np.array([[math.cos(y), 0, math.sin(y)], [0, 1, 0], [-math.sin(y), 0, math.cos(y)]])


def read_gaussians(scene, placed=True):
    """Means, principal axes (columns), sizes, opacities, luminances and projected areas times opacity of a scene's Gaussians,
    where the scene places them or as they are in the file."""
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
    mean = get("x", "y", "z")
    if placed:
        at, scale, turn = placement(scene)
        mean, axes, size = at + scale * mean @ turn.T, turn @ axes, scale * size
    return mean, axes, size, opacity, radiance, opacity * size.prod(1) * np.sqrt((size ** -2.0).sum(1))


def look_at_lights(scene, rays=1000, seed=0):
    """Light samples (compensated, kappa = 1) taken at the objects, by emitted power, on average:
    per_ray  light-sampled Gaussians on the ray of one; with one weight per
             Gaussian they share what one weight per ray gives to all of them
    lit      number of light-sampled Gaussians"""
    mean, axes, size, opacity, radiance, area = read_gaussians(scene)
    power, at = area * np.maximum(0, radiance - (area * radiance).sum() / area.sum()), np.array(OBJECT_CENTER, float)
    rng = np.random.default_rng(seed)
    k = rng.choice(len(mean), rays, p=power / power.sum())
    to = mean[k] + np.einsum("nij,nj->ni", axes[k], size[k] * rng.normal(size=(rays, 3))) - at
    whiten = np.swapaxes(axes, 1, 2) / size[:, :, None]
    a, met = np.einsum("nij,nj->ni", whiten, at - mean), []
    for v in to:
        b = whiten @ v
        t = -(a * b).sum(1) / (b * b).sum(1)
        alpha = opacity * np.exp(-0.5 * ((a + t[:, None] * b) ** 2).sum(1))
        met.append((power[(t > 0) & (alpha >= 1 / 255)] > 0).sum())
    return {"per_ray": float(np.mean(met)), "lit": int((power > 0).sum()), "gaussians": len(mean)}


def what_arrives(scene):
    """The renderer's own report on these lights, from the objects:
    hidden       how much of a light sample's Gaussian is hidden by others, on average
    thin         share of the light sampled lights send that comes from directions where light
                 samples are rarer than BSDF samples can be (density below 1 / pi)
    ..._arrival  the same with lights chosen by what arrives instead of by emitted power
    ..._ours     and with directions from the mixture fitted to the arriving light, of which
    terms_ours   Gaussians have their densities added up for a light sample;
    aim_seconds  how long it takes to measure the light and fit the mixture"""
    renderer, out = common.find_renderer(None), {}
    for sampler, end in (("power", ""), ("arrival", "_arrival"), ("mixture", "_ours")):
        r = json.loads(subprocess.run([str(x) for x in (renderer, "--scene", scene, "--quiet", "--field-report", "--field-compensation", 1, "--field-tree", "cost", "--field-mis", "ray", "--field-sampler", sampler)],
                                      check=True, capture_output=True, text=True).stdout.splitlines()[-1])
        out |= {k + end: r[k] for k in ("hidden", "thin", "terms") if (k, end) != ("hidden", "_ours")}
    return {**out, "aim_seconds": r["aim_seconds"]}


def direction_density(x, w, mean, whiten):
    """Density of each direction w (k, 3) from x to a point drawn from each of the Gaussians (n, k), in closed form."""
    a, b = np.einsum("nij,nj->ni", whiten, x - mean), np.einsum("nij,kj->nki", whiten, w)
    beta = np.linalg.norm(b, axis=2)
    t = -np.einsum("ni,nki->nk", a, b) / beta ** 2
    d2 = ((a[:, None] + t[..., None] * b) ** 2).sum(2)
    i0 = math.sqrt(math.pi / 2) * erfc(-beta * t / math.sqrt(2))
    return (np.abs(np.linalg.det(whiten))[:, None] * np.exp(-d2 / 2) / ((2 * math.pi) ** 1.5 * beta)
            * ((t ** 2 + 1 / beta ** 2) * i0 + t / beta * np.exp(-(beta * t) ** 2 / 2)))


def mixture_of(scene):
    """The mixture that the renderer fits to the light that arrives at the objects: shares, means and whitening matrices. And the mean radiance there."""
    with tempfile.TemporaryDirectory() as tmp:
        table = Path(tmp) / "mixture.csv"
        r = subprocess.run([str(x) for x in (common.find_renderer(None), "--scene", scene, "--quiet", "--field-report", "--field-compensation", 1, "--field-sampler", "mixture", "--field-mixture-out", table)],
                           check=True, capture_output=True, text=True)
        d = np.genfromtxt(table, delimiter=",", names=True)
    cov = np.stack([d[k] for k in ("xx", "xy", "xz", "xy", "yy", "yz", "xz", "yz", "zz")], 1).reshape(-1, 3, 3)
    return d["share"], np.stack([d[k] for k in "xyz"], 1), np.linalg.inv(np.linalg.cholesky(cov)), json.loads(r.stdout.splitlines()[-1])["mean"]


def light_from(x, w, mean, whiten, opacity, radiance):
    """What reaches x from each direction w (k, 3) through the Gaussians."""
    a, out = np.einsum("nij,nj->ni", whiten, x - mean), []
    for v in w:
        b = whiten @ v
        t = -(a * b).sum(1) / (b * b).sum(1)
        alpha = opacity * np.exp(-0.5 * ((a + t[:, None] * b) ** 2).sum(1))
        i = np.nonzero((t > 0) & (alpha >= 1 / 255))[0]
        i = i[np.argsort(t[i])]
        out.append((np.cumprod(np.append(1, 1 - alpha[i]))[:-1] * alpha[i] * radiance[i]).sum())
    return np.array(out)


def ray_densities(n=1000, shown=40):
    """Across the first lamp, seen from the objects: the density of light sampling for some single Gaussians, for
    all together and for the mixture fitted to the light, and of BSDF sampling on a matte surface that faces the
    lamp. And the light of the lamp itself, less the mean."""
    scene = OUT / "overlap" / f"lamps_{n}" / "hdr.xml"
    mean, axes, size, opacity, radiance, area = read_gaussians(scene)
    power, x = area * np.maximum(0, radiance - (area * radiance).sum() / area.sum()), np.array(OBJECT_CENTER, float)
    center, radius = np.array(LAMPS[0][0]), LAMPS[0][1]
    lamp = (np.linalg.norm(mean - center, axis=1) < 3 * radius) & (radiance > 10)
    to = (center - x) / np.linalg.norm(center - x)
    side = np.cross(to, (0, 1, 0)) / np.linalg.norm(np.cross(to, (0, 1, 0)))
    degrees = np.linspace(-6, 6, 121)
    w = np.cos(np.radians(degrees))[:, None] * to + np.sin(np.radians(degrees))[:, None] * side
    p = (power / power.sum())[lamp][:, None] * direction_density(x, w, mean[lamp], np.swapaxes(axes[lamp], 1, 2) / size[lamp][:, :, None])
    bsdf = (w @ to) / math.pi
    share, at, narrow, average = mixture_of(scene)
    mixture = (share[:, None] * direction_density(x, w, at, narrow)).sum(0)
    light = light_from(x, w, mean, np.swapaxes(axes, 1, 2) / size[:, :, None], opacity, np.maximum(0, radiance - average))
    out = common.RESULTS_DIR / "ray_densities"
    out.mkdir(parents=True, exist_ok=True)
    with open(out / f"lamps_{n}.csv", "w", newline="") as f:
        table = csv.writer(f)
        table.writerow(["degrees", "light", "bsdf", "all", "mixture", *(f"gaussian_{i}" for i in range(shown))])
        table.writerows([f"{v:.4g}" for v in row] for row in np.column_stack([degrees, light, bsdf, p.sum(0), mixture, p[:shown].T]))
    (out / "summary.json").write_text(json.dumps({
        "gaussians": int(lamp.sum()), "lamp_radius_degrees": math.degrees(radius / np.linalg.norm(center - x)),
        "singles_below_bsdf_at_center": float((p[:, 60] < bsdf[60]).mean()), "all_over_bsdf_at_center": float(p[:, 60].sum() / bsdf[60])}, indent=2) + "\n")
    print((out / "summary.json").read_text())


def main():
    if sys.argv[1:2] == ["--look"]:
        named = sys.argv[2:3] == ["--name"]
        found = {}
        for scene in map(Path, sys.argv[4 if named else 2:]):
            found[f"{scene.parent.name}/{scene.stem}"] = look = {**look_at_lights(scene), **what_arrives(scene)}
            print(scene, look, flush=True)
        if named:
            out = common.RESULTS_DIR / sys.argv[3] / "lights.json"
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_text(json.dumps(found, indent=2) + "\n")
        return
    if sys.argv[1:2] == ["--densities"]:
        return ray_densities()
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
    ray_densities()


if __name__ == "__main__":
    main()
