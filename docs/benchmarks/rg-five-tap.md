# Five-tap history with inline RG resolve

Starting with Build 9 the default build selects the normalized five-tap cross for the RG plugin only. Standard Full and Lite keep their existing filters. Pass `--no-rg-history-5tap` to reproduce nine-tap RG resolve. The history samples come from a separate texture, so the existing inline color tile covers the same area with either filter. Zero motion still uses a single history sample.

```sh
python3 tools/plugins/build.py --rg-history-5tap --output build/rg-h5/plugins
python3 tools/plugins/build.py --lite --rg-history-5tap --output build/rg-h5/plugins
```

## Apple M5 results

Build 7 (`df0dffc`) versus the five-tap experiment. The paired harness used the plugin API, MPP, FP16 history, manual exposure, reversed Depth32Float and low-resolution motion. Pipeline masks confirmed inline resolve in both variants. The fixture used 1706×960 → 2560×1440 and 1280×720 → 1920×1080. Each result is the median of four alternating run medians after two warmup pairs. Each run timed 28 non-reset frames. All pairs reported nominal thermal state.

| Output | Plugin | Nine taps (ms) | Five taps (ms) | Five-tap wins |
|---|---|---:|---:|---:|
| 1440p | FullRG | 3.2804 | 3.2025 | 4/4 |
| 1440p | LiteRG | 2.4428 | 2.3630 | 4/4 |
| 1080p | FullRG | 1.8706 | 1.8214 | 4/4 |
| 1080p | LiteRG | 1.5310 | 1.4975 | 4/4 |

## Synthetic reconstruction

A separate 1440p check used R32Float depth, an eight-position jitter cycle and a synthetic scene with an 8×8 supersampled reference. Both filters matched on reset. The table covers frames 9–32. Each column shows nine → five taps. Lower luma RMSE and lower temporal RMSE (change in reconstruction error) are better. Disoccluded pixels have no temporal score. Small differences on these scenes may be imperceptible. Game captures are still needed to judge shimmer and ghosting.

| Plugin | Region | Luma RMSE | Temporal RMSE |
|---|---|---:|---:|
| FullRG | gradient | 0.00128596 → 0.00128600 | 0.00017778 → 0.00017706 |
| FullRG | wire pan | 0.08074068 → 0.08073236 | 0.11936815 → 0.11936271 |
| FullRG | objects | 0.02966679 → 0.02960461 | 0.04159631 → 0.04151072 |
| FullRG | particles | 0.00281505 → 0.00281908 | 0.00418868 → 0.00419548 |
| FullRG | disoccluded | 0.07052256 → 0.07028182 | — |
| FullRG | diagonal | 0.09433563 → 0.09335357 | 0.13731950 → 0.13592930 |
| FullRG | leading | 0.02396639 → 0.02355888 | 0.03612999 → 0.03562908 |
| LiteRG | gradient | 0.00129144 → 0.00129191 | 0.00015279 → 0.00015277 |
| LiteRG | wire pan | 0.08355905 → 0.08355752 | 0.12442768 → 0.12442396 |
| LiteRG | objects | 0.02887004 → 0.02887626 | 0.04094779 → 0.04095911 |
| LiteRG | particles | 0.00278678 → 0.00278621 | 0.00405575 → 0.00405483 |
| LiteRG | disoccluded | 0.05282651 → 0.05280422 | — |
| LiteRG | diagonal | 0.09217837 → 0.09165358 | 0.13135364 → 0.13073100 |
| LiteRG | leading | 0.02358680 → 0.02311408 | 0.03544505 → 0.03483001 |
