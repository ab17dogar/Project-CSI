# Trained captures, final set of 26 December 2026

`room_window` and `room_lamps`, 240 photos each at 640 x 480 and 64 samples per pixel, eight captures per room, 15,000 iterations on an
NVIDIA RTX 5000 Ada. Trained with commit adc1966, reported with 48d90de.

- All 96 ranges hold the truth.
- HDR captures of the whole room are close before anything is estimated: 0.98 to 1.01 times the true light in `room_window`, 0.88 to 1.06 in
  `room_lamps`. With photos of the table only, their estimates are off by 0.06 and 0.02 on average.
- Ordinary captures stay mostly too dark: their estimates are off by 0.14 to 0.34 on average. With distances they are closest in three of four
  cases: `room_lamps` casual (0.15, against 0.26 without and 0.20 for plain 3DGS), `room_window` complete (0.24, 0.34, 0.32) and `room_lamps`
  complete (0.14, 0.22, 0.16). In `room_window` casual plain 3DGS is closest (0.25, against 0.32 with distances and 0.31 without).
- The error a capture admits (`accuracy`) is 0.08 to 0.16, above 0.15 only for `room_lamps casual-nodepth`.
- Ranges are wide with photos of the table only: the upper end is 16 times the lower on average, against 2.5 times with photos of the whole room.
- Earlier reports on the same captures: from flat surfaces alone (adc1966), `complete-hdr` had 0.48 to 0.75 of the light; with rough spots as
  loose balls (46e9f36), captures admitted errors of 0.10 to 0.20 and ordinary estimates were off by 0.30 on average (now 0.24), but the ranges
  for photos of the table only were narrower (9.5 times).
- The distances bring the surfaces of ordinary captures from 3.7 to 8.7 cm off to 2.0 to 2.8 cm (`off_median_m`).
- Weak spots: `room_window casual` has only 0.81 of the window's light, and one held-out view of `room_lamps casual-plain` lies behind a veil.
- PSNR is measured against the noisy photos, which limits ordinary captures to 32 or 33 dB. HDR captures use a logarithmic scale: do not compare
  the two.
