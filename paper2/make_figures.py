#!/usr/bin/env python3
"""Figures and tables of the light-aware capture paper, from the committed results.

    python3 paper2/make_figures.py            # plots, tables, numbers in the text

Reads benchmarks/results/light_{subject,plan_hdr,plan_clipped,elsewhere,stress,ablation,materials}/<room>.csv
(and plan_hdr_b, plan_clipped_b: a second set of starting photos),
written by benchmarks/light_aware.py, light_trained and light_trained_test (trained_rooms.py), light_real (real_light.py) and light_real_plan_{hdr,clipped} (real_plan.py), and writes paper2/figures/, paper2/tables/ and paper2/numbers.tex.
Brightness is always relative to what a perfect capture would give, green channel.
"""
import csv
import json
import sys
from collections import defaultdict
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
from matplotlib import patheffects
import numpy as np

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(ROOT / "benchmarks"))
from plot_convergence import AXIS, GRID, INK, INK_2, MUTED  # noqa: E402

RESULTS = ROOT / "benchmarks" / "results"
FIG, TAB = HERE / "figures", HERE / "tables"
BLUE, PALE, ORANGE, PEACH, GREEN = "#2a78d6", "#a9cbf2", "#eb6834", "#f6c2ab", "#1baf7a"
ROOMS = {"room_lamps": "Lamps", "room_panels": "Panels", "room_window": "Window", "room_uplight": "Uplighter",
         "room_partition": "Partition", "room_glow": "Glowing ceiling"}
REAL = {"classroom": "Classroom", "conference": "Conference room", "lectureroom": "Lecture room"}
word = lambda n: "no one two three four five six seven eight nine ten eleven twelve".split()[n] if n <= 12 else str(n)
plt.rcParams.update({"font.size": 7.5, "axes.edgecolor": AXIS, "axes.labelcolor": INK_2, "text.color": INK,
                     "xtick.color": INK_2, "ytick.color": INK_2, "axes.linewidth": 0.6, "pdf.fonttype": 42,
                     "font.family": "sans-serif", "axes.spines.top": False, "axes.spines.right": False})


def load(name):
    rows = []
    for f in sorted((RESULTS / name).glob("*.csv")):
        for r in csv.DictReader(open(f)):
            for k, v in r.items():
                try:
                    r[k] = float(v)
                except (TypeError, ValueError):
                    pass
            rows.append(r)
    return rows


def pick(rows, **want):
    return [r for r in rows if all(r[k] == v for k, v in want.items())]


def col(rows, key):
    return np.array([r[key] for r in rows], float)


def pct(v):
    """In percent, with two digits."""
    return f"{100 * v:.0f}" if abs(v) >= 0.0995 else f"{100 * v:.1f}"


def off(rows, key):
    """Mean distance from the truth."""
    return float(np.abs(col(rows, key) - 1).mean())


def ratio(rows):
    """Geometric mean of hi / lo."""
    return float(np.exp(np.log(col(rows, "hi") / col(rows, "lo")).mean()))


def coverage(rows):
    return int(col(rows, "holds").sum()), len(rows)


def trust(rows):
    """The cases in thirds, from the narrowest range to the widest: where each third ends, and how far the estimates are off in each."""
    w, e = col(rows, "hi") / col(rows, "lo"), np.abs(col(rows, "estimate") - 1)
    thirds = np.array_split(np.argsort(w), 3)
    return [w[k].max() for k in thirds], [e[k].mean() for k in thirds]


def by_room(rows, f):
    """f per room, then averaged: rooms count equally."""
    groups = defaultdict(list)
    for r in rows:
        groups[r["room"]].append(r)
    return float(np.mean([f(g) for g in groups.values()]))


def fig_setup():
    """A cut through a room: what the photos show, what they do not, and how both light a wall tile and an object."""
    from matplotlib.patches import Circle, FancyArrowPatch, Polygon, Rectangle
    W, H, c = 6.0, 3.0, 0.6  # metres
    fig, ax = plt.subplots(figsize=(3.4, 1.66))
    fig.subplots_adjust(0, 0, 1, 1)
    ax.set(xlim=(-0.2, 7.78), ylim=(-0.44, 3.47), aspect="equal")
    ax.axis("off")
    blue, pale, dark, light, rust = "#dbe9fa", "#8fb8ec", "#1f5fae", "#f7d3c1", "#b8431a"
    block = lambda x, y, w, h, **kw: ax.add_patch(Rectangle((x, y), w, h, **{"lw": 0.5, **kw}))
    text = lambda x, y, s, color=INK, ha="center", **kw: ax.text(x, y, s, color=color, ha=ha, va="center", fontsize=6.4, zorder=8, **kw)
    arrow = lambda a, b, color: ax.add_patch(FancyArrowPatch(a, b, arrowstyle="-|>", mutation_scale=6, lw=0.9, color=color, shrinkA=0, shrinkB=0, zorder=6))
    # Space, in voxels, less what two photos of the table look into
    for x in np.arange(0, W - 0.01, c):
        for y in np.arange(0, H - 0.01, c):
            block(x, y, c, c, facecolor="white", edgecolor="#efb39a", hatch="....", lw=0.35)
    photos = [((0.95, 1.6), (W, 2.05), (1.75, 0)), ((1.55, 2.2), (W, 1.5), (2.5, 0))]
    for e, top, floor in photos:
        ax.add_patch(Polygon([e, top, (W, 0), floor], closed=True, facecolor=blue, edgecolor=blue, lw=0.3, zorder=2))
    for (x, y), aim in zip([e for e, *_ in photos], ((W, 1.0), (W, 0.5))):
        d = np.array(aim) - (x, y)
        d /= np.hypot(*d)
        n, at = np.array((-d[1], d[0])), np.array((x, y))
        ax.add_patch(Polygon([at + 0.02 * d, at + 0.2 * d + 0.12 * n, at + 0.2 * d - 0.12 * n], closed=True, color=INK, lw=0, zorder=5))
        block(*(at - 0.24 * d - 0.1 * n), 0.28, 0.2, angle=np.degrees(np.arctan2(d[1], d[0])), color=INK, zorder=5)
    # Unseen surfaces, in patches; seen ones, in tiles; a window that is white in the photos
    s = 0.12
    for k in range(10):
        block(k * c, H, c, s, facecolor=ORANGE if k == 7 else light, edgecolor=ORANGE)
    for k in range(5):
        block(-s, k * c, s, c, facecolor=light, edgecolor=ORANGE)
    for a, b in ((0, c), (c, 2 * c), (2 * c, 1.75)):
        block(a, -s, b - a, s, facecolor=light, edgecolor=ORANGE)
    for a, b in ((2.05, 2.4), (2.4, H)):
        block(W, a, s, b - a, facecolor=light, edgecolor=ORANGE)
    for a in np.arange(1.75, W - 0.1, 0.3):
        block(a, -s, min(0.3, W - a), s, facecolor=pale, edgecolor=dark)
    for a in np.arange(0, 2.0, 0.3):
        block(W, a, s, min(0.3, 2.05 - a), facecolor=dark if abs(a - 0.6) < 0.01 else pale, edgecolor=dark)
    block(W - 0.02, 1.25, s + 0.06, 0.62, facecolor="white", edgecolor=ORANGE, lw=1.1, zorder=3)
    # The table, a sheet of paper, and the object
    for x in (2.98, 4.47):
        block(x, 0, 0.05, 0.7, facecolor=pale, edgecolor=dark, zorder=3)
    block(2.9, 0.7, 1.7, 0.07, facecolor=pale, edgecolor=dark, zorder=3)
    block(3.02, 0.77, 0.42, 0.045, facecolor="white", edgecolor=INK, zorder=4)
    ax.add_patch(Circle((3.98, 0.97), 0.2, facecolor="#e9e9e6", edgecolor=INK, lw=0.7, zorder=4))
    for a, b, color in (((4.5, 2.98), (5.97, 0.82), ORANGE), ((4.5, 2.98), (4.05, 1.2), ORANGE), ((5.96, 1.52), (4.22, 1.02), ORANGE), ((5.15, 0.02), (5.96, 0.68), dark),
                        ((2.72, 1.02), (2.99, 0.84), INK)):
        arrow(a, b, color)
    white = dict(bbox=dict(facecolor="white", edgecolor="none", pad=0.8, alpha=0.9))
    text(4.5, 3.29, "unseen surface, $x_j$", rust)
    text(1.0, 2.7, "unseen space", rust, **white)
    text(6.27, 1.56, "clipped, $x_i$\nabove white", rust, "left", linespacing=1.15)
    text(6.27, 0.75, "tile $k$", dark, "left")
    text(5.1, 2.42, "$F_{kj}$", rust, "left", **white)
    text(4.1, 2.02, "$G_j$", rust)
    text(4.93, 1.4, "$G_i$", rust)
    text(5.36, 0.42, "$E_k$", dark)
    text(2.55, 1.12, "paper")
    text(3.55, 1.33, "object")
    text(0.55, 1.95, "photos", **white)
    text(3.9, -0.3, "surfaces in the photos: known light", dark)
    fig.savefig(FIG / "setup.pdf", metadata={"CreationDate": None})
    plt.close(fig)


