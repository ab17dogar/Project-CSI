#!/usr/bin/env python3
"""Figures and tables of the light-aware capture paper, from the committed results.

    python3 paper2/make_figures.py            # plots, tables, numbers in the text
    python3 paper2/make_figures.py teaser     # also the teaser (renders; needs captures/)

Reads benchmarks/results/light_{subject,plan_hdr,plan_clipped,elsewhere,stress,ablation,materials}/<room>.csv
(and plan_hdr_b, plan_clipped_b: a second set of starting photos),
written by benchmarks/light_aware.py, light_trained and light_trained_test (trained_rooms.py), light_real (real_light.py) and light_real_plan_{hdr,clipped} (real_plan.py), and writes paper2/figures/, paper2/tables/ and paper2/numbers.tex.
Brightness is always relative to what a perfect capture would give, green channel.
"""
import csv
import json
import subprocess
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
BLUE, PALE, ORANGE, GREEN = "#2a78d6", "#a9cbf2", "#eb6834", "#1baf7a"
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


def off(rows, key):
    """Mean distance from the truth."""
    return float(np.abs(col(rows, key) - 1).mean())


def ratio(rows):
    """Geometric mean of hi / lo."""
    return float(np.exp(np.log(col(rows, "hi") / col(rows, "lo")).mean()))


def coverage(rows):
    return int(col(rows, "holds").sum()), len(rows)


def by_room(rows, f):
    """f per room, then averaged: rooms count equally."""
    groups = defaultdict(list)
    for r in rows:
        groups[r["room"]].append(r)
    return float(np.mean([f(g) for g in groups.values()]))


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


def fig_plan(hdr, clipped, name="plan", worst=0.19, start="4 photos of the subject and a sheet of paper"):
    style = {"subject": ("more photos of the subject", MUTED, (0, (1, 1.2))), "random": ("random", MUTED, "-"),
             "surface": ("most new surface (oracle)", ORANGE, "-"), "bracket": ("the same, every photo bracketed", ORANGE, (0, (3, 1.2))),
             "response": ("where light would matter", GREEN, "-"), "look ahead": ("where the worst case hides (ours)", BLUE, "-")}
    fig, axes = plt.subplots(2, 2, figsize=(7.1, 3.7), sharex=True, sharey="row")
    for j, (rows, title) in enumerate(((hdr, "Photos with full dynamic range"), (clipped, "Ordinary photos; a short exposure counts as a shot"))):
        steps = sorted({int(r["added"]) for r in rows})
        for s in [k for k in style if any(r["strategy"] == k for r in rows)]:
            label, c, ls = style[s]
            for i, f in enumerate((ratio, lambda q: off(q, "estimate"))):
                y = [by_room(pick(rows, strategy=s, added=n), f) for n in steps]
                axes[i, j].plot(steps, y, color=c, ls=ls, lw=2 if s == "look ahead" else 1.4, marker="o", ms=3.5, mec="white", mew=0.6,
                                label=label, zorder=5 if s == "look ahead" else 3)
        axes[0, j].set_title(title, fontsize=7.5, loc="left")
        axes[1, j].set_xlabel(f"shots added to {start}")
        axes[1, j].legend(frameon=False, fontsize=6.6, loc="upper right", ncols=1, labelspacing=0.35)
    axes[0, 0].set_ylabel("possible range,\nbrightest / darkest")
    axes[1, 0].set_ylabel("error of the estimate")
    axes[1, 0].yaxis.set_major_formatter(lambda v, _: f"{100 * v:.0f}%")
    axes[0, 0].set_ylim(bottom=1)
    axes[1, 0].set_ylim(0, worst)
    axes[1, 0].set_yticks(np.arange(0, worst, 0.05 if worst < 0.3 else 0.1))
    for ax in axes.ravel():
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.tick_params(length=0)
    fig.tight_layout(pad=0.4, w_pad=1.2)
    fig.savefig(FIG / f"{name}.pdf", metadata={"CreationDate": None})


CASES = {"as assumed": "as assumed", "photo exposures 10% off": "each photo's exposure 10% off",
         "room 0.5 m larger than assumed": "room 0.5 m larger than assumed", "paper 10% darker than assumed": "paper 10% darker than assumed", "glossy": "satin walls, polished floor",
         "clutter": "unseen furniture blocks light", "patterned": "planks, stripes, posters, rug"}


