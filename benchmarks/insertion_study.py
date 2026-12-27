#!/usr/bin/env python3
"""Two-way insertion into a capture, with the error attributed to its source.

    python3 benchmarks/insertion_study.py captures/room_*
    python3 benchmarks/insertion_study.py captures/room_uplight --truth-time 1200    # see below
    python3 benchmarks/trained_rooms.py room_lamps --steps insertion    # the same in captures trained by 3DGS

For each synthetic capture (capture_rooms.py) renders, converged:

  truth       the original room with the objects, path traced
  room        the original room without them
  composite   the capture with the objects, every surface of the capture
              relit by the ratio of the light it receives with and without
              the objects (--field-receivers): shadows and reflected light

and swaps one stage at a time to find where error comes from: clipped
instead of HDR input, an environment map / bright Gaussians only / point
lights instead of the field, and no relighting of the capture. Errors are
relMSE against truth, per region:

  object      the inserted objects
  influence   other pixels they change by more than --threshold in truth.
              Noise of truth and room above the threshold passes for such a
              change: room_uplight, lit by its ceiling alone, needs 1200 s
              each to come near the noise that the others have after 25 s
  rest        everything else

object_relmse is computed on 4x4 block averages, so that it measures what the
lighting model gets wrong and not the noise it was rendered with
(object_relmse_pixels has both).

A captured surface receives light at the first Gaussian on the camera ray. The
capture does not block it from nearer than --clear metres: a trained surface is
several layers thick, and its own layers would hide the light. Objects block at
any distance. All Gaussians within --clear together tell the direction it faces;
one by one, those of a trained surface face anywhere.

Reconstruction error is removed from the last two by comparing *changes*:
relative error of the predicted ratio with / without objects against the
true ratio, so a blurry capture does not hide or fake a missing shadow.
"""
import argparse
import csv
import json
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

import common
from capture_rooms import OBJECT_CENTER, read_pfm

OURS = ["--field-compensation", "1", "--field-tree", "cost", "--field-mis", "ray"]
CASES = [f"hdr_{m}" for m in ("field", "envmap", "bright", "points_64", "points_1024")] + ["ldr_field", "ldr_envmap"]
PROBE = ",".join(map(str, OBJECT_CENTER))
LUM = np.array([0.2126, 0.7152, 0.0722])


def models(white):
    return {
        "field": [],
        "envmap": ["--field-lighting", "envmap", "--field-probe", PROBE],
        "bright": ["--field-lighting", "bright", "--field-threshold", str(0.95 * white)],
        "points_64": ["--field-lighting", "points", "--field-points", "64"],
        "points_1024": ["--field-lighting", "points", "--field-points", "1024"],
    }


