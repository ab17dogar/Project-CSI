#!/usr/bin/env python3
"""How well does learned light estimation light the objects? A baseline for light_aware.py.

    python3 benchmarks/learned_light.py photos       # the input, in captures/learned: four ordinary photos of the table in each of six rooms
    # chrome_balls.py: DiffusionLight-Turbo paints a chrome ball into every photo, balls/<room>_<photo>_ev{0,-25,-50}.png; those of DiffusionLight would go to balls_original/
    python3 benchmarks/learned_light.py evaluate     # the objects lit by these balls, against the truth

DiffusionLight (Phongthawee et al. 2024, Chinchuthakun et al. 2025) paints a
chrome ball into the middle of a photo, at three exposures, and what the ball
mirrors is an environment map with full dynamic range. The photos are the four
of the table that light_aware.py starts from (set 0, clipped), path traced
again with 1024 x 768 pixels, with a black border to make them square.

The balls are 8-bit images with a gamma of 2.4, cut to the ball. For
comparison, the same is done with a real mirror ball: placed where the objects
will stand, photographed from the same four places with full dynamic range.

Results: benchmarks/results/light_learned/
"""
import argparse
import csv
import subprocess
from pathlib import Path

import numpy as np
from PIL import Image

import common
from capture_planning import room as photo_room
from capture_rooms import OBJECT_CENTER, OBJECTS, OUT, read_pfm, scene_xml, sphere, write_room

ROOMS = ["room_lamps", "room_panels", "room_window", "room_uplight", "room_partition", "room_glow"]
DATA, PHOTOS = common.RESULTS_DIR / "light_learned", OUT / "learned"
LEARNED = {"DiffusionLight-Turbo": "balls", "DiffusionLight": "balls_original"}
FOV, SIZE = 75.0, (1024, 768)
GAMMA, STOPS = 2.4, (0.0, -2.5, -5.0)  # of the balls
RADIUS = 0.1                           # of the real mirror ball


def table_photos(name):
    """Poses of the four photos, and the radiance at which they clip."""
    from light_aware import subject_sets
    if not (OUT / name / "capture.json").is_file():
        write_room(name)
    r = photo_room(name, common.find_renderer(None), 0.1)
    r.n_subject = r.n_orbit
    return [r.poses[i] for i in subject_sets(r, 4, 1)[0]], r.white


def picture(scene, pose, width, fov, spp, stem, seed=1):
    fmt = lambda v: ",".join(repr(float(c)) for c in v)
    subprocess.run([str(x) for x in (common.find_renderer(None), "--scene", scene, "--samples", spp, "--width", width, "--look-from", fmt(pose[0]), "--look-at", fmt(pose[1]),
                                     "--fov", fov, "--seed", seed, "--no-denoise", "--quiet", "--no-flip", "--out", f"{stem}.png", "--pfm", f"{stem}.pfm")], check=True, capture_output=True)
    return read_pfm(f"{stem}.pfm")


def photos(names, spp):
    PHOTOS.mkdir(parents=True, exist_ok=True)
    (DATA / "photos").mkdir(parents=True, exist_ok=True)
    for name in names:
        poses, white = table_photos(name)
        for k, pose in enumerate(poses):
            out = PHOTOS / f"{name}_{k}.jpg"
            if out.is_file():
                continue
            x = np.clip(picture(OUT / name / "room.xml", pose, SIZE[0], FOV, spp * (4 if name == "room_uplight" else 1), OUT / name / "planning" / "learned", 9_000_000 + k) / white, 0, 1)
            x = np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)
            square = np.zeros((SIZE[0], SIZE[0], 3))
            top = (SIZE[0] - SIZE[1]) // 2
            square[top:top + SIZE[1]] = x
            image = Image.fromarray((255 * square + 0.5).astype(np.uint8))
            image.resize((384, 384), Image.LANCZOS).save(DATA / "photos" / out.name, quality=90)  # to look at
            image.save(out, quality=95)
            print("wrote", out, flush=True)


def merge(balls):
    """One ball with full dynamic range from three exposures, by their luminance, as DiffusionLight does: what is nearly
    white in one exposure comes from the next darker one, with the colors of the first."""
    lum = np.array([0.212671, 0.715160, 0.072169])
    linear = [b ** GAMMA / 2.0 ** s for b, s in zip(balls, STOPS)]
    out = linear[0] @ lum
    for i in range(1, len(balls)):
        white = 1 / 2.0 ** STOPS[i - 1]
        share = np.clip((linear[i - 1] @ lum - 0.9 * white) / (0.1 * white), 0, 1)
        darker = linear[i] @ lum
        share = np.where(out > darker, 0, share)
        out = (1 - share) * out + share * darker
    return linear[0] * (out / np.maximum(linear[0] @ lum, 1e-6))[..., None]


