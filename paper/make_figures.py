#!/usr/bin/env python3
"""Figures and tables of the paper, from the committed results.

    python3 paper/make_figures.py

Reads benchmarks/results/{rooms_mixture,rooms_rays,trained_mixture,trained_mixture_even,real_mixture,overlap_mixture,kappa_mixture,kappa_zero,tree_builds,bias_mixture,ray_densities,noise_images,insertion,trained_insertion,capture_planning,light_directions,real_other,real_places,reach,convergence} and writes
paper/figures/*.pdf (.png for the images), paper/tables/*.tex and paper/numbers.tex, the numbers of the text. check_claims.py
tests what the text says about them.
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
from plot_convergence import AXIS, GRID, INK, INK_2, MUTED  # noqa: E402

RESULTS = ROOT / "benchmarks" / "results"
FIG, TAB = HERE / "figures", HERE / "tables"
BLUE, ORANGE, GREEN = "#2a78d6", "#eb6834", "#1baf7a"
ROOMS = {"room_lamps": "Lamps", "room_panels": "Panels", "room_window": "Window", "room_uplight": "Uplighter",
         "room_glow": "Glow"}
# How to select a Gaussian, with one MIS weight per Gaussian or per ray.
SELECT = {"mis_power": "power", "mis_power_M16": "power, resampled", "mis_tree": "light tree", "emitters": "emitters by threshold", "emitters_M16": "emitters, resampled",
          "comp_power": "compensated", "comp_power_M16": "compensated, resampled", "comp_tree": "compensated + tree"}
UNITS = {"": "one weight per Gaussian", "_ray": "one weight per ray"}
BASE = {"bsdf": "BSDF sampling", "bsdf_sto": "BSDF sampling, stochastic rays"}
# Directions from a mixture fitted to the arriving light, weighed at every point or the same everywhere; and with the same compensation and one weight per ray, Gaussians chosen by the light that arrives from them, or that they emit
OURS, EVEN, ARRIVAL, POWER = "mixture", "mixture_even", "comp_arrival_ray", "comp_power_ray"
METHODS = [*BASE] + [m + u for u in UNITS for m in SELECT if not (u and m.endswith("_M16"))] + [ARRIVAL, EVEN, OURS]
MAPS = {"map_ray": "one map per object", "maps_ray": "eight maps per object"}  # light samples are directions from a map of the light there
CHEAPER = {f"{OURS}_hybrid": "ours, stochastic bounce rays", f"{OURS}_sto": "ours, stochastic rays"}
# In the tables of the paper. The supplement has all.
SHOWN = ["bsdf", "mis_power", "mis_power_M16", "mis_tree", "emitters", "comp_power", "comp_power_M16", "emitters_ray", "comp_power_ray", ARRIVAL, EVEN, OURS, f"{OURS}_sto", "map_ray"]
# The captures of the real rooms that were trained from ordinary photos are a study of their own.
ALSO = {"real_mixture": ["real_other"]}


WORDS = "no one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen twenty".split()
# The study of the fused captures on another machine, with older methods only.
OTHER_MACHINE = "rooms_rays"
# The study in trained captures with other captures, trained the same way, on another machine, from before the mixture was weighed at every point.
TRAINED_AGAIN = "trained_mixture_even"


plt.rcParams.update({"font.size": 7.5, "axes.edgecolor": AXIS, "axes.labelcolor": INK_2, "text.color": INK,
                     "xtick.color": INK_2, "ytick.color": INK_2, "axes.linewidth": 0.6, "pdf.fonttype": 42,
                     "font.family": "sans-serif", "axes.spines.top": False, "axes.spines.right": False})


def table(name, file="table.csv"):
    with open(RESULTS / name / file) as f:
        return list(csv.DictReader(f))


def tree_scene(s):
    """What tree_builds calls a scene of the other studies: room_lamps/hdr, or (room, capture)."""
    return f"fused/{s}" if isinstance(s, str) else f"trained/{s[1]}/{'real_' * (s[0] in REAL)}{s[0]}_{s[1]}"


def with_tree(rows):
    """The light tree over all Gaussians as the text describes it, with binned splits. It was measured in a run of its own (tree_builds),
    because the other studies had built it with median splits. Its row is relative to BSDF sampling in that run."""
    found = {f"{f.parent.name}/{r['scene']}": r for f in sorted((RESULTS / "tree_builds").glob("*/table.csv")) for r in csv.DictReader(open(f)) if r["method"] == "mis_tree_cost"}
    for *s, m in [k for k in rows if k[-1] == "mis_tree"]:
        rows[(*s, m)] = found[tree_scene(s[0] if len(s) == 1 else tuple(s))]
    return rows


def sampling_rows(name="rooms_mixture"):
    rows = {(r["scene"], r["method"]): r for r in table(name)}
    return with_tree(rows) if name == "rooms_mixture" else rows


def seed_errors(name="rooms_mixture"):
    """(scene, method): {seed: error}"""
    out = defaultdict(dict)
    for r in table(name, "runs.csv"):
        out[r["scene"], r["method"]][int(r["seed"])] = float(r["relmse"])
    return out


def parts(folder, name):
    """The files of this name in all parts of a study"""
    return [f for d in (folder, *ALSO.get(folder, ())) for f in sorted((RESULTS / d).glob(f"*/{name}"))]


def lights_of(name):
    """scene: the report on its lights (overlap_study.py --look)"""
    f = RESULTS / name / "lights.json"
    return {k if "/" in k else k + "/hdr": v for k, v in json.loads(f.read_text()).items()} if f.is_file() else {}


def setup(name):
    """How a study was run: seconds per render, seeds, methods and so on. A study in parts was run the same way in all."""
    d = RESULTS / name
    runs = [json.loads(f.read_text()) for f in ([d / "run.json"] if (d / "run.json").is_file() else d.glob("*/run.json"))]
    assert len({(r["time"], r["seeds"]) for r in runs}) == 1, name
    return runs[0]


def number(v):
    return f"{v:.3f}" if v < 0.1 else f"{v:.2f}"


def ratio_lines(row, scenes, label=lambda m: m, more={}, key="ratio"):
    """Lines of a table of errors relative to BSDF sampling, row(scene, method), with more methods at the end.
    At equal time (key="ratio") or equal sample counts ("per_sample"). Methods without results are left out."""
    known = [m for m in [*METHODS, *MAPS, *more] if m in SHOWN and all(row(s, m) for s in scenes)]
    # Bold, at equal time: the lowest of all methods, also of those that are only in the supplement, and those whose interval reaches it. BSDF sampling, to which all
    # intervals are relative, has none of its own: it is bold where that of the lowest reaches 1.
    best = {s: min((float(row(s, m)["ratio"]), m) for m in (*METHODS, *MAPS, *CHEAPER) if row(s, m)) for s in scenes}
    bold = lambda s, m: key == "ratio" and (float(row(s, m)["lo"]) <= best[s][0] or m == "bsdf" and float(row(s, best[s][1])["hi"]) >= 1)
    cell = lambda s, m: (r"\textbf{%s}" if bold(s, m) else "%s") % number(float(row(s, m)[key]))
    line = lambda name, m: name + " & " + " & ".join(cell(s, m) for s in scenes) + r" \\"
    lines = [line(label(name), m) for m, name in BASE.items() if m in known]
    for u, title in UNITS.items():
        if any(m + u in known for m in SELECT):
            lines.append(rf"\multicolumn{{{1 + len(scenes)}}}{{@{{}}l}}{{\emph{{MIS, {title}}}}} \\")
            lines += [line(r"\quad " + label(SELECT[m]), m + u) for m in SELECT if m + u in known]
            lines += [line(r"\quad " + label("compensated, by arriving light"), ARRIVAL), line(r"\quad directions from a mixture", EVEN), line(r"\quad weighed at every point \emph{(ours)}", OURS)] if u and OURS in known else []
    lines += [line(r"\quad " + name, m) for m, name in more.items() if m in known]
    if any(m in known for m in MAPS):
        lines.append(rf"\multicolumn{{{1 + len(scenes)}}}{{@{{}}l}}{{\emph{{MIS, maps of the light at the objects}}}} \\")
        lines += [line(r"\quad " + name, m) for m, name in MAPS.items() if m in known]
    return lines


def fig_overview():
    """All captures at a glance: the methods that matter, relative to BSDF sampling at equal time."""
    fused, trained, real = sampling_rows(), trained_rows("trained_mixture")[0], trained_rows("real_mixture")[0]
    kinds = [("idealized", BLUE, "o", {s: {m: r for (x, m), r in fused.items() if x == s} for s in dict.fromkeys(k[0] for k in fused)}, lambda s: s.endswith("/hdr")),
             *((name, color, marker, {s: {m: r for (*x, m), r in rows.items() if tuple(x) == s} for s in dict.fromkeys(k[:2] for k in rows)}, lambda s: s[1] == "complete-hdr")
               for name, color, marker, rows in (("trained", ORANGE, "s", trained), ("real rooms", GREEN, "^", real)))]
    shown = {"mis_power": "power,\nstandard MIS", "mis_power_M16": "power,\nresampled", "mis_tree": "light tree", "emitters_ray": "emitters by\nthreshold", "map_ray": "maps at\nthe objects", POWER: "compensated,\nper ray", OURS: "ours"}
    fig, axes = plt.subplots(1, 2, figsize=(3.4, 2.45), sharey=True)
    for ax, hdr in zip(axes, (True, False)):
        some = [(color, marker, rows[s]) for _, color, marker, rows, is_hdr in kinds for s in rows if is_hdr(s) == hdr]
        for i, m in enumerate(shown):
            for j, (color, marker, row) in enumerate(some):
                if m not in row:
                    continue
                ax.plot(float(row[m]["ratio"]), i + 0.76 * ((j + 0.5) / len(some) - 0.5), marker, color=color, ms=3.0, mec="white", mew=0.3, zorder=3)
        ax.axhspan(len(shown) - 1.5, len(shown) - 0.5, color=GRID, alpha=0.5, lw=0, zorder=0)
        ax.axvline(1, color=AXIS, lw=0.8, zorder=1)
        ax.set_xscale("log")
        ax.set_xlim(0.005, 4)
        ax.set_xticks([0.01, 0.1, 1], ["0.01", "0.1", "1"])
        ax.minorticks_off()
        ax.set_title(f"{len(some)} captures, HDR" if hdr else f"{len(some)}, clipped or ordinary", fontsize=6.8, loc="left", pad=3)
        ax.grid(axis="x", color=GRID, lw=0.5)
        ax.tick_params(length=0)
        ax.set_ylim(len(shown) - 0.5, -0.5)
    axes[0].set_yticks(range(len(shown)), list(shown.values()), linespacing=0.95)
    fig.supxlabel("relMSE relative to BSDF sampling (log scale)", fontsize=7, color=INK_2, x=0.64, y=0.012)
    handles = [plt.Line2D([], [], color=c, marker=k, ls="", ms=4, mec="white", mew=0.4, label=name) for name, c, k, *_ in kinds]
    fig.legend(handles=handles, loc="upper center", ncols=3, frameon=False, fontsize=6.8, handletextpad=0.2, columnspacing=1.4, borderpad=0, bbox_to_anchor=(0.62, 1.0))
    fig.tight_layout(pad=0.3, w_pad=0.6, rect=(0, 0.025, 1, 0.945))
    fig.savefig(FIG / "overview.pdf", metadata={"CreationDate": None})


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


def fig_densities():
    """Why one weight per Gaussian fails, and why samples of the Gaussians miss the rim: the densities of the directions across a lamp of 1000 of them."""
    d = np.genfromtxt(RESULTS / "ray_densities" / "lamps_1000.csv", delimiter=",", names=True)
    fig, (top, ax) = plt.subplots(2, 1, figsize=(3.4, 2.05), sharex=True, height_ratios=(1, 9))
    top.imshow(d["light"][None] / d["light"].max(), extent=(-6, 6, 0, 1), cmap="gray", vmin=0, vmax=1, aspect="auto", interpolation="nearest")
    top.text(6.25, 0.5, "the lamp, as seen\nfrom the objects", va="center", fontsize=6.8, color=INK, linespacing=1.0)
    top.add_patch(plt.Rectangle((-6, 0), 12, 1, fill=False, ec=AXIS, lw=0.8, clip_on=False))
    top.set_yticks([])
    top.spines[["left", "bottom"]].set_visible(False)
    top.tick_params(length=0)
    for name in (k for k in d.dtype.names if k.startswith("gaussian_")):
        ax.plot(d["degrees"], d[name], color=MUTED, lw=0.5, alpha=0.55, zorder=2)
    ax.plot(d["degrees"], d["bsdf"], color=ORANGE, lw=1.8, zorder=3)
    ax.plot(d["degrees"], d["all"], color=BLUE, lw=1.8, zorder=3)
    ax.plot(d["degrees"], d["mixture"], color=GREEN, lw=1.8, zorder=4)
    ax.set_yscale("log")
    ax.set_ylim(0.004, 400)
    ax.set_xlim(-6, 10.9)
    ax.set_xticks([-5, -2.5, 0, 2.5, 5], ["$-5$°", "$-2.5$°", "0°", "2.5°", "5°"])
    ax.set_yticks([0.01, 1, 100], ["0.01", "1", "100"])
    ax.minorticks_off()
    ax.set_ylabel("density (1/sr)")
    ax.set_xlabel("direction, from the center of the lamp", x=0.36)
    ax.tick_params(length=0)
    ax.grid(axis="y", color=GRID, lw=0.5)
    for x, y, text in ((1.35, 210, "samples of all 1000 Gaussians"), (4.75, 14, "of the mixture (ours)"), (6.25, d["bsdf"][-1], "of the BSDF"), (6.25, 0.022, "of single Gaussians\n(40 of them)")):
        ax.text(x, y, text, va="center", fontsize=6.8, color=INK, linespacing=1.05)
    fig.tight_layout(pad=0.3, h_pad=0.15)
    fig.savefig(FIG / "densities.pdf", metadata={"CreationDate": None})


def fig_directions():
    """Where the light of the lecture room comes from, seen from the objects, and where light samples go (light_directions.py)."""
    f = RESULTS / "light_directions" / "real_lectureroom_complete-hdr.npz"
    if not f.is_file():
        return print("no maps of the directions; skipping their figure")
    d = np.load(f)
    size = d["light"].shape[0]
    u = (np.arange(size) + 0.5) / size * 2 - 1
    r = np.hypot(*np.meshgrid(u, u))
    disc = np.clip((1 - r) * size / 2, 0, 1)
    srgb = lambda v: np.where(v <= 0.0031308, 12.92 * v, 1.055 * np.maximum(v, 1e-9) ** (1 / 2.4) - 0.055)
    blues = matplotlib.colors.LinearSegmentedColormap.from_list("blues", ["#ffffff", "#cfe0f6", "#7fb0ea", BLUE, "#174a8c", "#06182f"])
    scale = matplotlib.colors.LogNorm(0.03, 100)
    light = d["light"].astype(float)
    light /= light.sum() * 2 * np.pi / (r < 1).sum()  # as a density
    shown = [(None, "View from the objects"), (light, "Light above the mean"), (d["power"], "Samples: lights by power"), (d["mixture"], "Samples: our mixture"), (d["weighed"], "for a point facing left")]
    fig, axes = plt.subplots(1, 5, figsize=(7.1, 1.6))
    for ax, (v, title) in zip(axes, shown):
        rgb = srgb(np.clip(d["view"].astype(float), 0, 1)) if v is None else blues(scale(np.maximum(v.astype(float), 1e-6)))[..., :3]
        ax.imshow(np.dstack([rgb, disc]), interpolation="antialiased")
        ax.set_axis_off()
        ax.set_title(title, fontsize=7, pad=2)
        if v is not None:
            ax.add_patch(plt.Circle((size / 2 - 0.5, size / 2 - 0.5), size / 2, fill=False, ec=AXIS, lw=0.6, clip_on=False))
    fig.subplots_adjust(left=0.002, right=0.925, bottom=0.01, top=0.9, wspace=0.04)
    bar = fig.colorbar(matplotlib.cm.ScalarMappable(scale, blues), cax=fig.add_axes([0.938, 0.12, 0.011, 0.66]))
    bar.set_ticks([0.1, 1, 10, 100], labels=["0.1", "1", "10", "100"])
    bar.ax.minorticks_off()
    bar.ax.tick_params(length=2, labelsize=6.5, pad=2)
    bar.outline.set_linewidth(0.4)
    bar.ax.set_title("1/sr", fontsize=6.5, pad=3)
    fig.savefig(FIG / "directions.pdf", dpi=300, metadata={"CreationDate": None})


def fig_noise():
    """One render per method after the same time (noise_images.py), in the trained capture of a room if there is one."""
    folders = [next(d for c in ("complete-hdr", "hdr") for d in [RESULTS / "noise_images" / f"{room}_{c}"] if (d / "errors.json").is_file())
               for room in ("room_lamps", "room_window", "room_uplight")]
    cols = {"bsdf": "BSDF sampling", "mis_power": "Selection by power", "mis_power_M16": "Power, resampled", "emitters_ray": "Emitter threshold", "map_ray": "Maps of the light",
            OURS: "Ours", "reference": "Reference"}
    shape = plt.imread(folders[0] / "reference.png").shape
    height = 7.1 / len(cols) * shape[0] / shape[1]
    fig, axes = plt.subplots(len(folders), len(cols), figsize=(7.1, height * len(folders) + 0.16), squeeze=False)
    for i, d in enumerate(folders):
        errors = json.loads((d / "errors.json").read_text())
        for j, (m, label) in enumerate(cols.items()):
            axes[i][j].imshow(plt.imread(d / f"{m}.png"), interpolation="nearest", aspect="auto")
            axes[i][j].set_axis_off()
            if i == 0:
                axes[i][j].set_title(label, fontsize=7, loc="left", pad=3)
            text = f"{errors[m]:#.2g}" if m in errors else ROOMS["_".join(d.name.split("_")[:2])] + (", trained" if "complete" in d.name else "")
            axes[i][j].text(0.98, 0.04, text, transform=axes[i][j].transAxes, ha="right", fontsize=6.5, color="white",
                            bbox=dict(facecolor="black", alpha=0.55, lw=0, pad=1.2))
    fig.subplots_adjust(left=0.002, right=0.998, bottom=0.004, top=1 - 0.16 / (height * len(folders) + 0.16), wspace=0.02, hspace=0.03)
    fig.savefig(FIG / "noise.png", dpi=450)


def fig_insertion():
    """Objects in trained captures: the pictures that insertion_study.py saved."""
    rooms = [r for r in ROOMS if (RESULTS / "trained_insertion" / r / "pictures" / f"{r}_truth.png").is_file()]
    if not rooms:
        return print("no pictures of trained captures with objects; skipping the image grid")
    cols = [("truth", "Ground truth"), ("complete-hdr_field", "Trained capture + objects"), ("complete-hdr_field_composite", "+ relit capture (ours)"),
            ("complete-hdr_envmap_composite", "Environment map"), ("complete_field_composite", "Ours, ordinary photos")]
    part = slice(45, 250), slice(5, 395)  # the objects and what they shade
    height = 7.1 / len(cols) * (part[0].stop - part[0].start) / (part[1].stop - part[1].start)
    fig, axes = plt.subplots(len(rooms), len(cols), figsize=(7.1, height * len(rooms) + 0.16), squeeze=False)
    for i, room in enumerate(rooms):
        for j, (name, label) in enumerate(cols):
            axes[i][j].imshow(plt.imread(RESULTS / "trained_insertion" / room / "pictures" / f"{room}_{name}.png")[part], interpolation="nearest", aspect="auto")
            axes[i][j].set_axis_off()
            if i == 0:
                axes[i][j].set_title(label, fontsize=7, loc="left", pad=3)
    fig.subplots_adjust(left=0.002, right=0.998, bottom=0.004, top=1 - 0.16 / (height * len(rooms) + 0.16), wspace=0.02, hspace=0.03)
    fig.savefig(FIG / "insertion.png", dpi=450)


def fig_real():
    """Fig. 1, the real rooms side by side: the capture with the dragon, a photo, and what three methods give after the same time (real_rooms.py --steps pictures --dragon)."""
    pictures, noise = RESULTS / "real_mixture", lambda room: RESULTS / "noise_images" / f"real_{room}_complete-hdr_dragon"
    if not all((pictures / r / "relit_dragon.png").is_file() and (noise(r) / "errors.json").is_file() for r in REAL):
        return print("no pictures of the dragon in the real rooms; keeping Fig. 1")
    shown = {"bsdf": "BSDF", "mis_power": "MIS", OURS: "ours"}
    gap, between, title = 0.025, 0.09, 0.15  # inches
    wide = (7.1 - 2 * between) / 3
    w = (wide - (len(shown) - 1) * gap) / len(shown)
    high, low = 0.61 * wide, 0.75 * w
    height = title + high + gap + low
    fig = plt.figure(figsize=(7.1, height))

    def cell(path, x, y, w, h, text="", frame=False, part=0.5):
        """A picture, cut to its place. part: how much of what is cut away goes from the top"""
        ax = fig.add_axes([x / 7.1, 1 - (y + h) / height, w / 7.1, h / height], xticks=[], yticks=[])
        image = plt.imread(path)
        rows, cols = image.shape[:2]
        r, c = min(rows, round(cols * h / w)), min(cols, round(rows * w / h))
        top, left = round((rows - r) * part), (cols - c) // 2
        ax.imshow(image[top:top + r, left:left + c], interpolation="antialiased", aspect="auto")
        ax.spines[:].set(visible=frame, color="white", linewidth=1)
        if text:
            ax.text(0.98, 0.03, text, transform=ax.transAxes, ha="right", fontsize=5.8, color="white", bbox=dict(facecolor="black", alpha=0.5, lw=0, pad=0.9))

    for i, room in enumerate(REAL):
        errors, left = json.loads((noise(room) / "errors.json").read_text()), i * (wide + between)
        cell(pictures / room / "relit_dragon.png", left, title, wide, high)
        cell(pictures / room / "photo.png", left + 0.72 * wide - 0.04, title + high - 0.21 * wide - 0.04, 0.28 * wide, 0.21 * wide, "photograph", frame=True)
        for k, (m, label) in enumerate(shown.items()):
            cell(noise(room) / f"{m}.png", left + k * (w + gap), title + high + gap, w, low, f"{label} {errors[m]:#.2g}")
        fig.text(left / 7.1, 1 - 0.105 / height, REAL[room], fontsize=7.5, color=INK, va="center")
    fig.savefig(FIG / "real.png", dpi=450)


def real_objects():
    """The folder with the photos of real objects in a room of our own, and of virtual ones in its captures (own_room.py --steps compare). None if there are none."""
    return next((d for d in sorted((RESULTS / "real_objects").glob("*")) if (d / "table.csv").is_file()), None)


def objects_numbers():
    """Macros: how bright the virtual objects are, and the table around them, relative to the photos of the real ones: ObjectsWhiteHdr, ..., ObjectsTableBareHdr (the table without our relighting). And how
    far off they are in percent, ObjectsErrWhiteHdr, ...: the root of the relMSE of blocks of 4 x 4 pixels, for the table the median error of how much light the objects take from it or add."""
    if not (folder := real_objects()):
        return {}
    rows = list(csv.DictReader(open(folder / "table.csv")))
    out = {"ObjectsPhotos": WORDS[len({r["photo"] for r in rows})]}
    for capture, kind in (("complete-hdr", "Hdr"), ("complete", "Ordinary")):
        for part, name in (("white ball", "White"), ("box", "Box"), ("silver ball", "Silver"), ("table, relit", "Table"), ("table, as captured", "TableBare")):
            if q := [r for r in rows if r["capture"] == capture and r["part"] == part]:
                bright, error = (np.average([float(r[k]) for r in q], weights=[float(r["pixels"]) for r in q]) for k in ("brightness", "error"))
                out |= {f"Objects{name}{kind}": f"{bright:.2f}", f"ObjectsErr{name}{kind}": f"{100 * (error if 'table' in part else error ** 0.5):.0f}"}
    return out


def fig_objects():
    """Two of the photos of the real objects, and the same views of the captures with virtual ones in their place."""
    if not (folder := real_objects()):
        return print("no photos of real objects; no figure of them")
    strips = [plt.imread(f) for f in sorted(folder.glob("objects_*.png"))[:2]]
    high, wide = strips[0].shape[0], strips[0].shape[0] * 4 // 3
    titles = ["Photograph", "Ours, HDR photos", "Ours, ordinary photos"][:strips[0].shape[1] // wide]
    part = slice(round(0.1 * high), round(0.9 * high)), slice(round(0.1 * wide), round(0.9 * wide))  # the objects are in the middle
    height = 3.33 / len(titles) * 3 / 4
    fig, axes = plt.subplots(len(strips), len(titles), figsize=(3.33, height * len(strips) + 0.16), squeeze=False)
    for i, strip in enumerate(strips):
        for k, title in enumerate(titles):
            axes[i][k].imshow(strip[:, k * wide:(k + 1) * wide][part], interpolation="antialiased", aspect="auto")
            axes[i][k].set_axis_off()
            if i == 0:
                axes[i][k].set_title(title, fontsize=7, loc="left", pad=3)
    fig.subplots_adjust(left=0.002, right=0.998, bottom=0.004, top=1 - 0.16 / (height * len(strips) + 0.16), wspace=0.02, hspace=0.03)
    fig.savefig(FIG / "objects.png", dpi=450)


def fig_places():
    """The objects at other places of the real rooms (real_rooms.py --steps places): every place, a few methods."""
    runs = errors_in_parts("real_places")
    spots = list(dict.fromkeys(k[0] for k in runs))
    if not spots:
        return print("no results at other places; skipping their figure")
    shown = {"mis_power": "power, standard MIS", "mis_power_M16": "power, resampled", "emitters_ray": "emitters by threshold", "map_ray": "maps at the objects", POWER: "compensated, one\nweight per ray", OURS: "ours"}
    look = dict(zip(REAL, ((BLUE, "o"), (ORANGE, "s"), (GREEN, "^"))))
    fig, ax = plt.subplots(figsize=(3.4, 1.75))
    for i, m in enumerate(shown):
        for j, s in enumerate(spots):
            color, marker = look[s.split("/")[0]]
            v, lo, hi = compare(runs, (s,), m, "bsdf")
            y = i + 0.72 * ((j + 0.5) / len(spots) - 0.5)
            ax.plot([lo, hi], [y, y], color=color, lw=0.9, alpha=0.55, solid_capstyle="round", zorder=2)
            ax.plot(v, y, marker, color=color, ms=3.6, mec="white", mew=0.4, zorder=3)
    ax.axhspan(len(shown) - 1.5, len(shown) - 0.5, color=GRID, alpha=0.5, lw=0, zorder=0)
    ax.axvline(1, color=AXIS, lw=0.8, zorder=1)
    ax.set_xscale("log")
    ticks = [x for x in (0.02, 0.05, 0.1, 0.2, 0.5, 1, 2) if ax.get_xlim()[0] <= x <= ax.get_xlim()[1]]
    ax.set_xticks(ticks, [f"{x:g}" for x in ticks])
    ax.minorticks_off()
    ax.set_yticks(range(len(shown)), list(shown.values()))
    ax.set_ylim(len(shown) - 0.5, -0.5)
    ax.tick_params(length=0)
    ax.grid(axis="x", color=GRID, lw=0.5)
    ax.set_xlabel("relMSE relative to BSDF sampling (log scale)", fontsize=7)
    handles = [plt.Line2D([], [], color=c, marker=k, ls="", ms=4, mec="white", mew=0.4, label=REAL[r]) for r, (c, k) in look.items() if any(s.startswith(r + "/") for s in spots)]
    fig.legend(handles=handles, loc="upper center", ncols=len(handles), frameon=False, fontsize=6.8, handletextpad=0.2, columnspacing=1.4, borderpad=0, bbox_to_anchor=(0.5, 1.0))
    fig.tight_layout(pad=0.3, rect=(0, 0, 1, 0.93))
    fig.savefig(FIG / "places.pdf", metadata={"CreationDate": None})


def fig_convergence():
    """The error over the time of a render, in one idealized capture and one real room (field_study.py with several --time)."""
    runs = errors_in_parts("convergence")
    if not runs:
        return print("no results over time; skipping their figure")
    at = lambda scene: float(scene.split("/")[0].split("-")[1][:-1])
    shown = {"bsdf": ("BSDF sampling", ORANGE, "-"), "mis_power": ("power, standard MIS", MUTED, "-"), "mis_power_M16": ("power, resampled", MUTED, (0, (3, 1.5))),
             "map_ray": ("maps at the objects", BLUE, "-"), OURS: ("ours", GREEN, "-")}
    rooms = {"lamps": "Lamps, idealized", "lectureroom": "Lecture room"}
    fig, axes = plt.subplots(1, 2, figsize=(3.4, 1.6), sharey=True)
    for ax, (room, title) in zip(axes, rooms.items()):
        ends = {}
        for m, (label, color, dash) in shown.items():
            x, y = np.array(sorted((at(k[0]), np.mean(list(v.values()))) for k, v in runs.items() if k[0].startswith(room + "-") and k[1] == m)).T
            ax.plot(x, y, color=color, ls=dash, lw=1.8 if m == OURS else 1.3, marker="o", ms=3, mec="white", mew=0.4, zorder={OURS: 4, "bsdf": 3}.get(m, 2))
            ends[label] = x[-1], y[-1]
        ax.set_xscale("log")
        ax.set_yscale("log")
        ax.set_xticks(x, [f"{t:g}" for t in x])
        ax.minorticks_off()
        ax.tick_params(length=0)
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.set_title(title, fontsize=7, loc="left", pad=3)
    axes[0].set_ylabel("relMSE")
    # The lines are named at their ends on the right, spread out where they are close
    low, high = np.log10(axes[1].get_ylim())
    spots = sorted(ends.items(), key=lambda e: e[1][1])
    y = [np.log10(v[1]) for _, v in spots]
    for i in range(1, len(y)):
        y[i] = max(y[i], y[i - 1] + 0.085 * (high - low))
    for (label, (x_end, _)), v in zip(spots, y):
        axes[1].annotate(label, (x_end, 10 ** v), xytext=(5, 0), textcoords="offset points", va="center", fontsize=6.5, color=INK, annotation_clip=False)
    fig.supxlabel("seconds per render", fontsize=7, color=INK_2, x=0.42, y=0.012)
    fig.tight_layout(pad=0.3, w_pad=1.2, rect=(0, 0, 0.99, 1))
    fig.savefig(FIG / "convergence.pdf", metadata={"CreationDate": None})


def insertion_rows():
    """(room, input, lighting): row, in the fused captures (input hdr, ldr) and in the trained ones (complete-hdr, complete, complete-plain)."""
    files = [RESULTS / "insertion" / "table.csv", *(RESULTS / "trained_insertion").glob("room_*/table.csv")]
    return {(r["capture"], r["input"], r["lighting"]): r for f in files for r in csv.DictReader(open(f))}


def tex_tables():
    rows = sampling_rows()
    scenes = [f"{r}/hdr" for r in ROOMS] + [f"{r}/ldr" for r in list(ROOMS)[:4]]
    for key, name in (("ratio", "sampling"),):
        lines = [r"\begin{tabular}{@{}l" + "r" * len(scenes) + "@{}}", r"\toprule",
                 r" & \multicolumn{5}{c}{HDR capture} & \multicolumn{4}{c}{Clipped (LDR) capture} \\",
                 r"\cmidrule(lr){2-6}\cmidrule(lr){7-10}",
                 " & " + " & ".join(ROOMS[s.split("/")[0]] for s in scenes) + r" \\", r"\midrule",
                 *ratio_lines(lambda s, m: rows.get((s, m)), scenes, more=CHEAPER, key=key)]
        (TAB / f"{name}.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")

    # The lamps as N overlapping Gaussians each; the first scene is the fused capture itself.
    o, met = sampling_rows("overlap_mixture"), lights_of("overlap_mixture")
    cases = list(dict.fromkeys(x[0] for x in o))
    lines = [r"\begin{tabular}{@{}lrrrr@{}}", r"\toprule", r" & discs & " + " & ".join(rf"$N={c.split('/')[0].split('_')[1]}$" for c in cases[1:]) + r" \\", r"\midrule",
             "lights on a ray & " + " & ".join(f"{met[c]['per_ray']:.0f}" for c in cases) + r" \\"]
    for m, label in (("comp_power", UNITS[""]), ("comp_power_M16", r"\quad resampled"), (POWER, UNITS["_ray"]), (ARRIVAL, r"\quad by arriving light"), (EVEN, r"\quad from a mixture"), (OURS, r"\quad the same, weighed \emph{(ours)}"), ("map_ray", "one map per object")):
        if (cases[-1], m) in o:
            lines.append(rf"{label} & " + " & ".join(number(float(o[c, m]["ratio"])) for c in cases) + r" \\")
    (TAB / "overlap.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")

    ins = insertion_rows()
    fused = {("hdr", "field"): "Field (ours)", ("hdr", "envmap"): "Environment map", ("hdr", "bright"): "Bright Gaussians only",
             ("hdr", "points_64"): "64 point lights", ("hdr", "points_1024"): "1024 point lights",
             ("ldr", "field"): "Field, clipped capture", ("ldr", "envmap"): "Environment map, clipped"}
    trained = {("complete-hdr", "field"): "Field (ours), HDR photos", ("complete-hdr", "envmap"): "Environment map, HDR photos",
               ("complete", "field"): "Field, ordinary photos", ("complete", "envmap"): "Environment map, ordinary photos", ("complete-plain", "field"): "Field, plain 3DGS"}
    rooms = [r for r in ROOMS if (r, "hdr", "field") in ins]
    cell = lambda r, case: f"{float(ins[(r, *case)]['object_relmse']):.3f} & {float(ins[(r, *case)]['influence_ratio_rmse']):.2f}" if (r, *case) in ins else "& "
    lines = [r"\begin{tabular}{@{}l" + "rr" * len(rooms) + "@{}}", r"\toprule",
             " & " + " & ".join(rf"\multicolumn{{2}}{{c}}{{{ROOMS[r]}}}" for r in rooms) + r" \\",
             " & " + " & ".join("obj. & infl." for _ in rooms) + r" \\", r"\midrule",
             "Ignoring the objects & " + " & ".join(f"-- & {float(ins[(r, 'hdr', 'field')]['influence_no_relighting']):.2f}" for r in rooms) + r" \\"]
    for title, label in (("Fused captures", fused), ("Trained captures", trained)):
        if any((r, *case) in ins for r in rooms for case in label):
            lines.append(rf"\multicolumn{{{1 + 2 * len(rooms)}}}{{@{{}}l}}{{\emph{{{title}}}}} \\")
            lines += [rf"\quad {text} & " + " & ".join(cell(r, case) for r in rooms) + r" \\" for case, text in label.items() if any((r, *case) in ins for r in rooms)]
    (TAB / "insertion.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")


REAL = {"classroom": "Classroom", "conference": "Conference room", "lectureroom": "Lecture room"}
TRAINED = {"complete-hdr": "HDR", "complete": "ordinary", "complete-plain": "plain"}
SHORT = {"BSDF sampling, stochastic rays": "BSDF, stochastic", "emitters by threshold": "emitters", "compensated": "comp.", "compensated, resampled": "comp., resampled", "compensated + tree": "comp.\\ + tree",
         "compensated, by arriving light": "comp., by arriving light"}


def trained_rows(folder):
    """(room, capture, method): its row and its error for every seed, for the
    captures trained by 3DGS (trained_rooms.py --steps noise)."""
    rows, runs = {}, defaultdict(dict)
    for f in parts(folder, "table.csv"):
        for r in csv.DictReader(open(f)):
            rows[f.parent.name, r["scene"].split("/")[0], r["method"]] = r
        for r in csv.DictReader(open(f.with_name("runs.csv"))):
            runs[f.parent.name, r["scene"].split("/")[0], r["method"]][int(r["seed"])] = float(r["relmse"])
    return with_tree(rows) if folder in ("trained_mixture", "real_mixture") else rows, runs


def errors_in_parts(folder):
    """(part/scene, method): {seed: error}, for a study in parts, those that are finished"""
    out = defaultdict(dict)
    for f in sorted((RESULTS / folder).glob("*/runs.csv")):
        if f.with_name("table.csv").is_file():
            for r in csv.DictReader(open(f)):
                out[f"{f.parent.name}/{r['scene']}", r["method"]][int(r["seed"])] = float(r["relmse"])
    return out


def compare(runs, scene, a, b):
    """The error of method a relative to b at equal time, with its 95% interval over paired seeds."""
    x, y = (np.array([runs[(*scene, m)][s] for s in sorted(runs[(*scene, m)])]) for m in (a, b))
    i = np.random.default_rng(0).integers(len(x), size=(10000, len(x)))
    return (x.mean() / y.mean(), *np.percentile(x[i].mean(1) / y[i].mean(1), [2.5, 97.5]))


def trained_lights(folder="trained_mixture"):
    """(room, capture): the report on its lights. per_ray is the number of light-sampled Gaussians on the ray of a light sample."""
    return {(f.parent.name, c): v for f in parts(folder, "lights.json") for c, v in json.loads(f.read_text()).items()}


def trained_table(folder="trained_mixture", names=ROOMS, out="trained"):
    """The main comparison again, in trained captures, and the numbers for the text."""
    rows, runs = trained_rows(folder)
    rooms = [r for r in names if any(k[0] == r for k in rows)]
    if not rooms:
        return print(f"no results in {folder}; skipping its table")
    scenes = [(r, c) for r in rooms for c in TRAINED if (r, c, "bsdf") in rows]
    ends = np.cumsum([sum(s[0] == r for s in scenes) for r in rooms])
    wide = len(scenes) > 6  # over both columns of the page, with full names
    lights = trained_lights(folder)
    lines = [r"\begin{tabular}{@{}l" + "r" * len(scenes) + "@{}}", r"\toprule",
             " & " + " & ".join(rf"\multicolumn{{{sum(s[0] == r for s in scenes)}}}{{c}}{{{names[r]}}}" for r in rooms) + r" \\",
             "".join(rf"\cmidrule(lr){{{a + 2}-{b + 1}}}" for a, b in zip([0, *ends], ends)),
             " & " + " & ".join(TRAINED[c] for _, c in scenes) + r" \\", r"\midrule",
             *(["lights on a ray & " + " & ".join(f"{lights[s]['per_ray']:.0f}" for s in scenes) + r" \\"] if all(s in lights for s in scenes) else []),
             *ratio_lines(lambda s, m: rows.get((*s, m)), scenes, *((str, CHEAPER) if wide else (lambda m: SHORT.get(m, m),)))]
    (TAB / f"{out}.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")
    print(f"{folder}, error at equal time [95% interval]:")
    pairs = [(m, "bsdf") for m in METHODS[1:]] + [("comp_power", "mis_power"), ("comp_tree", "mis_tree"), ("comp_power", "emitters"), ("comp_tree", "comp_power")]
    pairs += [(POWER, x) for x in ("comp_power", "mis_power_ray", "comp_tree_ray")] + [(EVEN, ARRIVAL)] + [(OURS, x) for x in (EVEN, "bsdf_sto", POWER, "mis_power", "emitters_ray", "comp_tree_ray")]
    pairs += [(f"{OURS}_sto", x) for x in ("bsdf_sto", OURS)] + [(f"{OURS}_hybrid", OURS)]
    for a, b in pairs:
        if all((*s, m) in rows for s in scenes for m in (a, b)):
            print(f"  {a + ' / ' + b:32s}" + "  ".join("{:.2f} [{:.2f}, {:.2f}]".format(*compare(runs, s, a, b)) for s in scenes))
    print("  " + "samples per pixel".ljust(32) + "  ".join(f"{s[0].removeprefix('room_')} {s[1]}" for s in scenes))
    for m in METHODS:
        if (*scenes[0], m) in rows:
            print(f"  {m:32s}" + "  ".join(f"{float(rows[(*s, m)]['spp']):.0f}".ljust(17) for s in scenes))


def candidate_errors(base=None):
    """scene: {number of candidates: error}, of resampled light samples with our compensation relative to ours"""
    runs = {k: v for k, v in errors_in_parts("resampling_settings").items() if "_compensated" in k[0]}
    return {s.split("/", 1)[1]: {n: compare(runs, (s,), f"comp_power_M{n}", base or OURS)[0] for n in (4, 16, 64)} for s in dict.fromkeys(k[0] for k in runs)}


def bias_results():
    """Of bias_check.py: every capture, and the repetitions of those whose interval misses 1"""
    return ({f.stem: json.loads(f.read_text()) for f in sorted((RESULTS / folder).glob("*.json"))} for folder in ("bias_mixture", "bias_mixture_again"))


def point_results():
    """Of point_check.py: the light at single places, for each capture, and the repetitions of those in doubt"""
    return ({f.stem: json.loads(f.read_text())["places"] for f in sorted((RESULTS / folder).glob("*.json"))} for folder in ("bias_points", "bias_points_again"))


def study_numbers():
    """The numbers of Sec. 6.1 to 6.4, the abstract and the conclusion. a/b: the error of method a relative to b at equal time."""
    two, times = lambda v: f"{v:.2f}", lambda v: f"{v:.0f}" if v >= 9.95 else f"{v:.1f}"
    gmean = lambda v: float(np.exp(np.mean(np.log(v))))
    hdr, ldr = [f"{r}/hdr" for r in ROOMS], [f"{r}/ldr" for r in list(ROOMS)[:4]]
    lamps, panels, window, uplight, glow = hdr
    rows, seeds = sampling_rows(), seed_errors()
    ratio = lambda s, a, b="bsdf": compare(seeds, (s,), a, b)[0]
    trees = errors_in_parts("tree_builds")
    tree = lambda s, a="mis_tree_cost", b="bsdf": compare(trees, (tree_scene(s),), a, b)[0]
    best = {s: min(v.values()) for s, v in candidate_errors().items()}  # resampling with our compensation and the best number of candidates, relative to ours
    out = {}

    def span(name, a, b, scenes=(*hdr, *ldr)):
        v = [ratio(s, a, b) for s in scenes]
        out[name + "Low"], out[name + "High"] = two(min(v)), two(max(v))

    ours = OURS
    out |= {"Gain" + n: times(1 / ratio(s, ours)) for n, s in (("Lamps", lamps), ("Panels", panels), ("Window", window), ("Uplighter", uplight))}
    out["OursGlow"] = two(ratio(glow, ours))
    out["GainGlow"] = times(1 / ratio(glow, ours))
    out |= {"OursClippedLamps" + n: two(v) for n, v in zip(("", "Low", "High"), compare(seeds, (ldr[0],), ours, "bsdf"))}
    out["OursClippedLampsSample"] = two(float(rows[ldr[0], ours]["per_sample"]))
    out["ClippedLampsBest"] = f"{100 * (1 - min(ratio(ldr[0], a) for s, a in rows if s == ldr[0])):.0f}"
    # The exceptions are named in the text; check_claims.py tests that there are no others.
    eight = [s for s in (*hdr, *ldr) if s != ldr[0]]
    span("Ours", ours, "bsdf", eight)
    span("Standard", ours, "mis_power", eight)
    span("Comp", "comp_power", "mis_power")
    span("CompRay", POWER, "mis_power_ray")
    span("Ray", POWER, "comp_power", [s for s in eight if s != ldr[2]])
    out |= {"RayClipped" + n: two(ratio(s, POWER, "comp_power")) for n, s in (("Lamps", ldr[0]), ("Window", ldr[2]))}
    span("Arrival", ARRIVAL, POWER)
    span("Even", EVEN, POWER)
    span("Weigh", ours, EVEN)
    span("Mixture", ours, POWER)
    out |= {"Third" + ("" if s in hdr else "Clipped") + ROOMS[s.split("/")[0]]: two(ratio(s, ours, POWER)) for s in (*hdr, *ldr)}
    v = [float(rows[s, ours]["per_sample"]) / float(rows[s, POWER]["per_sample"]) for s in (*hdr, *ldr)]
    out |= {"ThirdSampleLow": two(min(v)), "ThirdSampleHigh": two(max(v))}
    if (lamps, "mis_power_M16") in seeds:
        span("Resampled", "mis_power_M16", "mis_power")
        span("ResampledSmall", "mis_power_M16", "mis_power", (lamps, panels))
    out["RayPlainLamps"] = two(ratio(ldr[0], "mis_power_ray", "mis_power"))
    out["TreeGlow"] = two(tree(glow))
    out["TreeMax"] = f"{max(map(tree, hdr + ldr)):.1f}"
    v = [tree(s, "comp_tree", "mis_tree_cost") for s in hdr + ldr]
    out |= {"TreeCompLow": two(min(v)), "TreeCompHigh": two(max(v))}
    span("TreeOurs", "comp_tree_ray", POWER)
    out |= {"TreeGaussian" + n: two(ratio(s, "comp_tree", "comp_power")) for n, s in (("Lamps", lamps), ("Panels", panels))}
    span("Emitters", ours, "emitters_ray", [f"{r}/{k}" for r in list(ROOMS)[:3] for k in ("hdr", "ldr")])
    out |= {"Emitters" + n: two(ratio(s, ours, "emitters_ray")) for n, s in (("Uplighter", uplight), ("ClippedUplighter", ldr[3]))}
    out |= {n: two(gmean([ratio(s, ours) for s in v])) for n, v in (("ClippingBefore", hdr[:4]), ("ClippingAfter", ldr))}
    span("Stochastic", f"{ours}_sto", ours)
    span("Hybrid", f"{ours}_hybrid", ours)
    span("StochasticBsdf", "bsdf_sto", "bsdf")
    # Maps of the light at the objects, against ours
    about = lambda v: two(v) if v < 1.5 else times(v)
    if (lamps, "map_ray") in seeds:
        out |= {"Map" + ROOMS[s.split("/")[0]]: about(ratio(s, "map_ray", ours)) for s in hdr}
        span("MapClipped", "map_ray", ours, ldr)
        span("Maps", "maps_ray", "map_ray", [lamps, panels])
    other = seed_errors(OTHER_MACHINE)
    out["RepeatedMax"] = f"{100 * max(abs(ratio(s, POWER) / compare(other, (s,), POWER, 'bsdf')[0] - 1) for s in hdr + ldr):.0f}"
    out["StochasticSamples"] = f"{100 * gmean([float(rows[s, ours + '_sto']['spp']) / float(rows[s, ours]['spp']) for s in hdr + ldr]) - 100:.0f}"

    out["LightsFused"] = f"{lights_of('overlap_mixture')['room_lamps/hdr']['per_ray']:.0f}"
    seeds = seed_errors("overlap_mixture")
    hundred, thousand = "lamps_100/hdr", "lamps_1000/hdr"
    out |= {"OverlapGain" + n: times(ratio(s, "comp_power", POWER)) for n, s in (("Hundred", hundred), ("Thousand", thousand))}
    out |= {"Overlap" + n: two(ratio(thousand, a)) for n, a in (("Gaussian", "comp_power"), ("Power", "mis_power"), ("Emitters", "emitters"), ("Ray", POWER))}
    out |= {"OverlapOurs" + n: number(ratio(s, ours)) for n, s in (("Discs", "room_lamps/hdr"), ("Ten", "lamps_10/hdr"), ("Hundred", hundred), ("Thousand", thousand))}
    v = [float(sampling_rows("overlap_mixture")[s, ours]["per_sample"]) for s in ("room_lamps/hdr", "lamps_10/hdr", hundred, thousand)]
    out |= {"OverlapOursSampleLow": f"{min(v):.4f}", "OverlapOursSampleHigh": f"{max(v):.4f}"}
    out["OverlapOursSlower"] = times(float(sampling_rows("overlap_mixture")["room_lamps/hdr", ours]["spp"]) / float(sampling_rows("overlap_mixture")[thousand, ours]["spp"]))
    if (thousand, "comp_power_M16") in seeds:
        out |= {"OverlapResampled" + n: two(ratio(s, "comp_power_M16")) for n, s in (("Hundred", hundred), ("Thousand", thousand))}
    if ("lamps_1000/hdr", "map_ray") in seeds:
        out |= {"OverlapMap" + n: times(ratio(s, "map_ray", ours)) for n, s in (("Hundred", hundred), ("Thousand", thousand))}
        out |= {"OverlapMapRay" + n: two(ratio(s, "map_ray", POWER)) for n, s in (("Hundred", hundred), ("Thousand", thousand))}
        out["OverlapSpeed"] = f"{float(sampling_rows('overlap_mixture')[thousand, 'bsdf']['spp']) / float(sampling_rows('overlap_mixture')[thousand, POWER]['spp']):.0f}"
    out["OverlapSample"] = two(float(sampling_rows("overlap_mixture")[thousand, "comp_power"]["per_sample"]))

    density = json.loads((RESULTS / "ray_densities" / "summary.json").read_text())
    out["DensityBelow"] = f"{100 * density['singles_below_bsdf_at_center']:.0f}"
    out["DensityRatio"] = f"{round(density['all_over_bsdf_at_center'], -2):.0f}"

    # The two checks for bias: against BSDF sampling, where a capture whose interval misses 1 is repeated, and against pictures at single points
    bias, again = bias_results()
    out |= {"BiasCaptures": WORDS[len(bias)], "BiasLow": f"{min(b['light'] for b in bias.values()):.3f}", "BiasHigh": f"{max(b['light'] for b in bias.values()):.3f}"}
    interval = lambda b: f"${b['lo']:.4f}$--${b['hi']:.4f}$"
    missed = {k: b for k, b in bias.items() if not b["lo"] <= 1 <= b["hi"]}
    out["BiasIntervals"] = r"each $95\%$ interval contains $1$, and the narrowest is " + interval(min(bias.values(), key=lambda b: b["hi"] - b["lo"])) if not missed else (
        rf"{WORDS[len(bias) - len(missed)]} of the $95\%$ intervals contain $1$, the other{'s are' if len(missed) > 1 else ' is'} " + " and ".join(map(interval, missed.values())) +
        (rf", and {'their' if len(missed) > 1 else 'its'} repetition with new random numbers and twice the time gives " + " and ".join(interval(again[k]) for k in missed) if all(k in again for k in missed) else ""))
    points, repeated = point_results()
    if points:
        off = [abs(p["ours"] / p["pictures"] - 1) for v in (*points.values(), *repeated.values()) for p in v]
        out |= {"PointsCaptures": f"{WORDS[len(points)]} capture{'s' * (len(points) > 1)}", "PointsPlaces": sum(map(len, points.values())), "PointsWorst": f"{100 * max(off):.2f}"}

    # Trained captures. bright: HDR photos of rooms that lamps, panels or a window light.
    out |= {"FusedGaussian" + n: number(compare(seed_errors(), (s,), "comp_power", "bsdf")[0]) for n, s in (("Lamps", lamps), ("Panels", panels))}
    rows, trained = trained_rows("trained_mixture")
    scenes = list(dict.fromkeys(k[:2] for k in trained))
    bright, ordinary = [s for s in scenes if s[1] == "complete-hdr" and s[0] != "room_glow"], [s for s in scenes if s[1] != "complete-hdr"]
    per_ray = {s: v["per_ray"] for s, v in trained_lights().items()}
    for name, a, b, where in (("Ours", ours, "bsdf", scenes), ("OursOrdinary", ours, "bsdf", ordinary), ("Standard", ours, "mis_power", scenes), ("Ray", POWER, "comp_power", bright),
                              ("RayOrdinary", POWER, "comp_power", ordinary), ("Comp", POWER, "mis_power_ray", scenes), ("Arrival", ARRIVAL, POWER, scenes), ("Even", EVEN, POWER, scenes), ("Weigh", ours, EVEN, scenes), ("Mixture", ours, POWER, scenes), ("MixtureBright", ours, POWER, bright), ("Emitters", ours, "emitters_ray", [s for s in scenes if s in bright or s[0] == "room_panels"]),
                              ("EmittersDim", ours, "emitters_ray", [s for s in scenes if s not in bright and s[0] != "room_panels"]), ("TreeOurs", "comp_tree_ray", POWER, scenes),
                              ("StochasticBsdf", "bsdf_sto", "bsdf", scenes), ("Stochastic", ours + "_sto", ours, scenes), ("Both", ours + "_sto", "bsdf_sto", scenes)):
        v = [compare(trained, s, a, b)[0] for s in where]
        out["Tr" + name + "Low"], out["Tr" + name + "High"] = (number(x) if x < 0.1 else two(x) for x in (min(v), max(v)))
    for room, _ in bright:
        s, name = (room, "complete-hdr"), ROOMS[room]
        out |= {"TrGain" + name: times(1 / compare(trained, s, ours, "bsdf")[0]), "TrGaussian" + name: two(compare(trained, s, "comp_power", "bsdf")[0]), "TrLights" + name: f"{per_ray[s]:.0f}"}
    rest = [v for s, v in per_ray.items() if s != ("room_lamps", "complete-hdr")]
    out |= {"TrLightsLow": f"{min(rest):.0f}", "TrLightsHigh": f"{max(rest):.0f}"}
    gains = [1 / compare(trained, s, ours, "bsdf")[0] for s in bright]
    out |= {"TrGainLow": times(min(gains)), "TrGainHigh": times(max(gains)), "TrStandardGainLamps": times(1 / compare(trained, ("room_lamps", "complete-hdr"), "mis_power", "bsdf")[0])}
    again = trained_rows(TRAINED_AGAIN)[1]
    out |= {"TrAgain" + name: f"{100 * max(abs(compare(again, s, a, 'bsdf')[0] / compare(trained, s, a, 'bsdf')[0] - 1) for s in scenes):.0f}" for name, a in (("Mixture", EVEN), ("Power", POWER))}
    # For every capture: is it from HDR photos, and is the whole interval of our error below that of BSDF sampling?
    trained_scenes = scenes
    won = [(s in hdr, compare(seed_errors(), (s,), ours, "bsdf")[2] < 1) for s in hdr + ldr] + [(s[1] == "complete-hdr", compare(trained, s, ours, "bsdf")[2] < 1) for s in scenes]
    # Against the other approaches: resampling (the best of its versions), maps of the light at the objects
    if (*bright[0], "comp_power_M16") in trained:
        out["TrResampledBest"] = times(min([compare(trained, s, m, ours)[0] for s in bright for m in ("mis_power_M16", "emitters_M16", "comp_power_M16")] + [v for s, v in best.items() if "/room_" in s]))
        out |= {name + ROOMS[s[0]]: about(compare(trained, s, m, ours)[0]) for s in scenes if s[1] == "complete-hdr" for name, m in (("TrMap", "map_ray"), ("TrEmitters", "emitters_ray"))}
        v = [compare(trained, s, "map_ray", ours)[0] for s in ordinary]
        out |= {"TrMapOrdinaryLow": two(min(v)), "TrMapOrdinaryHigh": two(max(v))}

    # Real rooms
    rows, real = trained_rows("real_mixture")
    scenes = list(dict.fromkeys(k[:2] for k in real))
    if scenes:
        bright, ordinary = [s for s in scenes if s[1] == "complete-hdr"], [s for s in scenes if s[1] != "complete-hdr"]
        gain = lambda a, b, where: [1 / compare(real, s, a, b)[0] for s in where]
        for name, v in (("RealGain", gain(ours, "bsdf", bright)), ("MixtureRealGain", gain(ours, POWER, bright)), ("MixtureRealArrival", gain(ours, ARRIVAL, bright)), ("RealPowerGain", gain(POWER, "bsdf", bright)), ("RealStandardGain", gain("mis_power", "bsdf", bright)),
                        ("RealEmittersGain", gain("emitters_ray", "bsdf", bright)), ("RealMap", [1 / x for x in gain("map_ray", ours, bright)] if (*bright[0], "map_ray") in real else [0])):
            out |= {name + "Low": times(min(v)), name + "High": times(max(v))}
        out |= {"RealGain" + room.capitalize(): times(1 / compare(real, (room, c), ours, "bsdf")[0]) for room, c in bright}
        for name, a, b, some in (("RealComp", POWER, "mis_power_ray", bright), ("RealRay", POWER, "comp_power", bright),
                                 ("RealThird", ours, POWER, bright), ("RealArrival", ARRIVAL, POWER, bright), ("RealEven", EVEN, ARRIVAL, bright), ("RealWeigh", ours, EVEN, bright), ("RealEmitters", ours, "emitters_ray", bright), ("RealStochasticBsdf", "bsdf_sto", "bsdf", bright),
                                 ("RealStochastic", ours + "_sto", ours, bright)):
            v = [compare(real, s, a, b)[0] for s in some if (*s, a) in real and (*s, b) in real]
            if v:
                out |= {name + "Low": two(min(v)), name + "High": two(max(v))}
        v = list(map(tree, bright))
        out |= {"RealTreeLow": two(min(v)), "RealTreeHigh": two(max(v))}
        if (*bright[0], "mis_power_M16") in real:
            v = gain("mis_power_M16", "mis_power", bright)
            out |= {"RealResampledStandardLow": times(min(v)), "RealResampledStandardHigh": times(max(v))}
        won += [(s in bright, compare(real, s, ours, "bsdf")[2] < 1) for s in scenes]
        if ordinary:
            for name, a in (("", ours), ("Standard", "mis_power"), ("Map", "map_ray")):
                v = [compare(real, s, a, "bsdf")[0] for s in ordinary]
                out |= {f"RealOrdinary{name}Low": two(min(v)), f"RealOrdinary{name}High": two(max(v))}
            v = [float(rows[(*s, ours)]["per_sample"]) for s in ordinary]
            out |= {"RealOrdinarySampleLow": two(min(v)), "RealOrdinarySampleHigh": two(max(v)), "RealOrdinaryGain": f"{100 - 100 * min(compare(real, s, ours, 'bsdf')[0] for s in ordinary):.0f}"}
        info = [json.loads(f.read_text()) for f in parts("real_mixture", "captures.json")]
        used = [d[c] for d in info for c in TRAINED if c in d]
        out["RealCaptures"] = WORDS[len(scenes)]
        if info:
            out |= {"RealBrightest": f"{max(d['brightest'] for d in info):.0f}",
                    "RealGaussLow": round(min(d["gaussians"] for d in used) / 1000), "RealGaussHigh": round(max(d["gaussians"] for d in used) / 1000),
                    "RealPsnrLow": f"{min(d['psnr_held_out'] for d in used):.0f}", "RealPsnrHigh": f"{max(d['psnr_held_out'] for d in used):.0f}",
                    "RealLightLow": f"{min(d['light'] for d in used):.2f}", "RealLightHigh": f"{max(d['light'] for d in used):.2f}"}
        lights = [v for (_, c), v in trained_lights("real_mixture").items() if c == "complete-hdr"]
        out |= {"HiddenPower": f"{100 * max(d['hidden'] for d in lights):.0f}", "HiddenPowerLow": f"{100 * min(d['hidden'] for d in lights):.0f}",
                "ThinPower": f"{100 * max(d['thin'] for d in lights):.0f}", "ThinOurs": f"{100 * max(d['thin_ours'] for d in lights):.1f}",
                "RealTermsArrivalLow": f"{min(d['terms_arrival'] for d in lights):.0f}", "RealTermsArrivalHigh": f"{max(d['terms_arrival'] for d in lights):.0f}"}
        if all("terms_ours" in d for d in lights):
            out |= {"RealTermsLow": f"{min(d['terms_ours'] for d in lights):.0f}", "RealTermsHigh": f"{max(d['terms_ours'] for d in lights):.0f}"}
        some = [v for s, v in lights_of("rooms_mixture").items() if s.endswith("/hdr")] + [v for (_, c), v in trained_lights().items() if c == "complete-hdr"] + lights
        out |= {"LitLow": f"{100 * min(v['lit'] / v['gaussians'] for v in some):.0f}", "LitHigh": f"{100 * max(v['lit'] / v['gaussians'] for v in some):.0f}"}
        if terms := [v["terms_ours"] for group in (lights, [v for (_, c), v in trained_lights().items() if c == "complete-hdr"], [v for s, v in lights_of("rooms_mixture").items() if s.endswith("/hdr")], lights_of("overlap_mixture").values()) for v in group if "terms_ours" in v]:
            out |= {"TermsLow": f"{min(terms):.0f}", "TermsHigh": f"{max(terms):.0f}"}
    everywhere = lambda m: [compare(runs, s, m, "bsdf")[0] for runs in (seed_errors(), trained, real) for s in dict.fromkeys(k[:-1] for k in runs)]
    out |= {"CapturesGainHigh": times(1 / min(everywhere(ours)))}
    out |= {"CapturesWon": sum(w for _, w in won), "CapturesAll": len(won), "CapturesHdr": WORDS[sum(h for h, _ in won)], "CapturesHdrWon": WORDS[sum(w for h, w in won if h)],
            "CapturesOrdinary": WORDS[sum(not h for h, _ in won)], "CapturesOrdinaryWon": WORDS[sum(w for h, w in won if not h)]}

    # The objects at other places of the real rooms
    if places := errors_in_parts("real_places"):
        spots = list(dict.fromkeys(k[0] for k in places))
        gains = [1 / compare(places, (s,), ours, "bsdf")[0] for s in spots]
        others = {m for _, m in places} - {ours, "bsdf"}
        out |= {"PlacesCount": len(spots), "PlacesGainLow": times(min(gains)), "PlacesGainHigh": times(max(gains)), "PlacesGainMean": times(gmean(gains)),
                "PlacesBest": sum(all(compare(places, (s,), ours, m)[2] < 1 for m in others) for s in spots), "PlacesAhead": sum(all(compare(places, (s,), ours, m)[0] < 1 for m in others) for s in spots)}
        for name, m in (("Standard", "mis_power"), ("Emitters", "emitters_ray"), ("Power", POWER), ("Map", "map_ray")):
            v = [compare(places, (s,), m, ours)[0] for s in spots]
            out |= {f"Places{name}Low": times(min(v)), f"Places{name}High": times(max(v)), f"Places{name}Mean": times(gmean(v))}
        tables = [s for s in dict.fromkeys(k[:2] for k in real) if s[1] == "complete-hdr"]  # together with the table of each room, for the abstract
        out["EveryPlaces"] = WORDS[len(tables) + len(spots)]
        for name, m in (("", ours), ("Standard", "mis_power")):
            v = [1 / compare(real, s, m, "bsdf")[0] for s in tables] + [1 / compare(places, (s,), m, "bsdf")[0] for s in spots]
            out |= {f"Every{name}Low": times(min(v)), f"Every{name}High": times(max(v))}

    # The arriving light measured beside the objects instead of at them: the error relative to the table of the objects, over the
    # four directions and all captures of the study
    if reach := errors_in_parts("reach"):
        beside, power = defaultdict(list), []
        mean = {k: np.mean(list(v.values())) for k, v in reach.items()}
        for s in dict.fromkeys(k[0] for k in mean):
            power.append(mean[s, POWER] / mean[s, OURS])
            for (scene, m), e in mean.items():
                if scene == s and m.startswith("aim_"):
                    beside[float(m.split("_")[1])].append(e / mean[s, OURS])
        change = {d: 100 * gmean(v) - 100 for d, v in beside.items()}
        out |= {"ReachCaptures": WORDS[len(power)], "ReachPower": times(gmean(power)), "ReachNear": f"{max(abs(change[0.25]), abs(change[0.5])):.0f}",
                "ReachOne": f"{change[1.0]:.0f}", "ReachMore": f"{change[1.5]:.0f}", "ReachMoreWorst": times(max(beside[1.5]))}

    # All three objects of one material
    for (s, m), v in errors_in_parts("materials").items():
        room, name = "Lamps" if s.startswith("room_lamps/") else "Hall", {"matte": "Matte", "metal_0.25": "Smooth", "metal_0.1": "Mirror"}
        if m == ours and (kind := next((n for k, n in name.items() if s.endswith("_" + k)), None)):
            out[f"Material{room}{kind}"] = times(1 / compare(errors_in_parts("materials"), (s,), ours, "bsdf")[0])

    # The dragon in their place
    if dragon := errors_in_parts("dragon"):
        gain_of = {s: 1 / compare(dragon, (s,), ours, "bsdf")[0] for s in dict.fromkeys(k[0] for k in dragon)}
        there = [v for s, v in gain_of.items() if s.startswith("real_")]
        out |= {"DragonLamps": times(next(v for s, v in gain_of.items() if s.startswith("room_lamps"))), "DragonRealLow": times(min(there)), "DragonRealHigh": times(max(there))}

    # Shorter and longer renders
    if times_of := errors_in_parts("convergence"):
        for name, room in (("Lamps", "room_lamps"), ("Hall", "real_lectureroom")):
            v = [1 / compare(times_of, (s,), ours, "bsdf")[0] for s in dict.fromkeys(k[0] for k in times_of) if room in s]
            out |= {f"Convergence{name}Low": times(min(v)), f"Convergence{name}High": times(max(v))}

    # Resampling at its best in each capture. The groups are named in the text; check_claims.py tests them.
    even, behind = [best[s] for s in (panels, uplight, ldr[0], ldr[2])], [best[s] for s in (lamps, window, glow, ldr[3])]
    out |= {"ResampledBestAhead": two(best[ldr[1]]), "ResampledBestEvenLow": two(min(even)), "ResampledBestEvenHigh": two(max(even)), "ResampledBestBehindLow": times(min(behind)), "ResampledBestBehindHigh": times(max(behind)),
            "RealResampledBest": times(min([v for s, v in best.items() if "real_" in s] + [compare(real, s, "emitters_M16", ours)[0] for s in dict.fromkeys(k[:2] for k in real) if s[1] == "complete-hdr"])),
            "OverlapResampledMany": two(candidate_errors("bsdf")[thousand][64])}

    # How much the size of the mixture and the number of rays that look for the light matter, and what the distance adds to the cosine
    if settings := errors_in_parts("mixture_settings"):
        cases = list(dict.fromkeys(k[0] for k in settings))
        out["SettingsCaptures"] = WORDS[len(cases)]
        for name, some in (("Size", ("mixture_256", "mixture_1024")), ("Rays", ("mixture_2^14", "mixture_2^18"))):
            v = [compare(settings, (s,), m, ours)[0] for s in cases for m in some]
            out |= {f"Settings{name}Low": two(min(v)), f"Settings{name}High": two(max(v))}
    if weights := errors_in_parts("mixture_weights"):
        cases = list(dict.fromkeys(k[0] for k in weights))
        for name, some in (("Fused", [s for s in cases if s.startswith("fused/")]), ("Real", [s for s in cases if s.split("/")[0] in REAL]), *((n, [f"near/{s}/near"]) for n, s in (("NearLamp", "room_lamps"), ("NearWindow", "room_window")) if f"near/{s}/near" in cases)):
            for kind, a, b in (("Cosine", "mixture_cosine", EVEN), ("Distance", ours, "mixture_cosine")):
                v = [compare(weights, (s,), a, b)[0] for s in some]
                out |= {f"{name}{kind}Low": two(min(v)), f"{name}{kind}High": two(max(v))}
    # Without compensation: the mixture is fitted to all light, and every Gaussian is a light, as in path guiding
    if zero := errors_in_parts("kappa_zero"):
        v = {s: compare(zero, (s,), "kappa_0_mixture", ours)[0] for s in dict.fromkeys(k[0] for k in zero)}
        out |= {"ZeroLow": times(min(v.values())), "ZeroHigh": times(max(v.values()))}

    if "hidden" in (look := lights_of("rooms_mixture").get(lamps, {})):
        out["HiddenFused"] = f"{100 * look['hidden']:.0f}"
        out |= {"TermsClippedPanels" + n: f"{lights_of('rooms_mixture')[ldr[1]][k]:.0f}" for n, k in (("", "terms_ours"), ("Power", "terms"))}

    # The protocol, and what measuring the arriving light would cost if it were part of the time. The error falls with one over the time.
    aims = {}
    for name, folder, looks in (("Study", "rooms_mixture", lights_of("rooms_mixture")), ("Tr", "trained_mixture", trained_lights()), ("Real", "real_mixture", trained_lights("real_mixture"))):
        if looks or name == "Study":
            how = setup(folder)
            out |= {name + "Seconds": f"{how['time']:g}", name + "Seeds": how["seeds"]}
            if aim := [v["aim_seconds"] for v in looks.values() if "aim_seconds" in v]:
                aims[name] = aim
                out["AimCost" + name] = f"{100 * (how['time'] / (how['time'] - max(aim)) - 1):.0f}"
    if aims:
        out |= {"AimLow": f"{min(map(min, aims.values())):.1f}", "AimHigh": f"{max(map(max, aims.values())):.1f}"}
    out["KappaSeconds"] = f"{setup('kappa_mixture')['time']:g}"
    if ("room_glow", "complete-hdr") in trained_scenes:
        out["TrGlow"] = two(compare(trained, ("room_glow", "complete-hdr"), ours, "bsdf")[0])
    return out


def poster_table(trained):
    """For the poster abstract: the HDR captures, fused, trained and real, and one method of each kind."""
    fused, real = sampling_rows(), trained_rows("real_mixture")[0]
    groups = [("Idealized captures", [(name, {m: fused[f"{room}/hdr", m] for m in {k[1] for k in fused} if (f"{room}/hdr", m) in fused}) for room, name in ROOMS.items()])]
    for title, rows, names in (("Trained from rendered photos", trained, ROOMS), ("Trained from photographs", real, REAL)):
        groups.append((title, [(name.removesuffix(" room"), {k[2]: v for k, v in rows.items() if k[:2] == (room, "complete-hdr")}) for room, name in names.items() if (room, "complete-hdr", "bsdf") in rows]))
    groups = [g for g in groups if g[1]]
    cells = [c for _, cs in groups for c in cs]
    methods = {"bsdf": "BSDF sampling", "mis_power": "selection by power", "mis_power_M16": "the same, resampled", "mis_tree": "light tree", "emitters_ray": "lamps by threshold", "map_ray": "maps at the objects", OURS: r"\textbf{ours}"}
    methods = {m: name for m, name in methods.items() if all(m in row for _, row in cells)}
    best = [min(float(row[m]["ratio"]) for m in methods) for _, row in cells]
    ends = np.cumsum([len(cs) for _, cs in groups]) + 1
    lines = [r"\begin{tabular}{@{}l" + "r" * len(cells) + "@{}}", r"\toprule",
             " & " + " & ".join(rf"\multicolumn{{{len(cs)}}}{{c}}{{{title}}}" for title, cs in groups) + r" \\",
             "".join(rf"\cmidrule(lr){{{e - len(cs) + 1}-{e}}}" for e, (_, cs) in zip(ends, groups)), " & " + " & ".join(name for name, _ in cells) + r" \\", r"\midrule"]
    for m, name in methods.items():
        lines.append(name + " & " + " & ".join((r"\textbf{%s}" if float(row[m]["lo"]) <= b else "%s") % number(float(row[m]["ratio"])) for (_, row), b in zip(cells, best)) + r" \\")
    (TAB / "poster.tex").write_text("\n".join(lines + [r"\bottomrule", r"\end{tabular}"]) + "\n")


def main():
    FIG.mkdir(exist_ok=True)
    TAB.mkdir(exist_ok=True)
    tex_tables()
    rows, _ = trained_rows("trained_mixture")
    info = [json.loads(f.read_text()) for f in sorted((RESULTS / "trained_mixture").glob("*/captures.json"))]
    info = [d[c] for d in info for c in TRAINED]
    light = [d["traced"]["mean"] for d in info]
    (HERE / "numbers.tex").write_text("% Written by make_figures.py.\n" + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in {
        **study_numbers(), **objects_numbers(), "TrGaussLow": round(min(d["gaussians"] for d in info) / 1000), "TrGaussHigh": round(max(d["gaussians"] for d in info) / 1000),
        "TrLightLow": f"{min(light):.2f}", "TrLightHigh": f"{max(light):.2f}",
        "TrPixelError": f"{100 * np.mean([d['traced']['error'] for d in info]):.0f}"}.items()))
    trained_table()
    trained_table("real_mixture", REAL, "real")
    poster_table(rows)
    for draw in (fig_overview, fig_planning, fig_densities, fig_directions, fig_places, fig_convergence, fig_noise, fig_insertion, fig_real, fig_objects):
        draw()
    print("wrote", FIG, "and", TAB)


if __name__ == "__main__":
    main()
