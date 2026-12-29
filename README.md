# fsr4-mfxplugin

Metal upscaling core for FSR 4.1.1 Full and 4.1.2 Lite, including reduced-grid rendering and MPP and SIMD kernels. Each model has a standard and a reduced-grid (RG) MFXSwitch plugin.

## Build and test

Use macOS 26 or later with Xcode and the Metal toolchain. The Python tests use NumPy.

```sh
make
make test
```

The default target builds `build/libFSR4.a`. Link it into a plugin with Foundation, Metal and the C++ standard library. The archive contains encoder code only. Model data and compiled shaders are separate resources. Live encoding expects prepared assets by default. The live test targets enable local shader compilation with `FSR4_COMPILE=1`.

## Build the MFXSwitch plugins

Run `make plugins` for Full and Full RG on macOS 26 with Xcode and NumPy. After [importing Lite](#import-lite-shaders-and-weights), run `make plugins-lite` for Lite and Lite RG or `make plugins-all` for all four. The build generates shader graphs and dispatch manifests, then signs and verifies universal bundles for arm64 and x86_64.

Bundle IDs use the prefix `io.github.pikandchute.fsr4-mfxplugin.` followed by `full`, `fullrg`, `lite` or `literg`. The plugin API and Info.plist use the same ID.

| Bundle | Model ID |
| --- | --- |
| `build/plugins/Full.mfxplugin` | `mfx.amd.fsr.4.1.1` |
| `build/plugins/FullRG.mfxplugin` | `fsr.4.1.1.rg` |
| `build/plugins/Lite.mfxplugin` | `mfx.amd.fsr.4.1.2` |
| `build/plugins/LiteRG.mfxplugin` | `fsr.4.1.2.rg` |

Install the desired bundles with a plugin-capable MFXSwitch provider. They use ad hoc signatures for local testing. Each manifest includes [DLL import guidance](src/fsr41x/dll_sources.json) for its weight set. Full and Full RG share one source entry, and Lite and Lite RG share another. DLL hashes identify known builds. Managers verify the extracted bytes against the separate weight digests.

Standard Full and Lite support outputs up to **7680×4320**. The runtime selects the 4320 tier when the output exceeds 3840 pixels wide or 2160 pixels high, including 5120×1440 and 5120×2880. The tier reuses the existing normal and Ultra Performance weights. RG bundles keep their smaller network tiers and their existing output limits.

### M5 Quality shaders

Full Exact Fast, Lite and their Reduced Grid paths build [PR #46](https://github.com/UzenUPoZiTiV4ik/fsr4-native-macos/pull/46) kernels automatically for eligible 1080 and 2160 cache tiers. Run `make fsr41-quality` to prebuild both tiers, native weights and RG heads after importing Lite. On-demand builds use the same compilers.

The M5 path uses wide tensor PRE, specialized Lite RG PRE and wide POST for standard models. It requires linear color, manual exposure, reversed depth and non-jittered render-resolution motion vectors. The runtime checks hardware, tensor layout and frame geometry. Portable kernels remain available. RG defaults to FP16 history and no frame skipping. Standalone builds use nine history taps. Standalone live builds support `FSR4_LOSSY_FAST_HISTORY=1` for 10-bit history. Plugins ignore process-wide overrides and select MPP on supported M5 hardware or SIMD on earlier Apple GPUs.

Full RG skips the unused reprojected-color write and shares an 18×18 depth tile when the render and network grids match. Both RG models compute inline color bounds in half precision. Standard Lite and 1080-tier Full can read eligible Depth32Float inputs directly. For Lite with auto-exposure, the build also includes inline color conversion for Quality and Native AA. See the [paired M5 measurements](docs/benchmarks/m5-pr46-retests.md).

Use `--stock-shaders` with either shader compiler in a separate build directory to measure the portable PRE and original POST on the same MPP network. Tensor accumulation and filter rounding can change pixels and temporal history.

Standard Full and Lite plugins factor the Catmull-Rom weights in M5 Quality PRE. The filter keeps all nine bilinear history samples and the integer-motion shortcut. Floating-point rounding can change output pixels and temporal history.

Build 9 enables wide POST for eligible exact 2× Lite inputs on M5. Full RG and Lite RG use five-tap display history by default, including inline resolve. Network PRE retains nine taps. Use `--no-rg-history-5tap` with `tools/plugins/build.py` to compare against nine-tap resolve. See [Build 9 timings and image checks](docs/benchmarks/plugins-9.md).

### Pre-M5 SIMD optimizations

Build 8 speeds up convolution rounding in Full, Full RG, Lite and Lite RG on the SIMD backend. The runtime checks the GPU and model weights before enabling the optimization. Downsampling, the M5 MPP path and model versions are unchanged. See the [full-frame tests](docs/benchmarks/simd-rounding.md) for measurements with forced SIMD on M5.

Build 6 uses compact INT8 staging for downsampling in all four plugins. Eligible frames can read Depth32Float directly. Lite and Lite RG can convert color inline, and both RG plugins can resolve inline and skip an unused reprojection write. The runtime selects these paths automatically. No settings changes are required.

### Sparkle updates

Build 3 introduces a separate [Sparkle feed](https://sparkle-project.org/documentation/publishing/) for Full, FullRG, Lite and LiteRG. The manager handles update checks and consent. The plugins keep ABI 1 and do not load Sparkle into games. Use a manager with MFXSwitch feed support. Older installations need a one-time manual upgrade or a manager release that bundles the new plugins. A manual override takes precedence over a bundled plugin. Restart running games after updating.

Enter `https://github.com/pikandchute/fsr4-mfxplugin` in OmniScale to discover plugins in the latest stable release, or paste a feed URL directly. Each signed plugin pins its own `https://github.com/pikandchute/fsr4-mfxplugin/releases/latest/download/<name>.mfxplugin.xml` feed and the project's Ed25519 public key. Each feed references a fixed, versioned ZIP. Test-only plugin IDs do not advertise an update feed. Development builds using the previous feed names require a one-time manual reinstall.

#### Publisher workflow

1. Set `BUILD` in [appcast.py](tools/plugins/appcast.py) to a strictly higher number for each release. It controls all four bundle versions and the `plugins-<BUILD>` GitHub tag. The FSR model version stays separate.
2. Use the official [Sparkle 2.11 or later tools](https://github.com/sparkle-project/Sparkle/releases) on the signing Mac. The Keychain account is `io.github.pikandchute.fsr4-mfxplugin`. Keep the private key backed up securely outside the checkout. Ordinary plugin builds only need the public key. A new key or feed requires a manual upgrade.
3. With the Lite inputs imported, run `make plugin-appcasts SPARKLE_BIN=/path/to/Sparkle/bin`. This builds the universal plugins and stages four ZIPs and four XML feeds in `dist/plugins-<BUILD>/`. It refuses to overwrite a staged release. Run `make test-plugin-appcasts` to repeat verification offline using CryptoKit and macOS code signing.
4. Create a draft GitHub release with the versioned tag. Upload the four ZIPs first and then the four `.mfxplugin.xml` feeds, preserving filenames and bytes. For example, build 6 uses tag `plugins-6`, archive `Full-6.zip` and feed `Full.mfxplugin.xml`. Publish the complete release as **Latest**. Mark beta releases as prereleases. Keep old ZIPs available and include every supported feed in each stable release, even for unchanged plugins. The build commands do not publish anything.

### Runtime weights

The provider supplies the normal and Ultra Performance initializers from the [FSR 4 manifest inputs](src/fsr41x/fsr4_weights.json). Standard and RG use the same two files for each family. Each plugin verifies both sizes and SHA-256 digests before accepting the provider. Missing or corrupt weights prevent loading and can be retried after the store is repaired.

On first successful load, each plugin packs both presets in memory, including SIMD Winograd coefficients and reduced-grid heads. Both families reconstruct their M5 projection and POST tables from provider weights. Scalers share those immutable results within the plugin. Session setup builds the tier-specific parameters and verifies the packed data against the dispatch manifest. No Python, disk cache or weight-store writes are needed in the game.

The build still runs the offline reference generators to derive dispatch layouts and expected hashes. The plugin bundles contain shader sources, metadata and notices. Initializers, packed coefficient files, scalar neural shaders and binary tables stay outside the bundles.

For provider integration tests, `python3 tools/plugins/build.py --fixture --output build/test-plugins` gives Full a test-only ID. The [plugin ABI headers](third_party/mfxswitch) come from [MFXSwitch b3ed54c](https://github.com/mfxswitch/mfxswitch/tree/b3ed54cf2ee16d6e5c9b38109edf554e23a2519d).

Run `make test-plugins` (Full) or `make test-plugins-lite` (Lite) to build and load each pair together, compare runtime packing against the reference digests for both presets at every packaged tier, and check handling of missing or corrupt weights and incomplete frames. Use `make test-plugins-gpu` or `make test-plugins-lite-gpu` on a Metal-capable Mac to also render 720p input at 1080p and verify temporal history and reset for each model. Run `make test-plugins-1440p` for all four plugins at 1706×960 input and 2560×1440 output. The tests read Full initializers from `third_party/fsr411` and Lite initializers from `build/fsr412_model`. They leave the provider's plugin store untouched.

Run `make test-plugins-8k` or `make test-plugins-lite-8k` to check standard 7680×4320 output with 3840×2160 input (normal weights) and 2560×1440 input (Ultra Performance). These GPU tests read back full frames and require several gigabytes of available memory.

## Import Lite shaders and weights

A fresh Lite build needs both initializer files and the translated shader streams. Import them from the supported Vulkan DLL once per checkout.

```sh
python3 tools/fsr412/import_model.py --dll /path/to/amdvkffx64.dll --with-shaders
```

For initializers alone, omit `--with-shaders`. The importer also accepts the supported `amdxcffx64.dll` for that operation. It verifies the DLL digest, reads the file as data and writes to the ignored `build/fsr412_model/` directory. Neither Full bundle includes these Lite assets.

## Encode a frame

Use [fsr4_live.h](src/live/fsr4_live.h) to configure one library instance per plugin before rendering. Call `fsr4_live_set_resources` with the resource root and optional build directory, select the profile with `fsr4_live_set_profile`, and enable reduced grid with `fsr4_live_set_lossy_grid(1)` for profile 4 or 7. Finish configuration before starting concurrent encodes.

Pass a validated `Fsr4LiveFrameV2` to `fsr4_encode_live_frame_v2`. The caller owns command buffer submission. Use a stable owner per scaler, invalidate its history on a skipped frame, and release the owner when the scaler is destroyed.

## Development tools

- `make test-fsr411-live` exercises Full on Apple GPU family 10 with classic Metal and Metal 4. `make test-fsr411-live-simd` exercises the SIMD path.
- `make test-fsr411-cli` builds the optional recording runner and checks frame output. See [test data](TESTDATA.md).
- Lite tests that need model data require a local import with [import_model.py](tools/fsr412/import_model.py). Some GPU tests require additional trained weights.
- [Historical engineering notes](docs/) include measurements from the upstream application. Application-specific setup and commands there refer to the original project.

## Origins

Based on [fsr4-native-macos](https://github.com/UzenUPoZiTiV4ik/fsr4-native-macos), including [Full and Lite optimizations](https://github.com/UzenUPoZiTiV4ik/fsr4-native-macos/pull/46) and Mikhail Motyzhenkov’s pre-M5 SIMD improvements. See the upstream notices in [third_party](third_party/).
