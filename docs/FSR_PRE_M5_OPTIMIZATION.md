# Pre-M5 SIMD optimization

The M1-M4 backend executes the same INT8 models through Metal 3 half
simdgroup matrices with exact float accumulation. It does not require M5's
INT8 tensor instructions and does not replace the model with a floating-point
network.

## Current convolution rounding

The SIMD runtime now checks whether each convolution stage can round via
a half conversion with a 1536 offset. Compact downsampling stays on its
integer path. See [full-frame validation](benchmarks/simd-rounding.md) for
the proof, fallback behavior and paired GPU measurements. The earlier
measurements below describe the kernels at the time of each test.

## Changes

- `src/fsr411_simd.metal`: port the M5 MPP vector integer quantizer to the
  two adjacent channels owned by a SIMD lane. Unsigned wrapping, ties-to-even
  / explicit Lossy half-up rounding, residuals and int16 narrowing are retained.
- FNB/CT stage only the convolved channel banks with a 3x3 halo. Bypass banks
  are staged only for centre pixels. This removes unused loads/conversions
  and reduces threadgroup storage:

  | Block | Before | After | Reduction |
  | --- | ---: | ---: | ---: |
  | NF32 FNB/CT | 13056 bytes | 10624 bytes | 18.6% |
  | NF64 FNB/CT | 13824 bytes | 11008 bytes | 20.4% |

- `src/fsr411_runtime.h`: extend Lite's existing fixed-thread pipeline limit
  to all SIMD models. Compile for the actual 128 threads rather than an unused
  1024-thread group; check SIMD32 and static shared-memory requirements.
- `tools/fsr412/native_model.py`: publish/check per-output-column float
  accumulator bounds for Lite, as the Exact/Lossy generator already does.
  Maximum absolute INT8 dot bounds are 410112 Normal and 636672 Ultra,
  both below `2^24`. Biases and rounding still run in int32.

Weights, parameter bytes, neural/temporal graph, inference reuse policy,
M5 MPP kernels and automatic backend selection are unchanged. Existing
SIMD entry names retain their original dispatch shapes, so old model caches
remain compatible. Experimental MB overrides are benchmark-only; production
keeps MB16=4, MB32=4, MB64=2.

Naming: AMD Lite is `--fsr-version 4.1.2 --profile int8-lite`. Exact uses
`--fsr-version 4.1.1 --profile exact`. The retrained upstream 4.1.2 Lossy
keeps the internal name `--fsr-version 4.1.1 --profile lossy2`.

## Exploratory timing, 2026-10-30

Physical machine: Apple M5, macOS 27.0.1, forced `--simd`, battery power
at approximately 21-23%, other desktop applications running. **These are not
M1-M4 measurements, and the timing spread is too large for a firm speed claim.**

Input: `testcases/tc_game_balanced`, 1000x648 -> 1712x1112. Four serial rounds,
reversed variant order on alternating rounds, one warmup sequence and
20 measured two-frame sequences per invocation. No compilation, diagnostic
counters or copies in the timed command buffer. Both versions use the same
current host pipeline limit, caches and weights; this isolates shader changes,
not the separate host pipeline-limit change.

Median of four round means, complete GPU command buffer:

| Model | Before | After | Observed change |
| --- | ---: | ---: | ---: |
| Lite | 6.559 ms | 5.464 ms | -16.7% |
| Exact | 11.764 ms | 10.770 ms | -8.5% |
| Lossy 4.1.2 | 6.278 ms | 5.848 ms | -6.8% |

Round ranges overlap substantially. One Exact candidate round was slower
than its baseline. Lossy's sequence has one reset/inference frame and one
reuse frame: its all-frame mean is not an inference-only latency and does not
measure non-reset inference. No reuse count changes are attributed to the
optimization. [Recorded round summaries](reports/fsr-pre-m5-2026-10-30.json).

For reliable acceptance, repeat on physical M1/M2/M3/M4, on AC power,
without competing GPU work and with a longer capture containing both full
inference and reused steady-state frames.

## Exact Winograd 3x3, 2026-10-31

CNB16 and the convolved bank of FNB32 now use Winograd F(2x2,3x3) on the
same simdgroup half matrices. It needs 16 matrix products per bank instead
of 36 and is **exact, not an approximation**:

- input transform `B^T d B` is integral, |v| <= 512, exact in half;
- weights are stored as integers `T4 = H g H^T = 4 G g G^T`,
  |T4| <= 1152, exact in half (`src/fsr411_simd_weights.h`);
- before use, the host computes `512 * sum|T4|` for every output channel
  and output quarter. It must be `< 2^24`, which bounds every float partial
  sum in any order. Otherwise that pass keeps the direct 3x3 kernel;