def fig_subject(rows):
    counts = [2, 4, 8, 24, 84]
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.3), sharey=True)
    for ax, kind, title in zip(axes, ("hdr", "clipped"), ("Photos with full dynamic range", "Ordinary photos: lamps and windows clip")):
        for i, n in enumerate(counts):
            for paper, dx, c in ((0, -0.13, PALE), (1, 0.13, BLUE)):
                q = pick(rows, photos=n, input=kind, paper=paper)
                lo, hi, est = (float(np.exp(np.median(np.log(col(q, k))))) for k in ("lo", "hi", "estimate"))
                ax.plot([i + dx] * 2, [lo, hi], color=c, lw=5, solid_capstyle="butt", zorder=2)
                ax.plot(i + dx, est, "o", color=c, mec="white", mew=1, ms=5.5, zorder=4)
            ax.plot(i, np.median(col(pick(rows, photos=n, input=kind, paper=0), "known")), marker="_", color=INK, ms=16, mew=1.4, zorder=3)
        ax.axhline(1, color=AXIS, lw=0.8, zorder=1)
        ax.set_yscale("log")
        ax.set_ylim(0.35, 16)
        ax.set_yticks([0.5, 1, 2, 4, 8], ["0.5", "1", "2", "4", "8"])
        ax.minorticks_off()
        ax.set_xticks(range(len(counts)), ["2", "4", "8", "24", "84\n(whole room)"])
        ax.set_xlabel("photos")
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.tick_params(length=0)
        ax.set_title(title, fontsize=7.5, loc="left")
    axes[0].set_ylabel("brightness of the object (truth = 1)")
    a = axes[0]
    a.plot([], [], color=PALE, lw=5, label="possible, and estimate")
    a.plot([], [], color=BLUE, lw=5, label="the same with a sheet of paper")
    a.plot([], [], marker="_", color=INK, ms=12, mew=1.4, ls="none", label="as captured")
    a.legend(frameon=False, fontsize=6.8, loc="upper right", handlelength=1.6)
    fig.tight_layout(pad=0.4, w_pad=1.2)
    fig.savefig(FIG / "subject.pdf", metadata={"CreationDate": None})


STRATEGIES = {"subject": ("more photos of the subject", MUTED, (0, (1, 1.2))), "random": ("random", MUTED, "-"),
              "surface": ("most new surface (oracle)", ORANGE, "-"), "bracket": ("the same, every photo bracketed", ORANGE, (0, (3, 1.2))),
              "response": ("where light would matter", GREEN, "-"), "look ahead": ("where the worst case hides (ours)", BLUE, "-")}


def fig_plan(hdr, clipped, name="plan", start="4 photos of the subject and a sheet of paper"):
    fig, axes = plt.subplots(2, 2, figsize=(7.1, 3.7), sharex=True, sharey="row")
    worst = 0
    for j, (rows, title) in enumerate(((hdr, "Photos with full dynamic range"), (clipped, "Ordinary photos; a short exposure counts as a shot"))):
        steps = sorted({int(r["added"]) for r in rows})
        for s in [k for k in STRATEGIES if any(r["strategy"] == k for r in rows)]:
            label, c, ls = STRATEGIES[s]
            for i, f in enumerate((ratio, lambda q: off(q, "estimate"))):
                y = [by_room(pick(rows, strategy=s, added=n), f) for n in steps]
                worst = max(worst, *y) if i else worst
                axes[i, j].plot(steps, y, color=c, ls=ls, lw=2 if s == "look ahead" else 1.4, marker="o", ms=3.5, mec="white", mew=0.6,
                                label=label, zorder=5 if s == "look ahead" else 3)
        axes[0, j].set_title(title, fontsize=7.5, loc="left")
        axes[1, j].set_xlabel(f"shots added to {start}")
        axes[1, j].legend(frameon=False, fontsize=6.6, loc="upper right", ncols=1, labelspacing=0.35)
    axes[0, 0].set_ylabel("possible range,\nbrightest / darkest")
    axes[1, 0].set_ylabel("error of the estimate")
    axes[1, 0].yaxis.set_major_formatter(lambda v, _: f"{100 * v:.0f}%")
    axes[0, 0].set_ylim(bottom=1)
    axes[0, 0].set_yticks(np.arange(1, axes[0, 0].get_ylim()[1], 0.5))
    top = 1.9 * worst  # the legend needs room
    axes[1, 0].set_ylim(0, top)
    axes[1, 0].set_yticks(np.arange(0, top, next(d for d in (0.01, 0.02, 0.05, 0.1, 0.2, 0.5) if top / d < 6)))
    for ax in axes.ravel():
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.tick_params(length=0)
    fig.tight_layout(pad=0.4, w_pad=1.2)
    fig.savefig(FIG / f"{name}.pdf", metadata={"CreationDate": None})


CASES = {"as assumed": "as assumed", "photo exposures 10% off": "each photo's exposure 10% off", "camera raised the contrast": "camera raised the contrast",
         "room 0.5 m smaller than assumed": "room 0.5 m smaller than assumed", "paper 10% darker than assumed": "paper 10% darker than assumed", "glossy": "satin walls, polished floor",
         "clutter": "unseen furniture blocks light", "patterned": "planks, stripes, posters, rug"}


def fig_stress(rows):
    """Every single range: does it hold the truth?"""
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 3.2), sharey=True)
    for ax, n in zip(axes, (4, 12)):
        y, ticks = 0.0, []
        for case, label in CASES.items():
            if not (q := pick(rows, case=case, photos=n)):
                continue
            top = y
            for kind, c in (("hdr", BLUE), ("clipped", ORANGE)):
                for r in sorted(pick(q, input=kind), key=lambda r: r["hi"]):
                    ax.plot([r["lo"], r["hi"]], [y, y], color=c, lw=1.3, solid_capstyle="butt", zorder=2)
                    ax.plot(r["estimate"], y, "o", ms=2.4, color=INK, zorder=3)
                    y += 1
            ticks.append(((top + y - 1) / 2, f"{label}\n(own error {100 * np.mean(col(q, 'accuracy')):.0f}%)"))
            y += 2.5
        ax.axvline(1, color=INK, lw=0.7, zorder=1)
        ax.set_xscale("log")
        ax.set_xlim(0.3, 12)
        ax.set_xticks([0.5, 1, 2, 4, 8], ["0.5", "1", "2", "4", "8"])
        ax.minorticks_off()
        if n == 4:
            ax.set_yticks([t for t, _ in ticks], [t for _, t in ticks], fontsize=6.4)
        ax.set_ylim(y, -2)
        ax.grid(axis="x", color=GRID, lw=0.5)
        ax.tick_params(length=0)
        ax.set_title(f"{n} photos and a sheet of paper", fontsize=7.5, loc="left")
        ax.set_xlabel("brightness of the object (truth = 1)")
    axes[1].plot([], [], color=BLUE, lw=2, label="possible, full\ndynamic range")
    axes[1].plot([], [], color=ORANGE, lw=2, label="possible,\nordinary photos")
    axes[1].plot([], [], "o", ms=2.6, color=INK, label="estimate")
    axes[1].legend(frameon=False, fontsize=6.6, loc="upper right", handlelength=1.4, labelspacing=0.7)
    fig.tight_layout(pad=0.4, w_pad=1.0)
    fig.savefig(FIG / "stress.pdf", metadata={"CreationDate": None})


def write_table(name, header, body, align):
    TAB.mkdir(exist_ok=True)
    (TAB / f"{name}.tex").write_text("\\begin{tabular}{" + align + "}\\toprule\n" + header + " \\\\ \\midrule\n" + " \\\\\n".join(body) +
                                     " \\\\ \\bottomrule\n\\end{tabular}\n")


def tables(subject, elsewhere):
    body = []
    for room, name in list(ROOMS.items()) + [(None, "Mean")]:
        cells = []
        for kind in ("hdr", "clipped"):
            q = [r for r in pick(subject, photos=4, input=kind) if room in (None, r["room"])]
            a, b = pick(q, paper=0), pick(q, paper=1)
            cells += [pct(by_room(a, lambda g: off(g, "known"))), pct(by_room(b, lambda g: off(g, "estimate"))),
                      f"{by_room(a, ratio):.1f}", f"{by_room(b, ratio):.1f}"]
        body.append((r"\midrule " if room is None else "") + " & ".join([name] + cells))
    write_table("subject", r"& \multicolumn{4}{c}{full dynamic range} & \multicolumn{4}{c}{ordinary photos} \\"
                "\n" r"\cmidrule(lr){2-5}\cmidrule(lr){6-9} & \multicolumn{2}{c}{error (\%)} & \multicolumn{2}{c}{range} & "
                r"\multicolumn{2}{c}{error (\%)} & \multicolumn{2}{c}{range} \\" "\n"
                r"Room & capt. & est. & -- & paper & capt. & est. & -- & paper", body, "lrrrrrrrr")


ABLATION = {"ours": "ours", "ours, sheet folded": "with the sheet folded", "ours, no paper": "without paper", "every tile its own paint": "without shared paint",
            "best fit": "best fit instead of simplest", "least power of hidden lamps": "least lamp power instead",
            "unseen = mean of the seen": "holes filled with the mean",
            "unseen = what the sheet asks for": "holes filled as the sheet asks",
            "tiles 0.45 m": r"tiles of $0.45$\,m (ours $0.3$)", "patches 0.4 m": r"patches of $0.4$\,m (ours $0.6$)",
            "patches 0.9 m": r"patches of $0.9$\,m"}


