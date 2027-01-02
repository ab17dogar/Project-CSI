#!/usr/bin/env python3
"""Every single case of the studies, for the supplement: python3 paper2/make_supplement.py, then pdflatex supplement (twice).

Reads what make_figures.py reads and writes figures/supp_*.pdf and tables/supplement_*.tex. A study that is not there yet is left out."""
import sys

import matplotlib.pyplot as plt
import numpy as np

import make_figures as m
from make_figures import AXIS, BLUE, GRID, INK, INK_2, MUTED, ORANGE, PALE, PEACH, by_room, col, coverage, load, off, pct, pick, ratio

KINDS = {"hdr": ("full dynamic range", BLUE, PALE), "clipped": ("ordinary photos", ORANGE, PEACH), "clip": ("ordinary photos", ORANGE, PEACH)}
TRAINED = {"plain": "plain 3DGS", "nodepth": "trained for rays", "": "for rays, with distances", "hdr": "the same, full dynamic range"}
missing = []


def clean(ax, axis="y"):
    ax.grid(axis=axis, color=GRID, lw=0.5)
    ax.tick_params(length=0)


def save(fig, name):
    fig.savefig(m.FIG / f"supp_{name}.pdf", metadata={"CreationDate": None})
    plt.close(fig)


def fig_cases(rows):
    """The main study: every object in every set of photos, without and with the sheet of paper."""
    fig, axes = plt.subplots(len(m.ROOMS), 2, figsize=(7.1, 7.5), sharex=True, sharey=True)
    for line, (room, name) in zip(axes, m.ROOMS.items()):
        for ax, kind in zip(line, ("hdr", "clipped")):
            title, strong, pale = KINDS[kind]
            x, ticks = 0.0, []
            for n in (2, 4, 8, 24, 84):
                q, left = pick(rows, room=room, input=kind, photos=n), x
                for s, o in sorted({(r["set"], r["object"]) for r in q}):
                    bare, sheet = (pick(q, set=s, object=o, paper=p)[0] for p in (0, 1))
                    for r, c in ((bare, pale), (sheet, strong)):
                        ax.plot([x, x], [r["lo"], r["hi"]], color=c, lw=3.4, solid_capstyle="butt", zorder=2)
                    ax.plot(x, bare["known"], "_", color=INK, ms=5, mew=1.2, zorder=3)
                    ax.plot(x, sheet["estimate"], "o", color=strong, mec="white", mew=0.7, ms=4, zorder=4)
                    x += 1
                ticks.append(((left + x - 1) / 2, str(n)))
                x += 1.5
            ax.axhline(1, color=INK, lw=0.7, zorder=1)
            ax.set_yscale("log")
            ax.set_ylim(0.2, 40)
            ax.set_yticks([0.25, 1, 4, 16], ["0.25", "1", "4", "16"])
            ax.minorticks_off()
            ax.set_xticks([t for t, _ in ticks], [t for _, t in ticks])
            ax.set_xlim(-1.5, x - 1)
            clean(ax)
            ax.set_title(f"{name}, {title}", fontsize=7.5, loc="left", pad=3)
    for ax in axes[-1]:
        ax.set_xlabel("photos")
    line = lambda c, label, **k: plt.Line2D([], [], color=c, label=label, **{"lw": 3, **k})
    fig.legend(handles=[line(PALE, "possible, full range"), line(PEACH, "possible, ordinary"), line(BLUE, "with a sheet of paper"), line(ORANGE, "with a sheet of paper"),
                        line(INK_2, "estimate with the sheet", lw=0, marker="o", mec="white", mew=0.7, ms=5), line(INK, "as captured", lw=0, marker="_", ms=7, mew=1.3)],
               loc="upper center", ncols=3, frameon=False, fontsize=6.8, handlelength=1.3, columnspacing=2.5, labelspacing=0.3, borderpad=0, bbox_to_anchor=(0.5, 0.998))
    fig.supylabel("brightness of the object (truth = 1)", fontsize=7.5, x=0.004)
    fig.tight_layout(pad=0.4, w_pad=1.0, h_pad=0.6, rect=(0.012, 0, 1, 0.962))
    save(fig, "cases")


