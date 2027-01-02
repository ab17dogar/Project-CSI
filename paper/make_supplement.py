#!/usr/bin/env python3
"""Every number of the studies with its interval, for the supplement: python3 paper/make_supplement.py, then pdflatex supplement (twice).

Reads what make_figures.py reads and writes tables/supplement.tex. A study that is not finished is left out."""
import csv
import json
import re

import numpy as np

import make_figures as m

GAUSSIAN, RAY = "MIS, one weight per Gaussian", "MIS, one weight per ray"
SELECT = {"mis_power": "power", "mis_tree": "light tree, median splits", "mis_tree_cost": "light tree, binned splits", "emitters": "emitters by threshold", "comp_power": "compensated", "comp_tree": "compensated, light tree",
          "comp_arrival": "compensated, by arriving light"}
NAMES = {"bsdf": (None, "BSDF sampling"), "bsdf_sto": (None, "the same, stochastic rays"),
         **{k: (GAUSSIAN, v) for k, v in SELECT.items()}, **{k + "_ray": (RAY, v) for k, v in SELECT.items()},
         "mixture_even": (RAY, "directions from a fitted mixture"), "mixture_cosine": (RAY, "the same, weighed at every point by the cosine alone"), "mixture": (RAY, r"\textbf{the same, weighed at every point (ours)}"),
         "mixture_hybrid": (RAY, "ours, stochastic bounce rays"), "mixture_sto": (RAY, "ours, stochastic bounce and shadow rays"),
         "map_ray": ("MIS, directions from maps of the light", "one map per object"), "maps_ray": ("MIS, directions from maps of the light", "eight maps per object")}
for k in ("0", "0.25", "0.5", "2", "4", "8"):
    NAMES[f"kappa_{k}_mixture"] = (RAY, rf"ours, $\kappa={k}$" + " (fitted to all light)" * (k == "0"))
for k in (64, 128, 256, 1024, 2048):
    NAMES[f"mixture_{k}"] = (RAY, f"ours, {k} Gaussians in the mixture")
for k in (12, 14, 18):
    NAMES[f"mixture_2^{k}"] = (RAY, f"ours, $2^{{{k}}}$ rays to look for light")
# Resampled light samples right after the methods that they belong to
NAMES = {k: v for base, (group, name) in NAMES.items() for k, v in [(base, (group, name)), *((f"{base}_M{n}", (group, f"{name}, one of {n} samples")) for n in (4, 16, 64) if group in (GAUSSIAN, RAY))]}
ROOMS = {"room_lamps": "Lamps", "room_panels": "Panels", "room_window": "Window", "room_uplight": "Uplighter", "room_glow": "Glow"}
KINDS = {"complete-hdr": "HDR photos", "complete": "ordinary photos", "complete-plain": "ordinary photos, plain 3DGS"}
MATERIALS = {"matte": "matte", "plastic_0.35": "plastic, roughness $0.35$", **{f"metal_{r}": f"metal, roughness ${r}$" for r in ("0.5", "0.25", "0.1")}}  # material_study.py
lines, missing = [], []


def digits(v, n=3):
    v = float(v)
    return f"{v:.{n}f}" if v < 0.0995 else f"{v:.2f}" if v < 9.95 else f"{v:.0f}"


def rows_of(folder):
    """scene: {method: row}, from folder/table.csv or the parts folder/*/table.csv, and from folders that belong to it"""
    out = {}
    for f in [f for d in (folder, *m.ALSO.get(folder, ())) for f in [m.RESULTS / d / "table.csv", *sorted((m.RESULTS / d).glob("*/table.csv"))]]:
        if f.is_file():
            for r in csv.DictReader(open(f)):
                part = "" if f.parent.name == folder.split("/")[-1] else f.parent.name + "/"
                out.setdefault(part + r["scene"], {})[r["method"]] = r
    return out


def setting(folder):
    """Seeds and time. A study in parts may have other ones for the real rooms, which need more time."""
    kinds = {}
    for f in sorted((m.RESULTS / folder).rglob("run.json")):
        r = json.loads(f.read_text())
        kinds.setdefault((r["seeds"], r["time"]), set()).add(any("real_" in s for s in r["scenes"]))
    where = {True: " in the real rooms", False: " in the idealized captures"} if len(kinds) > 1 else dict.fromkeys((True, False), "")
    return ", ".join(rf"{seeds} paired seeds and {time:g}\,s per render{where[max(real)]}" for (seeds, time), real in sorted(kinds.items(), key=lambda x: max(x[1])))


