# Paper draft: "Everything Emits"

`main.pdf` is built from these sources:

```bash
python3 paper/make_figures.py     # tables and figures from benchmarks/results/
python3 paper/check_claims.py     # does the text still say what the data show?
cd paper && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

Every number in the tables, and nearly every number in the text (`numbers.tex`), is generated from committed
result files. `check_claims.py` tests what the text says about them, for example that a method is better in all
nine captures, and the numbers that are typed. The insertion figure also needs the renders in `captures/`,
which are not committed (`benchmarks/capture_rooms.py`, then
`benchmarks/insertion_study.py`).

## Before submission

- [ ] **Trained captures with one weight per ray.** The first study of trained captures (`benchmarks/results/trained_sampling`) had one MIS
      weight per Gaussian and gained little. Repeat it with one weight per ray (`trained_rooms.py --steps noise`, results in
      `benchmarks/results/trained_rays`); `make_figures.py` then writes the new `tables/trained.tex` and prints the numbers for the text.
      This decides whether the paper stands ([what the outcomes mean](../docs/CAPTURES.md#decision-for-paper-1)). After that, a real room.
- [ ] **Read the related work in full.** Entries marked "abstract only" in
      `references.bib` were read through search summaries. Check every sentence about
      them, drop the notes. First Villemin and Hery (2013), Simon et al. (2017) and Huang et al. (2021):
      they weigh whole rays through emissive volumes, and the paper credits them for it.
- [ ] Authors and their order, agreed with everyone who contributed, and the supervisor's
      approval.
- [ ] Move the text into the venue's template and page limit (Eurographics short papers:
      4 pages).
- [ ] Rerun the study of the fused captures on a dedicated machine. On the shared cloud machine used so far the speed of the
      methods drifts, also relative to each other.
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
