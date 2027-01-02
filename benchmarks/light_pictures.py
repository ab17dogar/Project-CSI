#!/usr/bin/env python3
"""What the objects see, and how they look in that light: pictures for the second paper.

    python3 benchmarks/light_pictures.py room_window room_uplight:hdr classroom     # writes captures/<room>/light_pictures/
    python3 paper2/make_figures.py                                                  # draws them

Four photos of the table, ordinary ones or with full range (:hdr), and a sheet of paper, in a synthetic room as in
light_aware.py or in a real one as in real_light.py. The three objects are lit by the light as captured, by the estimate,
by the darkest and the brightest light that the walls allow (for the mean of the objects, in green, in the color of the
estimate), and by the true light. In a real room, what all of its photos show together stands in for the truth. The
objects see each light as a panorama: that is a mirror ball of 2 cm in their place, photographed from above and unrolled.

<kind>.npz: photos, room (the background), mask, white (the radiance at which photos clip), accuracy, and for each light
its color on the pixels of the mask; <light>_seen, the panorama with the direction of the camera in its middle; and
<light>_shade, how much of its light the table keeps beside the objects, on the pixels of `table`. known_lost and
truth_lost are the parts of these two panoramas that no photo shows. How bright the objects are relative to the truth
goes to benchmarks/results/light_pictures/<room>_<kind>.json.
"""
import argparse
import json
import re
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path

import numpy as np

import common
from capture_rooms import CAMERA, OBJECT_CENTER, OBJECT_MATERIALS, OBJECTS, OUT, quad, read_pfm, scene_xml, sphere
from capture_views import BINARY, photograph
from light_aware import CELL, LIMIT, VOXEL, camera, study, subject_sets
from light_bounds import in_color, lamps, run_transport, tile_accuracy

BALL, ABOVE, SIDE = 0.02, 1.0, 240  # the mirror ball's radius and the height of its camera in metres, and its size in pixels
MIRROR = '<PBR name="mirror"><Color r="1" g="1" b="1"/><Metallic value="1"/><Roughness value="0"/></PBR>'
MEMORY = 6e8                        # bytes for the responses of the pixels that are computed at a time
LIGHTS = ("known", "estimate", "darkest", "brightest", "truth")
TABLE = 0.75                        # its height
DIM = {"room_uplight": 8}           # rooms that are lit indirectly only: more samples for what is path traced in the room itself


@dataclass
class capture:
    """A capture as light_transport takes it. turn and shift lead from the coordinates of the synthetic rooms, in which the
    objects and the camera are given, to its own."""
    folder: Path  # of state.ply and state.xml
    hull: tuple
    cell: float
    clusters: np.ndarray = None
    share: np.ndarray = None
    unseen: np.ndarray = None
    refine: int = 1
    turn: np.ndarray = field(default_factory=lambda: np.eye(3))
    shift: np.ndarray = field(default_factory=lambda: np.zeros(3))

    def rows(self, view, rows, **kw):
        """light_transport for pixels of a view, which has everything but the capture. Captured surfaces are a few centimetres
        thick: what stands on them or lies on them is visible all the same."""
        def put(m):
            v = self.turn @ [float(m[k]) for k in (2, 3, 4)] + (self.shift if m[1] in ("Position", "Look_From", "Look_at") else 0)
            return f'<{m[1]} x="{v[0]:.7f}" y="{v[1]:.7f}" z="{v[2]:.7f}"/>'
        xml = self.folder / "view.xml"
        xml.write_text(re.sub(r'<(Position|Look_From|Look_at|Up|U|V) x="([^"]+)" y="([^"]+)" z="([^"]+)"/>', put, view)
                       .replace("<Objects>", '<Objects>\n<GaussianField file="state.ply"/>'))
        work = self.folder / "view"
        work.mkdir(exist_ok=True)
        return run_transport(self.folder / "state.xml", work, self.hull, self.cell, None, xml, rows, self.clusters, self.share, self.unseen, self.refine, through=True, **kw)[1]

    def images(self, view, rows, lights, **kw):
        """Per row: the color under the known light, the same with each of the lights (channel, unknown) added, and the
        part of its view in which no photo shows anything."""
        known, lit, lost, start, batch = [], [], [], 0, 100
        while start <= rows.max():
            b = self.rows(view, np.where((rows >= start) & (rows < start + batch), rows - start, -1), **kw)
            start, batch = start + batch, max(100, int(MEMORY / (400 * b.response.shape[2])))  # 16 parts of 3 doubles for every unknown
            known.append(b.known)
            lit.append(b.known + np.einsum("rcu,kcu->krc", b.response, np.reshape(lights, (-1, *b.response.shape[1:]))))
            lost.append(b.response[:, 1, :b.patches].sum(-1))
        return [np.concatenate(known), *np.concatenate(lit, 1)], np.concatenate(lost)