- the full inverse equals `4 * dot` exactly; it is divided by four once,
  then the unchanged INT32 bias/rounding/clamp epilogue runs.

All real models pass the bound, with at least 1.68x margin: Lite and Lite
Ultra, Exact, retrained Lossy 4.1.2 (weights are identical in all tiers;
the GPU tests cover 1080 and 2160). CT32 and NF64 blocks keep
direct 3x3: Winograd measured 2-4% slower in CT32. Weights, manifest, scratch
layout, dispatch tiles and cache keys are unchanged. The runtime enables it
only after an on-device probe of the larger transformed products;
`FSR4_SIMD_WINOGRAD=0` (or `false`/`off`/`no`), set before launch,
disables it. The log line
`exact Winograd 3x3 in N of M neural passes` shows when it is active.

Forced `--simd` on Apple M5 (not M1-M4), one process, direct and Winograd
runtimes interleaved frame by frame, 30 rounds, median frame with inference.
Output, history and recurrent state were byte-identical:

| Model | 1000x648 -> 1712x1112 | 1280x720 -> 1920x1080 |
| --- | ---: | ---: |
| Lite 4.1.2 | 6.46 -> 5.51 ms (-15.6%) | 6.08 -> 4.96 ms (-14.7%) |
| Exact | 14.37 -> 12.19 ms (-14.4%) | 13.09 -> 11.11 ms (-15.0%) |
| Lossy 4.1.2 | 13.37 -> 10.98 ms (-15.6%) | 11.84 -> 10.00 ms (-15.3%) |

Lossy frames that reuse inference do not run these kernels and are unchanged.
[Recorded runs](reports/fsr-pre-m5-winograd-2026-10-31.json). M1-M4 have
different matrix throughput, and the CNB/FNB/CT selection above was
measured only on M5. Measure there with:

```sh
make bench-fsr-pre-m5
```

Examined but not enabled: removing the padding dispatches (0.2-0.3% of the
frame) and an INT8-staged downsample (`*_compact`, half the threadgroup
memory, exact, no gain on M5; worth measuring on M1-M4 with
`fsr411_simd_bench --compact-ds`).

## Apple M4 Max measurements, 2026-12-14

First measurements on real pre-M5 hardware: Apple M4 Max (32-core GPU),
macOS 27.2.1, AC power, thermal state nominal throughout. Two changes:

- **Proof-gated FP32 epilogues on the SIMD kernels.** The SIMD backend now
  uses the per-pass proof the M5 MPP kernels already rely on
  (`fsr411::prove_fp32_epilogues`): every biased accumulator plus shifted
  residual is an exact float integer of magnitude at most 2^24, there are no
  left accumulator shifts and no flags other than ReLU-before-round on the
  expansion. Requantization then runs as `rint((acc + bias) * 2^-shift)`
  plus clamp instead of the INT32 shift/round sequence, and is bit-identical.
  Stages without the proof (for example Lossy half-up rounding) keep INT32.
  Which proven stages pay off depends on the kernel, because INT32 epilogue
  work can overlap the FP pipe that the matrix products saturate. The
  runtime policy (`simd_fp32_policy`) was chosen from a paired ablation
  (`fsr411_simd_bench --ab-fp32 --fp32-mask N`):

  | Kernel | Winograd | Direct |
  | --- | --- | --- |
  | CNB16 | first conv, expansion | first conv |
  | FNB32 / FNB64 | first conv, expansion, residual | first conv, expansion |
  | CT32 / CT64 | all four stages | all four stages |
  | DS | INT32 (neutral) | INT32 (neutral) |

  `FSR4_SIMD_FP32=0` (or `false`/`off`/`no`), set before launch, keeps INT32.
  The log line `proven FP32 epilogues in N of M neural passes` shows when it
  is active.
- **CT64 keeps direct 3x3.** Its Winograd variant was 11-15% slower on M4 Max
  (2160 tier, INT32 epilogues: 1.141 vs 0.879 ms; FP32: 0.973 vs 0.836 ms).
  CNB16, FNB32, CT32 and FNB64 keep Winograd.

Isolated neural passes, 2160 tier, paired in one process, Winograd kernels,
every proven stage in FP32 (before the per-kernel policy was applied):

| Pass | Kind | INT32 | FP32 | Change |
| --- | --- | ---: | ---: | ---: |
| 9 | CT64 | 1.141 ms | 0.973 ms | -14.6% |
| 11 | CT32 | 0.882 ms | 0.779 ms | -11.7% |
| 4 | FNB32 | 0.619 ms | 0.561 ms | -9.4% |
| 7, 8 | FNB64 | 0.612 ms | 0.588 ms | -3.9% |
| 2, 12, post_cnb | CNB16 | 0.950-0.996 ms | 0.921-0.963 ms | -3.1 to -3.8% |
| 1 | CNB16 | 0.842 ms | 0.851 ms | +1.0% |
| all 13 passes | | 9.152 ms | 8.684 ms | -5.1% |