def fig_stress(rows):
    """Every single range: does it hold the truth?"""
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 3.0), sharey=True)
    for ax, n in zip(axes, (4, 12)):
        y, ticks = 0.0, []
        for case, label in CASES.items():
            q = pick(rows, case=case, photos=n)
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
    pct = lambda v: f"{100 * v:.0f}"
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


ABLATION = {"ours": "ours", "ours, no paper": "without paper", "every tile its own paint": "without shared paint",
            "best fit": "best fit instead of simplest", "unseen = mean of the seen": "holes filled with the mean",
            "tiles 0.45 m": r"tiles of $0.45$\,m (ours $0.3$)", "patches 0.4 m": r"patches of $0.4$\,m (ours $0.6$)",
            "patches 0.9 m": r"patches of $0.9$\,m"}


def ablation_table(rows):
    body = []
    for key, label in ABLATION.items():
        cells = []
        for kind in ("hdr", "clipped"):
            q = pick(rows, method=key, input=kind)
            cells += [f"{100 * by_room(q, lambda g: off(g, 'estimate')):.0f}", "--" if q[0]["lo"] == "" else f"{by_room(q, ratio):.1f}"]
        body.append(" & ".join([label] + cells))
    q = pick(rows, method="ours")
    known = [f"{100 * by_room(pick(q, input=k), lambda g: off(g, 'known')):.0f}" for k in ("hdr", "clipped")]
    body.insert(0, f"as captured & {known[0]} & -- & {known[1]} & --")
    write_table("ablation", r"& \multicolumn{2}{c}{full range} & \multicolumn{2}{c}{ordinary} \\" "\n"
                r"& error (\%) & range & error (\%) & range", body, "lrrrr")


def numbers(subject, hdr, clipped, elsewhere, stress, materials, ablation, tolerance):
    """\\newcommand for every number the text quotes."""
    out = {}
    pct = lambda v: f"{100 * v:.0f}"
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
    out["HoldsAll"], out["OfAll"] = (f"{v:,}".replace(",", "\\,") for v in coverage(everything))
    miss = [r for r in everything if not r["holds"]]
    # The text says that every exception is a capture whose own light is too bright.
    assert all(r["known"] > 1 and r["lo"] > 1 for r in miss), "a range missed light: rewrite the text"
    out["MissKnownLow"], out["MissKnownHigh"] = (pct(f([r["known"] - 1 for r in miss])) for f in (min, max))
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
                   TolTrue=f"{100 * col(tolerance, 'true_mean').mean():.1f}")
    out["INknownHdrLoss"], out["INknownClipLoss"] = out["KnownHdrFour"], out["KnownClipFour"]
    (HERE / "numbers.tex").write_text("% Written by make_figures.py.\n" + "".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(out.items())))
    return out


