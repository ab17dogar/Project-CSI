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
from field_study import MAIN  # noqa: E402
from overlap_study import read_gaussians  # noqa: E402

ROOMS = ["room_lamps", "room_panels", "room_window", "room_uplight", "room_glow"]
HDR, LDR = [f"{r}/hdr" for r in ROOMS], [f"{r}/ldr" for r in ROOMS[:4]]
ALL, OURS, EVEN, ARRIVAL, POWER = HDR + LDR, m.OURS, m.EVEN, m.ARRIVAL, m.POWER
RESAMPLED = ["mis_power_M16", "emitters_M16", "comp_power_M16"]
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

print("--- the studies are complete")
for folder, n in (("rooms_mixture", 1), ("trained_mixture", 4), ("real_mixture", 3), ("real_other", 3)):
    files = [f for f in (m.RESULTS / folder / "table.csv", *(m.RESULTS / folder).glob("*/table.csv")) if f.is_file()]
    lacking = {f.parent.name: sorted(set(MAIN) - {"mis_tree_cost"} - {r["method"] for r in m.table(f.parent.relative_to(m.RESULTS))}) for f in files}
    claim(f"{folder}: every method in every capture", len(files) == n and not any(lacking.values()), {k: v for k, v in lacking.items() if v} or f"{len(files)} of {n} parts")

# The light tree over all Gaussians with binned splits, in a run of its own, with what the text compares it to
trees, tree_table = m.errors_in_parts("tree_builds"), {(f.parent.name + "/" + r["scene"], r["method"]): r for f in (m.RESULTS / "tree_builds").glob("*/table.csv") for r in m.table(f.parent.relative_to(m.RESULTS))}
tree = lambda a="mis_tree_cost", b="bsdf", scenes=ALL: {s: m.compare(trees, (m.tree_scene(s),), a, b) for s in scenes}
tree_column = lambda method, key: np.array([float(tree_table[m.tree_scene(s), method][key]) for s in ALL])
count = {part: {len(v) for (s, a), v in trees.items() if s.startswith(part) and a in ("bsdf", "mis_tree", "mis_tree_cost")} for part in ("fused/", "trained/")}
claim("the light tree with binned splits: all 30 captures, with as many seeds as the other methods", len({s for s, _ in trees}) == 30 and count == {"fused/": {m.setup("rooms_mixture")["seeds"]}, "trained/": {10}}, count)

print("--- what to light-sample (abstract, conclusion, Sec. 6.1)")
eight = [s for s in ALL if s != clipped_lamps]
v = versus(OURS)
claim("ours beats BSDF sampling in all nine captures, but clearly only in eight: hardly in clipped Lamps", len(where(v, below)) == 9 and all(v[s][0] < 0.75 for s in eight) and 0.95 < v[clipped_lamps][0], show(v))
v = versus(OURS, "mis_power")
claim("ours beats standard MIS in all nine", len(where(v, below)) == 9, show(v))
v = {a: versus(a, scenes=[clipped_lamps])[clipped_lamps] for a in {k for s, k in rows} if a != "bsdf"}
claim("clipped Lamps: no light sampling gains more than a tenth", min(x[0] for x in v.values()) > 0.9, {k: np.round(x, 2).tolist() for k, x in v.items() if x[1] < 1})
claim("and has a lower error per sample", float(rows[clipped_lamps, OURS]["per_sample"]) < 1, rows[clipped_lamps, OURS]["per_sample"])
for u, name in (("", "Gaussian"), ("_ray", "ray")):
    v = versus("comp_power" + u, "mis_power" + u)
    claim(f"compensation improves selection by power in all nine, one weight per {name}", len(where(v, below)) == 9, show(v))
v = versus(POWER, "comp_power")
claim("one weight per ray improves compensated selection in seven captures, changes little in clipped Window, and loses in clipped Lamps",
      where(v, below) == [s for s in eight if s != clipped_window] and 0.9 < v[clipped_window][0] < 1.1 and where(v, above) == [clipped_lamps], show(v))