def tables(title, folder, name, order=lambda s: s, skip=(), label=NAMES, setup=None, figure=None, groups=(lambda s: True,)):
    """All methods of a study, two captures side by side, below its figure if it has one. No two captures of different groups side by side."""
    data = rows_of(folder)
    if not data:
        missing.append(folder)
        return
    lines.append(r"\Needspace{9cm}")  # no title alone at the end of a page
    lines.append(rf"\section{{{title}}}" + "\n")
    lines.append(rf"\noindent {setup or setting(folder)}." + "\n")
    if figure and (m.FIG / f"{figure}.pdf").is_file():
        lines.append(rf"\begin{{center}}\includegraphics[width=0.62\textwidth]{{{figure}}}\end{{center}}")
    for two in [scenes[i:i + 2] for g in groups for scenes in [sorted(filter(g, data), key=order)] for i in range(0, len(scenes), 2)]:
        lines.extend([r"\begin{center}\footnotesize", r"\begin{tabular}{@{}l" + "rrrr" * len(two) + "@{}}", r"\toprule",
                      " & " + " & ".join(rf"\multicolumn{{4}}{{c}}{{{name(s)}}}" for s in two) + r" \\",
                      " & " + " & ".join(rf"\multicolumn{{4}}{{c}}{{BSDF sampling: relMSE {digits(data[s]['bsdf']['relmse'], 4)}}}" for s in two) + r" \\",
                      "".join(rf"\cmidrule(lr){{{2 + 4 * k}-{5 + 4 * k}}}" for k in range(len(two))),
                      " & " + " & ".join(["equal time & 95\\% interval & equal samples & spp"] * len(two)) + r" \\", r"\midrule"])
        group = None
        for method in label:
            if method in skip or not any(method in data[s] for s in two):
                continue
            g, text = label[method]
            if method == m.OURS and not any("mixture_even" in d for d in data.values()):
                text = r"\textbf{ours}"  # there is no line above that it could be "the same" as
            if g != group and g:
                lines.append(rf"\multicolumn{{{1 + 4 * len(two)}}}{{@{{}}l}}{{\emph{{{g}}}}} \\")
            group = g
            cells = []
            for s in two:
                r = data[s].get(method)
                interval = "" if method == "bsdf" or r is None else rf"{digits(r['lo'])}--{digits(r['hi'])}"
                cells += [digits(r["ratio"]), interval, digits(r["per_sample"]), f"{float(r['spp']):.0f}"] if r else [""] * 4
            lines.append((r"\quad " if g else "") + text + " & " + " & ".join(cells) + r" \\")
        lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])


