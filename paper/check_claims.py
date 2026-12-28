"""Every statement of the paper's text about the results, checked against benchmarks/results: python3 paper/check_claims.py

make_figures.py writes the numbers themselves (numbers.tex); typed numbers are
checked here. Intervals are 95% bootstrap intervals over paired seeds.
"""
import json
import sys
from pathlib import Path

import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parent))
import make_figures as m  # noqa: E402
from overlap_study import look_at_lights, read_gaussians  # noqa: E402

ROOMS = ["room_lamps", "room_panels", "room_window", "room_uplight", "room_glow"]
HDR, LDR = [f"{r}/hdr" for r in ROOMS], [f"{r}/ldr" for r in ROOMS[:4]]
ALL, OURS, POWER = HDR + LDR, m.OURS, m.POWER  # selection by arriving light, and by emitted power
bad = []


def claim(text, ok, detail=""):
    print(("OK    " if ok else "WRONG ") + text, detail)
    if not ok:
        bad.append(text)


def near(value, printed, digits=2):
    return abs(value - printed) <= 0.5001 * 10 ** -digits


rows, seeds = m.sampling_rows(), m.seed_errors()
versus = lambda a, b="bsdf", scenes=ALL, data=seeds: {s: m.compare(data, (s,) if isinstance(s, str) else s, a, b) for s in scenes}
show = lambda v: {(s[5:] if isinstance(s, str) else "/".join(s)[5:]): "{:.2f} [{:.2f}, {:.2f}]".format(*x) for s, x in v.items()}
below, above = lambda x: x[2] < 1, lambda x: x[1] > 1  # the whole interval
where = lambda v, test: [s for s, x in v.items() if test(x)]
column = lambda method, key: np.array([float(rows[s, method][key]) for s in ALL])
clipped_lamps, clipped_window = LDR[0], LDR[2]

print("--- what to light-sample (abstract, conclusion, Sec. 5.1)")
eight = [s for s in ALL if s != clipped_lamps]
v = versus(OURS)
claim("ours beats BSDF sampling in eight of nine captures, all but clipped Lamps", where(v, below) == eight, show(v))
v = versus(OURS, "mis_power")
claim("ours beats standard MIS in the same eight", where(v, below) == eight, show(v))
again = versus(POWER, data=m.seed_errors(m.OTHER_MACHINE))
claim("on another processor the error of selection by emitted power relative to BSDF sampling differs by less than 10%", all(abs(versus(POWER)[s][0] / again[s][0] - 1) < 0.1 for s in ALL), show(again))
v = {a: versus(a, scenes=[clipped_lamps])[clipped_lamps] for a in {k for s, k in rows} if a != "bsdf"}
claim("clipped Lamps: no light sampling beats BSDF sampling, ours loses", not where(v, below) and above(v[OURS]), show({(k,): x for k, x in v.items()}))
for u, name in (("", "Gaussian"), ("_ray", "ray")):
    v = versus("comp_power" + u, "mis_power" + u)
    claim(f"compensation improves selection by power in all nine, one weight per {name}", len(where(v, below)) == 9, show(v))
v = versus(POWER, "comp_power")
claim("one weight per ray improves compensated selection in eight captures and loses in clipped Lamps", where(v, below) == eight and where(v, above) == [clipped_lamps], show(v))
v = versus("mis_power_ray", "mis_power")
claim("without compensation it raises the error in clipped Lamps, and gains nothing in Glow and clipped Window but lowers it in the other six",
      where(v, above) == [clipped_lamps] and [s for s in ALL if s not in where(v, below)] == [HDR[4], clipped_lamps, clipped_window], show(v))