v = versus("mis_power_ray", "mis_power")
claim("without compensation it raises the error in clipped Lamps, and gains nothing in Glow and clipped Window",
      clipped_lamps in where(v, above) and all(0.97 < v[s][0] < 1.1 for s in (HDR[4], clipped_window)), show(v))
per = tree_column("mis_tree_cost", "per_sample") / tree_column("mis_power", "per_sample")
claim("the hierarchy has a lower error per sample than power selection in every capture", (per < 1).all(), np.round(per, 2))
spp = tree_column("mis_tree_cost", "spp") / tree_column("mis_power", "spp")
claim("but nearly halves the number of samples", 0.5 <= spp.min() and spp.max() < 0.62, np.round(spp, 2))
v = tree()
claim("and is worse than BSDF sampling in Glow and in three of four clipped captures", where(v, above) == [HDR[4], *LDR[:3]], show(v))
v = tree("comp_tree", "mis_tree_cost")
claim("compensation improves the hierarchy in all nine", len(where(v, below)) == 9, show(v))
v = versus("comp_tree", "comp_power")
claim("with one weight per Gaussian it then beats selection by power in Lamps and Panels", where(v, below) == HDR[:2], show(v))
v = versus("comp_tree_ray", POWER)
claim("with one weight per ray the hierarchy never beats compensated power selection", not where(v, below), show(v))
v = versus(OURS, "emitters_ray", [f"{r}/{k}" for r in ROOMS[:3] for k in ("hdr", "ldr")])
claim("lamps, panels, window: ours or thresholded emitters can be ahead", bool(where(v, below)) and bool(where(v, above)), show(v))
v = versus(OURS, "emitters_ray", ["room_uplight/hdr", "room_uplight/ldr"])
claim("Uplighter: less than a third of the error of thresholded emitters", all(x[0] < 1 / 3 for x in v.values()), show(v))
v = versus(ARRIVAL, POWER)
claim("selection by arriving light matters little: between 0.8 and 1.1 in all nine", all(0.8 < x[0] < 1.1 for x in v.values()), show(v))
looks = {s: m.lights_of("rooms_mixture")[s] for s in ALL if s in m.lights_of("rooms_mixture")}
claim("because with emitted power light samples are nowhere too rare already", len(looks) == 9 and all(x["thin"] < 0.001 for x in looks.values()), {s[5:]: x["thin"] for s, x in looks.items()})
per = column(OURS, "per_sample") / column(POWER, "per_sample")
claim("our mixture has a lower error per sample than selection by power in all nine", (per < 1).all(), np.round(per, 2))
v = versus(OURS, POWER)
claim("at equal time it pays off in Glow, Panels and Lamps, HDR, and costs more than it brings in Window, HDR, and clipped Panels",
      {HDR[0], HDR[1], HDR[4]} <= set(where(v, below)) and where(v, above) == [HDR[2], LDR[1]], show(v))
v = versus("mis_power_M16", "mis_power")
claim("resampling improves standard MIS in Lamps and Panels, HDR, and raises its error elsewhere", where(v, below)[:2] == HDR[:2] and bool(where(v, above)), show(v))
tries = m.candidate_errors()
best = {s: min(v.values()) for s, v in tries.items()}
even = [HDR[1], HDR[3], LDR[0], LDR[2]]
claim("resampling with our compensation and the best number of candidates: ahead of ours in clipped Panels, about as good in Panels, Uplighter and clipped Lamps and Window, behind in the other four",
      set(ALL) < set(best) and best[LDR[1]] < 0.9 and all(0.9 < best[s] < 1.1 for s in even) and all(best[s] > 1.15 for s in ALL if s not in (*even, LDR[1])), {s[:24]: {n: round(float(x), 2) for n, x in v.items()} for s, v in tries.items()})
