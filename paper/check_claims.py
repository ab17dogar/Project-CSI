"""Every comparison in the paper's text, checked against benchmarks/results: python3 paper/check_claims.py

Intervals are 95% bootstrap intervals over paired seeds.
"""
import sys
from collections import defaultdict
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_figures as m  # noqa: E402

ROOMS = ["room_lamps", "room_panels", "room_window", "room_uplight", "room_glow"]
HDR, LDR = [f"{r}/hdr" for r in ROOMS], [f"{r}/ldr" for r in ROOMS[:4]]
bad = []


def claim(text, ok, detail=""):
    print(("OK    " if ok else "WRONG ") + text, detail)
    if not ok:
        bad.append(text)


def runs(*names):
    """(scene, method): {seed: error}; later runs replace earlier ones, as in the tables."""
    out = {}
    for name in names:
        fresh = defaultdict(dict)
        for r in m.table(name, "runs.csv"):
            fresh[r["scene"], r["method"]][int(r["seed"])] = float(r["relmse"])
        out.update(fresh)
    return out


def near(value, printed, digits=2):
    return abs(value - printed) <= 0.5001 * 10 ** -digits


rows, seeds = m.sampling_rows(), runs("rooms_sampling", "rooms_sampling_uplight")
cmp = lambda scene, a, b: m.compare(seeds, (scene,), a, b)
show = lambda x: "{:.2f} [{:.2f}, {:.2f}]".format(*x)
name = lambda s: s[5:]
gmean = lambda v: float(np.exp(np.mean(np.log(v))))

print("--- abstract, conclusion, Sec. 5.1")
vs = {s: cmp(s, "comp_power", "mis_power") for s in HDR + LDR}
r = [v[0] for v in vs.values()]
claim("compensated beats standard MIS (power) in all nine, 0.44-0.86, intervals below 1",
      all(v[2] < 1 for v in vs.values()) and near(min(r), 0.44) and near(max(r), 0.86), {name(s): show(v) for s, v in vs.items()})
b = {s: cmp(s, "comp_power", "bsdf") for s in HDR + LDR}
claim("compensated never loses to BSDF sampling", all(v[0] <= 1 for v in b.values()), {name(s): show(v) for s, v in b.items()})
light = [k for k in m.METHODS if k != "bsdf"]
loses = {k: [name(s) for s in HDR + LDR if float(rows[s, k]["ratio"]) > 1] for k in light}
claim("it is the only light-sampling method of the table that never loses", [k for k in light if not loses[k]] == ["comp_power"], loses)
claim("power loses in Glow and clipped Lamps, and only there", loses["mis_power"] == ["glow/hdr", "lamps/ldr"])
t = {s: float(rows[s, "mis_tree"]["ratio"]) for s in HDR + LDR}
claim("tree without compensation: 1.75 in Glow, 1.89 and 1.44 in two clipped rooms, at most 1.9",
      near(t["room_glow/hdr"], 1.75) and near(t["room_lamps/ldr"], 1.89) and near(t["room_window/ldr"], 1.44) and near(max(t.values()), 1.9, 1))
claim("compensated: error 44 times lower in Lamps, 11 times in Panels (HDR)",
      round(1 / b["room_lamps/hdr"][0]) == 44 and round(1 / b["room_panels/hdr"][0]) == 11,
      [round(1 / b[f"room_{x}/hdr"][0], 1) for x in ("lamps", "panels")])
e = {s: cmp(s, "comp_power", "emitters") for s in HDR + LDR}
claim("Uplighter: half the error of thresholded emitters, 0.49 and 0.44", near(e["room_uplight/hdr"][0], 0.49) and near(e["room_uplight/ldr"][0], 0.44))
three = [e[f"room_{x}/hdr"] for x in ("lamps", "panels", "window")]
claim("Lamps, Panels, Window in HDR: as good as thresholded emitters, 1.03-1.10, intervals containing 1",
      near(min(v[0] for v in three), 1.03) and near(max(v[0] for v in three), 1.10) and all(v[1] <= 1 <= v[2] for v in three), [show(v) for v in three])
claim("clipped: Panels 1.31 in favour of emitters, Lamps 0.77 and Window 0.90 in ours",
      near(e["room_panels/ldr"][0], 1.31) and near(e["room_lamps/ldr"][0], 0.77) and near(e["room_window/ldr"][0], 0.90),
      [show(e[f"room_{x}/ldr"]) for x in ("panels", "lamps", "window")])
