#!/usr/bin/env python3
"""Figures and tables of the paper, from the committed results.

    python3 paper/make_figures.py

Reads benchmarks/results/{rooms_sampling,kappa,insertion,capture_planning} and writes paper/figures/*.pdf (.png for the image grid)
and paper/tables/*.tex. The image grid needs captures/<room>/insertion/
(benchmarks/insertion_study.py) and is skipped without it.
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "benchmarks"))
from capture_rooms import read_pfm  # noqa: E402
from plot_convergence import AXIS, GRID, INK, INK_2, MUTED  # noqa: E402

RESULTS = ROOT / "benchmarks" / "results"
FIG, TAB = HERE / "figures", HERE / "tables"
BLUE, ORANGE, GREEN = "#2a78d6", "#eb6834", "#1baf7a"
ROOMS = {"room_lamps": "Lamps", "room_panels": "Panels", "room_window": "Window", "room_uplight": "Uplighter",
         "room_glow": "Glowing ceiling"}
METHODS = {"bsdf": "BSDF sampling", "mis_power": "MIS, power", "mis_tree": "MIS, light tree",
           "emitters": "MIS, emitters by threshold", "comp_power": "MIS, compensated (ours)",
           "comp_tree": "MIS, compensated + tree (ours)"}
plt.rcParams.update({"font.size": 7.5, "axes.edgecolor": AXIS, "axes.labelcolor": INK_2, "text.color": INK,
                     "xtick.color": INK_2, "ytick.color": INK_2, "axes.linewidth": 0.6, "pdf.fonttype": 42,
                     "font.family": "sans-serif", "axes.spines.top": False, "axes.spines.right": False})


def table(name, file="table.csv"):
    with open(RESULTS / name / file) as f:
        return list(csv.DictReader(f))


def sampling_rows():
    # The uplighter was captured again at more samples per view; its second
    # run replaces the first.
    return {(r["scene"], r["method"]): r for run in ("rooms_sampling", "rooms_sampling_uplight") for r in table(run)}


def fig_sampling():
    rows = sampling_rows()
    names = list(METHODS)
    fig, axes = plt.subplots(1, 5, figsize=(7.1, 1.75), sharey=True)
    for ax, (room, title) in zip(axes, ROOMS.items()):
        for i, m in enumerate(names):
            r = rows[(f"{room}/hdr", m)]
            v, lo, hi = (float(r[k]) for k in ("ratio", "lo", "hi"))
            c = BLUE if m.startswith("comp") else MUTED
            ax.plot([lo, hi], [i, i], color=c, lw=2, solid_capstyle="round", zorder=2)
            ax.plot(v, i, "o", color=c, ms=5, mec="white", mew=0.8, zorder=3)
            ax.annotate(f"{v:.3f}" if v < 0.1 else f"{v:.2f}", (hi, i), xytext=(4, 0), textcoords="offset points",
                        va="center", fontsize=6.3, color=INK_2)
        ax.axvline(1, color=AXIS, lw=0.8, zorder=1)
        ax.set_xscale("log")
        ax.set_xlim(0.012, 7)
        ax.set_xticks([0.1, 1], ["0.1", "1"])
        ax.minorticks_off()
        ax.set_title(title, fontsize=7.5, loc="left")
        ax.grid(axis="x", color=GRID, lw=0.5)
        ax.tick_params(length=0)
        ax.set_ylim(len(names) - 0.4, -0.6)
    axes[0].set_yticks(range(len(names)), [METHODS[m] for m in names])
    fig.supxlabel("relMSE on the inserted objects at equal time, relative to BSDF sampling (log scale)", fontsize=7, color=INK_2)
    fig.tight_layout(pad=0.4, w_pad=0.8)
    fig.savefig(FIG / "sampling.pdf")


def fig_planning():
    """For docs/NEW_DIRECTION.md; not part of the paper."""
    views, exposures = table("capture_planning", "views.csv"), table("capture_planning", "exposures.csv")
    titles = {**ROOMS, "room_partition": "Partition"}
    rooms = [r for r in titles if any(v["room"] == r for v in views)]
    fig = plt.figure(figsize=(7.1, 3.7))
    rows = [
        (views, "photos", "number of photos",
         [("random", "Random (mean and range of 3)", MUTED, "-"), ("subject", "More photos of the subject", ORANGE, "-"),
          ("surface", "Most new surface (oracle)", GREEN, "--"), ("light", "Light-aware", BLUE, "-")], 0.60, 55),
        (exposures, "short_exposures", "photos repeated with a short exposure",
         [("random", "Random (mean and range of 3)", MUTED, "-"), ("clipped pixels", "Most clipped pixels", ORANGE, "-"),
          ("light", "Light-aware", BLUE, "-")], 0.09, 48)]
    for data, xkey, xlabel, series, bottom, top in rows:
        handles = []
        for c, room in enumerate(rooms):
            ax = fig.add_axes([0.065 + c * 0.189, bottom, 0.17, 0.29])
            for key, label, color, dash in series:
                by = defaultdict(list)
                for r in data:
                    if r["room"] == room and r["strategy"] == key:
                        by[int(r[xkey])].append(100 * float(r["error"]))
                x = sorted(by)
                line, = ax.plot(x, [np.mean(by[k]) for k in x], color=color, ls=dash, lw=1.6, label=label,
                                zorder=3 if key == "light" else 2)
                if c == 0:
                    handles.append(line)
                if key == "random":
                    ax.fill_between(x, [min(by[k]) for k in x], [max(by[k]) for k in x], color=MUTED, alpha=0.15, lw=0)
            ax.set_ylim(0, top)
            ax.set_yticks(range(0, top, 20))
            ax.set_xticks([4, 8, 12] if xkey == "photos" else range(6))
            ax.grid(axis="y", color=GRID, lw=0.5)
            ax.tick_params(length=0)
            ax.set_title(titles[room], fontsize=7.5, loc="left", pad=3)
            if c:
                ax.set_yticklabels([])
            else:
                ax.set_ylabel("error of the objects (%)")
        fig.text(0.53, bottom - 0.085, xlabel, ha="center", fontsize=7, color=INK_2)
        fig.legend(handles=handles, loc="lower left", bbox_to_anchor=(0.055, bottom + 0.325), ncols=len(handles),
                   frameon=False, fontsize=6.8, handlelength=2.2, columnspacing=1.6, borderpad=0)
    fig.savefig(FIG / "planning.png", dpi=220)


def fig_insertion():
    def display(x, stops):
        x = np.clip(x * 2.0 ** stops, 0, 1)
        return np.where(x <= 0.0031308, 12.92 * x, 1.055 * x ** (1 / 2.4) - 0.055)
    folder = lambda r: next((f for f in (ROOT / "captures" / r / n for n in ("insertion_400", "insertion")) if (f / "truth.pfm").is_file()), None)
    rooms = [r for r in ("room_lamps", "room_panels", "room_window") if folder(r)]
    if not rooms:
        return print("no insertion renders; skipping the image grid")
    cols = [("truth", "Ground truth"), ("hdr_field", "Capture + objects"), ("hdr_field_composite", "+ relit capture (ours)"),
            ("hdr_envmap_composite", "Environment map"), ("ldr_field_composite", "Ours, clipped capture")]
    fig, axes = plt.subplots(len(rooms), len(cols), figsize=(7.1, 1.09 * len(rooms) + 0.16), squeeze=False)
    for i, room in enumerate(rooms):
        d = folder(room)
        stops = json.loads((d.parent / "capture.json").read_text())["exposure_stops"] + {"room_panels": 1.4}.get(room, 0.6)
        for j, (name, label) in enumerate(cols):
            img = np.load(d / f"{name}.npy") if name.endswith("composite") else read_pfm(d / f"{name}.pfm")
            axes[i][j].imshow(display(img, stops), interpolation="nearest")
            axes[i][j].set_axis_off()
            if i == 0:
                axes[i][j].set_title(label, fontsize=7, loc="left", pad=3)
    fig.subplots_adjust(left=0.002, right=0.998, bottom=0.004, top=1 - 0.16 / (1.09 * len(rooms) + 0.16), wspace=0.02, hspace=0.03)
    fig.savefig(FIG / "insertion.png", dpi=450)


def tex_tables():
    rows = sampling_rows()
    scenes = [f"{r}/hdr" for r in ROOMS] + [f"{r}/ldr" for r in list(ROOMS)[:4]]
    best = {s: min(float(rows[(s, m)]["ratio"]) for m in METHODS) for s in scenes}
    lines = [r"\begin{tabular}{l" + "r" * len(scenes) + "}", r"\toprule",
             r" & \multicolumn{5}{c}{HDR capture} & \multicolumn{4}{c}{Clipped (LDR) capture} \\",
             r"\cmidrule(lr){2-6}\cmidrule(lr){7-10}",
             " & " + " & ".join(ROOMS[s.split("/")[0]].replace("Glowing ceiling", "Glow") for s in scenes) + r" \\", r"\midrule"]
    for m, label in METHODS.items():
        cells = []
        for s in scenes:
            r = rows[(s, m)]
            v = float(r["ratio"])
            txt = f"{v:.3f}" if v < 0.1 else f"{v:.2f}"
            # Bold: the lowest, and those whose interval reaches it.
            cells.append(rf"\textbf{{{txt}}}" if float(r["lo"]) <= best[s] else txt)
        lines.append(label.replace("(ours)", r"\emph{(ours)}") + " & " + " & ".join(cells) + r" \\")
    (TAB / "sampling.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")

    shortcuts = {"comp_tree": "exact", "comp_tree_single": "single", "comp_tree_hybrid": "hybrid", "comp_tree_sto": "stochastic"}
    s3 = [f"{r}/hdr" for r in ("room_lamps", "room_panels", "room_window", "room_glow")]
    lines = [r"\begin{tabular}{lrrrr}", r"\toprule", " & " + " & ".join(ROOMS[s.split('/')[0]].replace("Glowing ceiling", "Glow") for s in s3) + r" \\", r"\midrule"]
    for m, label in shortcuts.items():
        lines.append(label + " & " + " & ".join(f"{float(rows[(s, m)]['relmse']) / float(rows[(s, 'comp_tree')]['relmse']):.2f} "
                                                f"({float(rows[(s, m)]['spp']) / float(rows[(s, 'comp_tree')]['spp']):.2f})" for s in s3) + r" \\")
    (TAB / "evaluation.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")

    k = {(r["scene"].split("/")[0], r["method"]): float(r["ratio"]) for run in ("kappa", "kappa_uplight") for r in table(run)}
    order = ["kappa_0.25", "kappa_0.5", "comp_tree", "kappa_2", "kappa_4", "kappa_8"]
    lines = [r"\begin{tabular}{lrrrrrr}", r"\toprule", r"$\kappa$ & 0.25 & 0.5 & 1 & 2 & 4 & 8 \\", r"\midrule"]
    for room in dict.fromkeys(x[0] for x in k):
        lines.append(ROOMS[room] + " & " + " & ".join(f"{k[(room, m)]:.3f}" for m in order) + r" \\")
    (TAB / "kappa.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")

    ins = {(r["capture"], r["input"], r["lighting"]): r for run in ("insertion", "insertion_uplight") for r in table(run)}
    label = {("hdr", "field"): "Field (ours)", ("hdr", "envmap"): "Environment map", ("hdr", "bright"): "Bright Gaussians only",
             ("hdr", "points_64"): "64 point lights", ("hdr", "points_1024"): "1024 point lights",
             ("ldr", "field"): "Field, clipped capture", ("ldr", "envmap"): "Environment map, clipped"}
    rooms = [r for r in ROOMS if (r, "hdr", "field") in ins]
    lines = [r"\begin{tabular}{l" + "rr" * len(rooms) + "}", r"\toprule",
             " & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{ROOMS[r]}}}" for r in rooms) + r" \\",
             " & " + " & ".join("obj. & infl." for _ in rooms) + r" \\", r"\midrule"]
    lines.append("Ignoring the objects & " + " & ".join(f"-- & {float(ins[(r, 'hdr', 'field')]['influence_no_relighting']):.2f}" for r in rooms) + r" \\")
    for (kind, model), text in label.items():
        lines.append(text + " & " + " & ".join(f"{float(ins[(r, kind, model)]['object_relmse']):.3f} & {float(ins[(r, kind, model)]['influence_ratio_rmse']):.2f}"
                                               for r in rooms) + r" \\")
    (TAB / "insertion.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")


TRAINED = {"complete-hdr": "HDR", "complete": "ordinary", "complete-plain": "plain"}
SHORT = {"bsdf": "BSDF sampling", "mis_power": "MIS, power", "mis_tree": "MIS, light tree", "emitters": "MIS, emitters",
         "comp_power": r"Compensated \emph{(ours)}", "comp_tree": r"Comp.\ + tree \emph{(ours)}"}


def trained_rows(folder="trained_sampling"):
    """(room, capture, method): its row and its error for every seed, for the
    captures trained by 3DGS (trained_rooms.py --steps noise)."""
    rows, runs = {}, defaultdict(dict)
    for f in sorted((RESULTS / folder).glob("*/table.csv")):
        for r in csv.DictReader(open(f)):
            rows[f.parent.name, r["scene"].split("/")[0], r["method"]] = r
        for r in csv.DictReader(open(f.with_name("runs.csv"))):
            runs[f.parent.name, r["scene"].split("/")[0], r["method"]][int(r["seed"])] = float(r["relmse"])
    return rows, runs


def compare(runs, scene, a, b):
    """The error of method a relative to b at equal time, with its 95% interval over paired seeds."""
    x, y = (np.array([runs[(*scene, m)][s] for s in sorted(runs[(*scene, m)])]) for m in (a, b))
    i = np.random.default_rng(0).integers(len(x), size=(10000, len(x)))
    return (x.mean() / y.mean(), *np.percentile(x[i].mean(1) / y[i].mean(1), [2.5, 97.5]))


def trained_table(rows, runs):
    """The main comparison again, in trained captures, and the numbers for the text."""
    rooms = [r for r in ROOMS if any(k[0] == r for k in rows)]
    scenes = [(r, c) for r in rooms for c in TRAINED if (r, c, "bsdf") in rows]
    best = {s: min(float(rows[(*s, m)]["ratio"]) for m in METHODS) for s in scenes}
    ends = np.cumsum([sum(s[0] == r for s in scenes) for r in rooms])
    lines = [r"\begin{tabular}{@{}l" + "r" * len(scenes) + "@{}}", r"\toprule",
             " & " + " & ".join(rf"\multicolumn{{{sum(s[0] == r for s in scenes)}}}{{c}}{{{ROOMS[r]}}}" for r in rooms) + r" \\",
             "".join(rf"\cmidrule(lr){{{a + 2}-{b + 1}}}" for a, b in zip([0, *ends], ends)),
             " & " + " & ".join(TRAINED[c] for _, c in scenes) + r" \\", r"\midrule"]
    for m in METHODS:
        cells = []
        for s in scenes:
            v, lo = float(rows[(*s, m)]["ratio"]), float(rows[(*s, m)]["lo"])
            txt = f"{v:.3f}" if v < 0.1 else f"{v:.2f}"
            cells.append(rf"\textbf{{{txt}}}" if lo <= best[s] else txt)
        lines.append(SHORT[m] + " & " + " & ".join(cells) + r" \\")
    (TAB / "trained.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")
    print("trained captures, error at equal time [95% interval]:")
    for a, b in (("comp_power", "bsdf"), ("comp_tree", "bsdf"), ("mis_power", "bsdf"), ("mis_tree", "bsdf"), ("emitters", "bsdf"),
                 ("comp_power", "mis_power"), ("comp_tree", "mis_tree"), ("comp_power", "emitters"), ("comp_tree", "comp_power")):
        print(f"  {a + ' / ' + b:24s}" + "  ".join("{:.2f} [{:.2f}, {:.2f}]".format(*compare(runs, s, a, b)) for s in scenes))
    print("  " + "samples per pixel".ljust(24) + "  ".join(f"{s[0][5:]} {s[1]}" for s in scenes))
    for m in METHODS:
        print(f"  {m:24s}" + "  ".join(f"{float(rows[(*s, m)]['spp']):.0f}".ljust(17) for s in scenes))


def main():
    FIG.mkdir(exist_ok=True)
    TAB.mkdir(exist_ok=True)
    tex_tables()
    fig_sampling()
    fig_planning()
    fig_insertion()
    info = [json.loads(f.read_text()) for f in sorted((RESULTS / "light_trained").glob("*_training.json"))]
    info = [d[c] for d in info for c in TRAINED]
    light = [d["traced"]["mean"] for d in info]
    (HERE / "numbers.tex").write_text("% Written by make_figures.py.\n" + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in {
        "TrGaussLow": round(min(d["gaussians"] for d in info) / 1000), "TrGaussHigh": round(max(d["gaussians"] for d in info) / 1000),
        "TrLightLow": f"{min(light):.2f}", "TrLightHigh": f"{max(light):.2f}",
        "TrPixelError": f"{100 * np.mean([d['traced']['error'] for d in info]):.0f}"}.items()))
    rows, runs = trained_rows()
    if rows:
        trained_table(rows, runs)
    print("wrote", FIG, "and", TAB)


if __name__ == "__main__":
    main()