claim("where Gaussians pile up it falls far behind", best["lamps_1000/hdr"] > 10 and all(v > 2 for s, v in best.items() if "complete-hdr" in s) and sum("complete-hdr" in s for s in best) == 5, {s[-24:]: round(float(v), 1) for s, v in best.items() if s not in ALL})
closest = {a: np.exp(np.mean([np.log(x[0]) for x in versus(a, OURS).values()])) for a in ("mis_power", "mis_power_M16", "emitters_ray", "map_ray")}
closest["tree"] = np.exp(np.mean([np.log(tree()[s][0] / versus(OURS)[s][0]) for s in ALL]))
claim("it comes closest to our method of the other approaches", np.exp(np.mean([np.log(best[s]) for s in ALL])) < min(closest.values()), {**{a: round(float(x), 2) for a, x in closest.items()}, "best resampled": round(float(np.exp(np.mean([np.log(best[s]) for s in ALL]))), 2)})
v = versus("map_ray", OURS, HDR[:2])
claim("maps of the light: far behind ours with small sources (Lamps, Panels)", all(x[1] > 2 for x in v.values()), show(v))
v = versus("maps_ray", "map_ray", HDR[:2])
claim("where eight maps per object are worse still", len(where(v, above)) == 2, show(v))
v = versus("map_ray", OURS, [*HDR[2:], *LDR])
claim("close to ours with large sources", all(0.9 < x[0] < 1.4 for x in v.values()), show(v))
v = versus(OURS + "_sto", OURS)
claim("the error of ours is higher with stochastic transparency in all nine", all(x[0] > 1 for x in v.values()), show(v))
zero = m.errors_in_parts("kappa_zero")
v = {s: m.compare(zero, (s,), "kappa_0_mixture", OURS) for s in dict.fromkeys(k[0] for k in zero)}
claim("without compensation the error of ours is higher in all twelve HDR captures", len(v) == 12 and all(x[1] > 1.5 for x in v.values()), {s: "{:.2f} [{:.2f}, {:.2f}]".format(*x) for s, x in v.items()})
k = {(s.split("/")[0], a): float(r["ratio"]) for (s, a), r in m.sampling_rows("kappa_mixture").items()}
change = {room[5:]: {n: round(k[room, f"kappa_{n}_mixture"] / k[room, OURS], 3) for n in ("0.25", "0.5", "2", "4", "8")} for room in dict.fromkeys(x[0] for x in k)}
claim("kappa from 1 to 4 changes the error by at most 6%, and 8 raises it by a third in Uplighter", all(abs(c[n] - 1) < 0.06 for c in change.values() for n in ("2", "4")) and 1.28 < change["uplight"]["8"] < 1.39, change)
claim("at 0.5 it is 1.1 to 1.8 times as high", near(min(c["0.5"] for c in change.values()), 1.1, 1) and near(max(c["0.5"] for c in change.values()), 1.8, 1))

settings = m.errors_in_parts("mixture_settings")
hall = next(k[0] for k in settings if "lectureroom" in k[0])
claim("with 64 Gaussians in the mixture the error in the lecture room is 1.4 times as high", near(m.compare(settings, (hall,), "mixture_64", OURS)[0], 1.4, 1), np.round(m.compare(settings, (hall,), "mixture_64", OURS), 2).tolist())
v = {k[0]: [round(m.compare(settings, (k[0],), f"mixture_{n}", OURS)[0], 2) for n in (256, 1024)] for k in settings}
claim("with 256 or 1024 it changes by less than a quarter everywhere", len(v) == 5 and all(0.8 < x < 1.25 for y in v.values() for x in y), v)

print("--- overlapping Gaussians (Fig. 2, Sec. 6.2)")
density = json.loads((m.RESULTS / "ray_densities" / "summary.json").read_text())
claim("lamp of 1000: nearly every single density is below that of BSDF sampling, all together are about 600 times above",
      density["gaussians"] == 1000 and density["singles_below_bsdf_at_center"] > 0.95 and 550 < density["all_over_bsdf_at_center"] < 650, density)