per = column("mis_tree", "per_sample") / column("mis_power", "per_sample")
claim("the hierarchy has a lower error per sample than power selection in every capture", (per < 1).all(), np.round(per, 2))
spp = column("mis_tree", "spp") / column("mis_power", "spp")
claim("but nearly halves the number of samples", 0.5 <= spp.min() and spp.max() < 0.62, np.round(spp, 2))
v = versus("mis_tree")
claim("and is worse than BSDF sampling in Glow and in three of four clipped captures", where(v, above) == ["room_glow/hdr", *LDR[:3]], show(v))
v = versus("comp_tree", "mis_tree")
claim("compensation improves the hierarchy in all nine", len(where(v, below)) == 9, show(v))
v = versus("comp_tree", "comp_power")
claim("with one weight per Gaussian it then beats selection by power in Lamps and Panels", where(v, below) == HDR[:2], show(v))
v = versus("comp_tree_ray", POWER)
claim("with one weight per ray the hierarchy never beats compensated power selection", not where(v, below), show(v))
v = versus(OURS, "emitters_ray", [f"{r}/{k}" for r in ROOMS[:3] for k in ("hdr", "ldr")])
claim("lamps, panels, window: ours or thresholded emitters can be ahead", bool(where(v, below)) and bool(where(v, above)), show(v))
v = versus(OURS, "emitters_ray", ["room_uplight/hdr", "room_uplight/ldr"])
claim("Uplighter: less than a third of the error of thresholded emitters", all(x[0] < 1 / 3 for x in v.values()), show(v))
v = versus(OURS, POWER)
claim("selection by arriving light hardly matters: between 0.8 and 1.1 in all nine", all(0.8 < x[0] < 1.1 for x in v.values()), show(v))
looks = {s: m.lights_of("rooms_arrival")[s] for s in ALL}
claim("because with emitted power light samples are nowhere too rare already", all(x["thin"] < 0.001 for x in looks.values()), {s[5:]: x["thin"] for s, x in looks.items()})
v = versus("map_ray", OURS, HDR[:2])
claim("maps of the light: far behind ours with small sources (Lamps, Panels)", all(x[1] > 2 for x in v.values()), show(v))
v = versus("maps_ray", "map_ray", HDR[:2])
claim("where eight maps per object are worse still", len(where(v, above)) == 2, show(v))
v = versus("map_ray", OURS, HDR[2:4])
claim("close to ours in Window and Uplighter", all(0.8 < x[0] < 1.2 for x in v.values()), show(v))
v = versus("map_ray", OURS, [HDR[4], *LDR])
claim("and ahead in Glow and in clipped Lamps and Window", where(v, below) == [HDR[4], clipped_lamps, clipped_window], show(v))
v = versus(OURS + "_sto", OURS)
claim("the error of ours is higher with stochastic transparency in all nine", all(x[0] > 1 for x in v.values()), show(v))
k = {(s.split("/")[0], a.replace("_arrival", "_ray") if a.startswith("kappa") else a): float(r["ratio"]) for (s, a), r in m.sampling_rows("kappa_arrival").items()}
change = {room[5:]: [round(k[room, f"kappa_{n}_ray"] / k[room, OURS], 2) for n in (2, 4, 8)] for room in dict.fromkeys(x[0] for x in k)}
claim("kappa from 1 to 4 changes the error by at most a quarter, for the better in Lamps, and 8 raises it by a third in Uplighter",
      all(0.75 <= x <= 1.25 for c in change.values() for x in c[:2]) and max(change["lamps"][:2]) < 0.9 and 1.28 < change["uplight"][2] < 1.39, change)

print("--- overlapping Gaussians (Fig. 2, Sec. 5.2)")
density = json.loads((m.RESULTS / "ray_densities" / "summary.json").read_text())
claim("lamp of 1000: nearly every single density is below that of BSDF sampling, all together are about 600 times above",
      density["gaussians"] == 1000 and density["singles_below_bsdf_at_center"] > 0.95 and 550 < density["all_over_bsdf_at_center"] < 650, density)
o, oseeds, met = m.sampling_rows("overlap_arrival"), m.seed_errors("overlap_arrival"), m.lights_of("overlap_arrival")
steps = [f"lamps_{n}/hdr" for n in (10, 100, 1000)]
v = versus("comp_power", scenes=steps, data=oseeds)
claim("one weight per Gaussian: the benefit fades as N grows", np.all(np.diff([x[0] for x in v.values()]) > 0), show(v))
v = {a: versus(a, scenes=steps[2:], data=oseeds)[steps[2]] for a in ("comp_power", "mis_power", "emitters")}
claim("N = 1000: worse than BSDF sampling however the Gaussians are selected", all(above(x) for x in v.values()), {a: np.round(x, 2) for a, x in v.items()})
claim("N = 1000: about a thousand lights on the ray of a light sample", 900 < met["lamps_1000/hdr"]["per_ray"] < 1100, {n: round(x["per_ray"]) for n, x in met.items()})
v = versus(OURS, scenes=steps, data=oseeds)
claim("one weight per ray stays below BSDF sampling", len(where(v, below)) == 3, show(v))
v = versus("map_ray", OURS, scenes=steps, data=oseeds)
claim("a map of the light is behind ours at N = 100 and ahead at N = 1000", where(v, above) == steps[:2] and where(v, below) == steps[2:], show(v))

