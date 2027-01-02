# The light tree over all Gaussians, built in two ways

`mis_tree_cost` has binned splits that minimize power times surface area, as Sec. 5 of the paper says. It is the row "light tree" of Tables 1, 3 and 5. `mis_tree` has median splits. The other studies
(`../rooms_mixture`, `../trained_mixture`, `../real_mixture`, `../real_other`) ran that one together with all other methods.

- `fused`: the nine idealized captures, 16 seeds, 3 s per render, also with the methods that the text compares the tree to. 2 January 2027, 14:27 to 15:15 UTC.
- `trained`: the twelve captures trained from rendered photos and the nine of real rooms, 10 seeds, 10 s per render. Seeds 1 to 6 on 2 January 2027, 11:50 to 13:37 UTC, seeds 7 to 10 from 15:15 to 16:40 UTC, against new references (`field_study.py --resume`).
- Machine: a virtual one with four cores of an Intel Xeon at 2.3 GHz, with nothing else running but a few short commands. The other studies ran on one with 2.1 GHz. What else runs on the same physical machine cannot be seen from inside: BSDF sampling
  rendered 240 samples per pixel in `room_lamps/hdr` in the afternoon and 339 before noon.
- The program was built from commit 5b2bdd2. `field_study.py` notes the commit that the repository is at when a run ends, so this was corrected by hand.
- Median splits have 0.84 to 1.15 times the error of binned ones in the idealized captures, 0.94 to 1.16 times in all others but one, and 1.98 times in the classroom from HDR photos.
