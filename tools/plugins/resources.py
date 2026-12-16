#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the relocatable Metal source and model data for the Full and Full RG plugins."""

from itertools import product
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys


ROOT = Path(__file__).resolve().parents[2]

def generate(script, *args):
    subprocess.run([sys.executable, ROOT / "tools" / script, *map(str, args)],
                   cwd=ROOT, stdout=subprocess.DEVNULL, check=True)


def export_graph(path, dest):
    manifest = json.loads(path.read_text())
    kernels = manifest["kernels"]
    if not set(manifest["order"] + ["ae", "ae_finalize", "rcas"]) <= kernels.keys():
        raise ValueError(f"Incomplete graph {path}")
    if path.parent.name != manifest["key"]:
        raise ValueError(f"Wrong shader key in {path}")
    out = dest / manifest["key"]
    out.mkdir()
    for entry in kernels.values():
        name = entry["library"]
        if Path(name).name != name or not name.endswith(".metal"):
            raise ValueError(f"Expected generated Metal source: {name}")
        for field in ("library", "literal_tables"):
            if not entry.get(field):
                continue
            file = path.parent / entry[field]
            if file.parent != path.parent or not file.stat().st_size:
                raise ValueError(f"Invalid shader asset {file}")
            expected = entry.get(field + "_sha256")
            if expected and hashlib.sha256(file.read_bytes()).hexdigest() != expected:
                raise ValueError(f"Stale shader asset {file}")
            shutil.copyfile(file, out / file.name)
    (out / "bindings.json").write_text(json.dumps(manifest, separators=(",", ":")) + "\n")


def prepare(dest):
    graphs, models, shaders = (dest / name for name in ("Graphs", "Models", "Shaders"))
    for folder in (graphs, models, shaders):
        folder.mkdir(parents=True, exist_ok=True)
    notices = dest / "Notices"
    notices.mkdir()
    for name in ("LICENSE", "LICENSE.AMD.md", "NOTICE.upstream.md"):
        shutil.copyfile(ROOT / "third_party/fsr411" / name, notices / name)
    source = ROOT / "src/fsr41x"
    shutil.copyfile(source / "fsr411_model.h", shaders / "fsr411_model.h")
    for kernel in ("fsr411_helpers", "fsr411_reference", "fsr411_simd", "fsr411_mpp",
                   "fsr41x_reduced_grid", "fsr41x_rg_heads_mpp"):
        name = kernel + ".metal"
        shutil.copyfile(source / "shaders" / name, shaders / name)

    # Keep the source-only compiler cache separate from offline metallibs.
    cache = ROOT / "build/plugin-msl"
    for preset in ("normal", "ultraperformance"):
        ultra = preset == "ultraperformance"
        generate("fsr412/rg_heads_weights.py", "--model", "full", "--preset", preset,
                 "--output", models / f"rg_heads_full_{preset}.bin")
        for tier in (1080, 2160):
            folder = f"fsr411_native_{tier}" + ("_ultraperformance" if ultra else "")
            generate("fsr411/gen_fsr411_native.py", "--tier", tier, "--preset", preset,
                     "--profile", "exact", "--outdir", cache / folder)
            (models / folder).mkdir()
            for name in ("fsr411_native_manifest.json", "fsr411_native_params.bin", "fsr411_native_weights.bin"):
                shutil.copyfile(cache / folder / name, models / folder / name)
            # Linear color with every depth, motion resolution, jitter and exposure flag.
            for depth, low, jitter, exposure in product(range(2), repeat=4):
                result = subprocess.check_output([
                    sys.executable, "tools/fsr411/compile_fsr411.py", "--source-only",
                    "--builddir", cache, "--res", str(tier), "--external-post-cnb", "1",
                    "--optimize", "1", "--ultra-performance", str(int(ultra)),
                    "--depth-inverted", str(depth), "--low-res-mv", str(low),
                    "--jittered-mv", str(jitter), "--colorspace", "0", "--auto-exposure",
                    str(exposure), "--profile", "exact-fast", "--post-cnb-alias", "1"], cwd=ROOT)
                export_graph(cache / json.loads(result)["key"] / "bindings.json", graphs)
    (graphs / "runtime-msl-v1").touch()
