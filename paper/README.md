# Paper draft: "Everything Emits"

`main.pdf` is built from these sources:

```bash
python3 paper/make_figures.py     # tables and figures from benchmarks/results/
python3 paper/check_claims.py     # does the text still say what the data show?
cd paper && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

Every number in the tables, and nearly every number in the text (`numbers.tex`), is generated from committed
result files. `check_claims.py` tests what the text says about them, for example that a method is better in all
nine captures, and the numbers that are typed. The figures need nothing but committed files either.

## Before submission

- [x] Trained captures with one weight per ray (`trained_rooms.py --steps noise`, results in `benchmarks/results/trained_rays`): the paper
      stands ([what came out](../docs/CAPTURES.md#decision-for-paper-1)). Objects in trained captures: `trained_rooms.py --steps insertion pictures`.
- [ ] **A real room**, photographed with a camera ([how](../docs/photo-guide.pdf)). All captures so far come
      from rendered photos. Reviewers will ask for one, at least as pictures.
- [x] Compare every sentence about related work with the full texts (26 December 2026,
      [what came out](../docs/LITERATURE_REVIEW.md#checked-in-the-full-texts-26-december-2026)).
- [x] Compare the bibliography with arXiv, Crossref and the publishers (27 December 2026).
- [x] Check the method for bias in whole captures, against BSDF sampling, which shares none of its light sampling
      ([what came out](../docs/GAUSSIAN_FIELDS.md#check-for-bias-in-whole-captures)).
- [ ] Search for new work right before submission; the closest papers are a few weeks old.
- [x] Author: Abu Bakar. Acknowledge everyone who contributed to the renderer (final version only, submissions are anonymous).
- [ ] The layout of Eurographics, and a poster abstract of 2 pages for Eurographics 2027
      ([dates and rules](../docs/RESEARCH_DIRECTION.md#eurographics-and-egsr-2027)).
- [ ] Make the repository private, or take the papers out of it, before the first submission: the review is anonymous.
- [x] Rerun the study of the fused captures on a machine without other load (`benchmarks/results/rooms_rays`, 27 December 2026). The first
      run, on a shared cloud machine with another processor, is in `rooms_rays_intel`: our error relative to BSDF sampling differs by at most 9%.
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
