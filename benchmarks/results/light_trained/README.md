# Trained captures, final set of 26 December 2026

`room_window` and `room_lamps`, 240 photos each at 640 x 480 and 64 samples per pixel, eight captures per room, 15,000 iterations on an
NVIDIA RTX 5000 Ada. Trained with commit adc1966, reported with 46e9f36.

- All 96 ranges hold the truth.
- HDR captures of the whole room are right before anything is estimated: 0.96 to 1.03 times the true light. With photos of the table only, the
  estimates of HDR captures are off by 0.06 and 0.14 on average.
- Ordinary captures stay too dark. Their estimates are off by 0.24 to 0.40 on average. Distances help in all four cases (0.37, 0.28, 0.25, 0.26
  against 0.40, 0.36, 0.32, 0.28 without), but are not always closer than plain 3DGS (0.26, 0.34, 0.26, 0.24). Order: `room_window` casual and
  complete, `room_lamps` casual and complete.
- The error a capture admits (`accuracy`) is 0.10 to 0.20. It is above 0.15 for `room_window casual-hdr` and, in both rooms, for
  `complete-nodepth` and `complete-plain`. Where it is large, the estimate adds little: for `room_window complete-nodepth` nothing at all.
- The previous report (adc1966), which rebuilt rooms from flat surfaces alone, had `complete-hdr` at 0.48 to 0.75 as captured and wider ranges in
  90 of 96 cases, but smaller admitted errors (0.06 to 0.16) and better estimates for 10 of the 12 ordinary captures (off by 0.25 on average, now
  0.30).
- The distances bring the surfaces of ordinary captures from 3.7 to 8.7 cm off to 2.0 to 2.8 cm (`off_median_m`).
- Weak spots: `room_window casual` has only 0.81 of the window's light, and one held-out view of `room_lamps casual-plain` lies behind a veil.
- PSNR is measured against the noisy photos, which limits ordinary captures to 32 or 33 dB. HDR captures use a logarithmic scale: do not compare
  the two.
