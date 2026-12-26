# Trained captures, final set of 26 December 2026

`room_window` and `room_lamps`, 240 photos each at 640 x 480 and 64 samples per pixel, eight captures per room, 15,000 iterations on an
NVIDIA RTX 5000 Ada. Trained and reported with commit adc1966.

- All 96 ranges hold the truth. The error a capture admits (`accuracy`) is 0.06 to 0.13, and 0.15 to 0.16 for `room_lamps complete-nodepth`.
- The distances bring the surfaces of ordinary captures from 3.7 to 8.7 cm off to 2.0 to 2.8 cm (`off_median_m`).
- They do not improve every estimate. With photos of the table only, plain 3DGS comes closest of the ordinary captures in both rooms: mean error
  0.23 and 0.14, against 0.33 and 0.26 with distances. With photos of the whole room, distances win in `room_window` (0.16 against 0.26 for
  plain 3DGS and 0.28 without distances), and in `room_lamps` the capture without them does (0.16 against 0.20).
- Weak spots: `room_window casual` has only 0.81 of the window's light, and one held-out view of `room_lamps casual-plain` lies behind a veil.
- PSNR is measured against the noisy photos, which limits ordinary captures to 32 or 33 dB. HDR captures use a logarithmic scale: do not compare
  the two.
