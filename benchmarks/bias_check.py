#!/usr/bin/env python3
"""Do BSDF sampling and our light sampling converge to the same image?

    python3 benchmarks/bias_check.py captures/overlap/lamps_1000/hdr.xml captures/room_lamps/hdr.xml
    python3 benchmarks/bias_check.py captures/room_*/trained/complete-hdr/room_*.xml --time 300 --name bias_trained

field_study.py measures every method against a reference that our own method
renders. If ours were biased, all others would look worse than they are. This
renders each scene for a long time with BSDF sampling, which samples no lights
and so cannot share such a mistake, and with ours, in independent parts, and
compares the inserted objects:

  light    mean over 8 x 8 pixel blocks of BSDF sampling / ours, and its 95%
           interval from the spread of the parts. Unbiased: 1 is inside.
  outside  share of blocks where the two differ by more than two standard
           errors. Unbiased: about 6% with 16 parts.

The interval depends on the noise of both. Where ours has a hundredth of the
error, a tenth of the time (--ours) hardly widens it.

One in twenty 95% intervals misses 1 even without a bias. The rule here: a scene
whose interval does is repeated with new random numbers (--first 16 after a run
with 16 parts) and twice the time, under another name, and both runs are reported.
Every scene has random numbers of its own. With the same ones, BSDF rays that happen
to miss a lamp would do so in all scenes that have it, and the results would depend on
each other (as they do in bias/ and for the first three scenes of bias_mixture/).

Results: benchmarks/results/<name>/<scene>.json
"""
import argparse
import json
import subprocess
import tempfile
import zlib
from pathlib import Path

import numpy as np

import common
from capture_rooms import read_pfm
from field_study import METHODS

OURS, BLOCK = "mixture", 8


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scenes", nargs="+", type=Path)
    ap.add_argument("--time", type=float, default=90.0, help="seconds per method, over all parts")
    ap.add_argument("--ours", type=float, help="seconds for our method (default: the same)")
    ap.add_argument("--parts", type=int, default=16)
    ap.add_argument("--first", type=int, default=0, help="number of the first part; parts with other numbers have other random numbers")
    ap.add_argument("--keep", type=Path, help="folder for the light of every part and block, to look at more closely")
    ap.add_argument("--name", default="bias")
    ap.add_argument("--bin")
    args = ap.parse_args()
    renderer, seconds = common.find_renderer(args.bin), {"bsdf": args.time, OURS: args.ours or args.time}
    out = common.RESULTS_DIR / args.name
    out.mkdir(parents=True, exist_ok=True)
    for scene in args.scenes:
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)

            def run(*more):
                subprocess.run([str(x) for x in (renderer, "--scene", scene.resolve(), "--no-denoise", "--quiet", "--out", tmp / "o.png", *more)],
                               check=True, capture_output=True)

            run("--samples", 1, "--geometry-out", tmp / "g")
            mask = read_pfm(tmp / "g_depth.pfm")[..., 0] > 0
            y, x = np.nonzero(mask)
            blocks, index, size = np.unique(y // BLOCK * 10000 + x // BLOCK, return_inverse=True, return_counts=True)
            whole = size >= BLOCK * BLOCK / 2  # blocks that lie mostly on an object

            def render(method, seed):
                run("--time-budget", seconds[method] / args.parts, "--seed", seed, "--no-flip", "--pfm", tmp / "o.pfm", *METHODS[method])
                return (np.bincount(index, read_pfm(tmp / "o.pfm")[mask].mean(-1)) / size)[whole]

            # The parts of both take turns, so that a change of speed meets both. No two share a seed, nor do two scenes.
            name = scene.stem if scene.stem.startswith(("room", "real")) else f"{scene.parent.name}_{scene.stem}"
            seed, parts = 5_000_000 + 1000 * (zlib.crc32(name.encode()) % 100_000), {"bsdf": [], OURS: []}
            for k in range(args.first, args.first + args.parts):
                for j, m in enumerate(parts):
                    parts[m].append(render(m, seed + 2 * k + j))
        a, b = (np.array(parts[m]) for m in parts)
        if args.keep:
            args.keep.mkdir(parents=True, exist_ok=True)
            np.savez(args.keep / f"{name}_{args.first}.npz", bsdf=a, ours=b, blocks=blocks[whole])
        light = [(v / b.mean(0)).mean(1) for v in (a, b)]  # one number per part
        error = np.sqrt(sum(v.var(ddof=1) / len(v) for v in light))
        ratio = light[0].mean() / light[1].mean()
        z = (a.mean(0) - b.mean(0)) / np.sqrt((a.var(0, ddof=1) + b.var(0, ddof=1)) / args.parts)
        result = {"light": ratio, "lo": ratio - 1.96 * error, "hi": ratio + 1.96 * error, "outside": float((np.abs(z) > 2).mean()), "blocks": int(whole.sum()),
                  "block_error": float(np.sqrt((a.var(0, ddof=1) / args.parts / b.mean(0) ** 2).mean())), "seconds": args.time, "seconds_ours": seconds[OURS], "parts": args.parts, "first": args.first,
                  "renderer_commit": common.git_commit()}
        (out / f"{name}.json").write_text(json.dumps(result, indent=2) + "\n")
        print(f"{name}: BSDF sampling / ours {ratio:.4f} [{result['lo']:.4f}, {result['hi']:.4f}], {100 * result['outside']:.0f}% of {result['blocks']} blocks "
              f"differ by more than two standard errors, one of which is {100 * result['block_error']:.1f}% of a block's light", flush=True)


if __name__ == "__main__":
    main()
