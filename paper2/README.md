# Paper draft: "What the Walls Know: Light-Aware Capture for Object Insertion"

| File | What it is |
|---|---|
| [main.pdf](main.pdf) | the paper |
| [egsr.pdf](egsr.pdf) | the same text in the layout of Eurographics, anonymous, for the review |
| [supplement.pdf](supplement.pdf) | every single case behind the averages, all variants of the method, all settings; anonymous |
| [supplement_images.html](supplement_images.html) | its second part, for any browser: six captures under two lights side by side, with a slider from the darkest to the brightest light that the walls allow |
| [CODE.md](CODE.md) | the README of the code package for the reviewers |

How far the brightness of an inserted object is off, and how wide the range of everything that the walls still allow is (brightest over darkest):

| Photos | As captured | Our estimate, with a sheet of paper | Range |
|---|---:|---:|---:|
| Six synthetic rooms, 4 photos with full dynamic range | 33% | **2.8%** | 2.1 |
| the same, ordinary photos | 49% | **2.1%** | 2.4 |
| Three real rooms, 4 photos with full dynamic range | 40% | **8.2%** | 5.9 |
| the same, ordinary photos | 65% | **9.4%** | 7.2 |

The range holds the truth in 3,356 of 3,360 cases in the synthetic rooms and in 268 of 268 in the real ones. The method and the tool are explained in [../docs/LIGHT_AWARE_CAPTURE.md](../docs/LIGHT_AWARE_CAPTURE.md).

## Build

```bash
python3 benchmarks/light_pictures.py conference classroom conference:hdr room_window room_uplight:hdr room_lamps:hdr   # renders for Figs. 1 and 3 (10 minutes per room; needs captures/)
python3 paper2/make_figures.py          # plots, tables and every number in the text, from benchmarks/results/light_*
python3 paper2/check_claims.py          # does the text still say what the data show?
python3 paper2/make_supplement.py       # figures and tables of the supplement
python3 paper2/make_viewer.py           # supplement_images.html, from the same renders as Figs. 1 and 3
python3 paper2/update_guide.py          # the same numbers in docs/LIGHT_AWARE_CAPTURE.md
cd paper2 && pdflatex main && bibtex main && pdflatex main && pdflatex main && pdflatex supplement && pdflatex supplement && cd ..
paper/build_eg.sh ../paper2/egsr        # the layout of Eurographics
python3 paper/make_code_archive.py paper2    # the code for the reviewers, without names
```

Numbers in the text are LaTeX macros in `numbers.tex`, written by `make_figures.py`. After rerunning an experiment, read
the sentences around them again: a macro updates a number, not a claim.

## Before submission

- [ ] **A real room, captured twice, with a real sheet of paper. The submission waits for it** (decided on 1 January 2027). The [protocol](../docs/LIGHT_AWARE_CAPTURE.md#protocol-for-a-room-of-your-own)
      takes an evening and a camera. In the public rooms below, nobody measured the light, and the sheet of paper is computed.
- [x] Real photographs of three public rooms (`benchmarks/real_light.py`): a few photos that show a place are the casual capture, and all photos of the room together the truth.
- [x] All studies repeated with the final rules (1 January 2027): the simplest light within one standard error of the best, captured lamps scaled to the light of the photos, probes in front of rough walls,
      the sheet of paper as a measurement, no light from the unseen floor, and four times as many rays. Before, 120 of 3,348 ranges missed the truth in the synthetic rooms, and the estimate was off by 5 to 6% with four photos.
- [ ] The trained captures ([commands](../docs/CAPTURES.md#step-1-the-synthetic-rooms-trained)) are still older than these rules. New trainings run on 2 January.
- [ ] The planner on real photographs (`benchmarks/real_plan.py`), right after that.
- [ ] A learned baseline: DiffusionLight-Turbo paints a chrome ball into the photos, and the objects are lit by what it mirrors (`benchmarks/learned_light.py`, `benchmarks/chrome_balls.py`). The real mirror ball is
      done: 7.2% error, 28% at worst.
- [x] Compare every sentence about related work with the full texts (26 December 2026,
      [what came out](../docs/LITERATURE_REVIEW.md#checked-in-the-full-texts-26-december-2026)). LightHarmony3D and AIR, both from 2026, read the walls as we do.
- [ ] Search for new work right before submission; the closest papers are a few weeks old. Check the title of the IBM report by Kalaiah et al. (2004) on its first page; its server was down.
- [x] The layout of Eurographics. Candidate: EGSR (Lugano, July 2027), [dates and rules](../docs/RESEARCH_DIRECTION.md#eurographics-and-egsr-2027).
- [x] Code for the reviewers: `make_code_archive.py paper2` packs the renderer, the method, the experiments and the numbers, and stops if a name is left in it. Make it again when the numbers are final.
- [x] Author: Abu Bakar. Acknowledge everyone who contributed to the renderer (final version only, submissions are anonymous).
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
