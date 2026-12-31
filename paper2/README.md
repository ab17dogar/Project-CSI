# Paper draft: "What the Walls Know: Light-Aware Capture for Object Insertion"

`main.pdf` is built from these sources:

```bash
python3 paper2/make_figures.py          # plots, tables and every number in the text, from benchmarks/results/light_*
python3 benchmarks/light_pictures.py conference classroom room_window room_uplight:hdr   # renders for Figs. 1 and 3 (10 minutes per room; needs captures/), before make_figures.py
python3 paper2/check_claims.py          # does the text still say what the data show?
python3 paper2/update_guide.py          # the same numbers in docs/LIGHT_AWARE_CAPTURE.md
cd paper2 && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

Numbers in the text are LaTeX macros in `numbers.tex`, written by `make_figures.py`. After rerunning an experiment, read
the sentences around them again: a macro updates a number, not a claim.

The method and the tool are explained in [../docs/LIGHT_AWARE_CAPTURE.md](../docs/LIGHT_AWARE_CAPTURE.md).

## Before submission

- [x] **Trained captures of the synthetic rooms** ([commands](../docs/CAPTURES.md#step-1-the-synthetic-rooms-trained)). Real training, exact truth, Sec. "Trained captures": the
      settings were chosen on two rooms and then fixed for three others.
- [ ] **A real room, captured twice.** Everything here is synthetic. The [protocol](../docs/LIGHT_AWARE_CAPTURE.md#protocol-for-a-room-of-your-own)
      takes an afternoon, a camera and a GPU for training. This decides whether the paper stands.
- [x] Until then, real photographs of three public rooms (`benchmarks/real_light.py`, 30 December 2026): a few of them that show a table are the casual capture, and all of them together the truth. The range holds in 253 of 256 cases, with a
      sheet of paper in all. The estimate helps with ordinary photos in every room (57% to 16% error on average), and does harm with HDR photos of the lecture room.
- [ ] The planner on the same photographs (`benchmarks/real_plan.py`): it runs after the last studies of paper 1.
- [ ] Repeat all studies with two changes in the code. The results in `benchmarks/results/light_*` are older than both (up to commit 2ea8ca7).
      1. The estimate takes the simplest light that predicts other walls as well as the best one, within one standard error (`SIMPLER = 1` in `light_bounds.py`, since 31 December 2026). In the lecture room the best one
         wins by a hair, with lamps that are not there.
      2. Captured lamps are scaled to send into the photos the light that these recorded, as `light_transport` sees it (`same_light`). In the synthetic rooms they were up to 11% too bright so far, and all 120
         ranges that miss the truth are due to that.
- [x] Compare every sentence about related work with the full texts (26 December 2026,
      [what came out](../docs/LITERATURE_REVIEW.md#checked-in-the-full-texts-26-december-2026)). LightHarmony3D and AIR, both from December 2026, read the walls as we do.
- [ ] Search for new work right before submission; the closest papers are a few weeks old.
- [ ] A learned baseline: DiffusionLight-Turbo paints a chrome ball into each of the four photos of the table, and the objects are lit by what it mirrors
      (`benchmarks/learned_light.py`, also with a real mirror ball for comparison). The real mirror ball is done (30 December 2026): 7% error, 28% at worst. The painting (`benchmarks/chrome_balls.py`) is
      written but not yet run; it needs a GPU or a night on a recent CPU.
- [x] Author: Abu Bakar. Acknowledge everyone who contributed to the renderer (final version only, submissions are anonymous).
- [ ] The venue's template and page limit. Candidates: Eurographics short papers (4 pages, 22 January 2027,
      [dates and rules](../docs/RESEARCH_DIRECTION.md#eurographics-and-egsr-2027)), 3DV, ISMAR (capture guidance).
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
