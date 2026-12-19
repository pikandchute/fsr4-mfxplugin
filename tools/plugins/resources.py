#!/usr/bin/env python3
# SPDX-License-Identifier: MIT
"""Build the relocatable Metal source and dispatch metadata for the Full and Lite plugins."""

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
    manifest.pop("initializer", None)  # The provider supplies the bytes by digest.
    kernels = manifest["kernels"]
    if not set(manifest["order"] + ["ae", "ae_finalize", "rcas"]) <= kernels.keys():
        raise ValueError(f"Incomplete graph {path}")
    if path.parent.name != manifest["key"]:
        raise ValueError(f"Wrong shader key in {path}")
    out = dest / manifest["key"]
    out.mkdir()
    # Ship source and expected digests only. Reconstruct the projections
    # from provider-owned initializer bytes when the graph is loaded.
    if "m5_kernels" in manifest:
        (out / "m5").mkdir()
        for stage, entry in manifest["m5_kernels"].items():
            name = stage + ".metal"
            table = entry.pop("literal_tables")
            expected_table = "post_wide.bin" if stage == "post_wide" else "pre.projection-k32.bin"
            if (entry["library"] != name or Path(name).name != name or table != expected_table
                    or not entry.get("literal_tables_sha256")):
                raise ValueError(f"Unexpected M5 resource in {stage}")
            file = path.parent / "m5" / name
            if hashlib.sha256(file.read_bytes()).hexdigest() != entry["library_sha256"]:
                raise ValueError(f"Invalid M5 shader asset {file}")
            entry["runtime_post" if stage == "post_wide" else "runtime_pre"] = True
            shutil.copyfile(file, out / "m5" / name)
    for stage, entry in kernels.items():
        if stage.startswith("pass") and stage[4:].isdigit():
            # Native passes replace the scalar shaders and their literal weights.
            kernels[stage] = {k: entry[k] for k in ("tile", "tensor_slot") if k in entry}
            kernels[stage]["native"] = True
            continue
        name = entry["library"]
        if Path(name).name != name or not name.endswith(".metal"):
            raise ValueError(f"Expected generated Metal source: {name}")
        file = path.parent / name
        expected = entry.get("library_sha256")
        if not file.stat().st_size or (expected and hashlib.sha256(file.read_bytes()).hexdigest() != expected):
            raise ValueError(f"Invalid shader asset {file}")
        shutil.copyfile(file, out / name)
        if entry.pop("literal_tables", None):
            if not stage.startswith("post") or not entry.get("literal_tables_sha256"):
                raise ValueError(f"Unexpected literal table in {stage}")
            entry["runtime_post"] = True
    (out / "bindings.json").write_text(json.dumps(manifest, separators=(",", ":")) + "\n")


def prepare(dest, *, lite=False):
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

    add_tiers(dest, (1080, 2160), lite=lite)
    (graphs / "runtime-msl-v1").touch()


def add_tiers(dest, tiers, *, lite):
    graphs, models = dest / "Graphs", dest / "Models"
    # Keep the source-only compiler cache separate from offline metallibs.
    cache = ROOT / ("build/plugin-msl-lite" if lite else "build/plugin-msl")
    version = "fsr412" if lite else "fsr411"
    generator = "fsr412/native_model.py" if lite else "fsr411/gen_fsr411_native.py"
    profile = "int8-lite" if lite else "exact"
    flags = [] if lite else ["--profile", "exact-fast", "--post-cnb-alias", "1"]
    for preset in ("normal", "ultraperformance"):
        ultra = preset == "ultraperformance"
        for tier in tiers:
            folder = f"{version}_native_{tier}" + ("_ultraperformance" if ultra else "")
            generate(generator, "--tier", tier, "--preset", preset,
                     "--profile", profile, "--outdir", cache / folder)
            (models / folder).mkdir()
            # Keep the reference generator's layout and digests only.
            name = "fsr411_native_manifest.json"
            shutil.copyfile(cache / folder / name, models / folder / name)
            # Linear color with every depth, motion resolution, jitter and exposure flag.
            for depth, low, jitter, exposure in product(range(2), repeat=4):
                result = subprocess.check_output([
                    sys.executable, f"tools/{version}/compile_{version}.py", "--source-only",
                    "--builddir", cache, "--res", str(tier), "--external-post-cnb", "1",
                    "--optimize", "1", "--ultra-performance", str(int(ultra)),
                    "--depth-inverted", str(depth), "--low-res-mv", str(low),
                    "--jittered-mv", str(jitter), "--colorspace", "0", "--auto-exposure",
                    str(exposure), *flags], cwd=ROOT)
                export_graph(cache / json.loads(result)["key"] / "bindings.json", graphs)