SHORT = {"ours": "Ours", "ours, sheet folded": "Fold", "ours, no paper": "Bare", "every tile its own paint": "Paint", "best fit": "Fit", "least power of hidden lamps": "Power",
         "unseen = mean of the seen": "Mean", "unseen = what the sheet asks for": "Sheet"}


def ablation_table(rows):
    """The table, and macros for what the text quotes of it: AblOursHdr, AblRangeOursHdr, ..."""
    body = []
    for key, label in ABLATION.items():
        cells = []
        for kind in ("hdr", "clipped"):
            if not (q := pick(rows, method=key, input=kind)):
                break
            cells += [pct(by_room(q, lambda g: off(g, "estimate"))), "--" if q[0]["lo"] == "" else f"{by_room(q, ratio):.1f}"]
        if cells:
            body.append(" & ".join([label] + cells))
    q = pick(rows, method="ours")
    known = [pct(by_room(pick(q, input=k), lambda g: off(g, "known"))) for k in ("hdr", "clipped")]
    body.insert(0, f"as captured & {known[0]} & -- & {known[1]} & --")
    write_table("ablation", r"& \multicolumn{2}{c}{full range} & \multicolumn{2}{c}{ordinary} \\" "\n"
                r"& error (\%) & range & error (\%) & range", body, "lrrrr")
    out = {}
    for key, name in SHORT.items():
        for kind, K in (("hdr", "Hdr"), ("clipped", "Clip")):
            if q := pick(rows, method=key, input=kind):
                out[f"Abl{name}{K}"] = pct(by_room(q, lambda g: off(g, "estimate")))
                if q[0]["lo"] != "":
                    out[f"AblRange{name}{K}"] = f"{by_room(q, ratio):.1f}"
    out["AblKnownHdr"], out["AblKnownClip"] = known
    for room, name in (("room_uplight", "Uplight"), ("room_glow", "Glow"), ("room_panels", "Panels")):
        if q := pick(rows, method="unseen = what the sheet asks for", room=room):
            out[f"AblSheet{name}"] = pct(off(q, "estimate"))
    times = sorted(float(out[f"AblRangePaint{K}"]) / float(out[f"AblRangeOurs{K}"]) for K in ("Hdr", "Clip"))
    out["AblPaintTimes"] = " to ".join(dict.fromkeys(word(round(x)) for x in times))
    return out


def numbers(subject, hdr, clipped, elsewhere, stress, materials, ablation, tolerance, power=()):
    """\\newcommand for every number the text quotes."""
    out = ablation_table(ablation + list(power)) if ablation else {}
    names = {2: "Two", 4: "Four", 8: "Eight", 24: "TwentyFour", 84: "All"}
    for kind, K in (("hdr", "Hdr"), ("clipped", "Clip")):
        for n, N in names.items():
            for paper, P in ((0, ""), (1, "Paper")):
                q = pick(subject, photos=n, input=kind, paper=paper)
                if not paper:
                    out[f"Known{K}{N}"] = pct(by_room(q, lambda g: 1 - col(g, "known").mean()))
                    out[f"KnownErr{K}{N}"] = pct(by_room(q, lambda g: off(g, "known")))
                    out[f"KnownBlocks{K}{N}"] = pct(by_room(q, lambda g: col(g, "known_blocks").mean()))
                out[f"Est{K}{N}{P}"] = pct(by_room(q, lambda g: off(g, "estimate")))
                out[f"EstBlocks{K}{N}{P}"] = pct(by_room(q, lambda g: col(g, "estimate_blocks").mean()))
                out[f"Ratio{K}{N}{P}"] = f"{by_room(q, ratio):.1f}"
                out[f"Hi{K}{N}{P}"] = f"{np.exp(np.median(np.log(col(q, 'hi')))):.1f}"
    for name, rows in (("Subject", subject), ("PlanHdr", hdr), ("PlanClip", clipped), ("Elsewhere", elsewhere), ("Stress", stress)):
        a, b = coverage(rows)
        out[f"Holds{name}"], out[f"Of{name}"] = str(a), str(b)
        miss = [r for r in rows if not r["holds"]]
        out[f"MissBy{name}"] = pct(max([max(r["lo"] - 1, 1 - r["hi"]) for r in miss], default=0))
    everything = subject + hdr + clipped + elsewhere + stress
    ends, errors = trust(pick(subject, paper=1) + hdr + clipped + pick(elsewhere, paper=1) + stress)
    out.update(TrustNarrow=f"{ends[0]:.1f}", TrustWide=f"{ends[1]:.1f}", TrustErrNarrow=pct(errors[0]), TrustErrWide=pct(errors[2]))
    out["HoldsAll"], out["OfAll"] = (f"{v:,}".replace(",", "\\,") for v in coverage(everything))
    miss = [r for r in everything if not r["holds"]]
    # The text says that every exception is a capture whose own light is too bright.
    assert all(r["known"] > 1 and r["lo"] > 1 for r in miss), "a range missed light: rewrite the text"
    out["MissWord"] = word(len(miss))
    if miss:
        out["MissKnownLow"], out["MissKnownHigh"] = (f"{100 * f([r['known'] - 1 for r in miss]):.0f}" for f in (min, max))
        out["MissLoHigh"] = f"{100 * max(r['lo'] - 1 for r in miss):.1f}"
    sheet = pick(subject, paper=1)
    out["EstWorse"], out["EstCases"] = str(sum(abs(r["estimate"] - 1) > abs(r["known"] - 1) for r in sheet)), str(len(sheet))
    errors = np.abs(col([r for r in sheet if r["photos"] <= 24], "estimate") - 1)
    out["EstNinety"], out["EstFarthest"] = pct(np.quantile(errors, 0.9)), pct(errors.max())
    out["ElseNear"], out["ElseFar"] = (f"{f(col(elsewhere, 'distance')):.1f}" for f in (min, max))
    for name, rows in (("Hdr", hdr), ("Clip", clipped)):
        for s in sorted({r["strategy"] for r in rows}):
            S = "".join(w.capitalize() for w in s.split())
            for n, N in ((0, "Zero"), (1, "One"), (2, "Two"), (3, "Three"), (4, "Four"), (6, "Six")):
                q = pick(rows, strategy=s, added=n)
                out[f"Plan{name}{S}{N}"] = f"{by_room(q, ratio):.2f}"
                out[f"PlanErr{name}{S}{N}"] = pct(by_room(q, lambda g: off(g, "estimate")))
    for n, N in ((4, "Four"), (12, "Twelve")):
        for kind, K in (("hdr", "Hdr"), ("clipped", "Clip")):
            for paper, P in ((0, ""), (1, "Paper")):
                q = pick(elsewhere, photos=n, input=kind, paper=paper)
                out[f"Else{K}{N}{P}"] = f"{by_room(q, ratio):.1f}"
                out[f"ElseKnown{K}{N}"] = pct(by_room(q, lambda g: off(g, "known")))
                out[f"ElseEst{K}{N}{P}"] = pct(by_room(q, lambda g: off(g, "estimate")))
    for case, C in (("as assumed", "Base"), ("patterned", "Patterned"), ("glossy", "Glossy"), ("clutter", "Clutter")):
        for n, N in ((4, "Four"), (12, "Twelve")):
            q = pick(stress, case=case, photos=n)
            out[f"Acc{C}{N}"] = pct(np.mean(col(q, "accuracy")))
            out[f"StressRatio{C}{N}"] = f"{by_room(q, ratio):.1f}"
    for case, C in (("as assumed", "Base"), ("paper 10% darker than assumed", "DarkPaper")):
        out[f"StressEst{C}"] = pct(by_room(pick(stress, case=case), lambda g: off(g, "estimate")))
    for case, C in (("glossy", "Satin"), ("camera raised the contrast", "Contrast")):
        if q := pick(stress, case=case, photos=4):
            out[f"StressEst{C}"] = pct(by_room(q, lambda g: off(g, "estimate")))
    for r in ("clay", "plastic", "metal", "chrome"):
        for n, N in ((4, "Four"), (12, "Twelve"), (30, "Thirty")):
            q = pick(materials, object=r, photos=n)
            if q:
                out[f"MatKnown{r.capitalize()}{N}"] = pct(np.mean(col(q, "known_error")))
                out[f"MatEst{r.capitalize()}{N}"] = pct(np.mean(col(q, "estimate_error")))
    for name, which in (("Matte", ("clay", "plastic")), ("Shiny", ("metal", "chrome"))):
        q = [r for r in materials if r["object"] in which]
        out[f"MatHolds{name}"] = pct(np.mean(col(q, "holds"))) if q else "??"
    if tolerance:
        ok = (col(tolerance, "true_mean") <= col(tolerance, "mean")) & (col(tolerance, "true_tail") <= col(tolerance, "tail")) & \
             (col(tolerance, "true_paper") <= col(tolerance, "paper"))
        out.update(TolPass=str(int(ok.sum())), TolAll=str(len(ok)), TolMean=f"{100 * col(tolerance, 'mean').mean():.1f}",
                   TolTrue=f"{100 * col(tolerance, 'true_mean').mean():.1f}", TolExcess=f"{max(np.ceil(100 * (col(tolerance, 'true_mean') / col(tolerance, 'mean')).max() - 100), 0):.0f}",
                   TolExcessLarge=f"{max(np.ceil(100 * (col(tolerance, 'true_tail') / col(tolerance, 'tail')).max() - 100), 0):.0f}")
    out["INknownHdrLoss"], out["INknownClipLoss"] = out["KnownHdrFour"], out["KnownClipFour"]
    (HERE / "numbers.tex").write_text("% Written by make_figures.py.\n" + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(out.items())))
    return out


