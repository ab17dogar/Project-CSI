#!/usr/bin/env python3
"""Which way of finding a capture's light is worth it? The go/no-go study.

    python3 benchmarks/capture_rooms.py
    python3 benchmarks/field_study.py --name rooms captures/room_*/hdr.xml captures/room_*/ldr.xml
    python3 benchmarks/field_study.py my_scene.xml --white 1.0   # any trained 3DGS .ply

Takes scenes whose light is a <GaussianField> and that contain inserted
geometry. For every scene, method and seed it renders for the same time and
measures relMSE on the inserted geometry only (elsewhere the camera sees the
capture directly and every method does the same). The reference is the mean
of independent long renders whose own noise is measured and subtracted.
Reports each method's error relative to BSDF sampling with a 95% bootstrap
confidence interval over seeds.

Everything is interleaved: every seed runs all methods on all scenes, the
methods back to back in an order that rotates, and the interval resamples
whole seeds. A machine whose speed drifts (shared cloud cores drift by 30%)
then slows every method alike instead of whichever one was running, and each
scene is measured at as many different times as there are seeds. The latter
matters because the drift does not slow every method by the same factor: with
all seeds of a scene in a row, one ratio came out as 0.97 [0.90, 1.06] and an
hour later as 1.20 [1.17, 1.23]. The per_sample column, the ratio at equal
sample counts, does not depend on speed at all (0.82 and 0.83 there).
"""
import argparse
import csv
import json
import subprocess
import tempfile
import time
from pathlib import Path

import numpy as np

import common
from capture_rooms import read_pfm

COMP = ["--field-compensation", 1, "--field-tree", "cost"]
STO = ["--field-eval", "stochastic"]
RAY = ["--field-mis", "ray"]
METHODS = {  # WHITE is replaced by 0.95 times the radiance that photographs clip at, WHITE*4 by four times that radiance
    "bsdf": ["--integrator", "bsdf"],
    "mis_power": [],
    "mis_tree": ["--field-sampler", "tree"],  # median splits
    "mis_tree_cost": ["--field-sampler", "tree", "--field-tree", "cost"],  # binned splits, in the tables of the paper
    "emitters": ["--field-nee-threshold", "WHITE"],
    "comp_power": COMP,
    "comp_tree": COMP + ["--field-sampler", "tree"],
    "bsdf_sto": ["--integrator", "bsdf"] + STO,
    "mis_tree_sto": ["--field-sampler", "tree"] + STO,
    "emitters_sto": ["--field-nee-threshold", "WHITE"] + STO,
    "comp_power_sto": COMP + STO,
    "comp_tree_sto": COMP + ["--field-sampler", "tree"] + STO,
    "mis_power_ray": RAY,
    "mis_tree_ray": ["--field-sampler", "tree"] + RAY,
    "emitters_ray": ["--field-nee-threshold", "WHITE"] + RAY,
    "comp_power_ray": COMP + RAY,
    "comp_tree_ray": COMP + ["--field-sampler", "tree"] + RAY,
    "comp_power_ray_sto": COMP + RAY + STO,
    "comp_tree_ray_sto": COMP + ["--field-sampler", "tree"] + RAY + STO,
    "comp_power_ray_hybrid": COMP + RAY + ["--field-eval", "hybrid"],
    "comp_tree_hybrid": COMP + ["--field-sampler", "tree", "--field-eval", "hybrid"],
    "comp_tree_single": COMP + ["--field-sampler", "tree", "--field-eval", "single"],
}
# By the light that arrives at the objects instead of by emitted power
METHODS |= {"comp_arrival": METHODS["comp_power"] + ["--field-sampler", "arrival"], "comp_arrival_ray": METHODS["comp_power_ray"] + ["--field-sampler", "arrival"]}
# Ours: directions from a mixture fitted to where the light that arrives at the objects comes from, its Gaussians weighed at every
# point by distance and angle. One weight per ray. mixture_even: every one of them counts the same everywhere
MIXTURE = ["--field-compensation", 1, "--field-sampler", "mixture"]
METHODS |= {"mixture": MIXTURE, "mixture_even": MIXTURE + ["--field-mixture-weigh", 0], "mixture_sto": MIXTURE + STO, "mixture_hybrid": MIXTURE + ["--field-eval", "hybrid"]}
METHODS["mixture_cosine"] = MIXTURE + ["--field-mixture-weigh", "cosine"]  # by the angle alone, not by the distance
for n in (64, 128, 256, 1024, 2048):  # Gaussians in the mixture (default 512)
    METHODS[f"mixture_{n}"] = MIXTURE + ["--field-mixture", n]
