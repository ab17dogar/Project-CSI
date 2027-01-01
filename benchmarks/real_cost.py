#!/usr/bin/env python3
"""What one capture state of a real room costs on one core. For the second paper, on a machine that does nothing else.

    python3 benchmarks/real_cost.py lectureroom:place3 conference:table

Four photos of a place with full dynamic range (or --clipped) and a sheet of paper, the first set of real_light.py: seconds to fuse the
photos, to simulate the light, to find the tolerance, the estimate and the range. light_aware.py cost does it for the synthetic rooms.

Results: benchmarks/results/light_cost/real.csv
"""
import argparse
from time import perf_counter

import numpy as np

import common
import light_report
from light_bounds import consistent_light
from real_light import ALBEDO, GAP, SIZE, UP, real_room, write

STEPS = ["fuse", "simulate", "tolerance", "estimate", "range"]
FIELDS = ["room", "place", "input", "tiles", "unknowns", *STEPS, "total"]


def cost(name, place, clipped):
    spent, sizes = dict.fromkeys(STEPS, 0.0), {}

    def timed(step, f):
        def g(*args, **kw):
            start = perf_counter()
            out = f(*args, **kw)
            spent[step] += perf_counter() - start
            return out
        return g

    class watched(consistent_light):
        """Only the program with the sheet counts. analyse also answers without it, for the experiments."""
        def __init__(self, T, *args, use=None, **kw):
            super().__init__(T, *args, use=use, **kw)
            if use is None:
                sizes.update(tiles=self.n, unknowns=int((self.limit > 0).sum()))
                self.estimate, self.extremes = timed("estimate", self.estimate), timed("range", self.extremes)

    before = {k: getattr(light_report, k) for k in ("assemble", "simulate", "tile_accuracy", "consistent_light")}
    light_report.assemble, light_report.simulate = timed("fuse", light_report.assemble), timed("simulate", light_report.simulate)
    light_report.tile_accuracy, light_report.consistent_light = timed("tolerance", light_report.tile_accuracy), watched
    try:
        room = real_room(name, 1, "planning_cost")
        near, p = room.showing(room.middle(place)), room.places[place]
        rng = np.random.default_rng(list(room.places).index(place))
        chosen = sorted(rng.choice(near, 4, replace=False))
        light_report.analyse(room.ply, [room.cameras[k] for k in chosen], p + (GAP - 0.02) * room.metre * UP, room.work / "report", "linear", p, room.paper(place), ALBEDO, 1 / room.metre,
                             SIZE, 1, standing=True, views=room.look(chosen, 2, clipped), clipping=clipped, windows=light_report.ROUGH, brief=True)
    finally:
        for k, f in before.items():
            setattr(light_report, k, f)
    return {"room": name, "place": place, "input": "clipped" if clipped else "hdr", **sizes, **spent, "total": sum(spent.values())}


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("places", nargs="+", help="room:place, for example conference:table")
    ap.add_argument("--clipped", action="store_true", help="ordinary photos")
    args = ap.parse_args()
    rows = []
    for at in args.places:
        rows.append(cost(*at.split(":"), args.clipped))
        q = rows[-1]
        print(f"{at}: {q['tiles']} tiles, {q['unknowns']} unknowns: " + ", ".join(f"{k} {q[k]:.0f} s" for k in (*STEPS, "total")), flush=True)
    out = common.RESULTS_DIR / "light_cost"
    out.mkdir(parents=True, exist_ok=True)
    write(out / "real.csv", FIELDS, rows)


if __name__ == "__main__":
    main()