PICTURES = {"teaser": [("real_conference", "clipped", "")],
            "pictures": [("room_window", "clipped", "Window\nordinary photos"), ("room_uplight", "hdr", "Uplighter\nfull dynamic range"), ("room_lamps", "hdr", "Lamps\nfull dynamic range"),
                         ("real_classroom", "clipped", "Classroom (real)\nordinary photos")]}
SEEN = {"known": "as captured", "estimate": "our estimate", "darkest": "darkest possible", "brightest": "brightest possible", "truth": "truth"}


def composed(z, key):
    """The objects in the room under one of the lights, and their shadows on the table: what light_pictures.py has computed."""
    from scipy.ndimage import gaussian_filter
    image, table = z["room"].astype(float), z["table"]
    shade, size = np.zeros_like(image), image.shape[1] / 400
    shade[table] = z[f"{key}_shade"]
    weight = np.maximum(gaussian_filter(table.astype(float), size), 1e-6)
    image[table] *= np.stack([gaussian_filter(shade[..., k], size) / weight for k in range(3)], -1)[table]
    image[z["mask"]] = z[key]
    return image


def fig_pictures(name, cases):
    """One row per case (room, kind of photos, its name): the photos, and for every light what the objects see and how they look."""
    from capture_rooms import OUT
    from PIL import Image
    width, wide, tall, lowest = 7.1, 1.9, 1.22, -20  # inches; aspect of a picture; of the photos, in widths; panoramas down to this elevation
    names = any(label for _, _, label in cases)
    left = 0.27 * names
    w = (width - left - 0.03 * 5) / (5 + tall)
    pano = w * (90 - lowest) / 360
    row, top = pano + w / wide + 0.015, 0.16
    fig = plt.figure(figsize=(width, top + len(cases) * (row + 0.05)))
    height = fig.get_figheight()

    def place(image, x, y, w, h):
        """An image, cut to the shape of its frame."""
        H, W = image.shape[:2]
        if W * h > H * w:
            d = round(W - H * w / h)
            image = image[:, d // 2:W - (d - d // 2)]
        else:
            d = round(H - W * h / w)
            image = image[d // 2:H - (d - d // 2)]
        ax = fig.add_axes([x / width, 1 - (y + h) / height, w / width, h / height])
        ax.imshow(image, interpolation="lanczos", aspect="auto")
        ax.axis("off")
        return ax
    for n, (room, kind, label) in enumerate(cases):
        z = np.load(OUT / room / "light_pictures" / f"{kind}.npz")
        y, lum = top + n * (row + 0.05), np.array([0.2126, 0.7152, 0.0722])
        ys, xs = np.nonzero(z["mask"])
        middle, half = (xs.min() + xs.max()) / 2, 0.545 * (xs.max() - xs.min())
        bottom = min(z["mask"].shape[0], round(ys.max() + 0.1 * half))
        cut = slice(round(bottom - 2 * half / wide), bottom), slice(round(middle - half), round(middle + half))
        exposure = min(0.25 / np.median(z["room"][cut] @ lum), 0.42 / np.mean(z["truth"] @ lum))
        show = lambda v: np.clip(v * exposure, 0, 1) ** (1 / 2.2)
        if names:
            fig.text(0.11 / width, 1 - (y + row / 2) / height, label, rotation=90, ha="center", va="center", fontsize=6, linespacing=1.1)
        p, gap, x = z["photos"], 0.02, left
        for k in range(4):
            a, b = (tall * w - gap) / 2, (row - gap) / 2
            place(show(p[k]), x + (k % 2) * (a + gap), y + (k // 2) * (b + gap), a, b)
        x += tall * w + 0.03
        for key, title in SEEN.items():
            seen = show(z[f"{key}_seen"])
            seen = np.asarray(Image.fromarray((255 * seen + 0.5).astype(np.uint8)).resize((1024, 512), Image.LANCZOS), float) / 255
            if f"{key}_lost" in z.files:  # what no photo shows is hatched
                lost = np.clip(np.asarray(Image.fromarray(z[f"{key}_lost"]).resize((1024, 512), Image.BILINEAR)), 0, 1)[..., None]
                i, j = np.mgrid[:512, :1024]
                seen = seen * (1 - lost) + lost * np.where((i + j) // 14 % 2, 0.62, 0.8)[..., None]
            place(seen[:round(512 * (90 - lowest) / 180)], x, y, w, pano)
            ax = place(show(composed(z, key))[cut], x, y + pano + 0.015, w, w / wide)
            if key != "truth":
                ax.text(0.03, 0.05, f"{z[key][:, 1].mean() / z['truth'][:, 1].mean():.2f}", transform=ax.transAxes, color="white", fontsize=6.5, fontweight="bold").set_path_effects([patheffects.withStroke(linewidth=1.6, foreground="#222222")])
            if n == 0:
                fig.text((x + w / 2) / width, 1 - 0.115 / height, title, ha="center", va="baseline", fontsize=6.8)
            x += w + 0.03
        if n == 0:
            fig.text((left + tall * w / 2) / width, 1 - 0.115 / height, "4 photos", ha="center", va="baseline", fontsize=6.8)
    fig.savefig(FIG / f"{name}.pdf", dpi=300, metadata={"CreationDate": None})
    if name == "teaser":  # for the guide
        fig.savefig(FIG / "teaser.png", dpi=220)
    plt.close(fig)


def fig_own(rows):
    """A room of our own (own_light.py): the objects as photographed, and virtual ones in their place under each light from the first four ordinary photos; below, every case: the halves
    of the folded sheet and the objects, relative to their photos, without (pale) and with the sheet of paper."""
    from capture_rooms import OUT
    from own_light import HALVES, OBJECTS
    from scipy.ndimage import gaussian_filter
    folder = OUT / f"real_{rows[0]['room']}" / "objects"
    z, photos, lum = np.load(folder / "light.npz"), np.load(folder / "light_photos.npz")["photos"], np.array([0.2126, 0.7152, 0.0722])
    views, keys = z["shown"], {**SEEN, "truth": "photograph"}
    width, tall, wide, chart, gap = 7.1, 1.22, 4 / 3, 1.5, 0.03  # inches; the photos on the left, in widths; aspect of a picture
    w = (width - gap * 5) / (5 + tall)
    h, top = w / wide, 0.16
    fig = plt.figure(figsize=(width, top + len(views) * (h + gap) + chart))
    height = fig.get_figheight()

    def put(image, x, y, w, h):
        ax = fig.add_axes([x / width, 1 - (y + h) / height, w / width, h / height])
        H, W = image.shape[:2]
        d, e = (round(W - H * w / h), 0) if W * h > H * w else (0, round(H - W * h / w))  # cut to the shape of its frame
        ax.imshow(image[e // 2:H - (e - e // 2), d // 2:W - (d - d // 2)], interpolation="lanczos", aspect="auto")
        ax.axis("off")
        return ax
    title = lambda x, text: fig.text(x / width, 1 - 0.115 / height, text, ha="center", va="baseline", fontsize=6.8)
    title(tall * w / 2, "4 photos")
    for row, n in enumerate(views):
        y, photo, mask, table = top + row * (h + gap), z[f"photo_{n}"].astype(float), z[f"mask_{n}"], z[f"table_{n}"]
        exposure = 0.42 / np.mean(photo[mask] @ lum)
        show = lambda v, e=exposure: np.clip(v * e, 0, 1) ** (1 / 2.2)
        a, b = (tall * w - 0.02) / 2, (h - 0.02) / 2
        (H, W), spots = mask.shape, [np.nonzero(mask.any(k))[0][[0, -1]] for k in (1, 0)]
        half = min(H / 2, max(0.85 * np.ptp(spots[0]), 0.72 * np.ptp(spots[1]) / wide))  # the objects, and some of the table around them
        cut = tuple(slice(*(np.array((-1, 1)) * s + np.clip(np.mean(q), s, size - s)).round().astype(int)) for q, s, size in zip(spots, (half, half * wide), (H, W)))
        if row == 0:
            for k in range(4):
                put(show(photos[k], 0.25 / np.median(photos[k] @ lum)), (k % 2) * (a + 0.02), y + (k // 2) * (b + 0.02), a, b)
        elif row == 1 and len(sheets := sorted(folder.glob("folded*.npy"))) > 1:
            for k, f in enumerate((sheets[0], sheets[-1])):
                v = np.load(f).astype(float)
                put(show(v, 0.6 / np.percentile(v @ lum, 95)), k * (a + 0.02), y, a, h)
        x = tall * w + gap
        for key, name in keys.items():
            if key == "truth":
                image = photo
            else:
                image, shade = z[f"bare_{n}"].astype(float), np.zeros_like(photo)
                shade[table] = z[f"{key}_shade_{n}"]
                size = photo.shape[1] / 400
                weight = np.maximum(gaussian_filter(table.astype(float), size), 1e-6)
                image[table] *= np.stack([gaussian_filter(shade[..., k], size) / weight for k in range(3)], -1)[table]
                image[mask] = z[f"{key}_{n}"]
            ax = put(show(image)[cut], x, y, w, h)
            if key != "truth":
                ax.text(0.03, 0.05, f"{image[mask][:, 1].mean() / photo[mask][:, 1].mean():.2f}", transform=ax.transAxes, color="white", fontsize=6.5, fontweight="bold").set_path_effects([patheffects.withStroke(linewidth=1.6, foreground="#222222")])
            if row == 0:
                title(x + w / 2, name)
            x += w + gap
    # Every case. If no lamp is in the photos, full dynamic range changes nothing.
    first = min(r["photos"] for r in rows)
    case = lambda r: (r["set"], r["part"], r["paper"])
    hdr, clip = ({case(r): r for r in pick(rows, photos=first, kind=kind)} for kind in ("hdr", "clip"))
    kinds = [(clip, ORANGE, PEACH)] if all(abs(hdr[c]["estimate"] - r["estimate"]) < 1e-6 for c, r in clip.items()) else [(hdr, BLUE, PALE), (clip, ORANGE, PEACH)]
    ax = fig.add_axes([0.46 / width, 0.2 / height, 1 - 0.48 / width, (chart - 0.45) / height])
    x, ticks = 0.0, []
    for parts, label in [([p], "") for p in HALVES] + [([p], p) for p in OBJECTS]:
        left = x
        for q, strong, pale in kinds:
            for (_, part, paper), r in sorted(q.items()):
                if part not in parts or not paper:
                    continue
                bare = q[r["set"], part, 0.0]
                ax.plot([x, x], [bare["lo"], bare["hi"]], color=pale, lw=1.7, solid_capstyle="butt", zorder=2)
                ax.plot([x, x], [r["lo"], r["hi"]], color=strong, lw=1.7, solid_capstyle="butt", zorder=2)
                ax.plot(x, r["known"], "_", color=INK, ms=3.6, mew=1.1, zorder=3)
                ax.plot(x, r["estimate"], "o", color=strong, mec="white", mew=0.6, ms=3.6, zorder=4)
                x += 1
        ticks.append(((left + x - 1) / 2, label))
        x += 2.5 if parts[0] in HALVES[:3] else 5
    ticks = [(np.mean([t for t, _ in ticks[:4]]), "the four halves of the folded sheet"), *ticks[4:]]
    ax.axhline(1, color=INK, lw=0.7, zorder=1)
    ax.set_yscale("log")
    highest = 1.2 * max(r["hi"] for r in rows if r["photos"] == first)
    marks = [t for t in (1 / 16, 1 / 8, 0.25, 0.5, 1, 2, 4, 8, 16, 32, 64) if min(r["known"] for r in rows) / 1.5 < t <= highest]
    ax.set_ylim(top=highest)
    ax.set_yticks(marks, [f"{t:g}" if t >= 0.25 else f"1/{1 / t:.0f}" for t in marks])
    ax.minorticks_off()
    ax.set_xticks([v for v, _ in ticks], [v for _, v in ticks])
    ax.set_xlim(-2, x - 4)
    ax.grid(axis="y", color=GRID, lw=0.5)
    ax.tick_params(length=0)
    ax.set_ylabel("brightness / photo", labelpad=2)
    line = lambda c, label, **k: plt.Line2D([], [], color=c, label=label, **{"lw": 2.5, **k})
    names = ["ordinary photos"] if len(kinds) == 1 else ["full dynamic range", "ordinary photos"]
    handles = [h for (_, strong, pale), name in zip(kinds, names) for h in (line(pale, f"possible without the sheet of paper, {name}"), line(strong, "with it, and estimate"))]
    fig.legend(handles=[*handles, line(INK, "as captured", lw=0, marker="_", ms=6, mew=1.2)], loc="upper center", ncols=5, frameon=False, fontsize=6.8, handlelength=1.4, columnspacing=1.6, borderpad=0,
               bbox_to_anchor=(0.5, (chart - 0.06) / height))
    fig.savefig(FIG / "own.pdf", dpi=300, metadata={"CreationDate": None})
    plt.close(fig)


def own_numbers(rows):
    """Macros for the room of our own: OwnKnownHalfFourClip, OwnEstWhiteFourHdr, OwnRangeObjectsFourClip, ..., and how well the light of all photos agrees with the photographed paper and objects."""
    from own_light import HALVES, OBJECTS
    groups, out = {"Half": HALVES, "Halves": ["halves"], "White": OBJECTS[:1], "Box": OBJECTS[1:2], "Silver": OBJECTS[2:], "Objects": OBJECTS}, {}
    for n in dict.fromkeys(r["photos"] for r in rows):
        for kind, K in (("hdr", "Hdr"), ("clip", "Clip")):
            for name, parts in groups.items():
                a, b = ([r for r in pick(rows, photos=n, kind=kind, paper=paper) if r["part"] in parts] for paper in (0, 1))
                if b:
                    out |= {f"Own{k}{name}{word(int(n)).capitalize()}{K}": v for k, v in
                            {"Known": pct(off(b, "known")), "Bare": pct(off(a, "estimate")), "Est": pct(off(b, "estimate")), "Worst": pct(np.abs(col(b, "estimate") - 1).max()),
                             "RangeBare": f"{ratio(a):.1f}", "Range": f"{ratio(b):.1f}"}.items()}
    light = {r["part"]: r["all"] for r in rows}
    out |= {"OwnAllHalf": pct(np.mean([abs(light[p] - 1) for p in HALVES])), "OwnAllWorst": pct(max(abs(light[p] - 1) for p in HALVES)), "OwnOwn": pct(col(rows, "accuracy").mean()),
            "OwnSets": word(len({r["set"] for r in rows}))} | dict(zip(("OwnHolds", "OwnAll"), coverage(rows)))
    for f in (RESULTS / "own_light").glob("*.json"):
        about = json.loads(f.read_text())
        out |= {"OwnPhotos": about["photos"], "OwnTable": about["photos_of_the_table"], "OwnRest": about["photos"] - about["photos_of_the_table"], "OwnObjects": word(about["photos_of_objects"]), "OwnSize": r" \times ".join(f"{v:.1f}" for v in (about["size_m"][k] for k in (0, 2)))}
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in out.items()))
    return out


TRAINED = {"plain": "plain 3DGS", "nodepth": "trained for rays", "": "and with distances", "hdr": "and full range"}


def load_trained(folder="light_trained"):
    """Rows of trained_rooms.py, and per capture how the training went."""
    rows, info = load(folder), {}
    for f in sorted((RESULTS / folder).glob("*_training.json")):
        for name, d in json.loads(f.read_text()).items():
            info[f.name.removesuffix("_training.json"), name] = d
    return rows, info


def trained_table(groups):
    """groups: a title, rows and training of some rooms each; one block of columns for each."""
    body = []
    for base, title in (("casual", "$80$ photos of the table"), ("complete", "$160$ more of the whole room")):
        body.append(rf"\multicolumn{{{1 + 7 * len(groups)}}}{{l}}{{\emph{{" + title + "}}")
        for option, label in TRAINED.items():
            name, cells = base + "-" * bool(option) + option, [r"\quad " + label]
            for _, rows, info in groups:
                q, t = pick(rows, capture=name), [d["traced"] for (_, n), d in info.items() if n == name]
                a, b = pick(q, paper=0), pick(q, paper=1)
                cells += [f"{100 * np.mean([d[k] for d in t]):.0f}" for k in ("off_median_m", "off_90_m")]
                cells += [pct(by_room(q, lambda g: col(g, "accuracy").mean())), pct(by_room(a, lambda g: off(g, "known"))),
                          pct(by_room(b, lambda g: off(g, "estimate"))), f"{by_room(b, ratio):.1f}", "%d/%d" % coverage(q)]
            body.append(" & ".join(cells))
    titles = "" if len(groups) == 1 else "".join(rf"& \multicolumn{{7}}{{c}}{{{title}}} " for title, _, _ in groups) + r"\\ " + "".join(
        rf"\cmidrule(lr){{{2 + 7 * k}-{8 + 7 * k}}}" for k in range(len(groups))) + "\n"
    write_table("trained", titles + r"& \multicolumn{2}{c}{surfaces off (cm)} & own & \multicolumn{2}{c}{error (\%)} & & " * len(groups) + r"\\" "\n" +
                (r"& median & $90\%$ & (\%) & capt. & est. & range & holds " * len(groups)).rstrip(), body, "l" + "rrrrrrr" * len(groups))


def trained_numbers(rows, info, prefix="Tr"):
    """Macros for Sec. Trained captures, added to numbers.tex. Tr: the rooms
    the settings were chosen on, Te: the others."""
    out, own = {}, []
    for base in ("casual", "complete"):
        for option, tag in (("plain", "Plain"), ("nodepth", "Rays"), ("", "Depth"), ("hdr", "Hdr")):
            name = base + "-" * bool(option) + option
            q, t = pick(rows, capture=name), [d["traced"] for (_, n), d in info.items() if n == name]
            if not q:
                continue
            a, b, key = pick(q, paper=0), pick(q, paper=1), base.capitalize() + tag
            out["TrOff" + key] = f"{100 * np.mean([d['off_median_m'] for d in t]):.0f}"
            out["TrOffNinety" + key] = f"{100 * np.mean([d['off_90_m'] for d in t]):.0f}"
            own.append(by_room(q, lambda g: col(g, "accuracy").mean()))
            out["TrOwn" + key] = pct(own[-1])
            out["TrKnown" + key] = pct(by_room(a, lambda g: off(g, "known")))
            out["TrEst" + key] = pct(by_room(b, lambda g: off(g, "estimate")))
            out["TrRange" + key] = f"{by_room(b, ratio):.1f}"
    out["TrHolds"], out["TrAll"] = coverage(rows)
    out["TrKnownAll"], out["TrEstAll"] = pct(off(rows, "known")), pct(off(rows, "estimate"))
    psnr = [r["psnr"] for r in rows if "hdr" not in r["capture"]]
    out["TrPsnrLow"], out["TrPsnrHigh"] = f"{min(psnr):.0f}", f"{max(psnr):.0f}"
    out["TrOwnLow"], out["TrOwnHigh"] = pct(min(own)), pct(max(own))
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{prefix + k[2:]}}}{{{v}}}\n" for k, v in sorted(out.items())))


def fig_real(rows, folded=()):
    """Every single case in the real rooms, with a sheet of paper: what the capture shows, the estimate, and the range, also with the sheet folded."""
    with_fold = {(r["room"], r["place"], r["photos"], r["set"], r["kind"]): r for r in folded}
    cases = {n: [[pick(rows, room=room, place=p, photos=n, paper=1) for p in dict.fromkeys(r["place"] for r in pick(rows, room=room, photos=n))] for room in REAL] for n in (4, 12)}
    width = {n: sum(len(place) + 1.5 for room in v for place in room) + 6 for n, v in cases.items()}
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.65 if folded else 2.5), sharey=True, gridspec_kw={"width_ratios": list(width.values())})
    for ax, (n, rooms) in zip(axes, cases.items()):
        x, ticks = 0.0, []
        for label, places in zip(REAL.values(), rooms):
            left = x
            for q in places:
                for kind, c, pale in (("hdr", BLUE, PALE), ("clip", ORANGE, PEACH)):
                    for r in pick(q, kind=kind):
                        ax.plot([x, x], [r["lo"], r["hi"]], color=pale if folded else c, lw=1.7, solid_capstyle="butt", zorder=2)
                        if f := with_fold.get((r["room"], r["place"], r["photos"], r["set"], r["kind"])):
                            ax.plot([x, x], [f["lo"], f["hi"]], color=c, lw=1.7, solid_capstyle="butt", zorder=2)
                        ax.plot(x, r["known"], "_", color=INK, ms=3.6, mew=1.1, zorder=3)
                        ax.plot(x, r["estimate"], "o", color=c, mec="white", mew=0.6, ms=3.6, zorder=4)
                        x += 1
                x += 1.5
            if places:
                ticks.append(((left + x - 2.5) / 2, label.replace(" ", "\n")))
                x += 3
        ax.axhline(1, color=INK, lw=0.7, zorder=1)
        ax.set_yscale("log")
        ticks_y = [t for t in (0.25, 0.5, 1, 2, 4, 8, 16, 32) if t <= 1.2 * max(r["hi"] for r in rows if r["paper"])]
        ax.set_ylim(top=1.2 * max(r["hi"] for r in rows if r["paper"]))
        ax.set_yticks(ticks_y, [f"{t:g}" for t in ticks_y])
        ax.minorticks_off()
        ax.set_xticks([v for v, _ in ticks], [v for _, v in ticks])
        ax.set_xlim(-2, x - 2.5)
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.tick_params(length=0)
        ax.set_title(f"{n} photos and a sheet of paper", fontsize=7.5, loc="left")
    axes[0].set_ylabel("brightness of the cube (truth = 1)")
    line = lambda c, label, **k: plt.Line2D([], [], color=c, label=label, **{"lw": 2.5, **k})
    handles = [line(BLUE, "possible, and estimate, full dynamic range"), line(ORANGE, "the same, ordinary photos")]
    if folded:
        handles = [line(PALE, "possible, full dynamic range"), line(PEACH, "possible, ordinary photos"), line(BLUE, "the same with the sheet folded"), line(ORANGE, "the same with the sheet folded"),
                   line(INK_2, "estimate, sheet flat", lw=0, marker="o", mec="white", mew=0.6, ms=4.5)]
    handles.append(line(INK, "as captured", lw=0, marker="_", ms=6, mew=1.2))
    fig.legend(handles=handles, loc="upper center", ncols=3, frameon=False, fontsize=6.8, handlelength=1.4, columnspacing=1.8, labelspacing=0.35, borderpad=0, bbox_to_anchor=(0.5, 0.995))
    fig.tight_layout(pad=0.4, w_pad=1.0, rect=(0, 0, 1, 0.88 if folded else 0.93))
    fig.savefig(FIG / "real.pdf", metadata={"CreationDate": None})


def real_rooms(rows):
    """Table and macros for Sec. Real photographs, from the rows of real_light.py: a few real photos of a place, and the capture of all photos as the truth."""
    out, body = {}, []
    for n, count in ((4, "Four"), (12, "Twelve")):
        for kind, label in (("hdr", "full range"), ("clip", "ordinary")):
            cells = [rf"${n}$ photos, {label}"]
            for room in (*REAL, None):
                q = [r for r in pick(rows, photos=n, kind=kind) if room in (None, r["room"])]
                a, b = pick(q, paper=0), pick(q, paper=1)
                if not q:
                    cells += [""] * 5
                    continue
                values = {"Known": pct(by_room(a, lambda g: off(g, "known"))), "Est": pct(by_room(b, lambda g: off(g, "estimate"))), "Range": f"{by_room(a, ratio):.1f}", "RangePaper": f"{by_room(b, ratio):.1f}"}
                cells += [*values.values(), "%d/%d" % coverage(q)]
                if room is None:
                    values |= {"EstBare": pct(by_room(a, lambda g: off(g, "estimate"))), "Loss": pct(1 - by_room(a, lambda g: col(g, "known").mean()))}
                    if "one_light" in b[0]:  # not in results from before January 2027
                        values["One"] = pct(by_room(b, lambda g: off(g, "one_light")))
                    out |= {f"Real{k}{count}{kind.capitalize()}": v for k, v in values.items()}
            body.append(" & ".join(cells))
    names = [*REAL.values(), "Mean"]
    write_table("real", "".join(rf"& \multicolumn{{5}}{{c}}{{{x}}} " for x in names) + r"\\ " + "".join(rf"\cmidrule(lr){{{2 + 5 * k}-{6 + 5 * k}}}" for k in range(len(names))) + "\n" +
                "& \\multicolumn{2}{c}{error (\\%)} & \\multicolumn{2}{c}{range} & " * len(names) + r"\\" + "\n" + ("& capt. & est. & -- & paper & holds " * len(names)).rstrip(), body, "l" + "rrrrr" * len(names))
    out["RealHolds"], out["RealAll"] = coverage(rows)
    sheet, missed = pick(rows, paper=1), [r for r in rows if not r["holds"]]
    out["RealPaperHolds"], out["RealPaperAll"] = coverage(sheet)
    out |= {"RealBetter": sum(abs(r["estimate"] - 1) < abs(r["known"] - 1) for r in sheet), "RealOwnMean": pct(by_room(rows, lambda g: col(g, "accuracy").mean())),
            "RealMissedWord": word(len(missed))}
    errors, (_, thirds) = np.abs(col(sheet, "estimate") - 1), trust(sheet)
    out |= {"RealTrustErrRest": pct(np.mean(thirds[:2])), "RealTrustErrWide": pct(thirds[2]), "RealMedian": pct(np.median(errors)), "RealNinety": pct(np.quantile(errors, 0.9)), "RealWorst": pct(errors.max())}
    worse = [r for r in sheet if abs(r["estimate"] - 1) >= abs(r["known"] - 1)]
    out |= {"RealWorseWord": word(len(worse)), "RealWorseKnown": pct(off(worse, "known") if len(worse) < 2 else np.abs(col(worse, "known") - 1).max())}
    if "one_light" in sheet[0]:
        out["RealOneHallClip"] = pct(off(pick(sheet, room="lectureroom", kind="clip", photos=4), "one_light"))
    if missed:
        out |= {"RealMissLow": pct(min(col(missed, "lo")) - 1), "RealMissHigh": pct(max(col(missed, "lo")) - 1)}
    for n, count in ((4, "Four"), (12, "Twelve")):  # where the estimate fails: the lecture room with full dynamic range
        hall = pick(sheet, room="lectureroom", kind="hdr", photos=n)
        out |= {f"RealHallKnown{count}": pct(off(hall, "known")), f"RealHallEst{count}": pct(off(hall, "estimate"))}
    out |= {"RealPlaces": len({(r["room"], r["place"]) for r in rows}), "RealOwnLow": pct(min(col(rows, "accuracy"))), "RealOwnHigh": pct(max(col(rows, "accuracy")))}
    # The truth: how much its lamps were scaled to send the photos' light back to their cameras, does it agree with the trained captures, and does the object see holes in it?
    scaled = [json.loads(f.read_text())["lamps_scaled"] for f in sorted((RESULTS / "light_real").glob("*.json"))]
    out |= {"RealLampsLow": f"{min(scaled):.2f}", "RealLampsHigh": f"{max(scaled):.2f}", "RealTrained": pct(off(rows, "trained")), "RealLost": f"{100 * max(col(rows, 'lost')):.1f}"}
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(out.items())))


def real_variants(rows):
    """Macros for the variations of the study in real rooms: the sheet of paper folded, and with four photos only: the sheet at another place, the tolerance from whole blocks of wall,
    and light probes between the bumps of the walls. Each is compared with the same cases of the study itself. Does the true light pass the test of the capture?"""
    passes = lambda r: r["true_mean"] <= r["accuracy"] and r["true_tail"] <= r["tail"] and not r["true_sheet"] > r["sheet"]
    key = lambda r: tuple(r[k] for k in ("room", "place", "photos", "set", "kind", "paper"))
    mean = lambda q, k: pct(by_room(q, lambda g: col(g, k).mean()))
    sheet, by_key = pick(rows, paper=1), {key(r): r for r in rows}
    out = {"RealPass": sum(map(passes, sheet)), "RealTrue": mean(sheet, "true_mean"), "RealAllowed": mean(sheet, "accuracy")}
    if apart := load("light_real_apart"):
        for kind, K in (("hdr", "Hdr"), ("clip", "Clip")):
            q = pick(apart, kind=kind)
            bare = [by_key[(*key(r)[:-1], 0.0)] for r in q]
            out |= {f"Apart{name}{K}": pct(by_room(x, lambda g: off(g, k))) for name, x, k in (("Known", q, "known"), ("Bare", bare, "estimate"), ("One", q, "one_light"), ("Est", q, "estimate"))}
            out |= {f"ApartRangeBare{K}": f"{by_room(bare, ratio):.1f}", f"ApartRange{K}": f"{by_room(q, ratio):.1f}"}
        out |= dict(zip(("ApartHolds", "ApartAll"), coverage(apart))) | {"ApartNear": f"{min(col(apart, 'apart')):.1f}", "ApartFar": f"{max(col(apart, 'apart')):.1f}"}
    if blocks := pick(load("light_real_blocks"), paper=1):
        for name, q in (("Tile", [by_key[key(r)] for r in blocks]), ("Block", blocks)):
            out |= {f"Real{name}Pass": sum(map(passes, q)), f"Real{name}Own": mean(q, "accuracy"), f"Real{name}Range": f"{by_room(q, ratio):.1f}", f"Real{name}Holds": coverage(q)[0]}
        out["RealBlockAll"] = len(blocks)
    if folded := load("light_real_folded"):
        for n, kind, K in ((4, "hdr", "FourHdr"), (4, "clip", "FourClip"), (12, "hdr", "TwelveHdr"), (12, "clip", "TwelveClip")):
            if q := pick(folded, photos=n, kind=kind):
                flat = [by_key[(*key(r)[:-1], 1.0)] for r in q]
                out |= {f"Fold{name}{K}": pct(by_room(x, lambda g: off(g, k))) for name, x, k in (("Flat", flat, "estimate"), ("FlatOne", flat, "one_light"), ("Est", q, "estimate"), ("One", q, "one_light"))}
                out |= {f"FoldRangeFlat{K}": f"{by_room(flat, ratio):.1f}", f"FoldRange{K}": f"{by_room(q, ratio):.1f}"}
        out |= dict(zip(("FoldHolds", "FoldAll"), coverage(folded)))
    if near := load("light_real_near"):
        for name, q in (("Near", near), ("Front", [by_key[key(r)] for r in near])):
            out |= {f"Real{name}Own": mean(q, "accuracy"), f"Real{name}Range": f"{by_room(pick(q, paper=1), ratio):.1f}", f"Real{name}Est": pct(by_room(pick(q, paper=1), lambda g: off(g, "estimate")))}
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(out.items())))
    return out