for n in (12, 14, 18):  # rays that look for the light (default 2^16)
    METHODS[f"mixture_2^{n}"] = MIXTURE + ["--field-aim-rays", 2 ** n]
# Directions from maps of the light at each object's surface, which is what path guiding learns: one map per object or eight, with
# eight times as many rays as ours and the resolution that worked best (benchmarks/results/map_settings).
MAP = ["--field-compensation", 1, "--field-sampler", "map", "--field-aim-rays", 2 ** 19, "--field-map-texel-rays", 64]
METHODS |= {"map_ray": MAP, "maps_ray": MAP + ["--field-map-cells", 2]}
# Are these baselines at their best? Other thresholds for lamps, and maps with fewer or more directions (16 or 256 rays for each)
METHODS |= {f"emitters_ray_{k}": ["--field-nee-threshold", f"WHITE*{k}"] + RAY for k in (2, 4, 8)}
METHODS |= {f"map_ray_{n}": [*MAP[:-1], n] for n in (16, 256)}
# Resampling, which ReSTIR builds on: one of M light samples is traced, picked by what it would bring
for m in ("mis_power", "emitters", "comp_power", "comp_arrival", "mis_power_ray", "comp_arrival_ray"):
    for n in (4, 16, 64):
        METHODS[f"{m}_M{n}"] = METHODS[m] + ["--field-candidates", n]
# How far one mixture reaches: fitted to the light at a point d metres away from the objects, in four directions, just above them
for d in (0.25, 0.5, 1, 1.5):
    for k, (x, z) in enumerate(((1, 0), (0, 1), (-1, 0), (0, -1))):
        METHODS[f"aim_{d}_{k}"] = MIXTURE + ["--field-aim-at", f"{d * x},1.1,{0.05 + d * z}"]
AIMS = [m for m in METHODS if m.startswith("aim_")]
for k in (0, 0.25, 0.5, 2, 4, 8):  # sensitivity to kappa. 0: the mixture is fitted to all light, and every Gaussian is a light, as in path guiding
    METHODS[f"kappa_{k}"] = ["--field-compensation", k, "--field-tree", "cost", "--field-sampler", "tree"]
    METHODS[f"kappa_{k}_ray"] = ["--field-compensation", k, "--field-tree", "cost"] + RAY
    METHODS[f"kappa_{k}_mixture"] = ["--field-compensation", k, "--field-sampler", "mixture"]
# One MIS weight per Gaussian and one per ray (_ray), for every way to select. BSDF sampling also
# with stochastic transparency, which makes it 3 to 6% better in trained captures.
MAIN = ["bsdf", "bsdf_sto", "mis_power", "mis_power_M16", "mis_tree", "mis_tree_cost", "emitters", "emitters_M16", "comp_power", "comp_power_M16", "comp_tree",
        "mis_power_ray", "mis_tree_ray", "emitters_ray", "comp_power_ray", "comp_tree_ray", "comp_arrival_ray", "mixture_even", "mixture", "mixture_sto", "mixture_hybrid", "map_ray", "maps_ray"]
REFERENCE = METHODS["mixture"]


def threshold(x, white):
    """An option of a method, with WHITE replaced"""
    return white * float(x[6:] or 0.95) if str(x).startswith("WHITE") else x