def teaser(room="room_panels", width=320, spp=1024):
    """The objects as captured, estimated, at both ends of the range, and in truth."""
    from capture_rooms import OBJECT_MATERIALS, OBJECTS, OUT, read_pfm, scene_xml
    from light_aware import CELL, LIMIT, study, subject_sets
    from light_bounds import BINARY, consistent_light, run_transport, tile_accuracy, variation
    d = OUT / room / "light_teaser"
    d.mkdir(parents=True, exist_ok=True)
    s = study(room, 4, "_teaser")
    photos = subject_sets(s, 4, 1)[0]
    st = s.simulate(s.capture(photos, True), photos, spp=16)
    render = lambda xml, stem, n: subprocess.run([str(x) for x in (ROOT / "build" / "Raytracer", "--scene", xml, "--samples", n, "--width", width,
                                                                   "--quiet", "--no-denoise", "--out", f"{stem}.png", "--pfm", f"{stem}.pfm",
                                                                   "--geometry-out", stem)], check=True, capture_output=True)
    (d / "bare.xml").write_text(scene_xml(OBJECT_MATERIALS, OBJECTS, width=width))
    render(d / "bare.xml", d / "bare", 1)
    render(OUT / room / "room.xml", d / "room", 1024)
    mask = read_pfm(d / "bare_depth.pfm")[..., 0] > 0
    rows = np.full(mask.shape, -1, np.int32)
    rows[mask] = np.arange(mask.sum())
    field = '<GaussianField file="state.ply"/>'
    (s.dir / "big.xml").write_text(scene_xml(OBJECT_MATERIALS, field + OBJECTS, width=width))
    (d / "work").mkdir(exist_ok=True)
    _, b = run_transport(s.dir / "state.xml", d / "work", st["hull"], CELL, None, s.dir / "big.xml", rows, st["clusters"], st["g"]["share"],
                         st["unseen"], st["refine"], spp=spp, threads=4)
    truth_xml = d / "truth.xml"
    truth_xml.write_text((OUT / room / "truth.xml").read_text().replace('<Width value="160"/>', f'<Width value="{width}"/>'))
    rows.astype("<i4").tofile(d / "rows.i32")
    subprocess.run([str(x) for x in (BINARY, "--reference", OUT / room / "room.xml", "--scene", truth_xml, "--rows", d / "rows.i32", "--spp", 512,
                                     "--threads", 4, "--out", d / "t")], check=True)
    out = {"known": b.known.copy(), "truth": np.fromfile(d / "t_reference.f32", "<f4").reshape(-1, 3)}
    for k in ("estimate", "darkest", "brightest"):
        out[k] = np.zeros_like(out["known"])
    a, T = st["a"], st["tiles"]
    limit = np.where((a.response.sum(0) > 1e-9) | (b.response.sum((0, 1)) > 1e-9), LIMIT, 0.0)
    tol = tile_accuracy(T, a, st["hull"], st["g"], limit)
    for c in range(3):
        m = consistent_light(T, a, c, limit, tol)
        x = m.estimate(variation(a, st["hull"], st["g"], c))
        _, _, x0, x1 = m.extremes(b.response[:, c].mean(0))
        for k, v in (("estimate", x), ("darkest", x0), ("brightest", x1)):
            out[k][:, c] = b.known[:, c] + b.response[:, c] @ v
        middle = out["estimate"][:, c].mean()  # moved into the range, as in light_aware.py
        out["estimate"][:, c] *= np.clip(middle, out["darkest"][:, c].mean() * (1 - tol.mean), out["brightest"][:, c].mean() * (1 + tol.mean)) / middle
    np.savez_compressed(d / "teaser.npz", mask=mask, room=read_pfm(d / "room.pfm"), white=s.white, accuracy=tol.mean,
                        photos=np.stack([np.minimum(s.views[i]["rgb"], s.white) for i in photos]), **out)


def draw_teaser(room="room_panels"):
    from capture_rooms import OUT
    z = np.load(OUT / room / "light_teaser" / "teaser.npz")
    show = lambda v: np.clip(np.clip(1.6 * v / float(z["white"]), 0, 1) ** (1 / 2.2), 0, 1)
    p = [show(v) for v in z["photos"]]
    gap = np.ones((p[0].shape[0], 4, 3)), np.ones((4, 2 * p[0].shape[1] + 4, 3))
    panels = [("4 ordinary photos", np.concatenate([np.concatenate([p[0], gap[0], p[1]], 1), gap[1], np.concatenate([p[2], gap[0], p[3]], 1)], 0))]
    mean = lambda k: float(z[k][:, 1].mean() / z["truth"][:, 1].mean())
    h, w = z["mask"].shape
    y, x = np.nonzero(z["mask"])
    cy = slice(max(0, y.min() - 28), min(h, y.max() + 22))
    span = cy.stop - cy.start
    cx = slice(max(0, x.min() - 6), min(w, x.max() + 7))
    for key, title in (("known", "as captured"), ("estimate", "our estimate"), ("darkest", "darkest possible"), ("brightest", "brightest possible"),
                       ("truth", "truth")):
        img = z["room"].copy()
        img[z["mask"]] = z[key]
        panels.append((title if key == "truth" else f"{title}: {mean(key):.2f}", show(img)[cy, cx]))
    # Every panel at its own aspect ratio, all of one height.
    aspect = [img.shape[1] / img.shape[0] for _, img in panels]
    fig, axes = plt.subplots(1, 6, figsize=(7.1, 7.1 / sum(aspect) / 0.84), width_ratios=aspect)
    for ax, (t, img) in zip(axes, panels):
        ax.imshow(img, interpolation="lanczos", aspect="auto")
        ax.set_title(t, fontsize=6.8, pad=3)
        ax.axis("off")
    fig.subplots_adjust(0.002, 0.01, 0.998, 0.86, wspace=0.03)
    fig.savefig(FIG / "teaser.pdf", dpi=400, metadata={"CreationDate": None})
    return {k: mean(k) for k in ("known", "estimate", "darkest", "brightest")}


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
                cells += [f"{100 * by_room(q, lambda g: col(g, 'accuracy').mean()):.0f}", f"{100 * by_room(a, lambda g: off(g, 'known')):.0f}",
                          f"{100 * by_room(b, lambda g: off(g, 'estimate')):.0f}", f"{by_room(b, ratio):.1f}", "%d/%d" % coverage(q)]
            body.append(" & ".join(cells))
    titles = "" if len(groups) == 1 else "".join(rf"& \multicolumn{{7}}{{c}}{{{title}}} " for title, _, _ in groups) + r"\\ " + "".join(
        rf"\cmidrule(lr){{{2 + 7 * k}-{8 + 7 * k}}}" for k in range(len(groups))) + "\n"
    write_table("trained", titles + r"& \multicolumn{2}{c}{surfaces off (cm)} & own & \multicolumn{2}{c}{error (\%)} & & " * len(groups) + r"\\" "\n" +
                (r"& median & $90\%$ & (\%) & capt. & est. & range & holds " * len(groups)).rstrip(), body, "l" + "rrrrrrr" * len(groups))