def settings():
    """Every constant of the method, from the source."""
    def found(file, pattern):
        """What the pattern's brackets match in a source file. The supplement is not written if the code has changed."""
        return re.search(pattern, (m.ROOT / file).read_text())[1]
    field = "src/engine/gaussian_field"
    clear, parts, samples = (found("benchmarks/insertion_study.py", p) for p in (r'"--clear", type=float, default=([\d.]+)', r"for k in range\((\d)\)\]", r'"--receiver-spp", type=int, default=(\d+)'))
    assert found(field + ".h", r"kMinAlpha = ([^;]+);") == "1.0 / 255.0" and found(field + ".cpp", r"c\[j\] \+= (\S+) \* sight") == "2.5e-5" and found(field + ".cpp", r"v \*= ([\d.]+);") == "2.0"
    assert found("src/main.cpp", r"fieldAimRays = ([^,;]+)") == "1 << 16" and found(field + ".h", r"mixture_size_ = (\d+)") == "512"
    rows = [("opacity of a Gaussian", rf"at most ${found(field + '.h', r'kMaxOpacity = ([0-9.]+)')}$; it ends where this falls below $1/255$"),
            ("samples at a vertex", "one of the light and one of the BSDF, with the power heuristic (exponent $2$)"),
            ("longest path", rf"${found('benchmarks/capture_rooms.py', r'width=160, depth=([0-9]+)')}$ bounces, with Russian roulette after ${found('src/engine/config.h', r'rouletteDepth = ([0-9]+)')}$"),
            (r"$\kappa$", "$1$"),
            ("points on each object that rays look for light from", rf"${found('src/main.cpp', r'objectPoints[(]([0-9]+)[)]')}$, spread evenly over its surface"),
            ("these rays", r"$2^{16}$: an eighth of them finds $\bar L$; three rounds of an eighth, a quarter and half of them follow"),
            ("groups of the points that they find", rf"split in two while they have more than ${found(field + '.cpp', r'light <= ([0-9.]+) [*] all')}/512$ of the light and at least ${found(field + '.cpp', r'few = ([0-9]+);')}$ points"),
            ("covariance of a group's Gaussian", r"twice that of its points, and in every direction the square of $0.5\%$ of its distance from the objects"),
            (r"light tree over $\mathcal C$", rf"${found(field + '.cpp', r'kBins = ([0-9]+)')}$ bins for each split, at most ${found(field + '.cpp', r'count <= ([0-9]+) ')}$ Gaussians in a leaf"),
            ("maps of the light", r"$2^{19}$ rays in all, $64$ for each direction: $52\times52$ directions of equal solid angle for each of three objects, $18\times18$ in each of eight maps per object"),
            ("thresholded emitters", r"$0.95$ times the radiance at which ordinary photographs clip"),
            ("relighting", rf"the capture does not block light within ${100 * float(clear):.0f}$\,cm; median of ${parts}$ renders with ${samples}$ samples per pixel"),
            ("the three objects", r"a ball of plastic ($40$\,cm, roughness $0.35$), a box of clay ($24$\,cm, diffuse), and a ball of metal ($36$\,cm, roughness $0.25$)"),
            ("training", rf"${int(found('benchmarks/trained_rooms.py', r'--iterations., type=int, default=([0-9]+)')) // 1000}\,000$ iterations from ${int(found('benchmarks/trained_rooms.py', r'--points., type=int, default=([0-9]+)')) // 1000}\,000$ points, spherical harmonics of degree ${found('benchmarks/train_gaussians.py', r'sh_degree=([0-9])')}$, weight ${found('benchmarks/train_gaussians.py', r'depth=([0-9.]+), grow')}$ for the distances")]
    lines.extend([r"\Needspace{9cm}", r"\section{All settings}", r"\begin{center}\footnotesize", r"\begin{tabular}{@{}l>{\raggedright\arraybackslash}p{0.62\textwidth}@{}}", r"\toprule",
                  *(f"{a} & {b} " + r"\\" for a, b in rows), r"\bottomrule", r"\end{tabular}", r"\end{center}"])


def options():
    """What each method is, as options of the renderer."""
    found = {}
    for folder in ("rooms_mixture", "real_mixture", "overlap_mixture", "kappa_mixture", "kappa_zero", "tree_builds", "mixture_settings", "mixture_weights", "resampling_settings"):
        for f in sorted((m.RESULTS / folder).rglob("run.json")):
            found |= json.loads(f.read_text())["methods"]
    lines.extend([r"\section{The methods as options of the renderer}", r"\noindent WHITE is 0.95 times the radiance at which ordinary photographs clip.", r"\begin{center}\footnotesize",
                  r"\begin{longtable}{@{}l>{\raggedright\arraybackslash}p{0.62\textwidth}@{}}", r"\toprule"])
    group = None
    for k, (g, text) in NAMES.items():
        if k in found:
            if g != group and g:
                lines.append(rf"\multicolumn{{2}}{{@{{}}l}}{{\emph{{{g}}}}} \\")
            group = g
            flags = " ".join(str(x) for x in found[k]).replace("--", "-{}-").replace("_", r"\_")
            lines.append((r"\quad " if g else "") + rf"{text} & \texttt{{{flags or '(the default)'}}} \\")
    lines.extend([r"\bottomrule", r"\end{longtable}", r"\end{center}"])


