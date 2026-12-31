# Equal-time runs in trained captures, with a mixture that is the same at every point

The run before `../trained_mixture`, which weighs the mixture at every point. It used other captures, trained the same way, and another machine, so the two tell how much of the results depends on either.

- The studies in this folder and in `../real_other_even`, side by side on one node of a cluster that was reserved for them, each with 4 threads on 4 CPUs of its own.
- Machine: 64 virtual CPUs, AMD. The node is a virtual machine and hides which processor it runs on (`QEMU Virtual CPU version 2.5+` in `run.json`).
- Shared cores: none found. A loop of floating-point work is as fast next to the same loop on another CPU as it is alone (tried with 252 pairs), and with one on each of the 64 the median is still 0.95 of that speed.
- Seven renders side by side against one alone, samples in the same time: 0.95 (`bsdf`), 0.88 (`mis_tree`), 0.94 (`mixture`).
- Start 2026-12-29T00:39:51, end 2026-12-29T03:05:20, local time.
- Other people's jobs on the node: none. CPU time of other users' programs and the system, measured once a minute: 0.02 cores on average, at most 0.04 (145 samples).
- What else runs on the same physical machine cannot be seen from the node. It took 0.001 cores' worth of time away on average, at most 0.004.
- Commit ceb1d29. The mixture still counted the same at every point then, so its rows are called `mixture_even`, the name of that version since commit 2e30294.
- The captures were trained for this on NVIDIA H200 NVL MIG 1g.35gb, 15,000 steps each; `captures.json` says what they are like. On photos held out, those of the synthetic rooms that were studied are within 0.1 dB of the ones in `../light_trained` and `../light_trained_test`.

| Study | Captures | CPUs | Start | End | Result |
|---|---|---|---|---|---|
| room_lamps | complete-hdr, complete, complete-plain | 0, 2, 4, 6 | 2026-12-29T00:39:51 | 2026-12-29T03:02:30 | finished |
| room_window | complete-hdr, complete, complete-plain | 16, 18, 20, 22 | 2026-12-29T00:39:51 | 2026-12-29T03:03:16 | finished |
| room_panels | complete-hdr, complete, complete-plain | 32, 34, 36, 38 | 2026-12-29T00:39:51 | 2026-12-29T03:03:54 | finished |
| room_glow | complete-hdr, complete, complete-plain | 48, 50, 52, 54 | 2026-12-29T00:39:51 | 2026-12-29T03:05:20 | finished |
| classroom | complete, complete-plain | 8, 10, 12, 14 | 2026-12-29T00:39:51 | 2026-12-29T02:25:45 | finished |
| conference | complete, complete-plain | 24, 26, 28, 30 | 2026-12-29T00:39:51 | 2026-12-29T02:20:25 | finished |
| lectureroom | complete, complete-plain | 40, 42, 44, 46 | 2026-12-29T00:39:51 | 2026-12-29T02:20:39 | finished |
