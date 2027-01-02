# Paper draft: "Everything Emits"

`main.pdf` is built from these sources:

```bash
python3 paper/make_figures.py     # tables and figures from benchmarks/results/
python3 paper/check_claims.py     # does the text still say what the data show?
cd paper && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

The supplement, `supplement.tex`, has every number of every study with its interval and the options of the renderer behind each method; `make_supplement.py` writes its tables.
Its second part, `supplement_images.html` (`make_viewer.py`), opens in any browser and compares the pictures of two methods side by side, in seven captures
and with four times as many pixels as in the paper (`benchmarks/results/noise_images_large`).

`egsr.pdf` is the same text in the layout of Eurographics, anonymous, for EGSR. `poster.pdf` is the poster abstract for Eurographics 2027, 2 pages, with a
text of its own. `paper/build_eg.sh egsr` and `paper/build_eg.sh poster` build them and fetch the official style files on first use.

Every number in the tables, and nearly every number in the text (`numbers.tex`), is generated from committed
result files. `check_claims.py` tests what the text says about them, for example that a method is better in all
nine captures, and the numbers that are typed. The figures need nothing but committed files either.

## Before submission

- [x] Trained captures with one weight per ray (`trained_rooms.py --steps noise`, results in `benchmarks/results/trained_rays`): the paper
      stands ([what came out](../docs/CAPTURES.md#decision-for-paper-1)). Objects in trained captures: `trained_rooms.py --steps insertion pictures`.
- [x] A better third step, and real rooms (28 and 29 December 2026). Captures of three real rooms from public photos (`benchmarks/real_rooms.py`) showed that selection by emitted power misses parts of
      real lamps. Light samples are now directions from a mixture that is fitted to where the light at the objects comes from and weighed at every point
      (`--field-sampler mixture`, [why](../docs/GAUSSIAN_FIELDS.md#which-gaussians-to-light-sample-stage-5)). Two more baselines, maps of the light (path guiding) and resampling (ReSTIR), are in the main comparison.
      All studies were repeated with it.
- [x] Captures trained from rendered photos (Table 3) again, with the mixture weighed at every point (31 December 2026), on the machine of Table 1. The run before, with other captures and on another machine, is the repetition that the supplement mentions.
- [x] The same for the captures of the real rooms from ordinary photos (Table 5, 2026-12-31). All tables were measured on the same machine now.
- [ ] **A room of our own**, photographed with a camera ([how](../docs/photo-guide.pdf)), with real objects to compare with (`benchmarks/own_room.py`, rehearsed with a
      simulated phone).
- [x] Compare every sentence about related work with the full texts (26 December 2026,
      [what came out](../docs/LITERATURE_REVIEW.md#checked-in-the-full-texts-26-december-2026)).
- [x] Compare the bibliography with arXiv, Crossref and the publishers (27 December 2026, new references 29 December, all of them again on 2 January 2027).
- [x] Check the method for bias in whole captures, against BSDF sampling, which shares none of its light sampling
      ([what came out](../docs/GAUSSIAN_FIELDS.md#check-for-bias-in-whole-captures)).
- [x] Questions that a reviewer may ask, measured on 29 and 30 December 2026: other materials from matte to nearly a mirror and a dragon of 871k triangles (`material_study.py`), renders from 0.5 to 32 s, resampling with
      the best number of candidates in every capture, lights right beside the objects (`near_study.py`), the light at single points (`point_check.py`).
- [x] Every statement about the method compared with the code (2 January 2027). The light tree of Tables 1, 3 and 5 had been built with median splits, not with the binned ones that the text describes. Measured again in all 30 captures
      (`benchmarks/results/tree_builds`): it is now no worse than BSDF sampling in the classroom from HDR photos, where it had 1.8 times its error. Also new: our mixture without compensation, which is what path guiding would fit, has 1.8 to 4.5
      times our error (`benchmarks/results/kappa_zero`).
- [ ] Search for new work right before submission; the closest papers are a few weeks old.
- [x] Author: Abu Bakar. Acknowledge everyone who contributed to the renderer (final version only, submissions are anonymous).
- [x] The layout of Eurographics (`egsr.tex`), and a draft of the poster abstract for Eurographics 2027 (`poster.tex`), due on 27 February
      ([dates and rules](../docs/RESEARCH_DIRECTION.md#eurographics-and-egsr-2027)). Put the real room into both, and use the templates of the
      submission system once an account is there.
- [ ] Make the repository private, or take the papers out of it, before the first submission: the review is anonymous.
- [x] Code for the reviewers: `python3 paper/make_code_archive.py` packs the renderer, the experiments and the numbers, with [CODE.md](CODE.md) as its README, and stops if a name
      or a path tells who wrote it. Tried from the unpacked archive on 31 December 2026, after the last results: build, tests, the first look, figures and claims. Run it again if anything changes before
      the submission.
- [x] Rerun the study of the fused captures on a machine without other load (`benchmarks/results/rooms_rays`, 27 December 2026). The first
      run, on a shared cloud machine with another processor, is in `rooms_rays_intel`: our error relative to BSDF sampling differs by at most 9%.
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