def solve(T, a, g, hull, known, response):
    """The light for objects with this mean color and response (channel, unknown): the estimate, and the darkest and the brightest
    that the walls allow in green, in the color of what the estimate adds (light, channel, unknown)."""
    limit = np.where((a.response.sum(0) > 1e-9) | (response.sum(0) > 1e-9), LIMIT, 0.0)
    tol = tile_accuracy(T, a, hull, g, limit)
    X, models = in_color(T, a, hull, g, limit, tol)
    added = (response * X).sum(1)
    if added[1] < 0.01 * known[1]:
        added = known
    return np.stack([X, *(np.outer(added / added[1], x) for x in models[1].extremes(response[1])[2:])]), tol.mean


def render(view, stem, spp, threads):
    """A picture of a whole scene, and how far away its geometry is."""
    Path(f"{stem}.xml").write_text(view)
    subprocess.run([str(x) for x in (common.find_renderer(None), "--scene", f"{stem}.xml", "--samples", spp, "--quiet", "--no-denoise", "--no-flip", "--threads", threads,
                                     "--out", f"{stem}.png", "--pfm", f"{stem}.pfm", "--geometry-out", stem)], check=True, capture_output=True)
    return read_pfm(f"{stem}.pfm"), read_pfm(f"{stem}_depth.pfm")[..., 0]


def gray_sheet(lift):
    """Material and geometry of a sheet on the table, `lift` above it, which catches the shadows of the objects."""
    return '\n<Lambertian name="sheet"><Color r="0.4" g="0.4" b="0.4"/></Lambertian>', quad((-0.7, TABLE + lift, -0.45), (0, 0, 0.9), (1.4, 0, 0), "sheet")


def table_view(width, lift, objects):
    """The gray sheet, with the objects or without."""
    material, sheet = gray_sheet(lift)
    return scene_xml(OBJECT_MATERIALS + material, sheet + f"\n{OBJECTS}" * objects, width=width)


def ball_view():
    """The mirror ball from above, the top of the picture toward -z, and its pixels."""
    c, W = np.array(OBJECT_CENTER, float), SIDE * 4 // 3
    fmt = lambda v: 'x="{}" y="{}" z="{}"'.format(*v)
    camera = f'<Camera><Look_From {fmt(c + (0, ABOVE, 0))}/><Look_at {fmt(c)}/><Up x="0" y="0" z="-1"/><FOV angle="{2 * np.degrees(np.arcsin(BALL / ABOVE))}"/></Camera>'
    y, x = np.mgrid[:SIDE, :W] + 0.5
    disc = np.hypot(x - W / 2, y - SIDE / 2) < 0.99 * SIDE / 2
    return re.sub(r"<Camera>.*?</Camera>", camera, scene_xml(MIRROR, sphere(OBJECT_CENTER, BALL, "mirror"), width=W)), disc


def unroll(values, disc, height=160):
    """What the ball mirrors as a panorama: up on top, and in the middle the direction in which the camera looks."""
    from scipy.ndimage import distance_transform_edt, map_coordinates
    image = np.zeros((*disc.shape, np.shape(values)[1] if np.ndim(values) > 1 else 1))
    image[disc] = np.reshape(values, (disc.sum(), -1))
    image = image[tuple(distance_transform_edt(~disc, return_distances=False, return_indices=True))]  # continued beyond the rim
    elevation, azimuth = (0.5 - (np.arange(height) + 0.5) / height) * np.pi, ((np.arange(2 * height) + 0.5) / height - 1) * np.pi
    ahead = (np.array(CAMERA[1], float) - CAMERA[0]) * (1, 0, 1)
    ahead /= np.linalg.norm(ahead)
    right, up = np.cross(ahead, (0, 1, 0)), np.array((0.0, 1.0, 0.0))
    d = np.cos(elevation)[:, None, None] * (np.cos(azimuth)[:, None] * ahead + np.sin(azimuth)[:, None] * right) + np.sin(elevation)[:, None, None] * up
    n = d + up  # halfway between the direction and the camera
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)
    at = [n[..., 2] * SIDE / 2 + (disc.shape[0] - 1) / 2, n[..., 0] * SIDE / 2 + (disc.shape[1] - 1) / 2]
    return np.stack([map_coordinates(image[..., k], at, order=1, mode="nearest") for k in range(image.shape[-1])], -1).squeeze()


