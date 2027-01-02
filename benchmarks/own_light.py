#!/usr/bin/env python3
"""What light do a few photos of a table miss? The test of the second paper in a room of your own, with real paper as the truth.

    python3 benchmarks/own_light.py mine    # after own_room.py (check, poses, photos) and the training of complete-hdr

A casual capture is four photos of round 1, as they are (clip: white at 1) or with full range (hdr), drawn at random
ten times. How far away everything is comes from the capture that was trained with all photos, as in real_light.py. The
sheet of paper is a real one: the blank middle of the marker sheet, in the same photos. From these alone, and by the rules
of light_report.py, the program predicts how bright the four halves of the folded sheet of round 5 are. They stood there,
and they were photographed: that is the truth. Both sheets are of the same paper, so no color has to be guessed. Their light
is computed where they really were: a few centimetres matter to a surface that a lamp just grazes.

Results: benchmarks/results/own_light/<room>.csv, one row for each half and one for their mean. known (as captured),
estimate, lo and hi are relative to the photographed half, without (paper 0) and with the flat sheet (1); all is what the
capture of all photos shows there.
"""
import argparse
import json
from dataclasses import replace

import numpy as np

import common
from light_bounds import FINER, RAYS, consistent_light, half_sheet, run_transport, tile_accuracy, variation, with_paper
from light_report import CELL, LIMIT, PROBES, ROUGH, assemble, simulate
from real_light import ALBEDO, GAP, real_room, write

FIELDS = "room set kind paper half known estimate lo hi all accuracy tiles holds".split()
MEAN = 4  # "half" of the rows for the mean of the four
FOLDED = (0.1485, 0.21)  # half a page (A5), folded across its longer side


def study(name, args):
    room, rows = real_room(name, args.threads, args.work), []
    sheet = json.loads((room.ply.parents[2] / "paper.json").read_text())
    flat, folded = ({k: np.array(v) for k, v in sheet[q].items()} for q in ("flat", "folded"))
    casual = len(json.loads((room.photos / "casual.json").read_text())["frames"])  # round 1 comes first
    near = [k for k in room.showing(flat["center"] + (0, 0.12, 0)) if k < casual]
    real = folded["color"][:, 1]
    halves = [half_sheet(f, FOLDED[0], FOLDED[1] / 2) for f in folded["facing"]]
    everything = np.array([ALBEDO * room.light(folded["center"] + p, n, folded["center"] + (0, GAP, 0))[0][1] for p, n in halves]) / real
    print(f"{name}: {len(near)} photos of round 1 show the sheet; the light of all photos on the halves, relative to their photos: {everything.round(2)}", flush=True)
    rng = np.random.default_rng(0)
    for s in range(args.sets):
        chosen = sorted(rng.choice(near, 4, replace=False))
        cameras = [room.cameras[k] for k in chosen]
        for kind in ("hdr", "clip"):
            work = room.work / "own"
            work.mkdir(exist_ok=True)
            views = room.look(chosen, 2, kind == "clip")
            g, _, frame = assemble(views, cameras, [c[3] for c in room.cameras], work, kind == "clip", 1 / room.metre, args.threads, ROUGH)
            st = simulate(g, views, frame.move(flat["center"]) + (0, 0.3, 0), work, frame.move(flat["center"]), flat["color"], ALBEDO, threads=args.threads, exact=True)
            T, a = st["tiles"], st["a"]
            facing = folded["facing"] @ frame.axes.T * (1, 0, 1)
            at = frame.move(folded["center"])
            roof = with_paper(T, folded["color"], at, facing / np.linalg.norm(facing, axis=1, keepdims=True), FOLDED).only(slice(-4, None))
            (work / "roof").mkdir(exist_ok=True)
            b, _ = run_transport(work / "state.xml", work / "roof", st["hull"], CELL, roof, cluster=st["clusters"], share=st["shares"], unseen=st["unseen"], refine=st["refine"],
                                 rays=FINER * RAYS, light_samples=FINER * 64, threads=args.threads, clear=at[1] + PROBES * g["rough"])
            limit = np.where((st["limit"] > 0) | (b.response.sum(0) > 1e-9), LIMIT, 0.0)
            tol = tile_accuracy(T, a, st["hull"], g, limit)
            K, G = np.append(b.known[:, 1], b.known[:, 1].mean()), np.concatenate([b.response, b.response.mean(0, keepdims=True)])
            truth, whole = np.append(real, real.mean()) / ALBEDO, np.append(everything, (everything * real).sum() / real.sum())
            for paper in (0, 1):
                m = consistent_light(T, a, 1, limit, tol, use=None if paper else ~T.known)
                x = m.estimate(variation(a, st["hull"], g, 1))
                for h in range(5):
                    lo, hi = ((K[h] + v) * (1 + sign * tol.mean) / truth[h] for v, sign in zip(m.extremes(G[h]), (-1, 1)))
                    q = {"room": name, "set": s, "kind": kind, "paper": paper, "half": h, "known": K[h] / truth[h], "estimate": float(np.clip((K[h] + G[h] @ x) / truth[h], lo, hi)),
                         "lo": lo, "hi": hi, "all": whole[h], "accuracy": tol.mean, "tiles": len(T.segment)}
                    rows.append({**q, "holds": int(lo <= 1 <= hi)})
                last = rows[-5:]
                print(f"set {s} {kind:4s} {'paper' if paper else '     '} own error {tol.mean:.3f}: " + " | ".join(f"{q['known']:.2f} -> {q['estimate']:.2f} [{q['lo']:.2f}, {q['hi']:.2f}]{'' if q['holds'] else ' MISSES'}" for q in last), flush=True)
    out = common.RESULTS_DIR / "own_light"
    out.mkdir(parents=True, exist_ok=True)
    write(out / f"{name}.csv", FIELDS, rows)
    for kind in ("hdr", "clip"):
        for paper in (0, 1):
            q = [r for r in rows if r["kind"] == kind and r["paper"] == paper]
            off = lambda k, which: 100 * np.mean([abs(r[k] - 1) for r in q if (r["half"] == MEAN) == which])
            print(f"{kind:4s} {'with the sheet   ' if paper else 'without the sheet'}: a half off by {off('known', False):.0f}% as captured, {off('estimate', False):.0f}% as estimated; their mean by {off('known', True):.0f}% and {off('estimate', True):.0f}%; "
                  f"range {np.exp(np.mean([np.log(r['hi'] / r['lo']) for r in q if r['half'] == MEAN])):.1f}; holds {sum(r['holds'] for r in q)} of {len(q)}")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("room")
    ap.add_argument("--sets", type=int, default=10)
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--work", default="planning_own")
    args = ap.parse_args()
    study(args.room, args)


if __name__ == "__main__":
    main()
