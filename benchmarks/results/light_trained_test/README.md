# Trained captures, test rooms, 26 December 2026

`room_panels`, `room_partition` and `room_glow`, photographed, trained and reported exactly like `room_window` and `room_lamps` in
`light_trained`, with commit c2719d9. The settings of the training and of the report were chosen on those two rooms, and fixed before these three
were trained. The method itself had been used on all of them before, with simulated captures. So this shows whether the settings carry over to
other rooms, not whether the method works on rooms it has never seen.

| | development rooms | test rooms |
|---|---|---|
| ranges that hold the truth | 96 of 96 | 144 of 144 |
| mean error of the estimate, ordinary photos | 0.24 | 0.20 |
| mean error of the estimate, HDR photos | 0.04 | 0.11 |
| error the captures admit | 0.08-0.16 | 0.06-0.16 |

No range misses the truth.

The numbers were put together by a script when the run finished.
