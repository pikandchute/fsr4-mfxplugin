# SPDX-License-Identifier: MIT
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "tools"))
from fsr411.input_sanitize import sanitize_msl


class InputSanitizeTests(unittest.TestCase):
    def test_nested_reads_and_history(self):
        source = """using namespace metal;
float3 c = r_input_color.read(uint2(clamp(p, lo, hi)), 0u).xyz;
float4 a = r_input_color.read(p, 0u);
rw_history_color.write(float4(mix(c, a.xyz, f), notes[i]), uint2(x,y));
"""
        guarded = sanitize_msl(source)
        self.assertEqual(guarded, sanitize_msl(guarded))
        self.assertIn("sanitizeColor(r_input_color.read(uint2(clamp(p, lo, hi)), 0u).xyz)", guarded)
        self.assertIn("sanitizeColor(r_input_color.read(p, 0u))", guarded)
        self.assertIn("float4(sanitizeColor(color.xyz), color.w)", guarded)
        self.assertIn("finiteHistory(float4(mix(c, a.xyz, f), notes[i])), uint2(x,y)", guarded)

    def test_inlined_read_uses_same_guard_as_reduced_grid(self):
        source = "using namespace metal;\nfloat3 c = sanitizeColor(r_input_color.read(p).xyz);"
        guarded = sanitize_msl(source)
        self.assertEqual(guarded.count("sanitizeColor("), 2)
        definition = guarded[guarded.index("static float3"):guarded.index("}\n") + 1]
        self.assertIn(definition, (ROOT / "src/fsr41x/shaders/fsr41x_reduced_grid.metal").read_text())

    def test_prepared_color_and_history_reads_are_untouched(self):
        source = "r_prepared_color.read(p, 0u).xyz + r_history_color.read(p).xyz"
        self.assertEqual(sanitize_msl(source), source)
        with self.assertRaises(ValueError):
            sanitize_msl("using namespace metal; r_input_color.sample(s, uv);")


if __name__ == "__main__":
    unittest.main()
