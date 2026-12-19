# SPDX-License-Identifier: MIT
"""Check default M5 shader generation with the Metal toolchain and imported Lite weights."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from fsr411 import input_sanitize, m5_quality


class M5QualityTests(unittest.TestCase):
    def test_other_variants_stay_portable(self):
        for key in ("fsr411_1080_di1_lm1_jm0_cs0_ae0_o1_fast_pc1_ca1",
                    "fsr412_2160_di1_lm1_jm0_cs0_ae0_o1_up0_pc1_v5"):
            self.assertTrue(m5_quality.eligible(key))
            for flag in ("di1", "lm1", "jm0", "cs0", "ae0", "o1"):
                self.assertFalse(m5_quality.eligible(key.replace(flag, flag[:-1] + str(1 - int(flag[-1])))))
            self.assertFalse(m5_quality.eligible(key + "_px2"))

    @unittest.skipUnless(sys.platform == "darwin" and (ROOT / "build/fsr412_model/lite-shaders").is_dir(),
                         "requires Metal and imported Lite weights")
    def test_default_stock_and_repair(self):
        with tempfile.TemporaryDirectory() as tmp:
            for tier in (1080, 2160):
                for lite in (False, True):
                    model = "fsr412" if lite else "fsr411"
                    cmd = [sys.executable, f"tools/{model}/compile_{model}.py", "--builddir", tmp,
                           "--res", str(tier), "--depth-inverted", "1", "--optimize", "1",
                           "--external-post-cnb", "1"]
                    if not lite:
                        cmd.extend(["--profile", "exact-fast", "--post-cnb-alias", "1"])

                    def compile_cache(*options):
                        result = json.loads(subprocess.check_output(cmd + list(options), cwd=ROOT))
                        directory = Path(result["dir"])
                        return directory, json.loads((directory / "bindings.json").read_text())

                    cache, default = compile_cache()
                    depth_variants = ["pre_depth_simd"] if lite else []
                    if lite and tier == 1080:
                        depth_variants.append("pre_rg_depth_simd")
                    for variant in depth_variants:
                        entry = default["kernels"][variant]
                        source = (cache / (variant + ".metal")).read_text()
                        self.assertIn("depth2d<float, access::read> r_depth", source)
                        self.assertFalse(entry.get("experimental_pre_tensor_projection"))
                        self.assertTrue((cache / entry["library"]).is_file())
                        self.assertEqual("rw_reprojected_color" in source, variant == "pre_depth_simd")
                    names = {"pre_tile", "pre_tile_inline"} if lite else {"pre"}
                    if lite or tier == 1080:
                        names.add("pre_depth")
                    if tier == 1080:
                        names.add("pre_rg")
                        simd = default["kernels"]["pre_rg_simd"]
                        self.assertFalse(simd.get("experimental_pre_tensor_projection"))
                        self.assertNotIn("rw_reprojected_color", (cache / "pre_rg_simd.metal").read_text())
                        self.assertEqual(simd["textures"], [t for t in default["kernels"]["pre"]["textures"]
                                                           if t[1] not in ("rw_reprojected_color", "r_prepared_color")])
                        if lite:
                            rg_source = (cache / "pre_rg_simd.metal").read_text()
                            self.assertNotIn("r_prepared_color", rg_source)
                            self.assertEqual(rg_source.count("sanitizeColor(r_input_color.read("), 4)
                        self.assertTrue((cache / simd["library"]).is_file())
                    self.assertEqual(set(default["m5_kernels"]), names | {"post_wide"})
                    for stage in names | {"post_wide"}:
                        source = (cache / "m5" / (stage + ".metal")).read_text()
                        if stage != "pre_tile":
                            self.assertIn("sanitizeColor(r_input_color.read(", source, stage)
                        self.assertEqual(source, input_sanitize.sanitize_msl(source), stage)
                    if lite:
                        self.assertIn("sanitizeColor(r_input_color.read(", (cache / "prepare_color.metal").read_text())
                    else:
                        self.assertEqual(default["input_sanitize"], input_sanitize.REVISION)
                        self.assertIn("sanitizeColor(r_input_color.read(", (cache / "ae.metal").read_text())
                    self.assertIn("rw_history_color.write(finiteHistory(", (cache / "m5/post_wide.metal").read_text())
                    if "pre_depth" in names:
                        self.assertIn("depth2d<float, access::read> r_depth", (cache / "m5/pre_depth.metal").read_text())
                    if tier == 1080 and not lite:
                        rg = (cache / "m5/pre_rg.metal").read_text()
                        self.assertIn("float, 324> Fsr411PreDepthTile", rg)
                        self.assertNotIn("rw_reprojected_color", rg)
                    for stage in names:
                        self.assertTrue(default["m5_kernels"][stage]["experimental_pre_tensor_projection"])
                    self.assertTrue(m5_quality.ready(cache, default))
                    self.assertNotIn("post_wide", default["kernels"])
                    self.assertFalse(default["kernels"]["pre"].get("experimental_pre_tensor_projection"))
                    if tier == 1080:
                        (cache / "m5/post_wide.bin").write_bytes(b"invalid")
                        self.assertFalse(m5_quality.ready(cache, default))
                        self.assertTrue(m5_quality.ready(cache, compile_cache()[1]))
                        self.assertNotIn("m5_kernels", compile_cache("--stock-shaders")[1])
                        self.assertTrue(m5_quality.ready(cache, compile_cache()[1]))


if __name__ == "__main__":
    unittest.main()
