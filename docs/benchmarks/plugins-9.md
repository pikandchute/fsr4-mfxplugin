# Build 9 GPU candidate compared with Build 8

The M5 test loaded the four released Build 8 archives and the regular Build 9 GPU bundles side by side. Both used the same synthetic input, low-resolution motion vectors, manual exposure, reversed Depth32Float and MPP. The timer measures Metal command buffer GPU time. It excludes CPU encoding and model loading.

Each plugin received four warmup cycles. The table reports the median of four alternating blocks of seven non-reset frames per plugin. The first pass with only one warmup cycle showed large startup variation and was discarded. The Quality inputs were 1706×960 and 1280×720. The separate Lite 2× inputs were 1280×720 and 960×540.

| Output | Model | Build 8 ms | Build 9 ms |
|---|---|---:|---:|
| 1440p | Full | 5.0499 | 5.1133 |
| 1440p | Full RG | 3.3761 | 3.2658 |
| 1440p | Lite | 3.1051 | 3.0963 |
| 1440p | Lite RG | 2.4785 | 2.4060 |
| 1440p | Lite 2× | 3.1750 | 3.0292 |
| 1080p | Full | 2.9684 | 2.8859 |
| 1080p | Full RG | 1.9094 | 1.8610 |
| 1080p | Lite | 1.7430 | 1.7419 |
| 1080p | Lite RG | 1.5415 | 1.5053 |
| 1080p | Lite 2× | 1.8117 | 1.7177 |

Full had no reliable gain. Two repeats at 1440p were 4.9582 → 4.9594 and 4.9664 → 5.1682 ms. At 1080p they were 2.8645 → 2.8992 and 2.8545 → 2.8747 ms. A reversed starting order with six blocks of 14 frames gave 5.5313 → 5.5339 and 3.0397 → 3.1342 ms. Treat the factored nine-tap filter as a possible small regression on Full. The RG and exact 2× Lite improvements were consistent across all four measured blocks at both sizes.

## Output checks

All four reset frames matched Build 8 on the 1440p Quality-scale synthetic test. The [region scores](plugins-9-quality.csv) cover frames 9–32 with R32Float depth. Lower is better. The temporal metric measures changes in luma error. Disoccluded pixels have no temporal score. Both RG models improved on moving diagonals and newly uncovered pixels. Full RG particle error and Lite RG moving-object error rose slightly.

At exact 2× Lite's wide POST changed reset-frame pixels. In the separate Depth32Float timing fixture the maximum absolute reset difference was 0.000977 at 1440p and 0.000488 at 1080p. In the 1440p synthetic scene the largest luma RMSE increase was 0.000052 on diagonals.

A separate replay used the same 150 captured frames at 865×540 → 1470×918. Mean absolute RGB differences on a tone-mapped 0–255 scale were 0.443 for Full, 0.374 for Full RG, 0.319 for Lite and 0.313 for Lite RG. This measures change relative to Build 8. The capture supplies no ground truth and does not exercise Lite's exact 2× path. The local comparison viewer offers split, Diff ×8, Diff ×32 and playback speed controls.

The four release archives contain GPU plugins only. The separate Lite Core ML previews require local models and have no release appcast.

## Full nine-tap isolation

An M5 follow-up compared the released Build 8 (8), Build 9 with original PRE weights arithmetic (P), and the staged factored Build 9 (F). P and F used byte-identical executable files. The only resource differences were the three M5 PRE shaders and their manifest digests. P matched the Build 8 resources, and its output matched Build 8 across eight frames at each size. F matched on all eight 1080p frames in this fixture and changed seven at 1440p.

Each of three short runs used all six orders, reversing the order list for the second run. The [results by block](plugins-9-full.csv) use seven timed non-reset frames per block, after warmup. All thermal readings were nominal. The first three timing columns give medians across 18 blocks. The final column is the median of the 18 within-block differences, which reduces sensitivity to changing GPU load.

| Output | Build 8 ms | Plain 9 ms | Factored 9 ms | Paired F minus P ms |
|---|---:|---:|---:|---:|
| 1440p | 4.9023 | 4.9223 | 4.9101 | −0.0001 |
| 1080p | 2.7801 | 2.7941 | 2.7922 | −0.0033 |

Factoring won 9 of 18 blocks at 1440p and 12 of 18 at 1080p. The earlier suspected regression did not reproduce consistently. This test provides no performance reason to remove factoring.