print("--- no bias (Sec. 5, protocol)")
bias = {f.stem: json.loads(f.read_text()) for f in sorted((m.RESULTS / m.study("bias_arrival")).glob("*.json"))}
claim("BSDF sampling and ours converge to the same light on the objects", all(b["lo"] <= 1 <= b["hi"] for b in bias.values()), {s: [round(b[k], 4) for k in ("light", "lo", "hi")] for s, b in bias.items()})

print("--- trained captures (Fig. 3, Sec. 5.3)")
_, trained = m.trained_rows("trained_arrival")
twelve = list(dict.fromkeys(x[:2] for x in trained))
hdr, ordinary = [s for s in twelve if s[1] == "complete-hdr"], [s for s in twelve if s[1] != "complete-hdr"]
bright, per_ray = [s for s in hdr if s[0] != "room_glow"], {s: x["per_ray"] for s, x in m.trained_lights().items()}
claim("twelve captures of four rooms with 10 seeds each", len(twelve) == 12 and {len(trained[k]) for k in trained} == {10}, sorted({s[0] for s in twelve}))
lamp = ("room_lamps", "complete-hdr")
claim("Lamps, HDR photos: the ray of a light sample meets the most lights", per_ray[lamp] == max(per_ray.values()), {"/".join(s)[5:]: round(v) for s, v in per_ray.items()})
v = {(s[0], a): versus(a, scenes=[s], data=trained)[s] for s in (lamp, ("room_panels", "complete-hdr")) for a in ("mis_power", "mis_tree", "emitters", "comp_power", "comp_tree")}
claim("Lamps and Panels, HDR photos: every way to select gains little with one weight per Gaussian", all(x[0] > 0.75 for x in v.values()), {"/".join(a)[5:]: np.round(x, 2).tolist() for a, x in v.items()})
v = versus(OURS, scenes=ordinary, data=trained)
claim("ordinary photos: ours beats BSDF sampling in all", len(where(v, below)) == len(ordinary), show(v))
v = versus(OURS, "bsdf", hdr, trained)
claim("HDR photos: ours beats BSDF sampling in all", len(where(v, below)) == len(hdr), show(v))
v = versus(POWER, "comp_power", ordinary, trained)
claim("ordinary photos: one weight per ray beats one per Gaussian in all", len(where(v, below)) == len(ordinary), show(v))
v = versus(POWER, "mis_power_ray", twelve, trained)
claim("compensation improves on power selection in all twelve, in eleven with an interval below 1", all(x[0] < 1 for x in v.values()) and len(where(v, below)) == 11, show(v))
v = versus("comp_tree_ray", POWER, twelve, trained)
claim("the hierarchy is worse than power selection in all twelve", len(where(v, above)) == 12, show(v))
v = versus(OURS, "emitters_ray", [s for s in twelve if s in bright or s[0] == "room_panels"], trained)
claim("Panels, and HDR photos of Lamps and Window: thresholded emitters are about as good as ours", all(0.9 < x[0] < 1.1 for x in v.values()), show(v))
v = versus(OURS, "emitters_ray", [s for s in twelve if s not in bright and s[0] != "room_panels"], trained)
claim("the other seven: ours beats thresholded emitters", len(v) == 7 and len(where(v, below)) == 7, show(v))
v = versus("bsdf_sto", "bsdf", twelve, trained)
claim("stochastic transparency lowers the error of BSDF sampling a little in all", all(0.9 < x[0] < 1 for x in v.values()), show(v))
v = versus(OURS + "_sto", OURS, twelve, trained)
claim("and that of ours", all(x[0] < 1 for x in v.values()), show(v))
table = m.trained_rows("trained_arrival")[0]
best = {s: min(float(r["ratio"]) for k, r in table.items() if k[:2] == s) for s in twelve}
claim("ours with it is the best in all twelve, or its interval reaches the best", all(float(table[(*s, OURS + "_sto")]["lo"]) <= best[s] for s in twelve), {"/".join(s)[5:]: (table[(*s, OURS + "_sto")]["ratio"][:5], round(b, 3)) for s, b in best.items()})
v = versus(OURS + "_sto", "bsdf_sto", twelve, trained)
claim("with it on both sides ours beats BSDF sampling in all", len(where(v, below)) == 12, show(v))