def trained_numbers(rows, info, prefix="Tr"):
    """Macros for Sec. Trained captures, added to numbers.tex. Tr: the rooms
    the settings were chosen on, Te: the others."""
    out = {}
    for base in ("casual", "complete"):
        for option, tag in (("plain", "Plain"), ("nodepth", "Rays"), ("", "Depth"), ("hdr", "Hdr")):
            name = base + "-" * bool(option) + option
            q, t = pick(rows, capture=name), [d["traced"] for (_, n), d in info.items() if n == name]
            if not q:
                continue
            a, b, key = pick(q, paper=0), pick(q, paper=1), base.capitalize() + tag
            out["TrOff" + key] = f"{100 * np.mean([d['off_median_m'] for d in t]):.0f}"
            out["TrOffNinety" + key] = f"{100 * np.mean([d['off_90_m'] for d in t]):.0f}"
            out["TrOwn" + key] = f"{100 * by_room(q, lambda g: col(g, 'accuracy').mean()):.0f}"
            out["TrKnown" + key] = f"{100 * by_room(a, lambda g: off(g, 'known')):.0f}"
            out["TrEst" + key] = f"{100 * by_room(b, lambda g: off(g, 'estimate')):.0f}"
            out["TrRange" + key] = f"{by_room(b, ratio):.1f}"
    out["TrHolds"], out["TrAll"] = coverage(rows)
    out["TrKnownAll"], out["TrEstAll"] = f"{100 * off(rows, 'known'):.0f}", f"{100 * off(rows, 'estimate'):.0f}"
    own = [float(v) for k, v in out.items() if k.startswith("TrOwn")]
    psnr = [r["psnr"] for r in rows if "hdr" not in r["capture"]]
    out["TrPsnrLow"], out["TrPsnrHigh"] = f"{min(psnr):.0f}", f"{max(psnr):.0f}"
    out["TrOwnLow"], out["TrOwnHigh"] = f"{min(own):.0f}", f"{max(own):.0f}"
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{prefix + k[2:]}}}{{{v}}}\n" for k, v in sorted(out.items())))


def fig_real(rows):
    """Every single case in the real rooms, with a sheet of paper: what the capture shows, the estimate, and the range."""
    cases = {n: [[pick(rows, room=room, place=p, photos=n, paper=1) for p in dict.fromkeys(r["place"] for r in pick(rows, room=room, photos=n))] for room in REAL] for n in (4, 12)}
    width = {n: sum(len(place) + 1.5 for room in v for place in room) + 6 for n, v in cases.items()}
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.5), sharey=True, gridspec_kw={"width_ratios": list(width.values())})
    for ax, (n, rooms) in zip(axes, cases.items()):
        x, ticks = 0.0, []
        for label, places in zip(REAL.values(), rooms):
            left = x
            for q in places:
                for kind, c in (("hdr", BLUE), ("clip", ORANGE)):
                    for r in pick(q, kind=kind):
                        ax.plot([x, x], [r["lo"], r["hi"]], color=c, lw=1.7, solid_capstyle="butt", zorder=2)
                        ax.plot(x, r["known"], "_", color=INK, ms=3.6, mew=1.1, zorder=3)
                        ax.plot(x, r["estimate"], "o", color=c, mec="white", mew=0.6, ms=3.6, zorder=4)
                        x += 1
                x += 1.5
            if places:
                ticks.append(((left + x - 2.5) / 2, label.replace(" ", "\n")))
                x += 3
        ax.axhline(1, color=INK, lw=0.7, zorder=1)
        ax.set_yscale("log")
        ax.set_ylim(top=36)
        ax.set_yticks([0.25, 0.5, 1, 2, 4, 8, 16, 32], ["0.25", "0.5", "1", "2", "4", "8", "16", "32"])
        ax.minorticks_off()
        ax.set_xticks([v for v, _ in ticks], [v for _, v in ticks])
        ax.set_xlim(-2, x - 2.5)
        ax.grid(axis="y", color=GRID, lw=0.5)
        ax.tick_params(length=0)
        ax.set_title(f"{n} photos and a sheet of paper", fontsize=7.5, loc="left")
    axes[0].set_ylabel("brightness of the cube (truth = 1)")
    handles = [plt.Line2D([], [], color=BLUE, lw=2.5, label="possible, and estimate, full dynamic range"), plt.Line2D([], [], color=ORANGE, lw=2.5, label="the same, ordinary photos"),
               plt.Line2D([], [], color=INK, marker="_", ls="", ms=6, mew=1.2, label="as captured")]
    fig.legend(handles=handles, loc="upper center", ncols=3, frameon=False, fontsize=6.8, handlelength=1.4, columnspacing=1.8, borderpad=0, bbox_to_anchor=(0.5, 0.995))
    fig.tight_layout(pad=0.4, w_pad=1.0, rect=(0, 0, 1, 0.93))
    fig.savefig(FIG / "real.pdf", metadata={"CreationDate": None})


