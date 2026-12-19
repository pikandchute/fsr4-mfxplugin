# SPDX-License-Identifier: MIT
"""Specialize portable SIMD PRE for reduced grids and direct depth reads."""
import hashlib
import re
import subprocess


def generate(directory, kernels, *, inline_color=False):
    entry = kernels["pre"]
    source = (directory / "pre.metal").read_text()
    # Keep the history math for the network. Only POST reads the separate RGB output.
    source, bindings = re.subn(
        r"texture2d<(?:half|float), access::write> rw_reprojected_color \[\[texture\(7\)\]\],? ", "", source)
    source, writes = re.subn(r"^ +rw_reprojected_color\.write\(.*?\);\n", "", source, flags=re.M)
    if bindings != 1 or writes != 1 or "rw_reprojected_color" in source:
        raise ValueError("Unexpected portable PRE reprojection output")
    textures = [t for t in entry["textures"] if t[1] != "rw_reprojected_color"]
    if inline_color:
        from bench.wide_pre import inline_rg_color
        from fsr411.input_sanitize import sanitize_msl
        source = sanitize_msl(inline_rg_color(source, (directory / "prepare_color.metal").read_text()))
        textures = [t for t in textures if t[1] != "r_prepared_color"]
    register(directory, kernels, "pre_rg_simd", source, dict(entry, textures=textures))


def generate_depth(directory, kernels, *, lite, reduced):
    base = "pre_rg_simd" if reduced else ("pre_tile_inline" if lite else "pre")
    source = (directory / (base + ".metal")).read_text()
    if source.count("texture2d<float> r_depth") != 1:
        raise ValueError("Unexpected SIMD PRE depth binding")
    source = source.replace("texture2d<float> r_depth", "depth2d<float, access::read> r_depth")
    # Untiled Lite stores eight float4 intermediates and consumes their X channel.
    source, vectors = re.subn(r"(float4 _\d+ = )(r_depth\.read\([^;]+\));", r"\1float4(\2);", source)
    source, scalars = re.subn(r"(r_depth\.read\([^;]*?\))\.x\b", r"\1", source)
    if (vectors, scalars) != ((8 if reduced else 0, 1) if lite else (0, 10)):
        raise ValueError("Unexpected SIMD PRE depth reads")
    name = "pre_rg_depth_simd" if reduced else "pre_depth_simd"
    register(directory, kernels, name, source, kernels[base])


def register(directory, kernels, name, source, entry):
    path = directory / (name + ".metal")
    path.write_text(source)
    lib = path
    if entry["library"].endswith(".metallib"):
        air, lib = path.with_suffix(".air"), path.with_suffix(".metallib")
        subprocess.run(["xcrun", "metal", "-std=macos-metal2.3", "-O3",
                        *entry.get("metal_math_flags", []), "-c", path, "-o", air], check=True)
        subprocess.run(["xcrun", "metallib", air, "-o", lib], check=True)
    variant = dict(entry, library=lib.name, library_sha256=hashlib.sha256(lib.read_bytes()).hexdigest(),
                   source_sha256=hashlib.sha256(path.read_bytes()).hexdigest())
    variant["stage" if "stage" in entry else "name"] = name
    kernels[name] = variant
