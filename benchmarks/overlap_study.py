#!/usr/bin/env python3
"""One MIS weight per Gaussian, or one per ray? The Lamps capture with each lamp made of N overlapping Gaussians.

    python3 benchmarks/capture_rooms.py room_lamps
    python3 benchmarks/overlap_study.py

Fusion covers a lamp with discs side by side. Training piles Gaussians up in
the same place. Here only that differs: the lamps' discs are replaced by N
Gaussians of about a lamp's size and of its radiance, on top of each other.
Results: benchmarks/results/overlap (field_study.py).
"""
import subprocess
import sys
from pathlib import Path

import numpy as np

from capture_rooms import C0, OBJECT_MATERIALS, OBJECTS, OUT, ROOMS, scene_xml

LAMPS = [((-1.2, 1.7, -1.6), 0.09), ((1.7, 1.45, 1.3), 0.08)]  # as in capture_rooms.ROOMS
COUNTS = (10, 100, 1000)


def main():
    raw = (OUT / "room_lamps" / "hdr.ply").read_bytes()
    start = raw.index(b"end_header\n") + 11
    header = raw[:start].decode()
    count = int(header.split("element vertex ")[1].split()[0])
    g = np.frombuffer(raw[start:], "<f4").reshape(count, -1)
    # Columns: position, normal, color, opacity, scale, rotation (capture_rooms.write_ply).
    rest = g[(C0 * g[:, 6:9] + 0.5) @ (0.2126, 0.7152, 0.0722) < 10]
    rng, scenes = np.random.default_rng(3), [OUT / "room_lamps" / "hdr.xml"]
    for n in COUNTS:
        parts = [rest]
        for (center, radius), (_, radiance) in zip(LAMPS, ROOMS["room_lamps"][0]):
            opacity = rng.uniform(0.3, 0.95, (n, 1))
            parts.append(np.concatenate([
                np.array(center) + rng.normal(0, 0.15 * radius, (n, 3)), np.zeros((n, 3)), np.tile((np.array(radiance) - 0.5) / C0, (n, 1)),
                np.log(opacity / (1 - opacity)), np.log(radius * rng.uniform(0.35, 0.6, (n, 3))), rng.normal(size=(n, 4))], 1))
        out = OUT / "overlap" / f"lamps_{n}"
        out.mkdir(parents=True, exist_ok=True)
        data = np.concatenate(parts).astype("<f4")
        (out / "hdr.ply").write_bytes(header.replace(f"element vertex {count}", f"element vertex {len(data)}").encode() + data.tobytes())
        (out / "hdr.xml").write_text(scene_xml(OBJECT_MATERIALS, '<GaussianField file="hdr.ply" transfer="linear"/>' + OBJECTS))
        scenes.append(out / "hdr.xml")
    subprocess.run([sys.executable, str(Path(__file__).with_name("field_study.py")), *map(str, scenes), "--name", "overlap", "--seeds", "8", "--ref-time", "60",
                    "--white", "1", "--methods", "bsdf", "mis_power", "emitters", "comp_power", "mis_power_ray", "emitters_ray", "comp_power_ray"], check=True)


if __name__ == "__main__":
    main()