def real_plan(hdr, clipped):
    """Figure and macros for the planner on real photographs, from the rows of real_plan.py: its range and error after each shot, and those of the other ways to choose."""
    out, few = {}, "Zero One Two Three Four Five Six".split()
    for kind, rows in (("Hdr", hdr), ("Clip", clipped)):
        for s in dict.fromkeys(r["strategy"] for r in rows):
            for n, count in enumerate(few):
                q = pick(rows, strategy=s, added=n)
                name = f"{kind}{s.title().replace(' ', '')}{count}"
                out |= {f"RealPlan{name}": f"{by_room(q, ratio):.1f}", f"RealPlanErr{name}": pct(by_room(q, lambda g: off(g, "estimate"))), f"RealPlanKnown{name}": pct(by_room(q, lambda g: off(g, "known")))}
        out[f"RealPlanShort{kind}"] = sum(r["action"] == "short" for r in pick(rows, strategy="look ahead"))
        out |= dict(zip((f"RealPlanHolds{kind}", f"RealPlanAll{kind}"), coverage(rows)))
    out["RealPlanCases"] = len({(r["room"], r["place"]) for r in hdr + clipped})
    fig_plan(hdr, clipped, "real_plan", "4 photos of the place and a sheet of paper")
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(out.items())))


def walls_table():
    """What do the walls add to the sheet of paper? Without them only the sheet has to be explained. Table walls.tex, and macros for the text: AloneAtFlatHdr, WallsRangeRealElseFoldClip, ...
    All with four photos. Nothing is written until every study is there."""
    load4 = lambda name: pick(load(name), photos=4)
    alone, ablation, real, real_alone = load("light_alone"), load("light_ablation"), pick(load4("light_real"), paper=1), load4("light_real_alone")
    objects, cubes = ([r for r in alone if r["object"].startswith("cube") == far] for far in (False, True))
    near, far = pick(real_alone, apart=0), [r for r in real_alone if r["apart"]]
    flat, fold = dict(sheet="flat", method="alone"), dict(sheet="folded", method="alone")
    distance = lambda rows, key: rf"${min(col(rows, key)):.1f}$--${max(col(rows, key)):.1f}$\,m" if rows else ""
    apart, apart_folded = load4("light_real_apart"), load4("light_real_apart_folded")
    groups = [("At", "Synthetic rooms: three objects beside the sheet", pick(objects, **flat), pick(ablation, method="ours"), pick(objects, **fold), pick(ablation, method="ours, sheet folded")),
              ("Else", f"Synthetic rooms: cubes, {distance(cubes, 'distance')} from it", pick(cubes, **flat), pick(load4("light_elsewhere"), paper=1), pick(cubes, **fold), pick(cubes, sheet="folded", method="walls")),
              ("RealAt", "Real rooms: a cube above the sheet", pick(near, paper=1), real, pick(near, paper=2), load4("light_real_folded")),
              ("RealElse", f"Real rooms: a cube, {distance(apart, 'apart')} from it", pick(far, paper=1), apart, pick(far, paper=2), apart_folded)]
    if not all(all(g[2:]) for g in groups) or len({r["room"] for r in alone}) < len(ROOMS):
        return print("tables/walls.tex is not written: a study is missing")
    body, out = [], {}
    for name, label, *parts in groups:
        body.append(rf"\multicolumn{{9}}{{l}}{{\emph{{{label}}}}}")
        for kinds, K, photos in ((("hdr",), "Hdr", "full range"), (("clipped", "clip"), "Clip", "ordinary")):
            cells = [r"\quad " + photos]
            for rows, who in zip(parts, ("AloneFlat", "WallsFlat", "AloneFold", "WallsFold")):
                q = [r for r in rows if r.get("input", r.get("kind")) in kinds]
                wide = by_room(q, ratio)
                cells += [pct(by_room(q, lambda g: off(g, "estimate"))), f"{wide:.1f}" if wide < 10 else f"{wide:.0f}"]
                out[f"{who[:5]}{name}{who[5:]}{K}"], out[f"{who[:5]}Range{name}{who[5:]}{K}"] = cells[-2:]
                out[f"{who[:5]}Holds{name}{who[5:]}{K}"] = "%d of %d" % coverage(q)
            body.append(" & ".join(cells))
    write_table("walls", r"& \multicolumn{4}{c}{sheet flat} & \multicolumn{4}{c}{sheet folded} \\ \cmidrule(lr){2-5}\cmidrule(lr){6-9}" "\n" + r"& \multicolumn{2}{c}{alone} & \multicolumn{2}{c}{with walls} " * 2 + r"\\" "\n" +
                ("& err. & range " * 4).rstrip(), body, "lrrrrrrrr")
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in out.items()))
    return out