o, oseeds, met = m.sampling_rows("overlap_mixture"), m.seed_errors("overlap_mixture"), m.lights_of("overlap_mixture")
steps = [f"lamps_{n}/hdr" for n in (10, 100, 1000)]
v = versus("comp_power", scenes=steps, data=oseeds)
claim("one weight per Gaussian: the benefit fades as N grows", np.all(np.diff([x[0] for x in v.values()]) > 0), show(v))
v = {a: versus(a, scenes=steps[2:], data=oseeds)[steps[2]] for a in ("comp_power", "mis_power", "emitters")}
claim("N = 1000: worse than BSDF sampling however the Gaussians are selected", all(above(x) for x in v.values()), {a: np.round(x, 2) for a, x in v.items()})
claim("N = 1000: about a thousand lights on the ray of a light sample", 900 < met["lamps_1000/hdr"]["per_ray"] < 1100, {n: round(x["per_ray"]) for n, x in met.items()})
v = versus(POWER, scenes=steps, data=oseeds)
claim("one weight per ray stays below BSDF sampling, but its error rises with N", len(where(v, below)) == 3 and np.all(np.diff([x[0] for x in v.values()]) > 0), show(v))
v = versus("comp_power_M16", scenes=steps, data=oseeds)
claim("resampling helps at N = 100, not at N = 1000, with 64 candidates hardly", v[steps[1]][2] < 1 and v[steps[2]][2] >= 1 and 0.9 < m.candidate_errors("bsdf")[steps[2]][64] < 1, show(v))
all_steps = ["room_lamps/hdr", *steps]
v = [float(o[s, OURS]["per_sample"]) for s in all_steps]
claim("with the mixture the number of Gaussians does not matter for the noise: per sample the error changes by less than a quarter from discs to N = 1000", max(v) < 1.25 * min(v), np.round(v, 4))
v = [float(o[s, OURS]["spp"]) for s in all_steps]
claim("at equal time it only rises at N = 1000, where a sample takes several times as long", max(v[:3]) < 1.3 * min(v[:3]) and v[3] < min(v) * 1.01 < v[0] / 3, [round(x) for x in v])
v = [float(o[s, "map_ray"]["per_sample"]) for s in all_steps]
claim("a map does not depend on N either", max(v) < 1.35 * min(v), np.round(v, 3))
v = versus("map_ray", OURS, scenes=steps, data=oseeds)
claim("a map of the light is far behind", all(x[1] > 2 for x in v.values()), show(v))

print("--- no bias (Sec. 6, protocol)")
bias, again = m.bias_results()
brief = lambda v: {s: [round(b[k], 4) for k in ("light", "lo", "hi")] for s, b in v.items()}
claim("six captures; every 95% interval contains 1, or that of its repetition with new random numbers does", len(bias) == 6 and all(b["lo"] <= 1 <= b["hi"] or s in again and again[s]["lo"] <= 1 <= again[s]["hi"] for s, b in bias.items()), (brief(bias), "repeated:", brief(again)))
points, repeated = ({(s, p["place"]): (p["ours"] / p["pictures"] - 1, float(np.hypot(p["ours_error"], p["pictures_error"])) / p["pictures"]) for s, v in x.items() for p in v} for x in m.point_results())
doubt = {k for k, (d, e) in points.items() if abs(d) > 3 * e or e > 1e-3}
z = [d / e for k, (d, e) in {**points, **repeated}.items()]
claim("single points: our light is that of the pictures, within the noise; places in doubt are measured again", points and doubt == set(repeated) and max(map(abs, z)) <= 3 and max(e for _, e in {**points, **repeated}.values()) <= 1e-3 and abs(sum(z)) / len(z) ** 0.5 < 2.5,
      {"points": len(points), "largest difference in percent": round(100 * max(abs(d) for x in (points, repeated) for d, _ in x.values()), 3), "in doubt": {k: np.round(np.multiply(100, points[k]), 3).tolist() for k in doubt},
       "repeated": {k: np.round(np.multiply(100, v), 3).tolist() for k, v in repeated.items()}, "largest in standard errors": round(max(map(abs, z)), 1), "of all together": round(sum(z) / len(z) ** 0.5, 2)} if points else "missing")

