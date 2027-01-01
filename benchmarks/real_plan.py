#!/usr/bin/env python3
"""Which photo next? The planner of the second paper on real photographs.

    python3 benchmarks/real_plan.py conference
    python3 benchmarks/real_plan.py conference --clipped    # ordinary photos; a short exposure of a photo is a shot, too

The rooms, places and truth of real_light.py. Every run starts with four photos that show a place, and a sheet of
paper there, and adds one shot at a time: one of 40 other photos of the room, drawn at random, or the short exposure
of a photo that it has. The strategies are those of light_aware.py: the planner (look ahead), random photos, and the
photo that shows the most new surface, an oracle, without (surface) and with a short exposure of each (bracket).

Results: benchmarks/results/light_real_plan_hdr/<room>.csv and light_real_plan_clipped/<room>.csv, relative to the truth.
"""
import argparse
import time

import numpy as np
from scipy.spatial import cKDTree

import common
from light_aware import next_action
from light_bounds import consistent_light, tile_accuracy, variation
from light_report import ROUGH, add_normals, fused, simulate, white_cube
from real_light import ALBEDO, GAP, SIZE, UP, in_picture, light_on, real_room, write
from real_rooms import ROOMS

FIELDS = "room place strategy added action photo known estimate lo hi accuracy tiles holds".split()


class shots:
    """The photos that can be taken for one place, as next_action wants them, and the light on a cube there."""

    def __init__(self, room, place, photos, clipped):
        self.room, self.photos, self.clipped = room, photos, clipped
        self.work = room.work / f"plan_{'clipped' if clipped else 'hdr'}"
        self.work.mkdir(exist_ok=True)
        self.table, self.paper = room.frame.move(room.places[place]), room.paper(place)
        self.cube = self.table + (0.5 * SIZE + GAP) * UP
        r = white_cube(self.cube, SIZE / 2, standing=True).receivers.astype(float)
        self.truth = light_on(r[:, :3], r[:, 3:], room.work / "all" / "state.xml", room.work / "all", room.box, room.threads)[0][1]
        self.poses = [(room.turned[k][1], k) for k in photos]
        self.views = [room.views[k] for k in photos]  # small ones, for the oracle
        self.taken = {}

    def sees(self, pose, P):
        x, y, z = in_picture(self.room.turned[pose[1]], P)
        return (z > 0) & (np.abs(x) < 1) & (np.abs(y) < 1)

    def photo(self, i, short):
        if (i, short) not in self.taken:
            v = self.room.look([self.photos[i]], 2, self.clipped and not short)[0]
            add_normals(v, ROUGH)
            self.room.frame.carry(v)
            self.taken[i, short] = v
        return self.taken[i, short]

    def state(self, photos, short=()):
        """What the capture of these photos knows of the light on the walls, on the paper and on the cube."""
        views = [{**self.photo(i, i in short), "short": i in short} for i in photos]
        g = fused(views, [self.room.turned[self.photos[i]] for i in photos], self.work, self.clipped, self.room.threads)
        st = simulate(g, views, self.cube, self.work, self.table, self.paper, ALBEDO, SIZE, threads=self.room.threads, most=400, standing=True)
        nearest = cKDTree(g["p"])
        g["inv"] = np.concatenate([nearest.query(v["p"][v["valid"]])[1] for v in views])
        return st | {"photos": list(photos), "short": list(short), "pixels": [int(v["valid"].sum()) for v in views]}

    def light(self, st):
        """The estimate and the range in the green channel, and what next_action needs of them."""
        T, a, b, t = st["tiles"], st["a"], st["b"], self.truth
        tol = tile_accuracy(T, a, st["hull"], st["g"], st["limit"])
        m = consistent_light(T, a, 1, st["limit"], tol)
        K, G = b.known.mean(0)[1], b.response.mean(0)
        estimate = K + G @ m.estimate(variation(a, st["hull"], st["g"], 1))
        dark, bright, x0, x1 = m.extremes(G)
        low, high = (K + dark) * (1 - tol.mean), (K + bright) * (1 + tol.mean)
        q = {"known": K / t, "estimate": np.clip(estimate, low, high) / t, "lo": low / t, "hi": high / t, "accuracy": tol.mean, "tiles": len(T.segment)}
        return {**q, "holds": int(q["lo"] <= 1 <= q["hi"])}, {"model": m, "K": np.array([K]), "G": G[None], "worst": [(x0, x1)]}


def plan(name, args):
    room, rows = real_room(name, args.threads, args.work), []
    out = common.RESULTS_DIR / f"{args.name}_{'clipped' if args.clipped else 'hdr'}"
    out.mkdir(parents=True, exist_ok=True)
    for number, place in enumerate(room.places):
        near = room.showing(room.middle(place))
        if args.places and place not in args.places or len(near) < 4:
            continue
        rng = np.random.default_rng([number, 1])
        first = sorted(rng.choice(near, 4, replace=False).tolist())
        s = shots(room, place, first + rng.permutation([k for k in range(len(room.cameras)) if k not in first])[:args.candidates].tolist(), args.clipped)
        st0 = s.state(range(4))
        start = s.light(st0)
        for strategy in args.strategies or ["look ahead", "surface", *["bracket"] * args.clipped, "random"]:
            rng, st, (q, r) = np.random.default_rng([number, 2]), st0, start
            for step in range(args.steps + 1):
                action, v, clock = "start", -1, time.time()
                if step:
                    action, v = next_action(s, st, r, strategy, rng, (), args.clipped)
                    st = s.state(st["photos"] + [v] * (action == "photo"), st["short"] + [v] * (action == "short"))
                    q, r = s.light(st)
                rows.append({"room": name, "place": place, "strategy": strategy, "added": step, "action": action, "photo": s.photos[v] if step else -1, **q})
                print(f"{name} {place} {strategy:10s} +{step} {action:5s} {rows[-1]['photo']:3d} own error {q['accuracy']:.3f}: {q['known']:.2f} -> {q['estimate']:.2f} [{q['lo']:.2f}, {q['hi']:.2f}]"
                      f"{'' if q['holds'] else ' MISSES'}  ({q['tiles']} tiles, {time.time() - clock:.0f} s)", flush=True)
            write(out / f"{name}.csv", FIELDS, rows)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("rooms", nargs="*", default=list(ROOMS))
    ap.add_argument("--clipped", action="store_true")
    ap.add_argument("--steps", type=int, default=6)
    ap.add_argument("--candidates", type=int, default=40)
    ap.add_argument("--strategies", nargs="+", choices=["look ahead", "surface", "bracket", "random", "response", "worst case"])
    ap.add_argument("--places", nargs="+", help="some of table, place1, ..., place4 (default: all)")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--work", default="planning", help="as in real_light.py")
    ap.add_argument("--name", default="light_real_plan")
    args = ap.parse_args()
    for room in args.rooms:
        plan(room, args)


if __name__ == "__main__":
    main()
