# M5 optimization retests on the PR #46 defaults

The control was native commit `e724da5` on top of `35b751b`. Measurements used the M5 MPP backend with isolated caches, Quality scale, reversed depth and low-resolution motion vectors. RG used FP16 history with no frame skipping. Native AA used equal render and output sizes. The AE cases enabled auto-exposure on both sides. Depth32Float cases used a real depth texture on both sides, with the original copy as the control.

Each comparison ran 1440p first, then 1080p. Values are **before → after in GPU ms**. Parentheses count pairs in which the candidate was faster. Each side shows the median of per-run medians. Runs alternated order, warmed up for two eight-frame cycles and timed the 28 non-reset frames in four more cycles. The runner rejected pairs reporting elevated thermal state at either endpoint. The frame checks compared SHA-256 hashes of output and active history on eight frames each of patterned, mixed-motion and gradient inputs. These synthetic workloads measure steady-state GPU time. Game performance and startup costs can differ.

## Isolated experiments

| Change | 1440p | 1080p | Decision |
|---|---:|---:|---|
| Full RG half bounds | 3.406 → 3.382 (4/6) | 1.951 → 1.924 (6/6) | Keep |
| Lite RG half bounds | 2.495 → 2.454 (6/6) | 1.599 → 1.561 (5/6) | Keep |
| Full RG constant unit scale | 3.433 → 3.474 (0/6) | 1.959 → 1.970 (3/6) | Drop |
| Full RG omit unused reprojection | 3.427 → 3.383 (6/6) | 1.952 → 1.926 (5/6) | Keep |
| Full RG 18×18 depth tile | 3.441 → 3.408 (6/6) | 1.950 → 1.936 (6/6) | Keep |
| Full RG omit reprojection + depth tile | 3.413 → 3.324 (6/6) | 1.950 → 1.910 (6/6) | Combine with half bounds |
| Lite inline AE | 3.733 → 3.548 (6/6) | 2.094 → 2.010 (6/6) | Keep |
| Lite Native AA inline AE | 5.503 → 3.884 (6/6) | 3.059 → 2.195 (6/6) | Keep |
| Full Native AA depth tile | 5.211 → 5.257 (1/6) | 3.001 → 3.005 (4/6) | Drop |
| Full RG 16-cell heads | 3.443 → 3.446 (3/6) | 1.951 → 1.953 (2/6) | Drop |
| Lite RG 16-cell heads | 2.501 → 2.500 (3/6) | 1.595 → 1.607 (3/6) | Drop |
| Full shared PRE color | 4.959 → 4.945 (11/16) | 2.836 → 2.808 (13/16) | Defer |
| Lite 14×14 PRE | 3.069 → 3.048 (11/16) | 1.743 → 1.737 (14/16) | Drop after combined test |
| Full direct Depth32Float | 4.926 → 4.944 (8/16) | 2.866 → 2.850 (12/16) | 1080 tier only |
| Lite direct Depth32Float | 3.102 → 3.062 (15/16) | 1.760 → 1.746 (16/16) | Both tiers |

The 16-pair rows pool the initial six pairs with ten more starting in reverse order. Full shared color had only a 2 µs median difference at 1080p in the second batch and won only three of ten pairs at 1440p. The smaller Lite tile split the second 1440p batch evenly. Lite RG already used direct FP32 inline PRE in the control.

## Combined checks

| Workload | 1440p | 1080p |
|---|---:|---:|
| Full RG | 3.419 → 3.283 (12/12) | 1.954 → 1.887 (11/12) |
| Lite RG | 2.488 → 2.447 (24/32) | 1.821 → 1.749 (21/32) |
| Full | 4.936 → 4.983 (7/16) | 2.850 → 2.855 (4/10) |
| Lite | 3.080 → 3.054 (7/10) | 1.808 → 1.806 (3/10) |
| Lite AE | 3.745 → 3.549 (6/6) | 2.117 → 2.039 (6/6) |
| Lite AE native AA | 5.489 → 3.890 (6/6) | 3.063 → 2.220 (6/6) |
| Full Depth32Float | 4.897 → 5.061 (0/4) | 2.871 → 2.850 (15/20) |
| Lite Depth32Float | 3.101 → 3.062 (17/20) | 1.761 → 1.747 (18/20) |

The Full and RG rows include combined trials where the only later shader change affected standard Lite. The Lite row excludes trials of the smaller tile. The final build preserved all 183 control metallibs byte for byte. Standard manual-exposure Full and Lite with R32Float depth run the same shaders as before. One Full 1440p batch reached 9.108 → 9.414 ms on a busy GPU, even before thermal alerts. The standard rows illustrate background variability.

Direct depth results include the isolated runs and the production check with identical depth shader source. Full 1440p retains the copy, so its 1440p depth result is a four-pair control. For Full 1080p the depth shader matched the isolated source. The production-only Full 1080p check measured 3.308 → 2.946 ms (3/4). The production-only depth check was noisy, especially at 1080p.

The 14×14 tile did not sustain the isolated 1080p gain. Across 26 combined pairs standard Lite measured 1.742 → 1.743 ms (15/26), so the implementation keeps the 16×16 tile. At 1440p the same standard Lite shaders ran on both sides. The median there was 3.052 → 3.054 ms across 26 pairs. A six-pair 1080p Lite RG run alternated between approximately 1.5 and 3.2 ms in both arms even though the thermal flag was nominal. An eight-pair reverse repeat yielded 1.549 → 1.522 ms (7/8). A later eight-pair repeat measured 2.594 → 4.438 ms at 1440p and 2.586 → 2.396 ms at 1080p. Across all 32 Lite RG pairs per resolution the median within-pair change was −0.036 ms at 1440p and −0.026 ms at 1080p. The [paired run medians](m5-pr46-pairs.csv) include these noisy batches. Runs that exhausted thermal retries before completing a comparison have no result row.

The original GPU suite reported different SIMD and Auto pixels on the first Lite RG frame, reproducible with the unchanged PR #46 runtime. The suite now checks byte parity between MPP, SIMD and scalar using a separate runtime with MPP tuning off so that all three share PRE math. Functional tests still exercise the configured kernels on classic Metal and Metal 4. The paired performance comparisons used MPP tuning on both sides.

## Host overhead

The archived plugin at `30201e6` was instrumented separately. Single-stream median mutex wait was 0.000042 ms across Full and Lite at both resolutions (128 samples per case). With two streams the median was 0.000125–0.000250 ms and the 95th percentile reached 0.104 ms (256 samples per case). Retain synchronization. Multistream contention needs separate end-to-end testing before changing shared state.