print("--- trained captures (Fig. 3, Sec. 6.3)")
table, trained = m.trained_rows("trained_mixture")
twelve = list(dict.fromkeys(x[:2] for x in trained))
hdr, ordinary = [s for s in twelve if s[1] == "complete-hdr"], [s for s in twelve if s[1] != "complete-hdr"]
bright, per_ray = [s for s in hdr if s[0] != "room_glow"], {s: x["per_ray"] for s, x in m.trained_lights().items()}
claim("twelve captures of four rooms with 10 seeds each", len(twelve) == 12 and {len(trained[k]) for k in trained} == {10}, sorted({s[0] for s in twelve}))
lamp = ("room_lamps", "complete-hdr")
claim("Lamps, HDR photos: the ray of a light sample meets the most lights", per_ray[lamp] == max(per_ray.values()), {"/".join(s)[5:]: round(v) for s, v in per_ray.items()})
v = {(room, a): versus(a, scenes=[f"{room}/hdr"])[f"{room}/hdr"][0] / versus(a, scenes=[(room, "complete-hdr")], data=trained)[room, "complete-hdr"][0]
     for room in ("room_lamps", "room_panels") for a in ("mis_power", "emitters", "comp_power", "comp_tree")}
v |= {(room, "tree"): tree(scenes=[f"{room}/hdr"])[f"{room}/hdr"][0] / tree(scenes=[(room, "complete-hdr")])[room, "complete-hdr"][0] for room in ("room_lamps", "room_panels")}
claim("Lamps and Panels, HDR photos: with one weight per Gaussian at most a quarter of the gain in the fused capture is left, however they are selected", all(x < 0.25 for x in v.values()), {"/".join(a)[5:]: round(float(x), 2) for a, x in v.items()})
v = versus(OURS, "bsdf", hdr, trained)
claim("HDR photos: ours beats BSDF sampling in all", len(where(v, below)) == len(hdr), show(v))
v = versus(OURS, "bsdf", ordinary, trained)
claim("ordinary photos: ours beats BSDF sampling in all eight", len(where(v, below)) == len(ordinary) == 8, show(v))
for a in ("emitters_ray", "map_ray", *RESAMPLED):
    v = versus(a, OURS, bright, trained)
    claim(f"HDR photos of Lamps, Panels and Window: {a} is behind ours", len(where(v, above)) == 3, show(v))
