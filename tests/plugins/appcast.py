#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Verify the release offline without accessing the signing key or loading plugin code."""
from pathlib import Path
import stat
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
import zipfile

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools/plugins"))
from appcast import BUILD, MODELS, PUBLIC_KEY, RELEASES, SPARKLE, inspect_bundle

VERIFY = """
import CryptoKit
import Foundation
let args = CommandLine.arguments
let key = try Curve25519.Signing.PublicKey(rawRepresentation: Data(base64Encoded: args[1])!)
let archive = try Data(contentsOf: URL(fileURLWithPath: args[2]))
let signature = Data(base64Encoded: args[3])!
guard key.isValidSignature(signature, for: archive) else { exit(1) }
"""


def check(directory, name, tmp, verify):
    ns = {"s": SPARKLE}
    feed = directory / f"{name}.mfxplugin.xml"
    assert not (directory / f"{name}.xml").exists()
    root = ET.parse(feed).getroot()
    assert root.tag == "rss" and root.get("version") == "2.0"
    item, = root.findall("channel/item")
    enclosure, = item.findall("enclosure")
    archive = directory / f"{name}-{BUILD}.zip"
    assert enclosure.get("url") == f"{RELEASES}/download/plugins-{BUILD}/{archive.name}"
    assert enclosure.get("type") == "application/octet-stream"
    assert int(enclosure.get("length")) == archive.stat().st_size
    signature = enclosure.attrib[f"{{{SPARKLE}}}edSignature"]
    subprocess.run([verify, PUBLIC_KEY, archive, signature], check=True)
    bundle = tmp / f"{name}.mfxplugin"
    with zipfile.ZipFile(archive) as z:
        assert len(set(z.namelist())) == len(z.namelist())
        for entry in z.infolist():
            path = Path(entry.filename)
            assert path.parts[0] == bundle.name and ".." not in path.parts
            assert path.suffix.lower() not in {".mlmodelc", ".mlpackage", ".mlmodel", ".bin"}
            assert stat.S_IFMT(entry.external_attr >> 16) in (stat.S_IFREG, stat.S_IFDIR)
            assert not path.name.startswith("._") and path.name not in (".DS_Store", "__MACOSX")
    subprocess.run(["ditto", "-x", "-k", archive, tmp], check=True)
    info = inspect_bundle(bundle)
    assert info["SUFeedURL"] == f"{RELEASES}/latest/download/{feed.name}"
    assert info["SUPublicEDKey"] == PUBLIC_KEY
    assert info["SUVerifyUpdateBeforeExtraction"] is True
    assert info["SUAllowsKeyRotationBeforeExtraction"] is False
    assert info["SUAllowsPackageUpdates"] is False
    assert item.findtext("s:version", namespaces=ns) == info["CFBundleVersion"]
    assert item.findtext("s:shortVersionString", namespaces=ns) == info["CFBundleShortVersionString"]
    assert item.findtext("s:minimumSystemVersion", namespaces=ns) == info["LSMinimumSystemVersion"]
    print(f"{name} build {BUILD} verified")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as scratch:
        tmp = Path(scratch)
        verify = tmp / "verify"
        subprocess.run(["xcrun", "swiftc", "-module-cache-path", tmp / "modules", "-", "-o", verify],
                       input=VERIFY, text=True, check=True)
        for name in MODELS:
            check(ROOT / "dist" / f"plugins-{BUILD}", name, tmp, verify)