def real_rooms(rows):
    """Table and macros for Sec. Real photographs, from the rows of real_light.py: a few real photos of a place, and the capture of all photos as the truth."""
    pct, out, body = lambda v: f"{100 * v:.0f}", {}, []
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


def real_plan(hdr, clipped):
    """Figure and macros for the planner on real photographs, from the rows of real_plan.py: its range and error after each shot, and those of the other ways to choose."""
    out, few = {}, "Zero One Two Three Four Five Six".split()
    for kind, rows in (("Hdr", hdr), ("Clip", clipped)):
        for s in dict.fromkeys(r["strategy"] for r in rows):
            for n, count in enumerate(few):
                q = pick(rows, strategy=s, added=n)
                name = f"{kind}{s.title().replace(' ', '')}{count}"
                out |= {f"RealPlan{name}": f"{by_room(q, ratio):.1f}", f"RealPlanErr{name}": f"{100 * by_room(q, lambda g: off(g, 'estimate')):.0f}", f"RealPlanKnown{name}": f"{100 * by_room(q, lambda g: off(g, 'known')):.0f}"}
        out[f"RealPlanShort{kind}"] = sum(r["action"] == "short" for r in pick(rows, strategy="look ahead"))
        out |= dict(zip((f"RealPlanHolds{kind}", f"RealPlanAll{kind}"), coverage(rows)))
    out["RealPlanCases"] = len({(r["room"], r["place"]) for r in hdr + clipped})
    worst = max(by_room(pick(rows, strategy=s, added=n), lambda g: off(g, "estimate")) for rows in (hdr, clipped) for s in {r["strategy"] for r in rows} for n in range(len(few)))
    fig_plan(hdr, clipped, "real_plan", 1.12 * worst, "4 photos of the place and a sheet of paper")
    with open(HERE / "numbers.tex", "a") as f:
        f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in sorted(out.items())))