def into(frame, at, scale, R):
    """turn and shift of a capture, from the scene of the first paper, which places the photos' poses so (placement), to the room's frame."""
    turn = frame.unit / scale * frame.axes @ R.T
    assert np.abs(turn @ turn.T - np.eye(3)).max() < 1e-3, "the objects would change their size"
    return dict(turn=turn, shift=-turn @ at - frame.unit * np.asarray(frame.corner))


def synthetic(name, clip, args):
    s = study(name, args.threads, "_pictures")
    photos = subject_sets(s, 4, 1)[0]
    st = s.simulate(s.capture(photos, clip), photos, spp=4)
    c = capture(s.dir, st["hull"], CELL, *lamps(st["g"], 3.5 * VOXEL), st["unseen"], st["refine"])
    room = (OUT / name / "room.xml").read_text()

    def truth(view, rows, spp):
        part = lambda tag: re.search(f"<{tag}>.*?</{tag}>", view, re.S)[0]
        text = re.sub(r"<(Config|Camera)>.*?</\1>", lambda m: part(m[1]), room, flags=re.S)
        for tag in ("Materials", "Objects"):
            text = text.replace(f"</{tag}>", part(tag)[len(tag) + 2:])
        (s.dir / "truth.xml").write_text(text)
        rows.astype("<i4").tofile(s.dir / "truth_rows.i32")
        subprocess.run([str(x) for x in (BINARY, "--reference", OUT / name / "room.xml", "--scene", s.dir / "truth.xml", "--rows", s.dir / "truth_rows.i32", "--spp", spp * DIM.get(name, 1),
                                         "--threads", args.threads, "--out", s.dir / "truth")], check=True)
        return np.fromfile(s.dir / "truth_reference.f32", "<f4").reshape(-1, 3).astype(float), None
    background, depth = render(re.sub(r'<Width value="\d+"/>', f'<Width value="{args.width}"/>', room), s.dir / "room", args.spp * DIM.get(name, 1), args.threads)
    _, e, r, u, f, tx, ty = camera(CAMERA[:2], CAMERA[2])
    H, W = depth.shape
    height = e[1] + depth * (f[1] + (2 * (np.arange(W) + 0.5) / W - 1) * tx * r[1] + (1 - 2 * (np.arange(H)[:, None] + 0.5) / H) * ty * u[1])
    shown = [np.minimum(s.views[i]["rgb"], s.white) if clip else s.views[i]["rgb"] for i in photos]
    return c, st["tiles"], st["a"], st["g"], truth, background, height, 0.001, shown, s.white


def real(name, clip, args):
    from light_report import ROUGH, assemble, simulate
    from overlap_study import placement
    from real_light import ALBEDO, SIZE, real_room
    from real_rooms import field_xml
    room, folder = real_room(name, args.threads, "pictures"), OUT / f"real_{name}" / "trained" / "complete-hdr"
    at, scale, R = placement(folder / f"real_{name}_complete-hdr.xml")
    p, work = room.places["table"], room.work / ("clipped" if clip else "hdr")
    work.mkdir(exist_ok=True)
    chosen = sorted(np.random.default_rng(0).choice(room.showing(room.middle("table")), 4, replace=False))  # the first set of real_light.py
    cameras, views = [room.cameras[k] for k in chosen], room.look(chosen, 2, clip)
    shown = [v["rgb"].copy() for v in views]
    g, _, frame = assemble(views, cameras, [c[3] for c in cameras], work, clip, 1 / room.metre, args.threads, ROUGH)
    st = simulate(g, views, frame.move(p) + (0, 0.5 * SIZE + 0.02, 0), work, frame.move(p), room.paper("table"), ALBEDO, SIZE, threads=args.threads)
    c = capture(work, st["hull"], CELL, st["clusters"], st["shares"], st["unseen"], st["refine"], **into(frame, at, scale, R))
    all_photos = capture(room.work / "all", room.box, max(room.box[1] - room.box[0]), **into(room.frame, at, scale, R))

    def truth(view, rows, spp):
        (known,), lost = all_photos.images(view, rows, np.zeros(0), spp=spp, threads=args.threads)
        return known, lost
    background = render(scene_xml("", field_xml(name, "complete-hdr", folder), width=args.width), work / "room", 16, args.threads)[0]
    _, e, *axes, tx, ty = camera(CAMERA[:2], CAMERA[2])
    eye = "", (e - at) @ R / scale, *(v @ R for v in axes), tx, ty  # the same camera among the poses of the photos
    height = (at + scale * photograph(work, room.ply, "linear", [eye], args.threads, background.shape[1::-1])[0]["p"] @ R.T)[..., 1]
    return c, st["tiles"], st["a"], g, truth, background, height, args.lift, shown, 1.0