glow = ("room_glow", "complete-hdr")
v = {a: versus(a, OURS, [glow], trained)[glow] for a in {k[2] for k in trained if k[:2] == glow} if not a.startswith(OURS)}
claim("Glow, HDR photos: a map comes closest, but is behind", above(v["map_ray"]) and all(x[0] > 0.97 * v["map_ray"][0] for x in v.values()), {a: round(float(x[0]), 2) for a, x in sorted(v.items(), key=lambda i: i[1][0])[:5]})
v = versus("map_ray", OURS, ordinary, trained)
claim("ordinary photos: a map has a higher error in all eight, in one of them within the interval", all(x[0] > 1.05 for x in v.values()) and len(where(v, above)) >= 7, show(v))
v = versus(POWER, "mis_power_ray", twelve, trained)
claim("compensation improves on power selection in all twelve", len(where(v, below)) == 12, show(v))
v = versus("comp_tree_ray", POWER, twelve, trained)
claim("the hierarchy is worse than power selection in all twelve", len(where(v, above)) == 12, show(v))
v = versus("bsdf_sto", "bsdf", twelve, trained)
claim("stochastic transparency lowers the error of BSDF sampling a little in all", all(0.85 < x[0] < 1 for x in v.values()), show(v))
less, v = np.mean([np.log(x[0]) for x in v.values()]), versus(OURS + "_sto", OURS, twelve, trained)
claim("and that of ours, more on average", all(x[0] < 1 for x in v.values()) and np.mean([np.log(x[0]) for x in v.values()]) < less, show(v))
again = m.trained_rows(m.TRAINED_AGAIN)[1]
v = {a: max(abs(m.compare(again, s, a, "bsdf")[0] / m.compare(trained, s, a, "bsdf")[0] - 1) for s in twelve) for a in (EVEN, POWER)}
claim("captures trained twice, on two machines: with the mixture the error changes less than half as much as with selection by power", 2 * v[EVEN] < v[POWER], {a: round(float(x), 3) for a, x in v.items()})
best = {s: min(float(r["ratio"]) for k, r in table.items() if k[:2] == s) for s in twelve}
claim("ours with it is the best in all twelve, or its interval reaches the best", all(float(table[(*s, OURS + "_sto")]["lo"]) <= best[s] for s in twelve), {"/".join(s)[5:]: (table[(*s, OURS + "_sto")]["ratio"][:5], round(b, 3)) for s, b in best.items()})
rendered = table

print("--- real rooms (Sec. 6.4)")
table, real = m.trained_rows("real_mixture")
nine = list(dict.fromkeys(x[:2] for x in real))
rooms, clipped = [s for s in nine if s[1] == "complete-hdr"], [s for s in nine if s[1] != "complete-hdr"]
claim("three rooms with three captures each, 10 seeds each", len(rooms) == 3 and len(clipped) == 6 and {len(real[k]) for k in real} == {10}, [s[0] for s in rooms])
show = lambda v: {s[0] + {"complete": " ord.", "complete-plain": " plain"}.get(s[1], ""): "{:.2f} [{:.2f}, {:.2f}]".format(*x) for s, x in v.items()}
v = {a: versus(OURS, a, rooms, real) for a in {k[2] for k in real if k[:2] == rooms[0]} - {OURS}}
claim("HDR photos: ours beats every other method in all three", all(below(x) for w in v.values() for x in w.values()), {a: round(max(x[2] for x in w.values()), 2) for a, w in v.items()})
v = versus("mis_power", "bsdf", rooms, real)
claim("standard MIS gains nothing in the lecture room", v["lectureroom", "complete-hdr"][2] >= 1, show(v))
v = tree(scenes=rooms)
claim("the light hierarchy gains nothing in any of the three", not where(v, below), show(v))
v = tree(scenes=[*ALL, *twelve, *nine])
claim("abstract: it can have twice the error of BSDF sampling", 1.95 < max(x[0] for x in v.values()) < 2.1, max((round(x[0], 2), s) for s, x in v.items()))
for a, b, step in ((POWER, "mis_power_ray", "compensation"), (POWER, "comp_power", "one weight per ray"), (ARRIVAL, POWER, "the light that arrives instead of power"), (EVEN, ARRIVAL, "directions from the mixture"), (OURS, EVEN, "weighing the mixture at every point")):
    v = versus(a, b, rooms, real)
    claim(f"{step} lowers the error in all three", len(where(v, below)) == 3, show(v))
v = versus("mis_power_M16", "mis_power", rooms, real)
claim("resampling divides the error of standard MIS by about two to three", all(1 / 3.6 < x[0] < 1 / 1.7 for x in v.values()), show(v))
for a, b in (("bsdf_sto", "bsdf"), (OURS + "_sto", OURS), (OURS + "_hybrid", OURS)):
    v = versus(a, b, rooms, real)
    claim(f"stochastic transparency raises the error of {b} in all three ({a})", len(where(v, above)) == 3, show(v))
