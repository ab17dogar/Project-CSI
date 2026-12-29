#!/usr/bin/env python3
"""Does the distance matter once a light is near? The objects right beside a lamp, and right at a window.

    python3 benchmarks/near_study.py

Our mixture is weighed at every point by the cosine over the squared distance. Everywhere else in the study the
lamps are metres away from the objects, and there the cosine alone does as well. Here the capture is moved and
turned around the objects, so that one side of them is several times as far from the light as the other: a lamp
hangs a quarter of a metre above one of them, or a window begins 13 cm beside them. Objects and camera stay.

Results: benchmarks/results/mixture_weights/near/, next to those with the light far away.
"""
import argparse
import math
import subprocess
import sys
from pathlib import Path

from capture_rooms import OBJECT_MATERIALS, OBJECTS, OUT, scene_xml

# room: the point (x, z) of the room that the objects go to, and the turn in degrees that keeps the camera inside
SPOTS = {"room_lamps": ((1.2, 1.3), 180), "room_window": ((2.3, 0.0), 0)}


def scene(room):
    """The scene next to the capture, because the path of its Gaussians is relative."""
    (x, z), turn = SPOTS[room]
    a = math.radians(turn)
    at = -(x * math.cos(a) + z * math.sin(a)), 0.05 - (z * math.cos(a) - x * math.sin(a))
    out = OUT / room / "near.xml"
    out.write_text(scene_xml(OBJECT_MATERIALS, f'<GaussianField file="hdr.ply"><Position x="{at[0]:.5f}" y="0" z="{at[1]:.5f}"/><Rotation x="0" y="{turn}" z="0"/></GaussianField>' + OBJECTS))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--time", type=float, default=3.0)
    ap.add_argument("--seeds", type=int, default=10)
    ap.add_argument("--ref-time", type=float, default=90.0)
    ap.add_argument("--bin")
    ap.add_argument("--keep", action="store_true", help="only write the scenes and keep them, to look at them")
    args = ap.parse_args()
    scenes = [scene(r) for r in SPOTS]
    if args.keep:
        return print(*scenes, sep="\n")
    subprocess.run([str(x) for x in (sys.executable, Path(__file__).with_name("field_study.py"), *scenes, "--name", "mixture_weights/near", "--methods", "bsdf", "comp_power_ray", "mixture_even", "mixture_cosine", "mixture",
                                     "--time", args.time, "--seeds", args.seeds, "--ref-time", args.ref_time, *(["--bin", args.bin] if args.bin else []))], check=True)
    for s in scenes:
        s.unlink()


if __name__ == "__main__":
    main()
