#!/usr/bin/env python3
"""What light do a few photos of a table miss? The test of the second paper in a room of your own, with real paper and real
objects as the truth.

    python3 benchmarks/own_light.py mine               # after own_room.py (check, poses, photos), the training of complete-hdr, and own_room.py --steps compare
    python3 benchmarks/own_light.py mine --show 0 4    # and pictures: the objects as in these of their photos

A casual capture is four photos of round 1 (--photos), as they are (clip: white at 1) or with full range (hdr), drawn at
random ten times. How far away everything is comes from the capture that was trained with all photos, as in real_light.py.
The sheet of paper is a real one: the blank middle of the marker sheet, in the same photos. From these alone, and by the
rules of light_report.py, the program predicts

  - how bright the four halves of the folded sheet of round 5 are. Both sheets are of the same paper: no color is guessed.
  - how bright the white ball, the box and the silver ball of round 4 are, once own_room.py --steps compare has placed
    them. Their colors are those that fit best in the light of all photos.

They stood there, and they were photographed: that is the truth. The light is computed where they really were: a few
centimetres matter to a surface that a lamp just grazes.

Results: benchmarks/results/own_light/<room>.csv, one row for each half, for their mean, and for each object. known (as
captured), estimate, lo and hi are relative to the brightness in the photos, in green, without (paper 0) and with the
flat sheet (1); all is what the capture of all photos shows there. <room>.json: about the photos. --show writes
captures/real_<room>/objects/light.npz, which paper2/make_figures.py draws: the photos, and virtual objects in the light
of the first four ordinary photos.
"""
import argparse
import json
import math
import re
from dataclasses import replace

import numpy as np

import common
from capture_rooms import scene_xml
from capture_views import photograph
from light_bounds import FINER, RAYS, consistent_light, half_sheet, run_transport, tile_accuracy, variation, with_paper
from light_pictures import TABLE, capture, gray_sheet, into, render, solve
from light_report import CELL, LIMIT, PROBES, ROUGH, assemble, simulate
from overlap_study import placement
from real_light import ALBEDO, GAP, real_room, write
from real_rooms import field_xml

FIELDS = "room photos set kind paper part known estimate lo hi all accuracy tiles holds".split()
HALVES, OBJECTS = [f"half {k + 1}" for k in range(4)], ["white ball", "box", "silver ball"]
FOLDED = (0.1485, 0.21)  # half a page (A5), folded across its longer side
COARSE, SHOWN = 8, 2     # the photos of the objects are this many times as large as the pictures for the numbers, and as those to look at
number = lambda mask: np.where(mask, np.cumsum(mask).reshape(mask.shape) - 1, -1).astype(np.int32)


