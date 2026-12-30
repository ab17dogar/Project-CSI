#!/usr/bin/env python3
"""Does the gain of light sampling depend on what the objects are made of, or on their shape?

    python3 benchmarks/material_study.py captures/room_lamps/hdr.xml --time 3 --ref-time 90
    python3 benchmarks/material_study.py captures/real_lectureroom/trained/complete-hdr/real_lectureroom_complete-hdr.xml --white 1 --time 10 --ref-time 300
    python3 benchmarks/material_study.py captures/room_lamps/hdr.xml --time 3 --ref-time 90 --variants dragon --name dragon

The other studies have one object each of rough plastic, clay and rough metal.
This gives all three the same material, one after another, from matte to nearly
a mirror, and compares the methods on each with field_study.py. BSDF sampling
finds light well on smooth objects, so there is less to gain there.
The variant dragon has the Stanford dragon in place of the three objects, of
plastic. Its folds hide the lamps from parts of it, which our light samples
do not know.

Results: benchmarks/results/<name>/<scene>/
"""
import argparse
import re
import subprocess
import sys
from pathlib import Path

from capture_rooms import DRAGON, OBJECTS

METAL = '<PBR name="{}"><Color r="0.9" g="0.75" b="0.5"/><Metallic value="1"/><Roughness value="%g"/></PBR>'
MATERIALS = {"matte": '<Lambertian name="{}"><Color r="0.65" g="0.65" b="0.65"/></Lambertian>',
             "plastic_0.35": '<PBR name="{}"><Color r="0.75" g="0.75" b="0.72"/><Metallic value="0"/><Roughness value="0.35"/></PBR>',
             **{f"metal_{r:g}": METAL % r for r in (0.5, 0.25, 0.1)}}
METHODS = ["bsdf", "mis_power", "mis_power_M16", "emitters_ray", "map_ray", "mixture"]


def variant(scene, name):
    """The scene with all its objects made of one material, or with the dragon, next to it, because the path of its Gaussians is relative."""
    xml, out = scene.read_text(), scene.with_name(f"{scene.stem}_{name}.xml")
    if name == "dragon":
        assert xml.count(OBJECTS) == 1, scene
        out.write_text(xml.replace(OBJECTS, DRAGON))
        return out
    before, materials, after = re.fullmatch(r"(.*<Materials>)(.*)(</Materials>.*)", xml, re.S).groups()
    names = re.findall(r'<\w+ name="(ins_\w+)">', materials)
    assert len(names) == 3, f"{scene}: {names}"
    out.write_text(before + "\n" + "\n".join(MATERIALS[name].format(n) for n in names) + "\n" + after)
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("scene", type=Path)
    ap.add_argument("--variants", nargs="*", default=list(MATERIALS), choices=[*MATERIALS, "dragon"])
    ap.add_argument("--methods", nargs="*", default=METHODS)
    ap.add_argument("--time", type=float, default=3.0)
    ap.add_argument("--seeds", type=int, default=8)
    ap.add_argument("--ref-time", type=float, default=90.0)
    ap.add_argument("--white", type=float)
    ap.add_argument("--name", default="materials")
    ap.add_argument("--bin")
    args = ap.parse_args()
    scenes = [variant(args.scene, v) for v in args.variants]
    label = args.scene.stem if args.scene.stem.startswith("real") else args.scene.parent.name
    more = [x for k in ("white", "bin") if (v := getattr(args, k)) for x in (f"--{k}", v)]
    subprocess.run([str(x) for x in (sys.executable, Path(__file__).with_name("field_study.py"), *scenes, "--name", f"{args.name}/{label}", "--methods", *args.methods,
                                     "--time", args.time, "--seeds", args.seeds, "--ref-time", args.ref_time, *more)], check=True)
    for s in scenes:
        s.unlink()


if __name__ == "__main__":
    main()