v = versus(OURS, "bsdf", clipped, real)
claim("ordinary photos: ours beats BSDF sampling in 2 of the six and is worse in 0, but gains little", len(where(v, below)) == 2 and len(where(v, above)) == 0 and all(x[0] > 0.88 for x in v.values()), show(v))
claim("but has a lower error per sample in all", all(float(table[(*s, OURS)]["per_sample"]) < 1 for s in clipped), {"/".join(s): table[(*s, OURS)]["per_sample"][:5] for s in clipped})
v = versus("mis_power", "bsdf", clipped, real)
claim("standard MIS never beats BSDF sampling", not where(v, below), show(v))
samples = {**{("rendered", *s): float(r["spp"]) / float(rendered[(*s, "bsdf")]["spp"]) for (*s, a), r in rendered.items() if a == "bsdf_sto"},
           **{("real", *s): float(r["spp"]) / float(table[(*s, "bsdf")]["spp"]) for (*s, a), r in table.items() if a == "bsdf_sto" and tuple(s) in rooms}}
claim("stochastic transparency saves about as much time as in captures from rendered photos (BSDF sampling: 3 to 14% more samples in all)", all(1.02 < x < 1.15 for x in samples.values()),
      {k: [round(f(x for s, x in samples.items() if s[0] == k), 2) for f in (min, max)] for k in ("rendered", "real")})
seconds, aim = m.setup("real_mixture")["time"], {s: x["aim_seconds"] for s, x in m.trained_lights("real_mixture").items() if s in rooms}
v = {s: float(table[(*s, OURS)]["ratio"]) * seconds / (seconds - aim[s]) / min(float(r["ratio"]) for k, r in table.items() if k[:2] == s and not k[2].startswith(OURS)) for s in rooms}
claim("measuring the arriving light, if it were part of the time, would leave ours ahead of all others in all three", all(x < 1 for x in v.values()), {s[0]: round(x, 2) for s, x in v.items()})

print("--- other places, and how far a mixture reaches (Sec. 6.4)")
places = m.errors_in_parts("real_places")
spots = list(dict.fromkeys(k[0] for k in places))
v = {s: {a: m.compare(places, (s,), OURS, a) for a in {k[1] for k in places} - {OURS}} for s in spots}
mean_error = {a: 1 / np.exp(np.mean([np.log(w[a][0]) for w in v.values()])) for a in ("mis_power", "mis_power_M16", "emitters_ray", "map_ray")}
claim("of the other approaches maps of the light come closest there", min(mean_error, key=mean_error.get) == "map_ray", {a: round(float(x), 2) for a, x in mean_error.items()})
claim("twelve other places: no method has a lower error than ours at any", len(spots) == 12 and all(x[0] < 1 for w in v.values() for x in w.values()), {s: max((round(x[0], 2), a) for a, x in w.items()) for s, w in v.items()})
reach = m.errors_in_parts("reach")
claim("reach: five captures", len({k[0] for k in reach}) == 5, sorted({k[0] for k in reach}))
mean = {k: np.mean(list(v.values())) for k, v in reach.items()}
beside = {d: [e / mean[s, OURS] for (s, a), e in mean.items() if a.startswith(f"aim_{d:g}_")] for d in (0.25, 0.5, 1, 1.5)}
gmeans = {d: round(float(np.exp(np.mean(np.log(v)))), 3) for d, v in beside.items()}
made = m.errors_in_parts("materials")
kinds = {(("Lamps" if s.startswith("room_lamps/") else "hall"), next(k for k in ("matte", "plastic_0.35", "metal_0.5", "metal_0.25", "metal_0.1") if s.endswith("_" + k))): s for s in {k[0] for k in made}}
v = {k: {a: m.compare(made, (s,), a, OURS) for a in {k[1] for k in made} - {OURS}} for k, s in kinds.items()}
claim("materials: ours beats BSDF sampling with all five, in both captures", len(v) == 10 and all(above(x["bsdf"]) for x in v.values()), {"/".join(k): round(x["bsdf"][0], 1) for k, x in sorted(v.items())})
claim("materials: down to a roughness of 0.25 no other method has a lower error", all(y[2] >= 1 and y[0] > 0.95 for (_, k), x in v.items() if k != "metal_0.1" for y in x.values()), {"/".join(k): round(min(y[0] for y in x.values()), 2) for k, x in sorted(v.items())})
claim("materials: at 0.1 thresholded emitters are as good in the lecture room and better in Lamps", v["hall", "metal_0.1"]["emitters_ray"][1] < 1 < v["hall", "metal_0.1"]["emitters_ray"][2] and below(v["Lamps", "metal_0.1"]["emitters_ray"]),
      {k: np.round(v[k, "metal_0.1"]["emitters_ray"], 2).tolist() for k in ("Lamps", "hall")})
