# FSR 4 for MFXSwitch

Metal upscaling core for FSR 4.1.1 Full and 4.1.2 Lite, including reduced-grid rendering and MPP and SIMD kernels. The macOS plugin targets build Full and Full RG from the same encoder.

## Build and test

Use macOS 26 or later with Xcode and the Metal toolchain. The Python tests use NumPy.

```sh
make
make test
```

The default target builds `build/libFSR4.a`. Link it into a plugin with Foundation, Metal and the C++ standard library. The archive contains encoder code only. Model data and compiled shaders are separate resources. Live encoding expects prepared assets by default. The live test targets enable local shader compilation with `FSR4_COMPILE=1`.

## Build the MFXSwitch plugins

Run `make plugins` on macOS 26 with Xcode. The build generates the graphs and packed model data from this checkout, then signs and verifies two universal bundles for arm64 and x86_64.

| Bundle | Model ID |
| --- | --- |
| `build/plugins/Full.mfxplugin` | `mfx.amd.fsr.4.1.1` |
| `build/plugins/FullRG.mfxplugin` | `fsr.4.1.1.rg` |

Install either bundle with a plugin-capable MFXSwitch provider. Both use ad hoc signatures for local testing. The provider supplies the two verified Full initializers listed in each manifest. The bundles include packed network data, shader sources and model notices. No manager checkout or DLL is required to build them.

For provider integration tests, `python3 tools/plugins/build.py --fixture --output build/test-plugins` gives Full a test-only ID. The [plugin ABI headers and weight catalog](third_party/mfxswitch) come from [MFXSwitch b3ed54c](https://github.com/mfxswitch/mfxswitch/tree/b3ed54cf2ee16d6e5c9b38109edf554e23a2519d).

## Import Lite shaders and weights

The Lite renderer and extraction tools remain available for local development. To extract both initializer files and translate the shader streams, supply the supported Vulkan DLL.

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
