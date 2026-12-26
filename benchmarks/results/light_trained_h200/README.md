# Trained captures, H200 run of 26 December 2026

`room_window` and `room_lamps`, 240 photos each at 640 x 480 and 64 samples per pixel, 15,000 iterations on an NVIDIA H200 NVL.
Trained with commit 23cd0db, reported with b5218f2. Later trainers (from 3f9dd9c on) differ.

- **The HDR captures are not reliable.** The training was unstable: Gaussians in `room_lamps` reached a radiance of 15,600 where the
  photos reach 136. `room_lamps casual-hdr` shows no room at all, so it has no rows in the csv. The others are kept as they came out.
- Two ranges miss the truth: `room_lamps casual`, table and corner, both with paper.
- In the casual captures many walls stand too close to the camera (`off_median_m`), though the pictures look right.
- PSNR is measured against the noisy photos, for HDR captures on a logarithmic scale: do not compare the two.