def cap_numbers(rows):
    """Does our cap on the radiance of hidden light matter? CapAloneFlatQuarter, CapWallsFoldFour, ...: the range with a quarter of it, with the cap itself, and with four times as much; CapTimesFlat, CapTimesFold:
    how many times as wide the last one makes the range from the sheet alone; CapWallsMost: how much wider, in percent, it makes any range from walls and sheet."""
    if len({r["room"] for r in rows}) < len(ROOMS):
        return
    caps, out = sorted({r["cap"] for r in rows}), {}
    for method in ("alone", "walls"):
        for sheet, S in (("flat", "Flat"), ("folded", "Fold")):
            for cap, C in zip(caps, ("Quarter", "Ours", "Four")):
                wide = by_room(pick(rows, method=method, sheet=sheet, cap=cap), ratio)
                out[f"Cap{method.capitalize()}{S}{C}"] = f"{wide:.1f}" if wide < 10 else f"{wide:.0f}"
    for sheet, S in (("flat", "Flat"), ("folded", "Fold")):
        ours, four = (by_room(pick(rows, method="alone", sheet=sheet, cap=cap), ratio) for cap in caps[1:])
        out[f"CapTimes{S}"] = f"{four / ours:.1f}"
    walls = {cap: np.array([r["hi"] / r["lo"] for r in pick(rows, method="walls", cap=cap)]) for cap in caps}
    out["CapWallsMost"] = pct((walls[caps[2]] / walls[caps[1]]).max() - 1)
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in out.items()))