def environment(ball, pose, height=128):
    """The ball's reflection as an environment map in the room's axes. The camera is far away and looks at its center."""
    from scipy.ndimage import map_coordinates
    e, a = (np.asarray(v, float) for v in pose)
    back = (e - a) / np.linalg.norm(e - a)
    right = np.cross((0, 1, 0), back)
    right /= np.linalg.norm(right)
    up = np.cross(back, right)
    v, u = np.meshgrid((np.arange(height) + 0.5) / height * np.pi, (np.arange(2 * height) + 0.5) / height * np.pi - np.pi, indexing="ij")
    d = np.stack([np.sin(v) * np.cos(u), np.cos(v), np.sin(v) * np.sin(u)], -1)
    n = np.stack([d @ right, d @ up, d @ back + 1], -1)     # halfway between the direction and the camera
    n /= np.maximum(np.linalg.norm(n, axis=-1, keepdims=True), 1e-9)
    S = ball.shape[0]
    y, x = (1 - n[..., 1]) / 2 * S - 0.5, (n[..., 0] + 1) / 2 * S - 0.5
    return np.stack([map_coordinates(ball[..., c], [y, x], order=1, mode="nearest") for c in range(3)], -1)


def write_hdr(path, image):
    """Radiance RGBE, not compressed."""
    m = image.max(-1)
    e = np.frexp(np.maximum(m, 1e-30))[1]
    data = np.concatenate([np.clip(image * np.ldexp(256.0, -e)[..., None], 0, 255), np.clip(e + 128, 0, 255)[..., None]], -1).astype(np.uint8)
    data[m < 1e-30] = 0
    path.write_bytes(b"#?RADIANCE\nFORMAT=32-bit_rle_rgbe\n\n-Y %d +X %d\n" % image.shape[:2] + data.tobytes())


def mirror_ball(name, pose, stem, spp):
    """A mirror ball in the room at the place of the objects, photographed from the same side, cut to the ball."""
    text = (OUT / name / "room.xml").read_text()
    text = text.replace("</Materials>", '<PBR name="mirror"><Color r="1" g="1" b="1"/><Metallic value="1"/><Roughness value="0"/></PBR>\n</Materials>')
    xml = OUT / name / "mirror_ball.xml"
    xml.write_text(text.replace("</Objects>", sphere(OBJECT_CENTER, RADIUS, "mirror") + "\n</Objects>"))
    c = np.array(OBJECT_CENTER, float)
    eye = c + (np.asarray(pose[0], float) - c)
    fov = 2 * np.degrees(np.arctan(RADIUS / np.sqrt(np.sum((eye - c) ** 2) - RADIUS ** 2)))
    x = picture(xml, (eye, c), 256 * 4 // 3, fov, spp, stem)
    side = (x.shape[1] - x.shape[0]) // 2
    return x[:, side:side + x.shape[0]], (eye, c)


def evaluate(names, spp):
    import light_aware as la
    rows = []
    for name in names:
        s = la.study(name, 4, "_learned")
        poses, white = table_photos(name)
        for k, pose in enumerate(poses):
            stem = s.dir / f"photo{k}"
            maps = {"mirror ball": environment(*mirror_ball(name, pose, stem, spp))}
            for method, folder in LEARNED.items():
                files = [DATA / folder / f"{name}_{k}_ev{round(10 * x)}.png" for x in STOPS]
                if all(f.is_file() for f in files):
                    maps[method] = white * environment(merge([np.asarray(Image.open(f).convert("RGB")) / 255.0 for f in files]), pose)
            for label, env in maps.items():
                write_hdr(s.dir / "learned.hdr", env)
                xml = s.dir / "learned.xml"
                xml.write_text(scene_xml(s.materials, OBJECTS).replace("</ItemContainer>", '<Environment hdri="learned.hdr"/></ItemContainer>'))
                subprocess.run([str(x) for x in (common.find_renderer(None), "--scene", xml, "--samples", spp, "--no-denoise", "--quiet", "--no-flip", "--out", f"{stem}.png", "--pfm", f"{stem}.pfm")],
                               check=True, capture_output=True)
                image, keep = read_pfm(f"{stem}.pfm")[..., 1], s.rows >= 0
                seen = np.bincount(s.rows[keep], image[keep], len(s.owner)) / s.weight
                light, truth = s.per_object(seen), s.per_object(s.truth[:, 1])
                off = s.per_object(np.abs(seen - s.truth[:, 1])) / truth
                rows += [{"room": name, "photo": k, "method": label, "object": o, "brightness": light[i] / truth[i], "block_error": off[i]} for i, o in enumerate(s.names)]
                print(f"{name:15s} photo {k}  {label:22s} " + "  ".join(f"{o} {light[i] / truth[i]:.2f}" for i, o in enumerate(s.names)), flush=True)
    DATA.mkdir(parents=True, exist_ok=True)
    with open(DATA / "objects.csv", "w", newline="") as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    for m in dict.fromkeys(r["method"] for r in rows):
        e = [abs(r["brightness"] - 1) for r in rows if r["method"] == m]
        print(f"{m}: brightness off by {100 * np.mean(e):.0f}% on average, {100 * np.max(e):.0f}% at worst")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=("photos", "evaluate"))
    ap.add_argument("rooms", nargs="*", default=ROOMS)
    ap.add_argument("--spp", type=int, default=512)
    args = ap.parse_args()
    if args.step == "photos":
        photos(args.rooms, args.spp)
    else:
        evaluate(args.rooms, args.spp)


if __name__ == "__main__":
    main()