def block_mean(x, mask, size=4):
    """Averages over blocks of masked pixels, and which blocks are mostly mask."""
    h, w = (s // size * size for s in mask.shape)
    total = lambda a: a[:h, :w].reshape(h // size, size, w // size, size, -1).sum((1, 3))
    n = total(mask[..., None].astype(float))
    return total(np.where(mask[..., None], x, 0)) / np.maximum(n, 1), n[..., 0] > size * size / 2


def display(x, room, stops):
    """As shown in the paper: a little brighter than the photographs, so that the objects are well exposed."""
    x = np.clip(x * 2.0 ** (stops + {"room_panels": 1.4}.get(room, 0.6)), 0, 1)
    return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("captures", nargs="+", type=Path)
    ap.add_argument("--time", type=float, default=8.0, help="seconds per render")
    ap.add_argument("--receiver-spp", type=int, default=64, help="per part; 5 parts")
    ap.add_argument("--truth-time", type=float, default=25.0)
    ap.add_argument("--threshold", type=float, default=0.05)
    ap.add_argument("--models", nargs="*", default=CASES, help="as <input>_<lighting>: <input>.xml is the capture with the objects, "
                    "<input>_empty.xml without them, and the lighting is field, envmap, bright, points_64 or points_1024")
    ap.add_argument("--clear", type=float, default=0.1, help="metres")
    ap.add_argument("--pictures", action="store_true", help="also save truth, renders and composites as they look, next to the table")
    ap.add_argument("--width", type=int, default=160)
    ap.add_argument("--rescore", action="store_true", help="recompute the table from saved renders")
    ap.add_argument("--name", default="insertion")
    ap.add_argument("--bin")
    args = ap.parse_args()
    renderer = common.find_renderer(args.bin)
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    rows = []
    for d in args.captures:
        info = json.loads((d / "capture.json").read_text())
        white = 2.0 ** -info["exposure_stops"]
        work = d / ("insertion" if args.width == 160 else f"insertion_{args.width}")
        work.mkdir(exist_ok=True)

        def render(scene, label, extra=(), seconds=args.time, seed=11, spp=None):
            pfm = work / f"{label}.pfm"
            if args.rescore:
                return read_pfm(pfm)
            subprocess.run([str(x) for x in (renderer, "--scene", (d / scene).resolve(), "--width", args.width, *(("--samples", spp) if spp else ("--time-budget", seconds, "--no-flip")), "--seed", seed,
                                             "--no-denoise", "--quiet", "--exposure", info["exposure_stops"],
                                             "--out", work / f"{label}.png", "--pfm", pfm, *extra)], check=True, capture_output=True)
            return read_pfm(pfm)

        def received(scene, extra):
            """Light arriving at the captured surfaces: median over parts, so
            that a rare bright path cannot leave a dot in the ratio. Same
            samples with and without the objects: what they do not touch
            cancels."""
            parts = [render(scene, "e", extra, seed=100 + k, spp=args.receiver_spp) @ LUM for k in range(5)]
            return np.median(parts, axis=0)

        truth = render("truth.xml", "truth", seconds=args.truth_time)
        room = render("room.xml", "room", seconds=args.truth_time)
        for s in ("truth", "room"):
            subprocess.run([str(x) for x in (renderer, "--scene", (d / f"{s}.xml").resolve(), "--samples", 1, "--quiet", "--no-denoise",
                                             "--width", args.width, "--out", work / "g.png", "--geometry-out", work / s)], check=True, capture_output=True)
        z1, z0 = (read_pfm(work / f"{s}_depth.pfm")[..., 0] for s in ("truth", "room"))
        obj = z1 < z0 * (1 - 1e-6)
        ratio_t = (truth @ LUM + 1e-3) / (room @ LUM + 1e-3)
        influence = (np.abs(ratio_t - 1) > args.threshold) & ~obj
        rest = ~obj & ~influence
        room_name, seen = info.get("room", d.name), {"truth": truth}
        for tag in args.models:
            model, extra = next((m, a) for m, a in models(white).items() if tag.endswith(f"_{m}"))
            kind = tag[:-len(model) - 1]
            img = render(f"{kind}.xml", tag, OURS + extra)
            if args.rescore:
                comp = np.load(work / f"{tag}_composite.npy").astype(np.float64)
                ratio = np.nan_to_num((comp @ LUM) / np.maximum(img @ LUM, 1e-9), nan=1.0)
            else:
                recv = OURS + extra + ["--field-receivers", "--receiver-clear", str(args.clear)]
                e1, e0 = (received(scene, recv) for scene in (f"{kind}.xml", f"{kind}_empty.xml"))
                floor = max(0.02 * np.median(e0), 1e-6)  # no light at all: ratio 1
                ratio = (e1 + floor) / (e0 + floor)
                comp = np.where(obj[..., None], img, img * ratio[..., None])
                np.save(work / f"{tag}_composite.npy", comp.astype(np.float32))
            seen |= {tag: img, f"{tag}_composite": comp}
            (ca, blocks), (ta, _) = block_mean(comp, obj), block_mean(truth, obj)
            rel = lambda a, b, m: float((((a - b) ** 2) / (b ** 2 + 0.01)).mean(-1)[m].mean())
            rows.append({"capture": room_name, "input": kind, "lighting": model,
                         "object_relmse": rel(ca, ta, blocks),
                         "object_relmse_pixels": rel(comp, truth, obj),
                         "object_bias": float((comp[obj].mean() - truth[obj].mean()) / truth[obj].mean()),
                         "influence_ratio_rmse": float(np.sqrt(((ratio - ratio_t)[influence] ** 2).mean())),
                         "influence_no_relighting": float(np.sqrt(((1 - ratio_t)[influence] ** 2).mean())),
                         "rest_ratio_rmse": float(np.sqrt(((ratio - ratio_t)[rest] ** 2).mean())),
                         "influence_pixels": int(influence.sum())})
            r = rows[-1]
            print(f"{room_name:12s} {tag:20s} object relMSE {r['object_relmse']:.4f} bias {100 * r['object_bias']:+6.1f}%  influence: ratio "
                  f"error {r['influence_ratio_rmse']:.3f} (ignoring the objects: {r['influence_no_relighting']:.3f})  rest {r['rest_ratio_rmse']:.3f}", flush=True)
        for name, image in seen.items() if args.pictures else ():
            Image.fromarray((255 * display(image, room_name, info["exposure_stops"]) + 0.5).astype(np.uint8)).save(out / f"{room_name}_{name}.png")
    with open(out / "table.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)


if __name__ == "__main__":
    main()