def fig_plans(hdr, clipped):
    """The planner room by room: the range after every shot, mean over objects and starting sets."""
    fig, axes = plt.subplots(2, len(m.ROOMS), figsize=(7.1, 2.8), sharex=True)
    for line, rows, label in zip(axes, (hdr, clipped), ("full range", "ordinary photos")):
        for ax, (room, name) in zip(line, m.ROOMS.items()):
            q = pick(rows, room=room)
            if not q:
                ax.axis("off")  # nothing clips under the glowing ceiling
                continue
            for s, (_, c, ls) in m.STRATEGIES.items():
                if p := pick(q, strategy=s):
                    steps = sorted({int(r["added"]) for r in p})
                    ax.plot(steps, [ratio(pick(p, added=n)) for n in steps], color=c, ls=ls, lw=1.8 if s == "look ahead" else 1.1, zorder=5 if s == "look ahead" else 3)
            ax.set_ylim(bottom=1)
            clean(ax)
            ax.set_title(name, fontsize=7, loc="left", pad=3)
        line[0].set_ylabel(f"range,\n{label}")
    for ax in axes[1]:
        ax.set_xlabel("shots added")
    axes[0, -1].set_xlabel("shots added")
    axes[0, -1].tick_params(labelbottom=True)
    fig.legend(handles=[plt.Line2D([], [], color=c, ls=ls, lw=1.6, label=label) for label, c, ls in m.STRATEGIES.values()], loc="upper center", ncols=3, frameon=False, fontsize=6.6,
               handlelength=1.8, columnspacing=2.5, labelspacing=0.3, borderpad=0, bbox_to_anchor=(0.5, 0.995))
    fig.tight_layout(pad=0.4, w_pad=0.4, rect=(0, 0, 1, 0.9))
    save(fig, "plans")


def fig_elsewhere(rows):
    """Does it matter how far from the sheet the object stands? Twelve cubes in each room, four photos."""
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.0), sharey=True)
    edges = np.array([0.0, 1.2, 1.7, 1.95, 2.2, 9.0])
    for ax, kind in zip(axes, ("hdr", "clipped")):
        title = KINDS[kind][0]
        for paper, key, c, label, z in ((0, "known", MUTED, "as captured", 2), (0, "estimate", PALE, "estimate without the sheet", 3), (1, "estimate", BLUE, "estimate with the sheet", 4)):
            q = pick(rows, input=kind, photos=4, paper=paper)
            d, e = col(q, "distance"), 100 * np.abs(col(q, key) - 1)
            ax.plot(d, e, "o", color=c, ms=2.6, mew=0, alpha=0.55, zorder=z)
            at = [(d[k].mean(), e[k].mean()) for a, b in zip(edges, edges[1:]) if (k := (d >= a) & (d < b)).sum() >= 5]
            ax.plot(*zip(*at), color=c, lw=2, zorder=z + 3, label=label)
        clean(ax)
        ax.set_ylim(0, 85)
        ax.yaxis.set_major_formatter(lambda v, _: f"{v:.0f}%")
        ax.set_title(title[0].upper() + title[1:], fontsize=7.5, loc="left")
        ax.set_xlabel("distance from the sheet of paper (m)")
    axes[0].set_ylabel("error of the cube")
    fig.legend(*axes[0].get_legend_handles_labels(), loc="upper center", ncols=3, frameon=False, fontsize=6.8, handlelength=1.4, columnspacing=2.5, borderpad=0, bbox_to_anchor=(0.5, 0.995))
    fig.tight_layout(pad=0.4, w_pad=1.0, rect=(0, 0, 1, 0.93))
    save(fig, "elsewhere")


def fig_tolerance(synthetic, real, blocks):
    """The error that a capture allows, and the one that the true light makes on its tiles: below the line it passes this part of the test."""
    fig, axes = plt.subplots(1, 2, figsize=(7.1, 2.3))
    sheet = lambda rows: [r for r in rows if r["paper"]]
    series = [[(synthetic, "mean", BLUE, "a partial capture")],
              [(sheet(real), "accuracy", ORANGE, "single tiles held out")] + [(sheet(blocks), "accuracy", PALE, "blocks of wall held out")] * bool(blocks)]
    for ax, title, group in zip(axes, ("Synthetic rooms", "Real rooms"), series):
        top = 1.08 * max(100 * max(col(rows, k).max(), col(rows, "true_mean").max()) for rows, k, _, _ in group)
        ax.plot([0, top], [0, top], color=INK, lw=0.7, zorder=1)
        for rows, key, c, label in group:
            ax.plot(100 * col(rows, key), 100 * col(rows, "true_mean"), "o", color=c, mec="white", mew=0.4, ms=4, label=label, zorder=3)
        ax.set(xlim=(0, top), ylim=(0, top))
        clean(ax, "both")
        ax.set_title(title, fontsize=7.5, loc="left")
        ax.set_xlabel("mean error that the capture allows (%)")
        ax.set_ylabel("mean error of the true light (%)")
        ax.legend(frameon=False, fontsize=6.6, loc="upper left", handletextpad=0.2)
    fig.tight_layout(pad=0.4, w_pad=1.5)
    save(fig, "tolerance")