def bootstrap_ratio(a, b, rng, n=10000):
    """95% interval of mean(a) / mean(b), resampling paired seeds."""
    i = rng.integers(len(a), size=(n, len(a)))
    return np.percentile(a[i].mean(1) / b[i].mean(1), [2.5, 97.5])


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenes", nargs="+", type=Path)
    ap.add_argument("--methods", nargs="*", default=MAIN, choices=METHODS)
    ap.add_argument("--time", type=float, default=2.0)
    ap.add_argument("--seeds", type=int, default=6)
    ap.add_argument("--ref-time", type=float, default=30.0, help="total, over --ref-parts renders")
    ap.add_argument("--ref-parts", type=int, default=6)
    ap.add_argument("--white", type=float, help="clipping radiance (default: from capture.json, else 1)")
    ap.add_argument("--extra", default="", help="extra renderer arguments")
    ap.add_argument("--name", default="study")
    ap.add_argument("--resume", action="store_true", help="go on with an interrupted study: keep the seeds in its runs.csv and run the others, against new references")
    ap.add_argument("--bin")
    args = ap.parse_args()
    renderer = common.find_renderer(args.bin)
    rng = np.random.default_rng(0)
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    rows, table = [], []
    if args.resume and (out / "runs.csv").is_file():
        with open(out / "runs.csv", newline="") as f:
            rows = [{**r, "seed": int(r["seed"]), "spp": float(r["spp"]), "relmse": float(r["relmse"]), "at": float(r["at"])} for r in csv.DictReader(f)]
    with tempfile.TemporaryDirectory() as tmp:
        tmp = Path(tmp)

        def render(scene, method_args, seconds, seed, white):
            a = [threshold(x, white) for x in method_args]
            subprocess.run([str(x) for x in (renderer, "--scene", scene.resolve(), "--time-budget", seconds,
                                             "--seed", seed, "--no-denoise", "--quiet", "--no-flip", "--out", tmp / "o.png",
                                             "--pfm", tmp / "o.pfm", "--log", tmp / "o.csv", *a, *args.extra.split())],
                           check=True, capture_output=True)
            lines = [l for l in (tmp / "o.csv").read_text().splitlines() if not l.startswith("#")]
            return read_pfm(tmp / "o.pfm"), float(list(csv.DictReader(lines))[-1]["spp"])

        def save(fname, data):
            with open(out / fname, "w", newline="") as f:
                w = csv.DictWriter(f, fieldnames=list(data[0]))
                w.writeheader()
                w.writerows(data)

        cases = {}
        for scene in args.scenes:
            cap = scene.parent / "capture.json"
            white = args.white or (2.0 ** -json.loads(cap.read_text())["exposure_stops"] if cap.is_file() else 1.0)
            subprocess.run([str(x) for x in (renderer, "--scene", scene.resolve(), "--samples", 1, "--quiet",
                                             "--no-denoise", "--out", tmp / "g.png", "--geometry-out", tmp / "g",
                                             *args.extra.split())], check=True, capture_output=True)
            mask = read_pfm(tmp / "g_depth.pfm")[..., 0] > 0
            parts = np.stack([render(scene, REFERENCE, args.ref_time / args.ref_parts, 2_000_000 + k, white)[0][mask]
                              for k in range(args.ref_parts)])
            ref, ref_var = parts.mean(0), parts.var(0, ddof=1) / len(parts)
            cases[f"{scene.parent.name}/{scene.stem}"] = scene, white, mask, ref, ref_var
            print(f"{scene.parent.name}/{scene.stem}: reference noise {float((ref_var / (ref ** 2 + .01)).mean()):.2e}", flush=True)

        start = time.time() - max((r["at"] for r in rows), default=0)
        for s in sorted(set(range(1, args.seeds + 1)) - {r["seed"] for r in rows}):
            k = s % len(args.methods)
            for label, (scene, white, mask, ref, ref_var) in cases.items():
                for m in args.methods[k:] + args.methods[:k]:
                    at = time.time() - start
                    img, spp = render(scene, METHODS[m], args.time, s, white)
                    e = float((((img[mask] - ref) ** 2 - ref_var) / (ref ** 2 + 0.01)).mean())
                    rows.append({"scene": label, "method": m, "seed": s, "spp": spp, "relmse": e, "at": round(at, 1)})
            save("runs.csv", rows)
            print(f"seed {s} of {args.seeds} done after {(time.time() - start) / 60:.0f} minutes", flush=True)

        for label in cases:
            err, spps = ({m: np.array([r[key] for r in rows if (r["scene"], r["method"]) == (label, m)]) for m in args.methods}
                         for key in ("relmse", "spp"))
            for m in args.methods:
                base = err.get("bsdf", err[m])
                lo, hi = (1, 1) if m == "bsdf" else bootstrap_ratio(err[m], base, rng)
                table.append({"scene": label, "method": m, "spp": spps[m].mean(), "relmse": err[m].mean(),
                              "ratio": err[m].mean() / base.mean(), "lo": lo, "hi": hi,
                              "per_sample": np.mean(err[m] * spps[m]) / np.mean(base * spps.get("bsdf", spps[m]))})
                t = table[-1]
                print(f"{label:18s} {m:21s} {t['spp']:6.0f} spp  relMSE {t['relmse']:.3e}  / bsdf "
                      f"{t['ratio']:.3f} [{lo:.3f}, {hi:.3f}]  per sample {t['per_sample']:.3f}", flush=True)
        save("table.csv", table)
    (out / "run.json").write_text(json.dumps({
        "scenes": [common.path_for_results(s) for s in args.scenes], "time": args.time, "seeds": args.seeds, "ref_time": args.ref_time,
        "extra": args.extra, "methods": {m: METHODS[m] for m in args.methods}, "machine": common.machine_info(),
        "renderer_commit": common.git_commit()}, indent=2))


if __name__ == "__main__":
    main()