dragon = m.errors_in_parts("dragon")
v = {s: {a: m.compare(dragon, (s,), a, OURS) for a in {k[1] for k in dragon} - {OURS}} for s in {k[0] for k in dragon}}
claim("the dragon: ours has the lowest error in all four captures", len(v) == 4 and all(above(x) for w in v.values() for x in w.values()), {s[-32:]: {a: round(float(x[0]), 1) for a, x in w.items()} for s, w in v.items()})
over_time = m.errors_in_parts("convergence")
v = {s: {a: m.compare(over_time, (s,), a, OURS) for a in {k[1] for k in over_time} - {OURS}} for s in {k[0] for k in over_time}}
claim("0.5 to 32 s per render: ours has the lowest error at each of the four times in both captures", len(v) == 8 and all(above(x) for w in v.values() for x in w.values()), {s.split("/")[0]: round(min(x[1] for x in w.values()), 2) for s, w in v.items()})
claim("reach: up to half a metre the error changes by a few percent at most on average, then it rises", all(abs(gmeans[d] - 1) < 0.03 for d in (0.25, 0.5)) and 1.05 < gmeans[1] < gmeans[1.5], gmeans)
power = [mean[s, POWER] / mean[s, OURS] for s in {k[0] for k in mean}]
claim("reach: on average a mixture from 1.5 m away is still better than selection by power", gmeans[1.5] < np.exp(np.mean(np.log(power))), round(float(np.exp(np.mean(np.log(power)))), 2))
weights = m.errors_in_parts("mixture_weights")
v = {s: m.compare(weights, (s,), "mixture_cosine", EVEN) for s in {k[0] for k in weights} if s.split("/")[0] in m.REAL}
claim("real rooms: the cosine alone lowers the error in all three", len(v) == 3 and all(below(x) for x in v.values()), {s.split("/")[0]: np.round(x, 2).tolist() for s, x in v.items()})
v = {s: m.compare(weights, (s,), OURS, "mixture_cosine") for s in {k[0] for k in weights}}
near_light = {s: v.pop(s) for s in list(v) if s.startswith("near/")}
claim("the distance adds almost nothing in the real rooms, and changes the error by at most 6% in the others", all(abs(x[0] - 1) < (0.03 if s.split("/")[0] in m.REAL else 0.065) for s, x in v.items()), {s[:18]: np.round(x, 2).tolist() for s, x in v.items()})
claim("the distance counts once a light is near: right beside a lamp and right at a window", len(near_light) == 2 and all(below(x) for x in near_light.values()), {s: np.round(x, 2).tolist() for s, x in near_light.items()})

print("--- the captures (Sec. 1 and 4)")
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
    claim("the idealized captures have about 139k Gaussians each", all(abs(x["gaussians"] - 139000) < 1000 for x in m.lights_of("rooms_mixture").values()), [x["gaussians"] for x in m.lights_of("rooms_mixture").values()])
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
