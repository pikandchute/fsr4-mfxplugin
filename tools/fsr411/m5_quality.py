# SPDX-License-Identifier: MIT
"""Build the PR #46 M5 Quality kernels alongside the portable shaders."""
import hashlib
import json
from pathlib import Path
import re
import subprocess
import tempfile

TOOLS = Path(__file__).resolve().parents[1]
GENERATORS = [Path(__file__), *(TOOLS / "bench" / name for name in
              ("stage_pre_projection.py", "wide_pre.py", "stage_wide_post.py"))]


def eligible(key):
    return key in {
        f"fsr{model}_{tier}_di1_lm1_jm0_cs0_ae0_o1_{variant}"
        for model, variant in (("411", "fast_pc1_ca1"), ("412", "up0_pc1_v5"))
        for tier in (1080, 2160)
    }


def stages(key):
    if key.startswith("fsr411_"):
        return ["pre", "post_wide"] + (["pre_rg", "pre_depth"] if key.startswith("fsr411_1080_") else [])
    names = ["pre_tile", "pre_tile_inline", "post_wide", "pre_depth"]
    if key.startswith("fsr412_1080_"):
        names.append("pre_rg")
    return names


def ready(directory, manifest):
    entries = manifest.get("m5_kernels", {})
    for name in stages(manifest["key"]):
        entry = entries.get(name)
        if not entry:
            return False
        for field in ("library", "literal_tables"):
            if not entry.get(field):
                return False
            path = directory / "m5" / entry[field]
            if not path.is_file() or hashlib.sha256(path.read_bytes()).hexdigest() != entry.get(field + "_sha256"):
                return False
    return True


def specialize_pre(wide, kernels, lite, *, direct_depth=False):
    from bench.wide_pre import full_rg_projection

    base = "pre_tile_inline" if lite else "pre"
    name = "pre_depth" if direct_depth else "pre_rg"
    entry = kernels[base].copy()
    src = wide / (name + ".metal")
    text = (wide / (base + ".metal")).read_text()
    if direct_depth:
        if text.count("texture2d<float> r_depth") != 1:
            raise ValueError("Unexpected PRE depth binding")
        text = text.replace("texture2d<float> r_depth", "depth2d<float, access::read> r_depth")
        text, count = re.subn(r"(r_depth\.read\(.*?\))\.x\b", r"\1", text)
        if count != (1 if lite else 10):
            raise ValueError("Unexpected PRE depth reads")
    else:
        text = full_rg_projection(text)
    src.write_text(text)
    air, lib = src.with_suffix(".air"), src.with_suffix(".metallib")
    if entry["library"].endswith(".metal"):
        lib = src
    else:
        subprocess.run(["xcrun", "metal", "-std=metal4.0", "-O3", *entry.get("metal_math_flags", []),
                        "-Wno-unused-variable", "-c", src, "-o", air], check=True)
        subprocess.run(["xcrun", "metallib", air, "-o", lib], check=True)
    if direct_depth:
        entry["stage" if lite else "name"] = name
    else:
        entry.update(name=name, textures=[t for t in entry["textures"] if t[1] != "rw_reprojected_color"])
    entry.update(library=lib.name, source_sha256=hashlib.sha256(src.read_bytes()).hexdigest(),
                 library_sha256=hashlib.sha256(lib.read_bytes()).hexdigest())
    kernels[name] = entry


def generate(directory, manifest, initializer):
    from bench.stage_pre_projection import stage_cache
    from bench.stage_wide_post import stage

    key = manifest["key"]
    names = stages(key)
    # Stage only the required sources. Never copy the entire cache into itself,
    # and never replace the stock kernels needed by older GPUs.
    with tempfile.TemporaryDirectory(dir=directory) as tmp:
        base, pre, wide = (Path(tmp) / name / key for name in ("base", "pre", "wide"))
        base.mkdir(parents=True)
        (base / "bindings.json").write_text(json.dumps(manifest))
        if "pre_tile" in names:
            inputs = ["pre_tile.metal", "post_tile.metal", "prepare_color.metal"]
            if "pre_rg" in names:
                inputs.append("pre.metal")
        else:
            inputs = ["pre.metal", "post_mpp.metal", manifest["kernels"]["post_mpp"]["literal_tables"]]
        for name in inputs:
            (base / name).write_bytes((directory / name).read_bytes())
        stage_cache(base, pre, initializer, wide=True, rg="pre_tile" in names and "pre_rg" in names)
        stage(pre, wide)
        kernels = json.loads((wide / "bindings.json").read_text())["kernels"]
        if "pre_rg" in names and "pre_tile" not in names:
            specialize_pre(wide, kernels, False)
        if "pre_depth" in names:
            specialize_pre(wide, kernels, "pre_tile" in names, direct_depth=True)
        out = directory / "m5"
        out.mkdir(exist_ok=True)
        files = {name + ".metal" for name in names}
        for name in names:
            files.update(kernels[name][field] for field in ("library", "literal_tables"))
        for name in files:
            (wide / name).replace(out / name)
        manifest["m5_kernels"] = {name: kernels[name] for name in names}
