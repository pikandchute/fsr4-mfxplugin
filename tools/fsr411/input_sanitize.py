# SPDX-License-Identifier: MIT
"""PR #4 color policy for generated Full and Lite Metal shaders.

Apply after source rewrites. Lite inlines the prepared-color expression into
other kernels, so guard insertion must also work on already wrapped reads.
"""
import hashlib
from pathlib import Path
import re

from common.hlsl_parse import argument_list, balanced_end

# Lite can reuse a Full AE library independently of the Full build cache.
REVISION = hashlib.sha256(Path(__file__).read_bytes()).hexdigest()

# An unsigned comparison rejects negatives, infinities and NaNs even under
# fast math. Keep in sync with fsr41x_reduced_grid.metal.
_COLOR = """static float3 sanitizeColor(float3 color) {
    uint3 bits = as_type<uint3>(color);
    float3 invalid = select(float3(0.0f), float3(65000.0f), bits < 0x7f800000u);
    return select(invalid, color, bits <= 0x477de800u);
}

"""
_RGBA = """static float4 sanitizeColor(float4 color) {
    return float4(sanitizeColor(color.xyz), color.w);
}
"""
_HISTORY = """static float4 finiteHistory(float4 color) {
    uint4 exponent = as_type<uint4>(color) & 0x7f800000u;
    return select(color, float4(0.0f), exponent == 0x7f800000u);
}
"""
_ACCESS = re.compile(r"\b(r_input_color|rw_history_color)\s*\.\s*(\w+)\s*\(")


def sanitize_msl(text):
    """Guard raw RGB before exposure and preserve finite history verbatim."""
    edits = []
    rgb = rgba = history = False
    for site in _ACCESS.finditer(text):
        end = balanced_end(text, site.end() - 1) + 1
        if site[1] == "r_input_color" and site[2] == "read":
            rgb = True
            if text.startswith((".xyz", ".rgb"), end):
                end += 4
            else:
                rgba = True
            if not text.endswith("sanitizeColor(", 0, site.start()):
                edits.append((site.start(), end, "sanitizeColor"))
        elif site[1] == "rw_history_color" and site[2] == "write":
            history = True
            value = argument_list(text[site.end():end - 1])[0]
            if not value.startswith("finiteHistory("):
                start = text.index(value, site.end(), end)
                edits.append((start, start + len(value), "finiteHistory"))
        else:
            raise ValueError(f"Unexpected FSR color access: {site[0]}")
    for start, end, function in reversed(edits):
        text = text[:start] + function + "(" + text[start:end] + ")" + text[end:]
    helpers = "".join(code for needed, code in ((rgb, _COLOR), (rgba, _RGBA), (history, _HISTORY))
                      if needed and code not in text)
    if helpers:
        namespace = "using namespace metal;"
        if namespace not in text:
            raise ValueError("Missing Metal namespace for FSR color guards")
        text = text.replace(namespace, namespace + "\n" + helpers, 1)
    return text
