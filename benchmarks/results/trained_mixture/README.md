# Equal-time runs in captures trained from rendered photos

The study of Table 3: four rooms with three captures each, 22 methods, 10 seeds, 10 s per render.

- `python3 benchmarks/trained_rooms.py ROOM --steps noise look --captures complete-hdr complete complete-plain --threads 4`, for `room_lamps`, `room_window`, `room_panels` and `room_glow`, one after the other.
- Start 2026-12-30 19:24, end 2026-12-31 05:37, UTC.
- Machine: a virtual one with four cores of an Intel Xeon at 2.1 GHz, the same as for `../rooms_mixture` and `../real_mixture`. The renders used all four, and next to them ran only short commands at the lowest priority. What else runs on the same physical machine cannot be seen from inside.
- The program was built from commit 2e30294. `field_study.py` notes the commit that the repository is at when a run ends, so this was corrected by hand.
- The captures were trained on the same machine, without a GPU, from 210 of 240 path-traced photos, with 15,000 steps in 32 to 57 minutes each. `captures.json` says what they are like, and `lights.json` how their lights overlap. `../trained_insertion`,
  `../resampling_settings/trained_compensated`, `../bias_mixture` and `../bias_points` use the same ones.
- Repetition: `../trained_mixture_even`, from before the mixture was weighed at every point, with other captures and on another machine. Relative to BSDF sampling, the error of `mixture_even` differs by at most 9% between the two, that of `comp_power_ray` by up to 33%.
