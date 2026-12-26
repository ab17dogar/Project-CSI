# Paper draft: "Everything Emits"

`main.pdf` is built from these sources:

```bash
python3 paper/make_figures.py     # tables and figures from benchmarks/results/
python3 paper/check_claims.py     # does the text still say what the data show?
cd paper && pdflatex main && bibtex main && pdflatex main && pdflatex main
```

Every number in the tables is generated from committed result files; numbers in the
text were copied from them and are checked by `check_claims.py`. The insertion figure also needs the renders in `captures/`,
which are not committed (`benchmarks/capture_rooms.py`, then
`benchmarks/insertion_study.py`).

## Before submission

- [ ] **Trained captures.** The captures are trained and described in Sec. "Trained captures"; the equal-time study of them is running
      (`trained_rooms.py --steps noise`, results in `benchmarks/results/trained_sampling`). `make_figures.py` then writes `tables/trained.tex` and
      prints the numbers for the text. This decides whether the paper stands. After that, a real room.
- [ ] **Read the 2025-26 papers in full.** Entries marked "abstract only" in
      `references.bib` were read through search summaries. Complete their author lists,
      check every sentence about them, drop the notes.
- [ ] Authors and their order, agreed with everyone who contributed, and the supervisor's
      approval.
- [ ] Move the text into the venue's template and page limit (Eurographics short papers:
      4 pages).
- [ ] Rerun the study on a dedicated machine (longer renders, 10 or more seeds).
- [ ] Disclose the use of AI tools as the venue and the university require.
- [ ] Archive code and data with a DOI.