def ablation(rows):
    """The ablation room by room: error and range."""
    out = []
    for kind, title in (("hdr", "Full dynamic range"), ("clipped", "Ordinary photos")):
        q = pick(rows, input=kind)
        body, ours = [], pick(q, method="ours")
        places = [*m.ROOMS, None]
        of = lambda part, room: [r for r in part if room in (None, r["room"])]
        body.append(" & ".join(["as captured"] + [f"{pct(by_room(of(ours, room), lambda g: off(g, 'known')))} & --" for room in places]))
        for key, label in m.ABLATION.items():
            if part := pick(q, method=key):
                body.append(" & ".join([label] + [pct(by_room(of(part, room), lambda g: off(g, "estimate"))) + " & " + ("--" if part[0]["lo"] == "" else f"{by_room(of(part, room), ratio):.1f}")
                                                 for room in places]))
        out.append(rf"\multicolumn{{{1 + 2 * len(places)}}}{{l}}{{\emph{{{title}}}}}")
        out += [r"\quad " + b for b in body]
    names = [*m.ROOMS.values(), "Mean"]
    m.write_table("supplement_ablation", "".join(rf"& \multicolumn{{2}}{{c}}{{{n}}} " for n in names) + r"\\ " + "".join(rf"\cmidrule(lr){{{2 + 2 * k}-{3 + 2 * k}}}" for k in range(len(names))) + "\n"
                  + ("& error & range " * len(names)).rstrip(), out, "l" + "rr" * len(names))


wide = lambda x: f"{x:.1f}" if x < 10 else f"{x:.0f}"


def span(r):
    return f"{r['lo']:.2f}--{r['hi']:.2f}"


def real_cases(rows, folded):
    """Every case in the real rooms, in a table over several pages."""
    with_fold = {(r["room"], r["place"], r["photos"], r["set"], r["kind"]): r for r in folded}
    body = []
    for room, name in m.REAL.items():
        for place in dict.fromkeys(r["place"] for r in pick(rows, room=room)):
            first = True
            for r in pick(rows, room=room, place=place, paper=1):
                bare, f = pick(rows, room=room, place=place, photos=r["photos"], set=r["set"], kind=r["kind"], paper=0)[0], with_fold.get((room, place, r["photos"], r["set"], r["kind"]))
                cells = [name, place.replace("place", "place ")] if first else ["", ""]
                cells += [f"{r['photos']:.0f}", f"{r['set'] + 1:.0f}", "full" if r["kind"] == "hdr" else "ordinary", f"{100 * r['accuracy']:.0f}", f"{r['known']:.2f}",
                         f"{bare['estimate']:.2f}", span(bare), f"{r['one_light']:.2f}", f"{r['estimate']:.2f}", span(r), *([f"{f['estimate']:.2f}", span(f)] if f else ["", ""] if folded else [])]
                body.append(r"\addlinespace[3pt] " * (first and bool(body)) + " & ".join(cells) + r" \\")
                first = False
    head = (r"& & & & & own & & \multicolumn{2}{c}{without a sheet} & sheet & \multicolumn{2}{c}{with a sheet}" + r" & \multicolumn{2}{c}{sheet folded}" * bool(folded) + r" \\ \cmidrule(lr){8-9}\cmidrule(lr){11-12}" + r"\cmidrule(lr){13-14}" * bool(folded) + "\n"
            r"room & place & photos & set & range & (\%) & capt. & est. & range & alone & est. & range" + " & est. & range" * bool(folded) + r" \\ \midrule")
    (m.TAB / "supplement_real.tex").write_text("\\begin{longtable}{lllllrrrrrrr" + "rr" * bool(folded) + "}\\toprule\n" + head + "\\endhead\n\\bottomrule\\endfoot\n" + "\n".join(body) + "\n\\end{longtable}\n")