def bias():
    found, again = m.bias_results()
    if not found:
        return missing.append("bias_mixture")
    name = lambda k: capture(k.replace("_hdr", "/hdr").replace("_ldr", "/ldr"))
    lines.extend([r"\section{Check for bias}", r"\noindent The light on the objects with BSDF sampling, which shares none of our light sampling, divided by that with our method, in long renders "
                  rf"({next(iter(found.values()))['seconds']:g}\,s with BSDF sampling, and with ours less where its noise matters less). The three captures of \emph{{Lamps}} with HDR were rendered with the same random numbers, so their deviations depend on each other: "
                  r"BSDF rays that happen to miss a lamp do so in all three. A capture whose interval misses 1 is repeated, with new random numbers and twice the time.", r"\begin{center}\footnotesize", r"\begin{tabular}{@{}lrrr@{}}", r"\toprule",
                  r"Capture & time with ours & ratio & 95\% interval \\", r"\midrule"])
    lines.extend(rf"{name(k)}{x} & {v.get('seconds_ours', v['seconds']):g}\,s & {v['light']:.4f} & {v['lo']:.4f}--{v['hi']:.4f} \\" for k in found for x, v in [("", found[k])] + ([(", repeated, twice the time", again[k])] if k in again else []))
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])
    points, again = m.point_results()
    if not points:
        return missing.append("bias_points")
    keys, balls = [p["place"] for p in next(iter(points.values()))], {"plastic": "left ball", "metal": "right ball"}
    places = [p.split(", (")[0] for p in keys]
    places = [f"{balls[p]} {places[:k].count(p) + 1}" if p in balls else p for k, p in enumerate(places)]
    cell = lambda p: f"{p['ours'] / p['pictures']:.4f} ({1e4 * (p['ours_error'] ** 2 + p['pictures_error'] ** 2) ** 0.5 / p['pictures']:.0f})"
    row = lambda k, v: name(k) + ", repeated" * (v is again.get(k)) + " & " + " & ".join(next((cell(p) for p in v if p["place"] == key), "--") for key in keys) + r" \\"
    lines.extend([r"\noindent At single points: a white square of 1\,cm in place of the objects, facing up, to the front, or to a side. Its light with our method divided by the sum over pictures of the capture that are taken from there in all directions, "
                  r"with close-ups of the brightest spots. In brackets the standard error, in units of the last digit. A place where the two differ by more than three standard errors, or where that error exceeds $0.1\%$, is measured again with new random numbers, more pictures and more renders.", r"\begin{center}\footnotesize", r"\setlength{\tabcolsep}{4pt}", r"\begin{tabular}{@{}l" + "r" * len(places) + "@{}}", r"\toprule",
                  "Capture & " + " & ".join(places) + r" \\", r"\midrule"])
    lines.extend(row(k, v) for k in points for v in (points[k], again.get(k)) if v)
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])


def reach():
    """The mixture fitted to the light beside the objects, at four distances and in four directions each."""
    runs = m.errors_in_parts("reach")
    if not runs:
        return missing.append("reach")
    mean = {k: sum(v.values()) / len(v) for k, v in runs.items()}
    far = sorted({float(k[1].split("_")[1]) for k in mean if k[1].startswith("aim_")})
    lines.extend([r"\section{How far one mixture reaches}", rf"\noindent {setting('reach')}. relMSE at equal time relative to that with the mixture fitted at the objects: the mean of four directions, and the lowest and the highest of them.",
                  r"\begin{center}\footnotesize", r"\begin{tabular}{@{}l" + "r" * (len(far) + 1) + "@{}}", r"\toprule",
                  "Capture & " + " & ".join(rf"{d:g}\,m beside them" for d in far) + r" & selection by power \\", r"\midrule"])
    for s in sorted({k[0] for k in mean}, key=by_room):
        v = [[mean[s, a] / mean[s, m.OURS] for a in {k[1] for k in mean if k[0] == s and k[1].startswith(f"aim_{d:g}_")}] for d in far]
        lines.append(capture(s) + " & " + " & ".join(f"{sum(x) / len(x):.2f} ({min(x):.2f}--{max(x):.2f})" for x in v) + rf" & {mean[s, m.POWER] / mean[s, m.OURS]:.2f} \\")
    lines.extend([r"\bottomrule", r"\end{tabular}", r"\end{center}"])


def capture(s):
    """A capture's name in words."""
    if n := re.search(r"lamps_(\d+)", s):
        return rf"\emph{{Lamps}}, each of {n[1]} overlapping Gaussians"
    room = next((v for k, v in {**ROOMS, **{f"real_{k}": v for k, v in m.REAL.items()}, **m.REAL}.items() if k in s), s.replace("_", " "))
    kind = next((KINDS[k] for k in sorted(KINDS, key=len, reverse=True) if k in s), "clipped capture" if s.endswith("/ldr") else "HDR capture")
    if s.endswith("/near"):  # near_study.py
        kind += ", the objects right beside " + ("a lamp" if "lamps" in s else "it")
    return rf"\emph{{{room}}}, {kind}"


def by_room(s):
    rooms, kind = [*ROOMS, *m.REAL], max((k for k in KINDS if k in s), key=len, default="complete-hdr")
    return (s.endswith("/ldr"), next((i for i, r in enumerate(rooms) if r in s), 99), list(KINDS).index(kind), s)


