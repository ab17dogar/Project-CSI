# Equal-time runs in captures of real rooms, trained from ordinary photos

The columns of ordinary photos in Table 5: three rooms with two captures each, trained from the public HDR photos after they were clipped at white, 22 methods, 10 seeds, 10 s per render. `../real_mixture` has the captures from HDR photos.

- `python3 benchmarks/real_rooms.py ROOM --steps noise look --captures complete complete-plain --threads 4`, for `lectureroom`, `conference` and `classroom`, one after the other.
- Start 2026-12-31 11:07, end 2026-12-31 17:07, UTC.
- Machine: the same as for `../trained_mixture` ([README](../trained_mixture/README.md)), with nothing else running but a few short commands.
- It restarted during the last of the ten seeds in the classroom. This seed was measured again right after, against new references (`field_study.py --resume`).
- The program was built from commit 2e30294. `field_study.py` notes the commit that the repository is at when a run ends, so this was corrected by hand.
- The captures were trained on the same machine, without a GPU, with 15,000 steps. `captures.json` says what they are like, and `lights.json` how their lights overlap.
- Repetition: `../real_other_even`, from before the mixture was weighed at every point, with other captures and on another machine ([README](../trained_mixture_even/README.md)). Relative to BSDF sampling, the error of `mixture_even` differs by at most 5% between the two, that of `comp_power_ray` by up to 6%.
