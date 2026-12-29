#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build universal Full and Lite MFXSwitch bundles."""
import argparse
import json
from pathlib import Path
import plistlib
import shutil
import subprocess
import tempfile

from appcast import ACCOUNT, BUILD, settings
from history9 import factor_standard_pre
from resources import add_tiers, prepare

ROOT = Path(__file__).resolve().parents[2]


def build(assets, directory, *, lite, reduced, fixture=False, rg_history_5tap=True):
    family = "Lite" if lite else "Full"
    binary_name = family + ("RG" if reduced else "")
    output = directory / (binary_name + ".mfxplugin")
    version = "4.1.2" if lite else "4.1.1"
    profile = (7 if reduced else 5) if lite else (4 if reduced else 2)
    plugin_id = ACCOUNT + "." + binary_name.lower()
    model = f"mfx.amd.fsr.{version}"
    model_id = f"fsr.{version}.rg" if reduced else model
    if fixture:
        # Exercise a previously unknown model in a real game catalog.
        model_id = plugin_id = "org.fsr4mac.test.full"
    descriptor = dict(id=model_id, name=f"FSR 4 {family}" + (" RG" if reduced else ""))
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
        if not reduced:
            factor_standard_pre(resources, lite=lite)
        catalog = json.loads((ROOT / "src/fsr41x/fsr4_weights.json").read_text())
        sources = json.loads((ROOT / "src/fsr41x/dll_sources.json").read_text())
        weights = []
        for resource in catalog[model].values():
            weights.append(dict(modelID=model, **resource))
        manifest = dict(schemaVersion=1, abi=1, type="upscaler", minimumOSVersion="26.0",
                        minimumAppleGPUFamily=7, weights=weights, dllSources={model: sources[model]},
                        model=descriptor)
        (resources / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n")
        (contents / "Info.plist").write_bytes(plistlib.dumps(dict(
            CFBundleIdentifier=plugin_id, CFBundlePackageType="BNDL",
            CFBundleExecutable=binary_name, CFBundleVersion=BUILD,
            CFBundleName=descriptor["name"], CFBundleShortVersionString=version,
            LSMinimumSystemVersion=manifest["minimumOSVersion"],
            **({} if fixture else settings(binary_name)))))
        binary = contents / "MacOS" / binary_name
        binary.parent.mkdir()
        subprocess.run([
            "xcrun", "clang++", "-std=c++17", "-O2", "-mmacosx-version-min=26.0", "-fobjc-arc",
            "-arch", "arm64", "-arch", "x86_64", "-bundle", "-fvisibility=hidden",
            "-fvisibility-inlines-hidden", "-Wl,-dead_strip", "-Wl,-exported_symbol,_mfxswitch_get_upscaler",
            "-Isrc", "-Isrc/common", "-Isrc/live", "-Isrc/fsr41x",
            "-DFSR4_LITE_ONLY=1" if lite else "-DFSR4_FULL_ONLY=1", "-DFSR4_UPSCALER_PLUGIN=1",
            f'-DFSR4_PLUGIN_ID="{plugin_id}"', f'-DFSR4_PLUGIN_MODEL="{model_id}"',
            f"-DFSR4_PLUGIN_PROFILE={profile}",
            *(["-DFSR4_PLUGIN_RG_H5=1"] if reduced and rg_history_5tap else []),
            "src/plugins/FSR4Plugin.mm", "src/live/fsr4_live.mm",
            "src/fsr41x/fsr412_live.mm" if lite else "src/fsr41x/fsr411_live.mm",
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
    parser.add_argument("--lite", action="store_true", help="Build Lite and Lite RG instead of Full")
    parser.add_argument("--rg-history-5tap", action=argparse.BooleanOptionalAction, default=True,
                        help="Use five history taps in RG resolve (default). Disable for nine taps.")
    args = parser.parse_args()
    if args.lite and args.fixture:
        parser.error("--fixture requires Full")
    if args.lite and not (ROOT / "build/fsr412_model/lite-shaders").is_dir():
        parser.error("Import Lite first with tools/fsr412/import_model.py --dll PATH --with-shaders")
    output = args.output.resolve()
    output.mkdir(parents=True, exist_ok=True)
    if args.fixture and output == (ROOT / "build/plugins").resolve():
        parser.error("Choose a separate --output directory for test fixtures")
    with tempfile.TemporaryDirectory(dir=output) as tmp:
        resources = Path(tmp) / "Resources"
        prepare(resources, lite=args.lite)
        build(resources, output, lite=args.lite, reduced=True, rg_history_5tap=args.rg_history_5tap)
        # RG uses a smaller network grid even for outputs above 4K.
        add_tiers(resources, (4320,), lite=args.lite)
        build(resources, output, lite=args.lite, reduced=False, fixture=args.fixture)
