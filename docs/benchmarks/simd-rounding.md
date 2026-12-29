# SIMD convolution rounding

The implementation uses the offset technique from WinMac's
[Metal kernels](https://github.com/sahib453/WinMac/blob/0fe7aa29e4ff3cedd467ad7eb9f34d16616c3e81/tools/metal/fsr4/simd_kernels.metal)
and [host proof](https://github.com/sahib453/WinMac/blob/0fe7aa29e4ff3cedd467ad7eb9f34d16616c3e81/tools/metal/fsr4/simd_epilogue.h).
It keeps our matrix loads, direct CT64, Winograd selection and compact
INT8 downsampling. The MPP path and on-disk model ABI are unchanged.

At load time the runtime stores 1536 plus the scaled bias as FP32 in the
unused widened bias slots. The existing proof now reserves an additional
1536 × 2⁹ of numerator range for SIMD half rounding. The largest eligible
right shift is nine. Every term remains exact in FP32. Half spacing is one
around 1536, an even integer, so conversion rounds ties to even. After
clamping, the low byte holds the signed INT8 result. Intermediate matrix
inputs subtract 1536 instead.

An on-device probe checks shifts 6 through 9 against integer rounding and
packing once per runtime. A failed or unavailable probe keeps the previous
FP32 policy. Unproven stages retain integer math. Setting FSR4_SIMD_FP32=0
in the standalone runtime disables both FP32 paths.

## Full-frame measurements

Apple M5, 10 GPU cores, forced SIMD, low power mode off. All runs ended
at nominal thermal state. GPU times cover a complete upscale command buffer
with synthetic inputs. They exclude model preparation and pipeline creation.
M5 normally uses MPP. M1 through M4 performance remains unmeasured here.

| Render → output | Mode | Before ms | After ms | Median paired change | Pairs |
| --- | --- | ---: | ---: | ---: | ---: |
| 1280×720 → 1920×1080 | Full Exact Fast | 7.242 | 7.051 | −2.77% | 60 |
| 1280×720 → 1920×1080 | Lite | 3.520 | 3.439 | −2.25% | 60 |
| 1280×720 → 1920×1080 | Full RG | 3.896 | 3.820 | −2.48% | 60 |
| 1280×720 → 1920×1080 | Lite RG | 2.526 | 2.489 | −1.61% | 60 |
| 1280×720 → 1920×1080 | Full Exact | 8.183 | 7.979 | −2.58% | 64 |
| 1706×960 → 2560×1440 | Full Exact Fast | 12.937 | 12.499 | −2.72% | 48 |
| 1706×960 → 2560×1440 | Lite | 6.437 | 6.293 | −2.35% | 48 |
| 2560×1440 → 3840×2160 | Full Exact Fast | 29.296 | 28.172 | −2.70% | 40 |
| 2560×1440 → 3840×2160 | Lite | 14.179 | 13.860 | −2.95% | 40 |

[Individual timings](simd-rounding-frames.csv) include an 80-pair repeat
at 1080p with Full −3.17%, Lite −2.06%, Full RG −1.76% and Lite RG −2.15%.
Before and after columns are separate medians. Percentages use the median
of the paired ratios. Both arms ran in one process with alternating order,
two warmup rounds and two frames per round. The baseline shader lacks the
rounding probe, so the current host uses the previous FP32 policy for it.

Every table row passed a separate 12-frame check with varying input seeds,
jitter and resets on frames 0 and 9. Output, active history and recurrent
state matched byte for byte on all 108 frames. The final timed frames also
matched. Direct and Winograd native tests passed 472 CPU reference cases
across seven sets of prepared weights, including Ultra Performance and Lite Lossy.

## Reproduce

From the repository root with prepared graphs, native models and RG heads,
use a temporary baseline tree with the previous Metal sources and the same
initializer files. The benchmark writes build/fsr411_simd_ab.json on each run.

```sh
set -e
before=$(mktemp -d "$PWD/build/simd-before.XXXXXX")
git archive df0dffc src | tar -x -C "$before"
ln -s "$PWD/third_party" "$before/third_party"
make build/tests/fsr411_simd_ab
for models in lite,fast lite-rg,full-rg; do
    build/tests/fsr411_simd_ab "$PWD" --compare-root "$before" --verify-sequence \
        --size 1280 720 1920 1080 --models "$models" --rounds 30
done
```

Use the corresponding dimensions and half the pair count for the other
rows. The model names are fast, exact and lite. The repeat used all four
standard and RG modes in one process without the separate sequence.