def pictures(name, clip, args):
    start, kind, is_real = time.time(), "clipped" if clip else "hdr", not name.startswith("room_")
    c, T, a, g, truth, background, height, lift, shown, white = (real if is_real else synthetic)(name, clip, args)
    d = OUT / (f"real_{name}" if is_real else name) / "light_pictures"
    d.mkdir(exist_ok=True)
    said = lambda what: print(f"{name} {kind}: {what} after {time.time() - start:.0f} s", flush=True)
    said("capture and tiles")
    number = lambda mask: np.where(mask, np.cumsum(mask).reshape(mask.shape) - 1, -1).astype(np.int32)
    depth = lambda view: render(view, d / "bare", 1, args.threads)[1]
    b = c.rows(scene_xml(OBJECT_MATERIALS, OBJECTS), np.where(depth(scene_xml(OBJECT_MATERIALS, OBJECTS)) > 0, 0, -1), spp=128, threads=args.threads)
    X, accuracy = solve(T, a, g, c.hull, b.known[0], b.response[0])
    said(f"light, which explains the walls to {100 * accuracy:.0f}%,")

    def under_all_lights(view, mask, spp, more=1):
        """The colors of the pixels under each of the LIGHTS, and which part of their view no photo shows, few or all of them."""
        lit, lost = c.images(view, number(mask), X, spp=spp, threads=args.threads)
        true, true_lost = truth(view, number(mask), spp * more)
        return dict(zip(LIGHTS, [*lit, true])), lost, np.zeros(len(lost)) if true_lost is None else true_lost
    objects = scene_xml(OBJECT_MATERIALS, OBJECTS, width=args.width)
    mask = depth(objects) > 0
    out = under_all_lights(objects, mask, args.spp)[0]
    mean = {k: v.mean(0) for k, v in out.items()}  # moved into the range, as in light_aware.py
    out["estimate"] *= np.clip(mean["estimate"], mean["darkest"] * (1 - accuracy), mean["brightest"] * (1 + accuracy)) / mean["estimate"]
    said("objects")
    view, disc = ball_view()
    seen, lost, true_lost = under_all_lights(view, disc, args.spp // 8, 8)
    out.update({f"{k}_seen": unroll(v, disc) for k, v in seen.items()}, known_lost=unroll(lost, disc), truth_lost=unroll(true_lost, disc))
    said("panoramas")
    empty, full = depth(table_view(args.width, lift, False)), depth(table_view(args.width, lift, True))
    table = (empty > 0) & (np.abs(full - empty) < 1e-4) & (np.abs(height - TABLE) < 0.05)
    before, after = (under_all_lights(table_view(args.width, lift, on), table, args.spp // 2)[0] for on in (False, True))
    out.update({f"{k}_shade": np.where(before[k] > 0, after[k] / np.maximum(before[k], 1e-9), 1) for k in LIGHTS})
    out = {k: v.astype(np.float32) for k, v in out.items()}
    np.savez_compressed(d / f"{kind}.npz", mask=mask, table=table, room=background.astype(np.float32), photos=np.stack(shown).astype(np.float32), white=white, accuracy=accuracy, light=X.astype(np.float32), **out)
    said(f"{d / kind}.npz written")
    brightness = {k: round(float(out[k][:, 1].mean() / out["truth"][:, 1].mean()), 4) for k in LIGHTS[:4]}
    results = common.RESULTS_DIR / "light_pictures"
    results.mkdir(exist_ok=True)
    (results / f"{d.parent.name}_{kind}.json").write_text(json.dumps({**brightness, "accuracy": round(float(accuracy), 4), "spp": args.spp}, indent=2) + "\n")
    print("relative to the truth: " + ", ".join(f"{k} {v:.2f}" for k, v in brightness.items()), flush=True)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("cases", nargs="+", help="a room, with :hdr for photos with full range")
    ap.add_argument("--width", type=int, default=480)
    ap.add_argument("--spp", type=int, default=512)
    ap.add_argument("--lift", type=float, default=0.03, help="how far above the table the shadows are caught in a real room, whose captured surfaces are a few centimetres thick")
    ap.add_argument("--threads", type=int, default=4)
    args = ap.parse_args()
    for case in args.cases:
        name, _, kind = case.partition(":")
        pictures(name, kind != "hdr", args)


if __name__ == "__main__":
    main()