def main():
    FIG.mkdir(exist_ok=True)
    if "teaser" in sys.argv[1:]:
        teaser()
    data = {k: load(f"light_{k}") for k in ("subject", "plan_hdr", "plan_clipped", "elsewhere", "stress", "materials", "ablation", "tolerance")}
    for k in ("plan_hdr", "plan_clipped"):
        data[k] += load(f"light_{k}_b")
    fig_subject(data["subject"])
    if data["plan_hdr"] and data["plan_clipped"]:
        fig_plan(data["plan_hdr"], data["plan_clipped"])
    fig_stress(data["stress"])
    tables(data["subject"], data["elsewhere"])
    if data["ablation"]:
        ablation_table(data["ablation"])
    numbers(*data.values())
    plan = data["plan_clipped"]
    later = [100 * by_room(pick(plan, strategy=k, added=n), lambda g: off(g, "estimate")) for k in {r["strategy"] for r in plan} for n in range(1, 7)]
    settings = pick(load("light_estimates"), paper=1)
    with open(HERE / "numbers.tex", "a") as f:
        for kind, tag in (("hdr", "Hdr"), ("clipped", "Clip")):  # 2 to 24 photos of the table, not one lucky number of them
            few = [r for r in pick(data["subject"], input=kind, paper=1) if r["photos"] <= 24]
            for key, name in (("known", "Known"), ("estimate", "Est")):
                f.write(f"\\newcommand{{\\{name}Few{tag}}}{{{100 * np.mean([by_room(pick(few, photos=n), lambda g: off(g, key)) for n in (2, 4, 8, 24)]):.0f}}}\n")
        f.write(f"\\newcommand{{\\PlanErrClipMin}}{{{min(later):.0f}}}\n\\newcommand{{\\PlanErrClipMax}}{{{max(later):.0f}}}\n")
        lamps = [r for r in pick(data["subject"], input="hdr", photos=4) if r["room"] == "room_lamps"]
        f.write(f"\\newcommand{{\\LampsKnown}}{{{100 * off(pick(lamps, paper=0), 'known'):.0f}}}\n\\newcommand{{\\LampsEst}}{{{100 * off(pick(lamps, paper=1), 'estimate'):.0f}}}\n")
        for key in ("tolerance", "fitted", "halfway"):
            for kind, tag in ((None, "All"), ("hdr", "Hdr"), ("clipped", "Clip")):
                q = settings if kind is None else pick(settings, input=kind)
                bias = by_room(q, lambda g: col(g, "estimate_" + key).mean() - 1)
                f.write(f"\\newcommand{{\\Set{key.capitalize()}{tag}}}{{{100 * by_room(q, lambda g: off(g, 'estimate_' + key)):.0f}}}\n"
                        f"\\newcommand{{\\SetBias{key.capitalize()}{tag}}}{{{abs(100 * bias):.0f}}}\n")
        # The objects lit by what a ball mirrors (learned_light.py): a real one, and those that a diffusion model paints
        balls = load("light_learned")
        for method, name in (("mirror ball", "Ball"), ("DiffusionLight-Turbo", "Learned")):
            if q := [r for r in balls if r["method"] == method]:
                e = 100 * np.abs(col(q, "brightness") - 1)
                f.write(f"\\newcommand{{\\{name}Error}}{{{e.mean():.0f}}}\n\\newcommand{{\\{name}Worst}}{{{e.max():.0f}}}\n")
    chosen, others = load_trained(), load_trained("light_trained_test")
    if chosen[0]:
        trained_table([("Lamps, window", *chosen)] + [("Ceiling panels, partition, glowing ceiling", *others)] * bool(others[0]))
        trained_numbers(*chosen)
        if others[0]:
            trained_numbers(*others, prefix="Te")
            both, ceiling = chosen[0] + others[0], [r for r in others[0] if r["room"] in ("room_panels", "room_glow")]
            held, own = coverage(both), [100 * by_room(pick(rows, capture=c), lambda g: col(g, "accuracy").mean()) for rows in (chosen[0], others[0]) for c in {r["capture"] for r in rows}]
            psnr = [r["psnr"] for r in both if "hdr" not in r["capture"]]
            clips = [r for r in others[0] if r["room"] != "room_glow"]  # there nothing is brighter than white
            with open(HERE / "numbers.tex", "a") as f:  # Ta: all five rooms; Ceiling: the two lit from the ceiling
                f.write("".join(f"\\newcommand{{\\{k}}}{{{v}}}\n" for k, v in {
                    "TaHolds": held[0], "TaAll": held[1], "TaOwnLow": f"{min(own):.0f}", "TaOwnHigh": f"{max(own):.0f}", "TaPsnrLow": f"{min(psnr):.0f}", "TaPsnrHigh": f"{max(psnr):.0f}",
                    "TeEstCompleteClipping": f"{100 * by_room(pick(clips, capture='complete', paper=1), lambda g: off(g, 'estimate')):.0f}",
                    **{f"Te{n}{tag}Ceiling": f"{100 * by_room(pick(ceiling, capture=c, paper=p), lambda g: off(g, k)):.0f}"
                       for n, k, p in (("Known", "known", 0), ("Est", "estimate", 1)) for tag, c in (("Hdr", "casual-hdr"), ("Depth", "casual"))}}.items()))
    if real := load("light_real"):
        real_rooms(real)
        fig_real(real)
    if (hdr := load("light_real_plan_hdr")) and (clipped := load("light_real_plan_clipped")):
        real_plan(hdr, clipped)
    try:
        print(draw_teaser())
    except FileNotFoundError:
        print("no teaser: run with 'teaser' first")


if __name__ == "__main__":
    main()
