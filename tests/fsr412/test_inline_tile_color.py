# SPDX-License-Identifier: MIT
import json
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from fsr412 import compile_fsr412 as compiler
from fsr412.optimization import (color_cache_source, inline_tile_color, input_color_cache,
                                 post_color_tile, post_exposure, pre_quad_routing)
from fsr412.pre_opt import pre_exposure, pre_tile


class InlineTileColor(unittest.TestCase):
    def test_manual_linear_inventory(self):
        self.check_linear_inventory(0)

    def test_auto_linear_inventory(self):
        self.check_linear_inventory(1)

    def check_linear_inventory(self, ae):
        if not (ROOT / "build/fsr412_model/lite-shaders").is_dir():
            self.skipTest("no imported Lite shader inventory")
        rows = json.loads(compiler.CATALOG.read_text())["shaders"]
        for tier in (1080, 2160):
            opts = dict(cs=0, ae=ae, up=0, di=1, lm=1, jm=0)
            post = compiler.pick(rows, "post", tier, opts)
            raw = compiler.external_post_cnb(compiler.source_for(post).read_text(), tier)
            text, formula = input_color_cache(compiler.signed_square(raw), 9)
            tiled = post_color_tile(post_exposure(text))
            prepare = color_cache_source(text, formula)
            result = inline_tile_color(tiled, prepare, "post")
            self.assertNotIn("r_prepared_color", result)
            gain = "r_auto_exposure_texture.read(uint2(0u), 0u).x" if ae else "fsr412Exposure"
            self.assertIn(gain + " / MLSR_Optimized_Constants.preExposure", result)
            if ae:
                native = post_color_tile(post_exposure(text), side=38)
                self.assertIn("fsr412PostTile[1444]", inline_tile_color(native, prepare, "post"))
                self.assertNotIn("fsr412Exposure", result)
                with self.assertRaises(ValueError):
                    inline_tile_color(tiled.replace("r_auto_exposure_texture", "unknown"), prepare, "post")
            with self.assertRaises(ValueError):
                inline_tile_color(text, prepare, "post")
            for di in (0, 1):
                for lm in (0, 1):
                    for jm in (0, 1):
                        row = compiler.pick(rows, "pre", tier, dict(opts, di=di, lm=lm, jm=jm))
                        raw = compiler.signed_square(compiler.source_for(row).read_text())
                        text, pre_formula = input_color_cache(raw, 4)
                        self.assertEqual(pre_formula, formula)
                        tiled = pre_tile(pre_quad_routing(pre_exposure(text, skip_roundtrip=False)))
                        result = inline_tile_color(tiled, prepare, "pre")
                        if ae and di and lm and not jm:
                            native = pre_tile(pre_quad_routing(pre_exposure(text, skip_roundtrip=False)), side=20)
                            self.assertLess(native.index("const int2 fsr412Origin"), native.index("for (uint fsr412LaneIndex"))
                            self.assertIn("fsr412DepthTile[400]", inline_tile_color(native, prepare, "pre"))
                        self.assertNotIn("r_prepared_color", result)
                        self.assertIn("r_auto_exposure_texture.read(uint2(0u), 0u).x /", result)
