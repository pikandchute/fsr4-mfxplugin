# SPDX-License-Identifier: MIT
"""Build the PR #46 M5 Quality kernels alongside the portable shaders."""
import hashlib
import json
from pathlib import Path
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
        return ["pre", "post_wide"]
    names = ["pre_tile", "pre_tile_inline", "post_wide"]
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
        stage_cache(base, pre, initializer, wide=True, rg="pre_rg" in names)
        stage(pre, wide)
        kernels = json.loads((wide / "bindings.json").read_text())["kernels"]
        out = directory / "m5"
        out.mkdir(exist_ok=True)
        files = {name + ".metal" for name in names}
        for name in names:
            files.update(kernels[name][field] for field in ("library", "literal_tables"))
        for name in files:
            (wide / name).replace(out / name)
        manifest["m5_kernels"] = {name: kernels[name] for name in names}