def across(title, folder, methods, intro):
    """Two methods in many captures, one line each: their errors relative to BSDF sampling, and that of the second relative to the first. For a study whose idealized and trained captures ran apart."""
    runs = m.errors_in_parts(folder)
    if not runs:
        return missing.append(folder)
    how = {f.parent.name: json.loads(f.read_text()) for f in (m.RESULTS / folder).glob("*/run.json")}
    setup = " and ".join(rf"{how[k]['seeds']} paired seeds and {how[k]['time']:g}\,s per render in the {words} captures" for k, words in (("fused", "idealized"), ("trained", "trained")) if k in how)
    (a, b), scenes = methods, sorted({k[0] for k in runs}, key=lambda s: (not s.startswith("fused/"), "real_" in s, by_room(s)[2], by_room(s)))
    off = {s: m.compare(runs, (s,), b, a) for s in scenes}
    mean = np.exp(np.mean([np.log(x[0]) for x in off.values()]))
    lines.extend([r"\Needspace{9cm}", rf"\section{{{title}}}", rf"\noindent {setup}. {intro} relMSE at equal time relative to BSDF sampling, with 95\% intervals, and of the second relative to the first ({mean:.2f} on geometric average).",
                  r"\begin{center}\footnotesize", r"\begin{longtable}{@{}lrrrrrr@{}}", r"\toprule",
                  "Capture & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{name}}}" for name in (*methods.values(), "second / first")) + r" \\", r"\midrule\endhead"])
    for s in scenes:
        cells = [(digits(v), f"{digits(lo)}--{digits(hi)}") for v, lo, hi in (m.compare(runs, (s,), a, "bsdf"), m.compare(runs, (s,), b, "bsdf"), off[s])]
        lines.append(capture(s) + " & " + " & ".join(f"{v} & {interval}" for v, interval in cells) + r" \\")
    lines.extend([r"\bottomrule", r"\end{longtable}", r"\end{center}"])


def main():
    tables("Five rooms, idealized captures (Table 1)", "rooms_mixture", capture, by_room)
    tables("Captures trained from rendered photos", "trained_mixture", capture, by_room)
    tables("Captures of real rooms", "real_mixture", capture, by_room)
    tables("Real rooms, the objects at other places", "real_places", lambda s: rf"{capture(s)}, place {s.split('_place')[-1]}")
    tables("Lamps made of overlapping Gaussians", "overlap_mixture", capture, lambda s: ("lamps_" in s, len(s)))
    tables(r"Sensitivity to $\kappa$", "kappa_mixture", capture, by_room)
    across(r"Without compensation: the mixture fitted to all light", "kappa_zero", {m.OURS: r"ours ($\kappa=1$)", "kappa_0_mixture": r"$\kappa=0$"},
           r"With $\kappa=0$ every Gaussian is a light and the mixture is fitted to all light, as in path guiding.")
    across("The light tree over all Gaussians, built in two ways", "tree_builds", {"mis_tree_cost": "binned splits", "mis_tree": "median splits"},
           r"Binned splits minimize power times surface area. The tables of the paper have this tree, measured here; the tables above have the one with median splits, which was measured together with the other methods. "
           r"These runs were made later than those of the other tables, on an Intel Xeon with 2.3 instead of 2.1\,GHz, so that the errors of the tree with median splits differ a little from those above.")
    tables("The size of the mixture, and the rays that look for light", "mixture_settings", capture, by_room)
    tables("How the mixture is weighed at a point: evenly, by the cosine, or by cosine and distance (ours)", "mixture_weights", capture, by_room)
    tables("Resampling: the number of light samples of which one is traced", "resampling_settings", capture, by_room, groups=(lambda s: "_compensated" not in s, lambda s: "_compensated" in s))
    material = lambda s: next(k for k in MATERIALS if s.endswith(k))
    tables("Other materials: all three objects matte, of plastic, or of metal", "materials", lambda s: f"{capture(s)}, {MATERIALS[material(s)]}", lambda s: (by_room(s)[1], list(MATERIALS).index(material(s))))
    tables("A complex object: the Stanford dragon in place of the three objects", "dragon", capture, by_room)
    seconds = lambda s: float(re.search(r"-([\d.]+)s/", s)[1])
    tables("Shorter and longer renders", "convergence", lambda s: rf"{capture(s)}, {seconds(s):g}\,s", lambda s: (by_room(s)[1], seconds(s)), setup="6 paired seeds", figure="convergence")
    reach()
    bias()
    settings()
    options()
    (m.TAB / "supplement.tex").write_text("\n".join(lines) + "\n")
    print("wrote", m.TAB / "supplement.tex", *([f"without {', '.join(missing)}"] if missing else []))


if __name__ == "__main__":
    main()
