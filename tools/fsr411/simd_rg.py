# SPDX-License-Identifier: MIT
"""Specialize portable PRE for SIMD reduced-grid graphs that bypass POST."""
import hashlib
import re
import subprocess


def generate(directory, kernels):
    entry = kernels["pre"]
    source = (directory / "pre.metal").read_text()
    # Keep the history math for the network. Only POST reads the separate RGB output.
    source, bindings = re.subn(
        r"texture2d<(?:half|float), access::write> rw_reprojected_color \[\[texture\(7\)\]\],? ", "", source)
    source, writes = re.subn(r"^ +rw_reprojected_color\.write\(.*?\);\n", "", source, flags=re.M)
    if bindings != 1 or writes != 1 or "rw_reprojected_color" in source:
        raise ValueError("Unexpected portable PRE reprojection output")
    path = directory / "pre_rg_simd.metal"
    path.write_text(source)
    lib = path
    if entry["library"].endswith(".metallib"):
        air, lib = path.with_suffix(".air"), path.with_suffix(".metallib")
        subprocess.run(["xcrun", "metal", "-std=macos-metal2.3", "-O3",
                        *entry.get("metal_math_flags", []), "-c", path, "-o", air], check=True)
        subprocess.run(["xcrun", "metallib", air, "-o", lib], check=True)
    variant = dict(entry, library=lib.name, library_sha256=hashlib.sha256(lib.read_bytes()).hexdigest(),
                   textures=[t for t in entry["textures"] if t[1] != "rw_reprojected_color"])
    variant["stage" if "stage" in entry else "name"] = "pre_rg_simd"
    kernels["pre_rg_simd"] = variant