def real_variants(rows):
    """The variants of the study in the real rooms, room by room, four photos each, next to the same cases of the study itself, and below them what the sheet can do without the walls."""
    key = lambda r: tuple(r[k] for k in ("room", "place", "photos", "set", "kind"))
    flat = {key(r): r for r in pick(rows, paper=1)}
    body = []
    for folder, label in ((None, "as in the paper"), ("light_real_folded", "sheet folded"), ("light_real_apart", "sheet elsewhere"), ("light_real_apart_folded", "sheet folded, elsewhere"), ("light_real_blocks", r"blocks of $1.2$\,m held out"),
                          ("light_real_near", r"walls measured at $1.2$\,cm")):
        q = pick(rows, paper=1, photos=4) if folder is None else [r for r in load(folder) if r["paper"] and r["photos"] == 4]
        if not q:
            missing.append(folder)
            continue
        cells = [label]
        for room in m.REAL:
            for kind in ("hdr", "clip"):
                part = pick(q, room=room, kind=kind)
                cells += [pct(off(part, "estimate")), f"{ratio(part):.1f}"] if part else ["", ""]
        body.append(" & ".join(cells + ["%d/%d" % coverage(q)]))
        if folder is None:
            uniform = " & ".join(["the same light from everywhere"] + [x for room in m.REAL for kind in ("hdr", "clip") for x in (pct(off(pick(q, room=room, kind=kind), "one_light")), "--")] + [""])
        assert all(key(r) in flat for r in q)
    alone = pick(load("light_real_alone"), photos=4)
    if not alone:
        missing.append("light_real_alone")
    head = lambda text: rf"\multicolumn{{14}}{{l}}{{\emph{{{text}}}}}"
    body = [head("Walls and sheet"), *body, head("The sheet alone"), uniform]
    for apart, where in ((False, ""), (True, ", elsewhere")):
        for paper, how in ((1, "flat"), (2, "folded")):
            if q := [r for r in alone if (r["apart"] > 0) == apart and r["paper"] == paper]:
                body.append(" & ".join([f"simplest light, {how}{where}"] + [x for room in m.REAL for kind in ("hdr", "clip") for part in (pick(q, room=room, kind=kind),) for x in (pct(off(part, "estimate")), wide(ratio(part)))]
                                       + ["%d/%d" % coverage(q)]))
    m.write_table("supplement_variants", "".join(rf"& \multicolumn{{4}}{{c}}{{{n}}} " for n in m.REAL.values()) + r"& \\ " + "".join(rf"\cmidrule(lr){{{2 + 4 * k}-{5 + 4 * k}}}" for k in range(3)) + "\n"
                  + r"& \multicolumn{2}{c}{full range} & \multicolumn{2}{c}{ordinary} " * 3 + r"& \\" + "\n" + "& error & range " * 6 + "& holds", body, "l" + "rr" * 6 + "r")


def trained(groups):
    """The trained captures, room by room."""
    body = []
    for rows, info in groups:
        for room in dict.fromkeys(r["room"] for r in rows):
            body.append(rf"\multicolumn{{8}}{{l}}{{\emph{{{m.ROOMS[room]}}}}}")
            for name, label in [(base + "-" * bool(option) + option, f"{photos}: {way}") for base, photos in (("casual", "table"), ("complete", "whole room")) for option, way in TRAINED.items()]:
                q, t = pick(rows, room=room, capture=name), info[room, name]["traced"]
                body.append(" & ".join([r"\quad " + label, f"{100 * t['off_median_m']:.0f}", f"{100 * t['off_90_m']:.0f}", pct(col(q, "accuracy").mean()), pct(off(pick(q, paper=0), "known")), pct(off(pick(q, paper=1), "estimate")),
                                        f"{ratio(pick(q, paper=1)):.1f}", "%d/%d" % coverage(q)]))
    m.write_table("supplement_trained", r"& \multicolumn{2}{c}{surfaces off (cm)} & own & \multicolumn{2}{c}{error (\%)} & & \\" "\n" r"& median & $90\%$ & (\%) & capt. & est. & range & holds", body, "lrrrrrrr")


def own(rows):
    """The room of our own (own_light.py): the halves of the folded sheet, their mean, and the objects."""
    body = []
    for part in dict.fromkeys(r["part"] for r in rows):
        cells = ["mean of the halves" if part == "halves" else part]
        for kind in ("hdr", "clip"):
            bare, sheet = (pick(rows, part=part, kind=kind, paper=paper, photos=4) for paper in (0, 1))
            cells += [pct(off(sheet, "known")), pct(off(bare, "estimate")), pct(off(sheet, "estimate")), f"{ratio(bare):.1f}", f"{ratio(sheet):.1f}"]
        q = pick(rows, part=part, photos=4)
        body.append(" & ".join([*cells, f"{q[0]['all']:.2f}", "%d/%d" % coverage(q)]))
    m.write_table("supplement_own", r"& \multicolumn{5}{c}{full range} & \multicolumn{5}{c}{ordinary photos} & & \\ \cmidrule(lr){2-6}\cmidrule(lr){7-11}" "\n" + r"& \multicolumn{3}{c}{error} & \multicolumn{2}{c}{range} " * 2 + r"& & \\" "\n"
                  + "& capt. & -- & paper & -- & paper " * 2 + "& all & holds", body, "l" + "r" * 12)


