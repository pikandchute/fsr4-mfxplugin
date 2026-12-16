#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build universal Full and Full RG MFXSwitch bundles."""
import argparse
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile

from resources import prepare

ROOT = Path(__file__).resolve().parents[2]


def build(assets, output, *, reduced=True, fixture=False):
    binary_name = "FullRG" if reduced else "Full"
    plugin_id = "io.github.pikandchute." + binary_name.lower()
    model = "mfx.amd.fsr.4.1.1"
    model_id = "fsr.4.1.1.rg" if reduced else model
    if fixture:
        # Exercise a previously unknown model in a real game catalog.
        model_id = plugin_id = "org.fsr4mac.test.full"
    descriptor = dict(id=model_id, name="FSR 4 Full RG" if reduced else "FSR 4 Full")
    if model_id != model:
        descriptor["derivedFrom"] = model
    if output.suffix != ".mfxplugin":
        raise ValueError("Choose a .mfxplugin output path")
    if output.is_symlink() or (output.exists() and not (output / "Contents/Info.plist").is_file()):
        raise ValueError(f"Refusing to replace unexpected output: {output}")
    with tempfile.TemporaryDirectory(dir=output.parent) as scratch:
        plugin = Path(scratch) / output.name
        contents = plugin / "Contents"
        resources = contents / "Resources"
        shutil.copytree(assets, resources)
        catalog = json.loads((ROOT / "third_party/mfxswitch/docs/mfxswitch_weights.json").read_text())
        weights = []
        for name, resource in catalog[model].items():
            weights.append(dict(modelID=model, name=name, **resource))
        manifest = dict(schemaVersion=1, abi=1, type="upscaler", minimumOSVersion="26.0",
                        minimumAppleGPUFamily=7, weights=weights,
                        model=descriptor)
        (resources / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier=plugin_id, CFBundlePackageType="BNDL",
            CFBundleExecutable=binary_name, CFBundleVersion="1")))
        binary = contents / "MacOS" / binary_name
        binary.parent.mkdir()
        subprocess.run([
            "xcrun", "clang++", "-std=c++17", "-O2", "-mmacosx-version-min=26.0", "-fobjc-arc",
            "-arch", "arm64", "-arch", "x86_64", "-bundle", "-fvisibility=hidden",
            "-fvisibility-inlines-hidden", "-Wl,-dead_strip", "-Wl,-exported_symbol,_mfxswitch_get_upscaler",
            "-Isrc", "-Isrc/common", "-Isrc/live", "-Isrc/fsr41x",
            "-DFSR4_FULL_ONLY=1", "-DFSR4_UPSCALER_PLUGIN=1",
            f'-DFSR4_PLUGIN_ID="{plugin_id}"', f'-DFSR4_PLUGIN_MODEL="{model_id}"',
            f"-DFSR4_PLUGIN_PROFILE={4 if reduced else 2}",
            "src/plugins/FSR411Plugin.mm", "src/live/fsr4_live.mm", "src/fsr41x/fsr411_live.mm",
            "-framework", "MetalFX", "-framework", "Metal", "-framework", "Foundation",
            "-o", binary], check=True, cwd=ROOT)
        subprocess.run(["codesign", "--force", "--sign", "-", "--timestamp=none", plugin], check=True)
        subprocess.run(["codesign", "--verify", "--strict", "--all-architectures", plugin], check=True)
        for arch in ("arm64", "x86_64"):
            symbols = subprocess.check_output(["nm", "-arch", arch, "-gjU", binary], text=True)
            if symbols.split() != ["_mfxswitch_get_upscaler"]:
                raise ValueError(f"Unexpected {arch} exports in {binary_name}: {symbols}")
        previous = Path(scratch) / "previous"
        if output.exists():
            output.rename(previous)
        try:
            plugin.rename(output)
        except OSError:
            if previous.exists():
                previous.rename(output)
            raise
        print(output)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "build/plugins")
    parser.add_argument("--fixture", action="store_true", help="Use a test-only model ID for Full")
    args = parser.parse_args()
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.fixture and output == (ROOT / "build/plugins").resolve():
        parser.error("Choose a separate --output directory for test fixtures")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        resources = Path(tmp) / "Resources"
        prepare(resources)
        build(resources, output / "FullRG.mfxplugin")
        build(resources, output / "Full.mfxplugin", reduced=False, fixture=args.fixture)