per = {s: float(rows[s, "mis_tree"]["per_sample"]) / float(rows[s, "mis_power"]["per_sample"]) for s in HDR + LDR}
claim("tree has lower error per sample than power selection in every case", all(v < 1 for v in per.values()), {name(s): round(v, 2) for s, v in per.items()})
spp = [float(rows[s, "mis_tree"]["spp"]) / float(rows[s, "mis_power"]["spp"]) for s in HDR + LDR]
claim("tree nearly halves the number of samples", 0.5 <= gmean(spp) < 0.65, f"{min(spp):.2f}-{max(spp):.2f}, mean {gmean(spp):.2f}")
cost = [gmean([float(rows[s, k]["ratio"]) for s in HDR + LDR]) for k in ("mis_tree_cost", "mis_tree")]
claim("cost-based splits did not help: 0.62 against 0.60", near(cost[0], 0.62) and near(cost[1], 0.60), np.round(cost, 3))
tt = {s: cmp(s, "comp_tree", "mis_tree") for s in HDR + LDR}
claim("compensation improves the tree by 0.31-0.60", near(min(v[0] for v in tt.values()), 0.31) and near(max(v[0] for v in tt.values()), 0.60) and all(v[2] < 1 for v in tt.values()))
tp = {s: cmp(s, "comp_tree", "comp_power") for s in HDR + LDR}
claim("tree on top of compensation: Lamps 0.73, Panels 0.87 (HDR); costs in three of four clipped captures, up to 1.29",
      near(tp["room_lamps/hdr"][0], 0.73) and near(tp["room_panels/hdr"][0], 0.87) and sum(tp[s][1] > 1 for s in LDR) == 3 and near(max(v[0] for v in tp.values()), 1.29),
      {name(s): show(v) for s, v in tp.items()})
c = [gmean([b[f"{r}/{k}"][0] for r in ROOMS[:4]]) for k in ("hdr", "ldr")]
claim("clipping: geometric mean over four rooms rises from 0.10 to 0.51", near(c[0], 0.10) and near(c[1], 0.51), np.round(c, 3))

print("--- kappa and cheaper evaluation")
k = {(r["scene"].split("/")[0], r["method"]): float(r["ratio"]) for run in ("kappa", "kappa_uplight") for r in m.table(run)}
change = {room[5:]: [round(k[room, f"kappa_{n}"] / k[room, "comp_tree"], 2) for n in (2, 4, 8)] for room in dict.fromkeys(x[0] for x in k)}
flat = [v for x in change.values() for v in x]
claim("kappa 1 to 8 changes the error by about a third at most, mostly downward", min(flat) >= 0.62 and max(flat) <= 1.38 and sum(v < 1 for v in flat) > len(flat) / 2, change)
s4 = [f"{r}/hdr" for r in ("room_lamps", "room_panels", "room_window", "room_glow")]
short = {x: {name(s): round(float(rows[s, f"comp_tree_{x}"]["relmse"]) / float(rows[s, "comp_tree"]["relmse"]), 3) for s in s4} for x in ("single", "hybrid", "sto")}
claim("no shortcut has lower error than exact evaluation, and all render more samples", all(v > 1 for x in short.values() for v in x.values())
      and all(float(rows[s, f"comp_tree_{x}"]["spp"]) > float(rows[s, "comp_tree"]["spp"]) for s in s4 for x in short), short)
claim("Glow: single and hybrid within 5%", all(short[x]["glow/hdr"] < 1.05 for x in ("single", "hybrid")))
claim("stochastic transparency suffers most", all(short["sto"][name(s)] > max(short["single"][name(s)], short["hybrid"][name(s)]) for s in s4))

print("--- insertion")
ins = {(r["capture"], r["input"], r["lighting"]): {k: float(v) for k, v in r.items() if k not in ("capture", "input", "lighting")}
       for run in ("insertion", "insertion_uplight") for r in m.table(run)}
obj = lambda room, kind, model: ins[room, kind, model]["object_relmse"]
others = {x[2] for x in ins} - {"field"}
claim("the field has the lowest object error in every HDR room", all(obj(r, "hdr", "field") < min(obj(r, "hdr", x) for x in others) for r in ROOMS))
env = [obj(r, "hdr", "envmap") / obj(r, "hdr", "field") for r in ROOMS]
claim("environment map: 9 and 10 times the error in Lamps and Panels, about 2.5 in Window and Uplighter, 1.2 in Glow",
      round(env[0]) == 9 and round(env[1]) == 10 and all(2.2 < v < 2.8 for v in env[2:4]) and near(env[4], 1.2, 1), np.round(env, 2))
bright = [ins[r, "hdr", "bright"]["object_bias"] for r in ROOMS]
claim("bright Gaussians only: objects at least 45% too dark", max(bright) <= -0.445, np.round(bright, 3))
bias = [ins[r, "hdr", "field"]["object_bias"] for r in ROOMS]
claim("field: brightness bias of up to +10%", max(bias) <= 0.105, np.round(bias, 3))
dark = [ins[r, "ldr", x]["object_bias"] for r in ROOMS[:3] for x in ("field", "envmap")]
claim("clipped Lamps, Panels, Window: objects 24-39% too dark with field and environment map", near(-max(dark), 0.24) and near(-min(dark), 0.39), np.round(dark, 3))
claim("clipped: field and environment map have practically the same error", all(abs(obj(r, "ldr", "field") / obj(r, "ldr", "envmap") - 1) < 0.1 for r in ROOMS[:3]))
claim("clipping costs more than an environment map in HDR in Panels and Window", all(obj(r, "ldr", "field") > obj(r, "hdr", "envmap") for r in ("room_panels", "room_window")))
no = [ins[r, "hdr", "field"]["influence_no_relighting"] for r in ROOMS]
yes = [ins[r, "hdr", "field"]["influence_ratio_rmse"] for r in ROOMS]
claim("ignoring the objects: RMS error 0.27-0.45, relit 0.05-0.11", near(min(no), 0.27) and near(max(no), 0.45) and near(min(yes), 0.05) and near(max(yes), 0.11))

print(f"{len(bad)} wrong" if bad else "all claims hold")
sys.exit(bool(bad))
