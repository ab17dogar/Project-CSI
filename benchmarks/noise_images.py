#!/usr/bin/env python3
"""What the noise looks like: the inserted objects after the same time with each method.

    python3 benchmarks/noise_images.py      # three fused captures, about 6 minutes
    python3 benchmarks/noise_images.py captures/room_lamps/trained/complete-hdr/room_lamps_complete-hdr.xml --white 1
    python3 paper/make_figures.py           # puts them into paper/figures/noise.png
    python3 benchmarks/noise_images.py ... --width 480 --name noise_images_large   # for paper/make_viewer.py

One render per method at 1.5 times the resolution of field_study.py. The time
grows with the pixels, so that a pixel gets as many samples as there. Writes
the part of the image around the objects, benchmarks/results/noise_images/
<capture>/<method>.png, and errors.json with each render's relMSE.
"""
import argparse
import json
import subprocess
import tempfile
from pathlib import Path

import numpy as np
from PIL import Image

import common
from capture_rooms import OUT, read_pfm
from field_study import METHODS, REFERENCE

SHOWN = ("bsdf", "mis_power", "mis_power_M16", "mis_tree_cost", "emitters_ray", "map_ray", "comp_power_ray", "mixture")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenes", nargs="*", type=Path, default=[OUT / r / "hdr.xml" for r in ("room_lamps", "room_window", "room_uplight")])
    ap.add_argument("--width", type=int, default=240)
    ap.add_argument("--time", type=float, default=2.0, help="for a render 160 pixels wide")
    ap.add_argument("--ref-time", type=float, default=90.0, help="total, over --ref-parts renders")
    ap.add_argument("--ref-parts", type=int, default=4)
    ap.add_argument("--white", type=float, help="clipping radiance (default: from capture.json)")
    ap.add_argument("--methods", nargs="*", default=SHOWN, choices=METHODS, help="only these, next to the pictures that are there already")
    ap.add_argument("--name", default="noise_images")
    ap.add_argument("--bin")
    args = ap.parse_args()
    renderer = common.find_renderer(args.bin)
    for scene in args.scenes:
        out = common.RESULTS_DIR / args.name / (scene.stem if scene.stem.startswith(("room", "real")) else f"{scene.parent.name}_{scene.stem}")
        out.mkdir(parents=True, exist_ok=True)
        white = args.white or 2.0 ** -json.loads((scene.parent / "capture.json").read_text())["exposure_stops"]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)

            def run(*more):
                subprocess.run([str(x) for x in (renderer, "--scene", scene.resolve(), "--width", args.width, "--no-denoise", "--quiet", "--out", tmp / "o.png", *more)],
                               check=True, capture_output=True)

            def render(method, seconds, seed):
                run("--time-budget", seconds, "--seed", seed, "--no-flip", "--pfm", tmp / "o.pfm", *(white * 0.95 if x == "WHITE" else x for x in method))
                return read_pfm(tmp / "o.pfm")

            run("--samples", 1, "--geometry-out", tmp / "g")
            mask = read_pfm(tmp / "g_depth.pfm")[..., 0] > 0
            parts = np.stack([render(REFERENCE, args.ref_time / args.ref_parts, 2_000_000 + k) for k in range(args.ref_parts)])
            images = {"reference": parts.mean(0), **{m: render(METHODS[m], args.time * (args.width / 160) ** 2, 1) for m in args.methods}}
        ref, ref_var = images["reference"][mask], parts[:, mask].var(0, ddof=1) / len(parts)
        errors = {m: float((((images[m][mask] - ref) ** 2 - ref_var) / (ref ** 2 + 0.01)).mean()) for m in args.methods}
        more = set(args.methods) < set(SHOWN) and (out / "errors.json").is_file() and (out / "reference.png").is_file()  # the other pictures stay, and the reference that they were compared with
        if more:
            errors = json.loads((out / "errors.json").read_text()) | errors
        ys, xs = np.nonzero(mask)
        b = args.width // 40  # a border around the objects
        box = np.s_[max(0, ys.min() - b):ys.max() + b, max(0, xs.min() - b):xs.max() + b]
        exposure = 0.22 / np.median(images["reference"][box] @ (0.2126, 0.7152, 0.0722))  # the same for all methods
        for m, image in images.items():
            if more and m == "reference":
                continue
            x = np.clip(image[box] * exposure, 0, 1)
            x = np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)
            Image.fromarray((255 * x + 0.5).astype(np.uint8)).save(out / f"{m}.png", optimize=True)
        (out / "errors.json").write_text(json.dumps(errors, indent=2) + "\n")
        print(out.name, {m: round(e, 4) for m, e in errors.items()}, flush=True)


if __name__ == "__main__":
    main()