def cost_numbers(rows):
    """Seconds on one core, from the fastest to the slowest of three rooms; CostStep...: the means with the 400 tiles of the planner; CostReal: a place in the real rooms."""
    rooms, real = [r for r in rows if "choose" in r], [r for r in rows if "total" in r]
    every, few = [r for r in rooms if r["tiles"] > 450], [r for r in rooms if r["tiles"] <= 450]
    mean = lambda *keys: f"{sum(col(few, k).mean() for k in keys):.0f}"
    span = lambda q, key, to=0: f"{round(col(q, key).min(), to):.0f}--{round(col(q, key).max(), to):.0f}"
    out = {"CostTiles": span(every, "tiles", -1), "CostSimulate": span(every, "simulate"), "CostSolve": span(every, "solve"), "CostStepState": mean("simulate", "solve"), "CostStepChoose": mean("choose")}
    if real:
        out.update(CostReal=span(real, "total"), CostRealUnknowns=span(real, "unknowns", -2))
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in out.items()))


def main():
    FIG.mkdir(exist_ok=True)
    data = {k: load(f"light_{k}") for k in ("subject", "plan_hdr", "plan_clipped", "elsewhere", "stress", "materials", "ablation", "tolerance")}
    for k in ("plan_hdr", "plan_clipped"):
        data[k] += load(f"light_{k}_b")
    fig_setup()
    fig_subject(data["subject"])
    if data["plan_hdr"] and data["plan_clipped"]:
        fig_plan(data["plan_hdr"], data["plan_clipped"])
    fig_stress(data["stress"])
    tables(data["subject"], data["elsewhere"])
    numbers(*data.values(), load("light_power"))
    later = [by_room(pick(plan, strategy=k, added=n), lambda g: off(g, "estimate")) for plan in (data["plan_hdr"], data["plan_clipped"]) for k in {r["strategy"] for r in plan} for n in range(1, 7)]
    settings = load("light_estimates")
    with open(HERE / "numbers.tex", "a") as f:
        for kind, tag in (("hdr", "Hdr"), ("clipped", "Clip")):  # 2 to 24 photos of the table, not one lucky number of them
            few = [r for r in pick(data["subject"], input=kind, paper=1) if r["photos"] <= 24]
            for key, name in (("known", "Known"), ("estimate", "Est")):
                f.write(f"\\newcommand{{\\{name}Few{tag}}}{{{pct(np.mean([by_room(pick(few, photos=n), lambda g: off(g, key)) for n in (2, 4, 8, 24)]))}}}\n")
        f.write(f"\\newcommand{{\\PlanErrMin}}{{{pct(min(later))}}}\n\\newcommand{{\\PlanErrMax}}{{{pct(max(later))}}}\n")
        lamps = [r for r in pick(data["subject"], input="hdr", photos=4) if r["room"] == "room_lamps"]
        f.write(f"\\newcommand{{\\LampsKnown}}{{{100 * off(pick(lamps, paper=0), 'known'):.0f}}}\n\\newcommand{{\\LampsEst}}{{{100 * off(pick(lamps, paper=1), 'estimate'):.0f}}}\n")
        for key in ("tolerance", "best", "one", "two", "three"):
            for kind, tag in ((None, "All"), ("hdr", "Hdr"), ("clipped", "Clip")):
                q = settings if kind is None else pick(settings, input=kind)
                bias = by_room(q, lambda g: col(g, "estimate_" + key).mean() - 1)
                f.write(f"\\newcommand{{\\Set{key.capitalize()}{tag}}}{{{pct(by_room(q, lambda g: off(g, 'estimate_' + key)))}}}\n"
                        f"\\newcommand{{\\SetBias{key.capitalize()}{tag}}}{{{abs(100 * bias):.0f}}}\n")
        # The color of the objects: red or blue relative to green, whichever is farther off
        colors = load("light_colors")
        for light in ("captured", "alone", "linked"):
            if q := pick(colors, light=light):
                f.write(f"\\newcommand{{\\Color{light.capitalize()}}}{{{pct(by_room(q, lambda g: np.maximum(np.abs(col(g, 'red') / col(g, 'green') - 1), np.abs(col(g, 'blue') / col(g, 'green') - 1)).mean()))}}}\n")
        # What the worst case makes of the white walls of the lamp room, from four ordinary photos without and with a sheet of paper
        example = load("light_example")
        for paper, P in ((0, ""), (1, "Paper")):
            if q := pick(example, input="clipped", paper=paper):
                light = col(q, "light").mean()
                f.write(f"\\newcommand{{\\ExampleLight{P}}}{{{light:.1f}}}\n\\newcommand{{\\ExampleAlbedo{P}}}{{{0.7 / light:.2f}}}\n")
        # The objects lit by what a ball mirrors (learned_light.py): a real one, and those that a diffusion model paints
        balls = load("light_learned")
        for method, name in (("mirror ball", "Ball"), ("DiffusionLight-Turbo", "Learned")):
            if q := [r for r in balls if r["method"] == method]:
                f.write(f"\\newcommand{{\\{name}Error}}{{{pct(off(q, 'brightness'))}}}\n\\newcommand{{\\{name}Worst}}{{{pct(np.abs(col(q, 'brightness') - 1).max())}}}\n")
    chosen, others = load_trained(), load_trained("light_trained_test")
    if chosen[0]:
        trained_table([("Lamps, window", *chosen)] + [("Ceiling panels, partition, glowing ceiling", *others)] * bool(others[0]))
        trained_numbers(*chosen)
        if others[0]:
            trained_numbers(*others, prefix="Te")
            both, ceiling = chosen[0] + others[0], [r for r in others[0] if r["room"] in ("room_panels", "room_glow")]
            held, own = coverage(both), [by_room(pick(rows, capture=c), lambda g: col(g, "accuracy").mean()) for rows in (chosen[0], others[0]) for c in {r["capture"] for r in rows}]
            psnr = [r["psnr"] for r in both if "hdr" not in r["capture"]]
            clips = [r for r in others[0] if r["room"] != "room_glow"]  # there nothing is brighter than white
            with open(HERE / "numbers.tex", "a") as f:  # Ta: all five rooms; Ceiling: the two lit from the ceiling
                f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in {
                    "TaHolds": held[0], "TaAll": held[1], "TaOwnLow": pct(min(own)), "TaOwnHigh": pct(max(own)), "TaPsnrLow": f"{min(psnr):.0f}", "TaPsnrHigh": f"{max(psnr):.0f}",
                    "TeEstCompleteClipping": pct(by_room(pick(clips, capture="complete", paper=1), lambda g: off(g, "estimate"))),
                    **{f"Te{n}{tag}Ceiling": pct(by_room(pick(ceiling, capture=c, paper=p), lambda g: off(g, k)))
                       for n, k, p in (("Known", "known", 0), ("Est", "estimate", 1)) for tag, c in (("Hdr", "casual-hdr"), ("Depth", "casual"))}}.items()))
    if cost := load("light_cost"):
        cost_numbers(cost)
    if real := load("light_real"):
        real_rooms(real)
        if "one_light" in real[0]:
            real_variants(real)
        fig_real(real, load("light_real_folded"))
        walls_table()
        cap_numbers(load("light_cap"))
    if (hdr := load("light_real_plan_hdr")) and (clipped := load("light_real_plan_clipped")):
        real_plan(hdr, clipped)
    if own := load("own_light"):
        own_numbers(own)
        try:
            fig_own(own)
        except FileNotFoundError as e:
            print(f"figures/own.pdf stays as it is: no {e.filename} here (benchmarks/own_light.py --show renders it)")
    for name, cases in PICTURES.items():
        try:
            fig_pictures(name, cases)
        except FileNotFoundError as e:
            print(f"figures/{name}.pdf stays as it is: no {e.filename} here (benchmarks/light_pictures.py renders it)")


if __name__ == "__main__":
    main()
