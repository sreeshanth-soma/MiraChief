# Benchmark results

Measured 2026-12-13 13:26 on Apple M2, 16 GiB RAM, macOS 26.5.1, Python 3.13.7.

Each run is a fresh process measured by `scripts/measure.py` (wall clock with `time.perf_counter`; peak memory from `getrusage(RUSAGE_CHILDREN).ru_maxrss` of that single child, reported in bytes on macOS and converted to MiB). Total = load + answer + write.

| People | Approach | Total seconds | Peak memory in MiB | Time after one update | Checker points |
| ---: | --- | ---: | ---: | ---: | ---: |
| 1,000 | Baseline | 4.65 | 33.6 | 4.64 s (full rerun) | 20.00/20 |
| 1,000 | Entry | 0.32 | 36.1 | 2.6 ms (re-answered 54 of 1,113) | 20.00/20 |
| 10,000 | Baseline | 487.91 | 176.8 | 517.24 s (full rerun) | 20.00/20 |
| 10,000 | Entry | 2.79 | 175.6 | 3.5 ms (re-answered 60 of 11,125) | 20.00/20 |

Update = one new boarding-staff confirmation for Mira's trip (`fixtures/<size>/new_marshal.jsonl`).
