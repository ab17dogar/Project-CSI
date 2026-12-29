#!/usr/bin/env python3
"""Where does the light of a capture come from, and where do light samples go? As maps of the directions above the objects.

    python3 benchmarks/light_directions.py captures/real_lectureroom/trained/complete-hdr/real_lectureroom_complete-hdr.xml

Equal-area fisheye views of the upper hemisphere from the middle of the objects:
  view      the capture itself, RGB
  light     what light sampling should find: the light of the Gaussians less the mean radiance at the objects (kappa = 1)
  power     density of light samples (1/sr) with lights chosen by emitted power
  mixture   the same for directions from the mixture that the renderer fits to the light at the objects, the same share everywhere
  weighed   the same with the mixture weighed for a point that faces left, on the side of the sphere
Results: benchmarks/results/light_directions/<scene>.npz, and how well each density fits in <scene>.json. thin: of the light from
bright directions (ten times the mean and more), the share that comes from where light samples are rarer than BSDF samples can be
(density below 1 / pi). The renderer reports the same from points all over the objects (--field-report).
"""
import argparse
import json
import math
import re
from pathlib import Path

import numpy as np
from scipy.spatial import cKDTree
from scipy.special import erfc

import common
from capture_rooms import C0, OBJECT_CENTER, OBJECT_MIDDLES
from overlap_study import direction_density, mixture_of, placement, read_gaussians

LUMINANCE = np.array([0.2126, 0.7152, 0.0722])
SIDE, NORMAL = np.array([-0.56, 0.95, 0.05]), np.array([-1.0, 0, 0])  # the left side of the sphere
PART = 1 << 20  # pairs at once


def directions(size):
    """Unit vectors of the pixels of an equal-area view of the upper hemisphere, up in the middle and the back of the room on top, and which pixels are in the disc."""
    u, v = np.meshgrid((np.arange(size) + 0.5) / size * 2 - 1, (np.arange(size) + 0.5) / size * 2 - 1)
    r2 = u * u + v * v
    inside = r2 < 1
    s = np.sqrt(2 - r2[inside])
    return np.stack([u[inside] * s, 1 - r2[inside], v[inside] * s], 1), inside


def colors(scene, turn):
    """A function: the RGB radiance of Gaussians i toward rays with directions w, with all coefficients of the file."""
    field = re.search(r"<GaussianField([^>]*)>", Path(scene).read_text())[1]
    assert 'transfer="srgb"' not in field, "only captures of HDR photos"
    raw = (Path(scene).parent / re.search(r'file="([^"]+)"', field)[1]).read_bytes()
    start = raw.index(b"end_header\n") + 11
    names = re.findall(r"property float (\S+)", raw[:start].decode())
    d = np.frombuffer(raw[start:], "<f4").reshape(-1, len(names))
    rest = sorted((n for n in names if n.startswith("f_rest_")), key=lambda n: int(n.split("_")[2]))
    each = len(rest) // 3
    assert each in (0, 3, 8), "only up to degree 2"
    dc, more = d[:, [names.index(f"f_dc_{k}") for k in range(3)]], d[:, [names.index(n) for n in rest]].reshape(len(d), 3, each)

    def radiance(i, w):
        x, y, z = (w @ turn).T  # in the frame of the file
        a, b = 0.4886025119029199, 1.0925484305920792
        basis = np.stack([-a * y, a * z, -a * x, b * x * y, -b * y * z, 0.31539156525252005 * (3 * z * z - 1), -b * x * z, 0.5 * b * (x * x - y * y)], 1)[:, :each]
        return np.maximum(0, 0.5 + C0 * dc[i] + np.einsum("ncj,nj->nc", more[i], basis))
    return radiance


def pairs(x, w, mean, whiten, size, opacity, few=20000):
    """All pairs of a ray from x and a Gaussian that it meets: ray, Gaussian, distance, opacity there."""
    tree, out, away = cKDTree(w), [], mean - x
    far = np.linalg.norm(away, axis=1)
    reach = np.arcsin(np.minimum(1, math.sqrt(2 * math.log(255)) * size.max(1) / far))
    a = np.einsum("nij,nj->ni", whiten, -away)
    for first in range(0, len(mean), few):
        g = np.arange(first, min(first + few, len(mean)))
        near = tree.query_ball_point(away[g] / far[g, None], np.where(reach[g] < 1.5, 2 * np.sin(reach[g] / 2), 2.0))
        i, k = np.repeat(g, [len(n) for n in near]), np.concatenate([np.asarray(n, int) for n in near])
        b = np.einsum("nij,nj->ni", whiten[i], w[k])
        t = -(a[i] * b).sum(1) / (b * b).sum(1)
        alpha = opacity[i] * np.exp(-0.5 * ((a[i] + t[:, None] * b) ** 2).sum(1))
        keep = (t > 0) & (alpha >= 1 / 255)
        out.append((k[keep], i[keep], t[keep], alpha[keep]))
    return [np.concatenate(v) for v in zip(*out)]


