# Paper draft: "What the Walls Know: Light-Aware Capture for Object Insertion"

`main.pdf` is built from these sources:

```bash
python3 paper2/make_figures.py          # plots, tables and every number in the text, from benchmarks/results/light_*
python3 paper2/make_figures.py teaser   # also the first figure; renders for a few minutes and needs captures/
cd paper2 && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

Numbers in the text are LaTeX macros in `numbers.tex`, written by `make_figures.py`. After rerunning an experiment, read
the sentences around them again: a macro updates a number, not a claim.

The method and the tool are explained in [../docs/LIGHT_AWARE_CAPTURE.md](../docs/LIGHT_AWARE_CAPTURE.md).

## Before submission

- [ ] **Trained captures of the synthetic rooms** ([commands](../docs/CAPTURES.md#step-1-the-synthetic-rooms-trained)). Real training, exact truth.
- [ ] **A real room, captured twice.** Everything here is synthetic. The [protocol](../docs/LIGHT_AWARE_CAPTURE.md#protocol-for-a-room-of-your-own)
      takes an afternoon, a camera and a GPU for training. This decides whether the paper stands.
- [ ] **Read the related work in full**, first AIR (arXiv 2612.08726), Manifold Sampling (SIGGRAPH Asia 2024) and Zhang et al. (ICCV 2013). Entries
      marked "abstract only" in `references.bib` were read through search summaries. Check every sentence about them and complete the authors.
- [ ] A learned baseline for completing the light, for example one of the insertion systems cited in the introduction.
- [ ] Authors and their order, agreed with everyone who contributed, and the supervisor's approval.
- [ ] The venue's template and page limit. Candidates: 3DV, ISMAR (capture guidance), EGSR, Eurographics.
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
