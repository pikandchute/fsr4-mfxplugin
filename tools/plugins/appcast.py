#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Package the four signed MFXSwitch plugins for a single GitHub release."""
import argparse
import base64
import json
from pathlib import Path
import plistlib
import re
import subprocess
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
BUILD = "9"
ACCOUNT = "io.github.pikandchute.fsr4-mfxplugin"
PUBLIC_KEY = "sge5SE8Li89M234M0m0fx3gFY4X1JAoTuvWXjTPk1uE="
RELEASES = "https://github.com/pikandchute/fsr4-mfxplugin/releases"
SPARKLE = "http://www.andymatuschak.org/xml-namespaces/sparkle"
ET.register_namespace("sparkle", SPARKLE)
MODELS = {"Full": "mfx.amd.fsr.4.1.1", "FullRG": "fsr.4.1.1.rg",
          "Lite": "mfx.amd.fsr.4.1.2", "LiteRG": "fsr.4.1.2.rg"}


def settings(name):
    if name not in MODELS or len(base64.b64decode(PUBLIC_KEY, validate=True)) != 32:
        raise ValueError("Invalid Sparkle identity")
    if not re.fullmatch(r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,2}", BUILD):
        raise ValueError("Invalid MFXSwitch build number")
    return dict(SUFeedURL=f"{RELEASES}/latest/download/{name}.mfxplugin.xml",
                SUPublicEDKey=PUBLIC_KEY, SUVerifyUpdateBeforeExtraction=True,
                SUAllowsKeyRotationBeforeExtraction=False, SUAllowsPackageUpdates=False)


def inspect_bundle(bundle):
    name = bundle.stem
    contents = bundle / "Contents"
    info = plistlib.loads((contents / "Info.plist").read_bytes())
    manifest = json.loads((contents / "Resources/manifest.json").read_text())
    expected = dict(CFBundleIdentifier=f"{ACCOUNT}.{name.lower()}", CFBundleExecutable=name,
                    CFBundleVersion=BUILD, LSMinimumSystemVersion=manifest["minimumOSVersion"],
                    **settings(name))
    for key, value in expected.items():
        if type(info.get(key)) is not type(value) or info[key] != value:
            raise ValueError(f"{bundle.name} has unexpected {key}")
    if manifest["model"]["id"] != MODELS[name] or manifest["abi"] != 1:
        raise ValueError(f"Unexpected plugin model or ABI in {bundle.name}")
    sources = json.loads((ROOT / "src/fsr41x/dll_sources.json").read_text())
    model = MODELS[name.removesuffix("RG")]
    if {w["modelID"] for w in manifest["weights"]} != {model} or manifest.get("dllSources") != {model: sources[model]}:
        raise ValueError(f"Unexpected DLL guidance for {bundle.name}")
    subprocess.run(["codesign", "--verify", "--strict", "--all-architectures", bundle], check=True)
    return info


def archive_bundle(bundle, archive):
    if bundle.is_symlink() or not bundle.is_dir():
        raise ValueError(f"Expected a bundle directory at {bundle}")
    with zipfile.ZipFile(archive, "x", compression=zipfile.ZIP_DEFLATED) as output:
        for path in sorted(bundle.rglob("*")):
            if path.is_symlink() or not (path.is_file() or path.is_dir()):
                raise ValueError(f"Unsafe archive entry {path}")
            if path.suffix.lower() in {".mlmodelc", ".mlpackage", ".mlmodel", ".bin"}:
                raise ValueError(f"Local model assets cannot ship in a plugin release: {path}")
            if path.name in (".DS_Store", "__MACOSX", "Icon\r") or path.name.startswith("._"):
                raise ValueError(f"Remove Finder metadata before signing {path}")
            output.write(path, path.relative_to(bundle.parent))
    if archive.stat().st_size > 256 * 1024 * 1024:
        raise ValueError(f"{archive.name} exceeds OmniScale's download limit")


def sign(archive, tools):
    command = [tools / "sign_update", "--account", ACCOUNT]
    result = subprocess.check_output([*command, archive], text=True)
    attrs = ET.fromstring(f'<signature xmlns:sparkle="{SPARKLE}" {result.strip()}/>').attrib
    signature = attrs[f"{{{SPARKLE}}}edSignature"]
    if len(base64.b64decode(signature, validate=True)) != 64 or int(attrs["length"]) != archive.stat().st_size:
        raise ValueError(f"Invalid signature or size for {archive.name}")
    subprocess.run([*command, "--verify", archive, signature], check=True)
    return signature, attrs["length"]


def feed(info, archive_name, signature, length):
    rss = ET.Element("rss", version="2.0")
    channel = ET.SubElement(rss, "channel")
    ET.SubElement(channel, "title").text = info["CFBundleName"]
    item = ET.SubElement(channel, "item")
    ET.SubElement(item, "title").text = f'{info["CFBundleName"]} (build {BUILD})'
    for field, key in (("version", "CFBundleVersion"), ("shortVersionString", "CFBundleShortVersionString"),
                       ("minimumSystemVersion", "LSMinimumSystemVersion")):
        ET.SubElement(item, f"{{{SPARKLE}}}{field}").text = info[key]
    ET.SubElement(item, "enclosure", {
        "url": f"{RELEASES}/download/plugins-{BUILD}/{archive_name}",
        "type": "application/octet-stream", "length": length,
        f"{{{SPARKLE}}}edSignature": signature,
    })
    ET.indent(rss)
    return ET.tostring(rss, encoding="utf-8", xml_declaration=True) + b"\n"


def package(tools):
    bundles = ROOT / "build/plugins"
    dest = ROOT / "dist" / f"plugins-{BUILD}"
    if dest.exists():
        raise FileExistsError(f"{dest} already exists. Bump BUILD for a new release.")
    public = subprocess.check_output([tools / "generate_keys", "--account", ACCOUNT, "-p"], text=True)
    if public.strip() != PUBLIC_KEY:
        raise ValueError("The Sparkle signing account does not match the pinned public key")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=dest.parent) as tmp:
        stage = Path(tmp) / dest.name
        stage.mkdir()
        for name in MODELS:
            bundle = bundles / f"{name}.mfxplugin"
            info = inspect_bundle(bundle)
            archive = stage / f"{name}-{BUILD}.zip"
            archive_bundle(bundle, archive)
            signature, length = sign(archive, tools)
            (stage / f"{name}.mfxplugin.xml").write_bytes(feed(info, archive.name, signature, length))
        stage.rename(dest)
    print(dest)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--sparkle-bin", type=Path, default=ROOT / "build/sparkle/bin")
    package(parser.parse_args().sparkle_bin.resolve())