def density_by_power(x, w, power, mean, whiten, size):
    """Density of light samples from x with Gaussians chosen by power. As in the renderer, only those that a ray meets count."""
    some = np.nonzero(power > 0)[0]
    ray, i, *_ = pairs(x, w, mean[some], whiten[some], size[some], np.ones(len(some)))
    i, out = some[i], np.zeros(len(w))
    a, volume = np.einsum("nij,nj->ni", whiten, x - mean), np.abs(np.linalg.det(whiten))
    for k in range(0, len(ray), PART):
        r, g = ray[k:k + PART], i[k:k + PART]
        b = np.einsum("nij,nj->ni", whiten[g], w[r])
        beta = np.linalg.norm(b, axis=1)
        t = -(a[g] * b).sum(1) / beta ** 2
        d2 = ((a[g] + t[:, None] * b) ** 2).sum(1)
        v = volume[g] * np.exp(-d2 / 2) / ((2 * math.pi) ** 1.5 * beta) * ((t ** 2 + 1 / beta ** 2) * math.sqrt(math.pi / 2) * erfc(-beta * t / math.sqrt(2)) + t / beta * np.exp(-(beta * t) ** 2 / 2))
        out += np.bincount(r, power[g] / power.sum() * v, len(w))
    return out


def density_of_mixture(x, w, share, mean, whiten, few=8):
    out = np.zeros(len(w))
    for k in range(0, len(mean), few):
        out += (share[k:k + few, None] * direction_density(x, w, mean[k:k + few], whiten[k:k + few])).sum(0)
    return out


def light_and_view(scene, x, w, average, gaussians):
    """RGB radiance from every direction, and the part of its luminance that is left to light sampling."""
    mean, whiten, size, opacity = gaussians
    ray, i, t, alpha = pairs(x, w, mean, whiten, size, opacity)
    order = np.lexsort((t, ray))
    ray, i, alpha = ray[order], i[order], alpha[order]
    passed = np.concatenate([[0], np.cumsum(np.log1p(-alpha))])  # the logarithm of what gets through all before, then only through those on the same ray
    weight = np.exp(passed[:-1] - passed[np.searchsorted(ray, np.arange(len(w)))][ray]) * alpha
    radiance, view, light = colors(scene, placement(scene)[2]), np.zeros((len(w), 3)), np.zeros(len(w))
    for k in range(0, len(ray), PART):
        r, v = ray[k:k + PART], weight[k:k + PART]
        c = radiance(i[k:k + PART], w[r])
        for j in range(3):
            view[:, j] += np.bincount(r, v * c[:, j], len(w))
        light += np.bincount(r, v * np.maximum(0, c @ LUMINANCE - average), len(w))
    return view, light


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenes", nargs="+", type=Path)
    ap.add_argument("--size", type=int, default=400, help="pixels across a view")
    args = ap.parse_args()
    x, (w, inside) = np.array(OBJECT_CENTER, float), directions(args.size)
    pixel, out = 2 * math.pi / len(w), common.RESULTS_DIR / "light_directions"
    out.mkdir(parents=True, exist_ok=True)
    for scene in args.scenes:
        mean, axes, size, opacity, luminance, area = read_gaussians(scene)
        whiten = np.swapaxes(axes, 1, 2) / size[:, :, None]
        share, at, narrow, average = mixture_of(scene)
        view, light = light_and_view(scene, x, w, average, (mean, whiten, size, opacity))
        power = area * np.maximum(0, luminance - (area * luminance).sum() / area.sum())
        # The weights of the mixture at a point (gaussian_field::weigh), with the middles of the objects for the points that the rays start from
        spread = np.trace(np.linalg.inv(np.swapaxes(narrow, 1, 2) @ narrow), axis1=1, axis2=2)
        strength = share / np.mean([1 / (((at - z) ** 2).sum(1) + spread) for z in np.array(OBJECT_MIDDLES)], 0)
        d = at - SIDE
        there = strength * np.maximum(0, d @ NORMAL + np.sqrt(spread / 2)) / ((d * d).sum(1) + spread) ** 1.5
        maps = {"view": view, "light": light, "power": density_by_power(x, w, power, mean, whiten, size), "mixture": density_of_mixture(x, w, share, at, narrow),
                "weighed": density_of_mixture(SIDE, w, there / there.sum(), at, narrow)}
        full = {}
        for name, v in maps.items():
            full[name] = np.zeros(inside.shape + v.shape[1:], np.float16)
            full[name][inside] = np.minimum(v, 6e4)
        np.savez_compressed(out / f"{scene.stem}.npz", **full)
        fit = {"mean": average, "light": float(light.sum() * pixel), "samples_above": {n: float(maps[n].sum() * pixel) for n in ("power", "mixture", "weighed")},
               "bright": float(light[light > 9 * average].sum() / light.sum()),
               "thin": {n: float(light[(light > 9 * average) & (maps[n] < 1 / math.pi)].sum() / light[light > 9 * average].sum()) for n in ("power", "mixture")}}
        (out / f"{scene.stem}.json").write_text(json.dumps(fit, indent=2) + "\n")
        print(scene.stem, json.dumps(fit), flush=True)


if __name__ == "__main__":
    main()