def settings():
    """Every constant of the method, as the code has it."""
    from inspect import signature
    import light_aware as la
    import light_bounds as lb
    import light_report as lr
    import real_light as rl
    rows = [("tiles on the visible surfaces", rf"${la.TILE}$\,m, at most $900$ ($400$ for the planner)", "ablation"),
            ("patches of unseen surfaces, voxels of unseen space", rf"${la.CELL}$\,m", "the size of hidden light that one is willing to consider"),
            ("cells to tell seen from unseen space", rf"${la.FINE}$\,m", "the smallest lamp that could hide there"),
            ("Gaussians of fused captures", rf"grid of ${la.VOXEL}$\,m", ""),
            ("rays per point on the walls; points per tile", rf"${lb.RAYS}$; $4$", "no better with four times as many"),
            ("rays per point on the sheet, and on the cube in trained and real captures", rf"${lb.FINER}$ times as many", ""),
            (r"rays per point on the cubes of Sec.~\ref*{paper-sec:elsewhere}", "$4$ times as many", ""),
            ("paths per pixel of the three objects", rf"${signature(la.study.simulate).parameters['spp'].default}$", ""),
            ("captured surface: where a ray ends, and what a photo shows", r"opaque to more than $50\%$", ""),
            ("tiles that may emit light", rf"clipped in part, or ${signature(lb.make_tiles).parameters['suspect_factor'].default:.0f}$ times as bright as the median Gaussian", ""),
            (r"albedo of a wall, $\rho_{\min}$ and $\rho_{\max}$", rf"${lb.RHO_MIN}$ and ${lb.RHO_MAX}$", "what paint can have"),
            ("one paint: change from Gaussian to Gaussian", r"less than $10\%$", ""),
            ("sheet of paper: albedo", r"$0.85 \pm 5\%$", "office paper"),
            ("sheet of paper: error in the estimate", rf"${100 * lb.SHEET:.0f}\%$, doubled until consistent light exists", ""),
            (r"$\kappa$: percentile of the errors", r"$90$", ""),
            ("simplest light within so many standard errors", rf"${lb.SIMPLER:.0f}$", "the usual rule; ablation"),
            ("cost of unseen space and of clipped surfaces", r"$4$ patch sides and $0.05$", "a lamp in space shines to all sides; what clipped is bright for certain"),
            ("planner: candidates whose range is computed", "$10$", ""),
            ("planner: a photo settles an unknown if it shows", "more than half of it", ""),
            ("largest unknown radiance", rf"${la.LIMIT:.0f}$", r"more than any lamp in the synthetic rooms; with a sheet of paper it does not matter (Sec.~\ref*{paper-sec:range})"),
            ("stress test: raised contrast of sRGB values $v$", r"$v + \frac{1}{2}(3v^2 - 2v^3 - v)$", "typical for JPEGs"),
            ("real rooms: light measured in front of a wall by", rf"${lr.PROBES:.0f}$ standard deviations of its roughness", "how well tiles agree"),
            ("real rooms: cube and sheet above the captured surface", rf"${100 * rl.GAP:.0f}$\,cm", "where the light no longer changes with the height")]
    m.write_table("supplement_settings", "setting & value & chosen by", [" & ".join(r) for r in rows], "".join(rf">{{\raggedright\arraybackslash}}p{{{w}cm}}" for w in (6.4, 5, 5)))


def main():
    data = {k: load(f"light_{k}") for k in ("subject", "plan_hdr", "plan_clipped", "elsewhere", "ablation", "power", "tolerance", "real")}
    for k in ("plan_hdr", "plan_clipped"):
        data[k] += load(f"light_{k}_b")
    fig_cases(data["subject"])
    fig_plans(data["plan_hdr"], data["plan_clipped"])
    fig_elsewhere(data["elsewhere"])
    fig_tolerance(data["tolerance"], data["real"], load("light_real_blocks"))
    ablation(data["ablation"] + data["power"])
    real_cases(data["real"], load("light_real_folded"))
    real_variants(data["real"])
    trained([m.load_trained(), m.load_trained("light_trained_test")])
    if ours := load("own_light"):
        own(ours)
    settings()
    print("supplement: figures and tables are written" + (f", without {', '.join(missing)}" if missing else ""))


if __name__ == "__main__":
    sys.exit(main())