print("--- real rooms (Sec. 5.4)")
table, real = m.trained_rows("real_rays")
rooms = [s for s in dict.fromkeys(x[:2] for x in real) if s[1] == "complete-hdr"]
claim("three rooms with 10 seeds each", len(rooms) == 3 and {len(real[k]) for k in real} == {10}, [s[0] for s in rooms])
show = lambda v: {s[0]: "{:.2f} [{:.2f}, {:.2f}]".format(*x) for s, x in v.items()}
v = {a: versus(OURS, a, rooms, real) for a in {k[2] for k in real} - {OURS}}
claim("HDR photos: ours beats every other method in all three", all(below(x) for w in v.values() for x in w.values()), {a: round(max(x[2] for x in w.values()), 2) for a, w in v.items()})
v = versus("mis_power", "bsdf", rooms, real)
claim("standard MIS gains nothing in the lecture room", v["lectureroom", "complete-hdr"][1] < 1 < v["lectureroom", "complete-hdr"][2], show(v))
v = versus("mis_tree", "bsdf", rooms, real)
claim("the light hierarchy is worse than BSDF sampling in all three", len(where(v, above)) == 3, show(v))
for a, b, step in ((POWER, "mis_power_ray", "compensation"), (POWER, "comp_power", "one weight per ray"), (OURS, POWER, "selection by arriving light")):
    v = versus(a, b, rooms, real)
    claim(f"{step} lowers the error in all three", len(where(v, below)) == 3, show(v))
for a, b in (("bsdf_sto", "bsdf"), (OURS + "_sto", OURS), (OURS + "_hybrid", OURS)):
    v = versus(a, b, rooms, real)
    claim(f"stochastic transparency raises the error of {b} in all three ({a})", len(where(v, above)) == 3, show(v))
samples = {**{("rendered", *s): float(r["spp"]) / float(m.trained_rows("trained_arrival")[0][(*s, "bsdf")]["spp"]) for (*s, a), r in m.trained_rows("trained_arrival")[0].items() if a == "bsdf_sto"},
           **{("real", *s): float(r["spp"]) / float(table[(*s, "bsdf")]["spp"]) for (*s, a), r in table.items() if a == "bsdf_sto"}}
claim("it saves about as much time as in captures from rendered photos (BSDF sampling: 3 to 14% more samples in all)", all(1.02 < x < 1.15 for x in samples.values()),
      {k: [round(f(x for s, x in samples.items() if s[0] == k), 2) for f in (min, max)] for k in ("rendered", "real")})
seconds, aim = m.setup("real_rays")["time"], {s: x["aim_seconds"] for s, x in m.trained_lights("real_rays").items() if s in rooms}
v = {s: float(table[(*s, OURS)]["ratio"]) * seconds / (seconds - aim[s]) / min(float(r["ratio"]) for k, r in table.items() if k[:2] == s and not k[2].startswith(OURS)) for s in rooms}
claim("measuring the arriving light, if it were part of the time, would leave ours ahead of all others in all three", all(x < 1 for x in v.values()), {s[0]: round(x, 2) for s, x in v.items()})

