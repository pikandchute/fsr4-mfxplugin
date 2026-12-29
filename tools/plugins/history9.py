# SPDX-License-Identifier: MIT
"""Factor the nine-tap Catmull-Rom weights for standard M5 Quality plugins."""
import hashlib
import json


def factor_history(source, lite):
    # Match the whole polynomial so a changed generator cannot silently lose work.
    f, half, left, square, scale, inner, right, center = (
        ("_556", "_557", "_561", "_562", "_563", "_570", "_572", "_573") if lite else
        ("_843", "_854", "_858", "_859", "_860", "_867", "_869", "_870"))
    old = f"""float2 {half} = {f} * 0.5;
                    float2 {left} = {f} * (float2(-0.5) + ({f} * (float2(1.0) - {half})));
                    float2 {square} = {f} * {f};
                    float2 {scale} = {f} * 1.5;
                    float2 {inner} = {f} * (float2(0.5) + ({f} * (float2(2.0) - {scale})));
                    float2 {right} = {square} * (float2(-0.5) + {half});
                    float2 {center} = (float2(1.0) + ({square} * (float2(-2.5) + {scale}))) + {inner};"""
    if source.count(old) != 1 or source.count('r_history_color.sample(') != 10:
        raise ValueError("Unexpected standard PRE history filter")
    # The outer weights sum to -side. Keep the inner sample position formula,
    # integer-motion shortcut and all nine hardware bilinear reads intact.
    new = f"""const float2 side = 0.5f * {f} * (1.0f - {f});
                    const float2 {left} = -side * (1.0f - {f});
                    const float2 {right} = -side * {f};
                    const float2 {center} = 1.0f + side;
                    const float2 {inner} = {f} * (0.5f + {f} * (2.0f - 1.5f * {f}));"""
    return source.replace(old, new)


def factor_standard_pre(resources, *, lite):
    # Work on the private plugin copy. RG shares the generator cache and
    # can fall back to the same PRE stages at other render scales.
    suffix = 'up0_pc1_v5' if lite else 'fast_pc1_ca1'
    for tier in (1080, 2160):
        graph = resources / 'Graphs' / f"fsr41{2 if lite else 1}_{tier}_di1_lm1_jm0_cs0_ae0_o1_{suffix}"
        bindings = graph / 'bindings.json'
        manifest = json.loads(bindings.read_text())
        stages = ['pre_tile', 'pre_tile_inline'] if lite else ['pre']
        if lite or tier == 1080:
            stages.append('pre_depth')
        for name in stages:
            path = graph / 'm5' / (name + '.metal')
            source = path.read_bytes()
            entry = manifest['m5_kernels'][name]
            if hashlib.sha256(source).hexdigest() != entry['library_sha256']:
                raise ValueError(f'Bad shader digest for {path}')
            updated = factor_history(source.decode(), lite).encode()
            path.write_bytes(updated)
            entry['library_sha256'] = entry['source_sha256'] = hashlib.sha256(updated).hexdigest()
        bindings.write_text(json.dumps(manifest, indent=2) + '\n')