Full frame, Exact (`--fsr-version 4.1.1 --profile exact --simd`), original
and changed CLI built from the same commit and alternated ABBA, 3 x 15
measured sequences each (315 non-reset frames), median GPU command buffer.
Outputs were byte-identical to the original at every size:

| Input -> output | Before | After | Change |
| --- | ---: | ---: | ---: |
| 1280x720 -> 1920x1080 | 3.470 ms | 3.273 ms | -5.7% |
| 1920x1080 -> 2560x1440 | 5.830 ms | 5.555 ms | -4.7% |
| 2560x1440 -> 3840x2160 | 12.434 ms | 11.999 ms | -3.5% |
| 1920x1080 -> 3840x2160 | 12.440 ms | 12.007 ms | -3.5% |

The network runs at half the output resolution, so both 4K rows cost the
same. At 4K, PRE (1.84 ms), POST (1.42 ms) and POST CNB (1.01 ms) are about
35% of the frame; PRE and POST are strict-float translated shaders and were
not changed. Lite and retrained Lossy 4.1.2 need the AMD DLL and the
fetched weights and were not measured here; they share these kernels and
the runtime policy. M1-M3 may favour different stages; rerun the ablation
there before changing the policy.

Validation on M4 Max: `fsr411_native_test --simd-fp32` and
`--simd-winograd-fp32` (now part of `make test-fsr411-simd-winograd`)
passed 52 cases each against the CPU integer oracle for Exact Normal at
1080/2160/4320, Exact Ultra Performance at 1080/2160 and legacy Lossy
Normal/Ultra Performance at 1080;
`make test-fsr411-simd`, `make test-fsr411-simd-quantize` and the direct vs
Winograd `fsr411_simd_ab` identity check also passed.

## Validation and use

Import Lite and obtain the trained Lossy weights first, as described in the
project README. Then:

```sh
make test
make test-fsr-pre-m5
make dist/crossover/libfsr4hook.dylib
```

`test-fsr-pre-m5` forces SIMD even on M5 and runs sequentially:

- Winograd: CPU proof of the transform and bound gate (9.8 million exact
  checks), then GPU results before quantization and full scratch bytes
  against the CPU integer oracle for every real model (`test-fsr411-simd-winograd`).

- Actual production `finish2` vs independent CPU integer arithmetic:
  251651 packed cases, 1006604 channel values, all flags/shifts, int32 wrap,
  rounding ties, residuals, int16 narrowing and output guards.
- Exact, legacy Lossy and retrained Lossy 4.1.2 full-graph parity, Normal and
  Ultra Performance, cropped textures, odd sizes, motion/jitter permutations,
  a multi-tile frame and tier 2160. Exact Fast retains its pre-existing relaxed
  PRE/POST tolerance.
- Lite Normal, auto-exposure/subrect/resets/RCAS/size changes and Ultra,
  on classic Metal and Metal 4. SIMD with the non-cached color transform
  matches translated AMD shaders bit for bit, including temporal state.
  The pre-existing prepared-color optimization retains its small float
  tolerance; no new tolerance is introduced for neural computations.

Isolated block checks also passed against the CPU oracle for Exact,
retrained Lossy 4.1.2 and Lite: 124 cases, comparing all scratch bytes,
including dirty padding and odd boundary tiles. These are correctness checks,
not performance measurements.

The built x86_64 CrossOver hook also passed forced-SIMD tests under Rosetta:
40 frames across classic Metal / Metal 4 and both motion resolutions,
including subrect sentinels, owner lifecycle and Exact/Lossy switches. This
integration check is available as `make test-fsr411-live-simd`.

The isolated benchmark can run without imported PRE/POST shaders or a DLL:

```sh
make build/tests/fsr411_simd_bench
build/tests/fsr411_simd_bench . build/fsr412_native_1080
build/tests/fsr411_simd_bench . build/fsr411_native_2160_lossy2
```

It measures specialized neural passes only, not full-frame latency. Options
`--legacy-pipeline`, `--mb16`, `--mb32`, `--mb64` and `--rounds` support
controlled experiments. Do not use an MB-overridden library with an ordinary
runtime manifest, because its dispatch tile would no longer match.

On M1-M4, `FSR4_MODEL=auto` selects SIMD automatically; `FSR4_MODEL=simd`
forces it. For manual CLI testing use `--simd`. Rebuild/reinstall the CrossOver
hook and restart the game to load host changes. Building the hook alone does
not modify installed bottles or other project checkouts.