def smaller(a, k):
    """The mean of blocks of k x k pixels."""
    h, w = (n // k for n in a.shape[:2])
    return a[:h * k, :w * k].reshape(h, k, w, k, *a.shape[2:]).mean((1, 3))


class real_objects:
    """The objects of round 4 as own_room.py --steps compare has placed them, and the photos of them."""

    def __init__(self, room):
        folder = room.ply.parents[2] / "objects"
        placed = json.loads((folder / "placed.json").read_text())
        self.views, self.parts, seen = placed["views"], (placed["materials"], placed["geometry"]), np.load(folder / "seen.npz")
        self.photos = [np.load(folder / v["file"]).astype(float) for v in self.views]
        self.seen = [seen[f"arr_{n}"] for n in range(len(self.views))]  # at half the size of the photos: 1 the white ball, 2 the box, 3 the silver ball
        scene = room.work / "scene.xml"
        scene.write_text(scene_xml("", field_xml(room.name, "complete-hdr", room.ply.parent)))
        self.folder, self.placed = folder, placement(scene)

    def scene(self, n, k, materials="", geometry="", objects=True):
        """What the camera of photo n sees, at 1/k of its size."""
        v, point = self.views[n], lambda tag, p: '<{} x="{:.7f}" y="{:.7f}" z="{:.7f}"/>'.format(tag, *p)
        M, fov = np.array(v["c2w"]), 2 * math.degrees(math.atan(v["height"] / 2 / v["focal"]))
        camera = f'<Camera>{point("Look_From", M[:3, 3])}{point("Look_at", M[:3, 3] + M[:3, 2])}{point("Up", -M[:3, 1])}<FOV angle="{fov:.7f}"/></Camera>'
        xml = scene_xml(materials + self.parts[0] * objects, geometry + "\n" + self.parts[1] * objects, width=v["width"] // k)
        return re.sub(r"<Camera>.*?</Camera>", camera, xml).replace('<Aspect_ratio value="1.3333333"/>', f'<Aspect_ratio value="{v["width"] / v["height"]:.7f}"/>')

    def add_up(self, c, **kw):
        """Over all photos, for each object: its known light (object, channel), its response (object, channel, unknown), and its light in the photos."""
        from scipy.ndimage import maximum_filter, minimum_filter
        known, photo, response = np.zeros((3, 3)), np.zeros((3, 3)), 0
        for n, S in enumerate(self.seen):
            inner = np.where(minimum_filter(S, 5) == maximum_filter(S, 5), S, 0)  # clear of the outlines
            which = np.max([(smaller(1.0 * (inner == i), COARSE // 2) == 1) * i for i in (1, 2, 3)], 0)
            b = c.rows(self.scene(n, COARSE), number(which > 0), **kw)
            one = (which[which > 0][:, None] == (1, 2, 3)).astype(float)
            known += one.T @ b.known
            photo += one.T @ smaller(self.photos[n], COARSE)[which > 0]
            response = response + np.einsum("ro,rcu->ocu", one, b.response)
        return known, response, photo


def pictures(objects, room, c, lights, mean, accuracy, clear, args):
    """Some photos of the objects, and in their place virtual ones under each of the lights: as captured, as estimated, the darkest and the brightest."""
    at, scale, R = objects.placed
    out = {"accuracy": accuracy, "shown": args.show}
    for n in args.show:
        v, M = objects.views[n], np.array(objects.views[n]["c2w"])
        eye = "", (M[:3, 3] - at) @ R / scale, M[:3, 0] @ R, -M[:3, 1] @ R, M[:3, 2] @ R, v["width"] / 2 / v["focal"], v["height"] / 2 / v["focal"]
        mask, size = objects.seen[n] > 0, (v["width"] // SHOWN, v["height"] // SHOWN)
        height = (at + scale * photograph(c.folder, room.ply, "linear", [eye], args.threads, size)[0]["p"] @ R.T)[..., 1]
        field = field_xml(room.name, "complete-hdr", room.ply.parent)
        bare = render(objects.scene(n, SHOWN, "", field, False), c.folder / "bare", 16, args.threads)[0]
        see = lambda view, mask, spp: c.images(view, number(mask), lights, spp=spp, threads=args.threads, clear=clear)[0]
        material, sheet = gray_sheet(args.lift)
        depth = lambda on: render(objects.scene(n, SHOWN, material, sheet, on), c.folder / "bare", 1, args.threads)[1]
        empty, full = depth(False), depth(True)
        table = (empty > 0) & (np.abs(full - empty) < 1e-4) & (np.abs(height - TABLE) < 0.05) & ~mask
        before, after = (see(objects.scene(n, SHOWN, material, sheet, on), table, args.spp // 2) for on in (False, True))
        out.update({f"photo_{n}": smaller(objects.photos[n], SHOWN), f"bare_{n}": bare, f"mask_{n}": mask, f"table_{n}": table})
        for key, lit, x, y in zip(("known", "estimate", "darkest", "brightest"), see(objects.scene(n, SHOWN), mask, args.spp), before, after):
            out[f"{key}_{n}"] = lit * (np.clip(mean[1], mean[2] * (1 - accuracy), mean[3] * (1 + accuracy)) / mean[1] if key == "estimate" else 1)
            out[f"{key}_shade_{n}"] = np.where(x > 0, y / np.maximum(x, 1e-9), 1)
        print(f"photo {n}: {mask.sum()} pixels of objects, {table.sum()} of the table", flush=True)
    np.savez_compressed(objects.folder / "light.npz", **{k: np.asarray(x, np.float32) if np.asarray(x).dtype == float else x for k, x in out.items()})


def study(name, args):
    room, rows = real_room(name, args.threads, args.work), []
    sheet = json.loads((room.ply.parents[2] / "paper.json").read_text())
    flat, folded = ({k: np.array(v) for k, v in sheet[q].items()} for q in ("flat", "folded"))
    casual = len(json.loads((room.photos / "casual.json").read_text())["frames"])  # round 1 comes first
    near = [k for k in room.showing(flat["center"] + (0, 0.12, 0)) if k < casual]
    objects = real_objects(room) if (room.ply.parents[2] / "objects" / "placed.json").is_file() else None
    parts = HALVES + ["halves"] + OBJECTS * bool(objects)
    halves = [half_sheet(f, FOLDED[0], FOLDED[1] / 2) for f in folded["facing"]]
    real, everything = folded["color"][:, 1] / ALBEDO, [room.light(folded["center"] + p, n, folded["center"] + (0, GAP, 0))[0][1] for p, n in halves]
    together = lambda four, three: np.concatenate([four, np.mean(four, 0, keepdims=True), *[three] * bool(objects)])
    k = None
    if objects:
        place = capture(room.work / "all", room.box, max(room.box[1] - room.box[0]), **into(room.frame, *objects.placed))
        k, _, photo = objects.add_up(place, spp=256, threads=args.threads, clear=float(room.frame.move(flat["center"] + (0, GAP, 0))[1]))
        k, photo = k[:, 1], photo[:, 1]
    truth = together(real, photo if objects else None)
    everything = together(np.array(everything), k) / truth
    print(f"{name}: {len(near)} photos of round 1 show the sheet; the light of all photos, relative to the photographed: " + ", ".join(f"{p} {v:.2f}" for p, v in zip(parts, everything)), flush=True)
    for count, s in [(n, s) for n in args.photos for s in range(args.sets)]:
        rng = np.random.default_rng(0) if s == 0 else rng
        chosen = sorted(rng.choice(near, count, replace=False))
        cameras = [room.cameras[k] for k in chosen]
        for kind in ("hdr", "clip"):
            work = room.work / "own"
            work.mkdir(exist_ok=True)
            views = room.look(chosen, 2, kind == "clip")
            shown = [v["rgb"].copy() for v in views]
            g, _, frame = assemble(views, cameras, [c[3] for c in room.cameras], work, kind == "clip", 1 / room.metre, args.threads, ROUGH)
            st = simulate(g, views, frame.move(flat["center"]) + (0, 0.3, 0), work, frame.move(flat["center"]), flat["color"], ALBEDO, threads=args.threads, exact=True)
            T, a, hull = st["tiles"], st["a"], st["hull"]
            facing = folded["facing"] @ frame.axes.T * (1, 0, 1)
            at = frame.move(folded["center"])
            clear = at[1] + PROBES * g["rough"]
            roof = with_paper(T, folded["color"], at, facing / np.linalg.norm(facing, axis=1, keepdims=True), FOLDED).only(slice(-4, None))
            (work / "roof").mkdir(exist_ok=True)
            b, _ = run_transport(work / "state.xml", work / "roof", hull, CELL, roof, cluster=st["clusters"], share=st["shares"], unseen=st["unseen"], refine=st["refine"],
                                 rays=FINER * RAYS, light_samples=FINER * 64, threads=args.threads, clear=clear)
            k, r = None, None
            if objects:
                c = capture(work, hull, CELL, st["clusters"], st["shares"], st["unseen"], st["refine"], **into(frame, *objects.placed))
                k, r, _ = objects.add_up(c, spp=128, threads=args.threads, clear=clear)
            K, G = together(b.known[:, 1], k[:, 1] if objects else None), together(b.response, r[:, 1] if objects else None)
            limit = np.where((st["limit"] > 0) | (G.sum(0) > 1e-9), LIMIT, 0.0)
            tol = tile_accuracy(T, a, hull, g, limit)
            for paper in (0, 1):
                m = consistent_light(T, a, 1, limit, tol, use=None if paper else ~T.known)
                x = m.estimate(variation(a, hull, g, 1))
                for h, part in enumerate(parts):
                    lo, hi = ((K[h] + v) * (1 + sign * tol.mean) / truth[h] for v, sign in zip(m.extremes(G[h]), (-1, 1)))
                    q = {"room": name, "photos": count, "set": s, "kind": kind, "paper": paper, "part": part, "known": K[h] / truth[h], "estimate": float(np.clip((K[h] + G[h] @ x) / truth[h], lo, hi)),
                         "lo": lo, "hi": hi, "all": everything[h], "accuracy": tol.mean, "tiles": len(T.segment)}
                    rows.append({**q, "holds": int(lo <= 1 <= hi)})
                print(f"{count} photos, set {s} {kind:4s} {'paper' if paper else '     '} own error {tol.mean:.3f}: "
                      + " | ".join(f"{q['part']} {q['known']:.2f} -> {q['estimate']:.2f} [{q['lo']:.2f}, {q['hi']:.2f}]{'' if q['holds'] else ' MISSES'}" for q in rows[-len(parts):]), flush=True)
            if objects and args.show and (count, s, kind) == (args.photos[0], 0, "clip"):
                k, r = k.sum(0), r.sum(0)
                lights, accuracy = solve(T, a, g, hull, k, r)
                pictures(objects, room, c, lights, [k[1], *(k[1] + (r[1] * x[1]).sum() for x in lights)], accuracy, clear, args)
                np.savez_compressed(objects.folder / "light_photos.npz", photos=np.stack(shown).astype(np.float32))
    out = common.RESULTS_DIR / "own_light"
    out.mkdir(parents=True, exist_ok=True)
    write(out / f"{name}.csv", FIELDS, rows)
    (out / f"{name}.json").write_text(json.dumps({**room.info, "photos_of_the_table": casual, "photos_of_objects": len(objects.views) if objects else 0}, indent=2) + "\n")
    for count, kind, paper in [(n, kind, paper) for n in args.photos for kind in ("hdr", "clip") for paper in (0, 1)]:
        q = [r for r in rows if (r["photos"], r["kind"], r["paper"]) == (count, kind, paper)]
        off = lambda k, which: 100 * np.mean([abs(r[k] - 1) for r in q if r["part"] in which])
        width = lambda which: np.exp(np.mean([np.log(r["hi"] / r["lo"]) for r in q if r["part"] in which]))
        print(f"{count} photos, {kind:4s} {'with the sheet   ' if paper else 'without the sheet'}: " + "; ".join(
            f"{what} off by {off('known', which):.0f}% as captured, {off('estimate', which):.0f}% as estimated, range {width(which):.1f}" for what, which in
            [("a half", HALVES), ("their mean", ["halves"])] + [(o, [o]) for o in OBJECTS if objects]) + f"; holds {sum(r['holds'] for r in q)} of {len(q)}", flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("room")
    ap.add_argument("--photos", type=int, nargs="+", default=[4])
    ap.add_argument("--sets", type=int, default=10)
    ap.add_argument("--show", type=int, nargs="*", default=[], help="photos of the objects to make pictures of")
    ap.add_argument("--spp", type=int, default=512, help="samples per pixel of the pictures")
    ap.add_argument("--lift", type=float, default=0.002, help="how far above the table the shadows are caught")
    ap.add_argument("--threads", type=int, default=4)
    ap.add_argument("--work", default="planning_own")
    args = ap.parse_args()
    study(args.room, args)


if __name__ == "__main__":
    main()