print("--- the captures (Sec. 1 and 3)")
scenes = [m.ROOT / "captures" / f"{s}.xml" for s in HDR]
if all(s.is_file() for s in scenes):
    shares = []
    for s in scenes[:3]:
        *_, radiance, area = read_gaussians(s)
        lamp = radiance >= radiance.max() / 4
        shares.append([100 * lamp.mean(), 100 * (area * radiance)[lamp].sum() / (area * radiance).sum()])
    count, power = np.transpose(shares)
    claim("Lamps, Panels, Window: the emitters are 0.1% to 2% of the Gaussians and hold 38% to 46% of the power", near(count.min(), 0.1, 1) and near(count.max(), 2, 0)
          and near(power.min(), 38, 0) and near(power.max(), 46, 0), np.round(shares, 2).tolist())
    lit = [look_at_lights(s, rays=1) for s in scenes]
    share = [x["lit"] / x["gaussians"] for x in lit]
    share += [x["lit"] / x["gaussians"] for (_, c), x in m.trained_lights().items() if c == "complete-hdr"]
    claim("light-sampled in the HDR captures: 4% to 37% of the Gaussians; fused 6k to 37k of about 139k", near(min(share), 0.04) and near(max(share), 0.37)
          and [round(f(x["lit"] for x in lit) / 1000) for f in (min, max)] == [6, 37] and all(abs(x["gaussians"] - 139000) < 1000 for x in lit), [(x["lit"], x["gaussians"]) for x in lit])
else:
    print("skipped: needs captures/ (benchmarks/capture_rooms.py)")

print("--- insertion")
ins = {key: {k: float(v) for k, v in r.items() if k not in ("capture", "input", "lighting")} for key, r in m.insertion_rows().items()}
obj = lambda room, kind, model: ins[room, kind, model]["object_relmse"]
others = {x[2] for x in ins} - {"field"}
claim("the field has the lowest object error in every HDR room", all(obj(r, "hdr", "field") < min(obj(r, "hdr", x) for x in others) for r in ROOMS))
env = [obj(r, "hdr", "envmap") / obj(r, "hdr", "field") for r in ROOMS]
claim("environment map: 10 and 11 times the error in Lamps and Panels, 2.4 and 2.8 in Window and Uplighter, 1.2 in Glow",
      round(env[0]) == 10 and round(env[1]) == 11 and near(env[2], 2.4, 1) and near(env[3], 2.8, 1) and near(env[4], 1.2, 1), np.round(env, 2))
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
claim("ignoring the objects: RMS error 0.28-0.50, relit 0.06-0.11", near(min(no), 0.28) and near(max(no), 0.50) and near(min(yes), 0.06) and near(max(yes), 0.11), np.round([no, yes], 3).tolist())

two = ("room_lamps", "room_window")
show = lambda *names: {r[5:]: [round(ins[(r, *n[:2])][n[2]], 4) for n in names] for r in two}
claim("trained, HDR photos: the field lights the objects about as accurately as in the fused captures", all(0.75 < obj(r, "complete-hdr", "field") / obj(r, "hdr", "field") < 1.25 for r in two), show(("complete-hdr", "field", "object_relmse"), ("hdr", "field", "object_relmse")))
claim("trained, HDR photos: at most 3% too bright", all(0 < ins[r, "complete-hdr", "field"]["object_bias"] < 0.035 for r in two), show(("complete-hdr", "field", "object_bias")))
env = [obj(r, "complete-hdr", "envmap") / obj(r, "complete-hdr", "field") for r in two]
claim("trained, HDR photos: environment map 8 and 2.4 times the error", round(env[0]) == 8 and near(env[1], 2.4, 1), np.round(env, 2))
dark = [ins[r, "complete", x]["object_bias"] for r in two for x in ("field", "envmap")]
claim("trained, ordinary photos: objects 22-31% too dark with field and environment map", near(-max(dark), 0.22) and near(-min(dark), 0.31), np.round(dark, 3))
yes = [ins[r, "complete-hdr", "field"]["influence_ratio_rmse"] for r in two]
claim("trained, HDR photos: relit 0.11 and 0.09, within 0.02 of the fused captures", near(yes[0], 0.11) and near(yes[1], 0.09) and all(abs(y - ins[r, "hdr", "field"]["influence_ratio_rmse"]) < 0.02 for y, r in zip(yes, two)),
      show(("complete-hdr", "field", "influence_ratio_rmse"), ("hdr", "field", "influence_ratio_rmse")))

print(f"{len(bad)} wrong" if bad else "all claims hold")
sys.exit(bool(bad))
