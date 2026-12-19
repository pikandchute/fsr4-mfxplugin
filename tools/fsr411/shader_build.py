"""Shared HLSL, SPIR-V and Metal build helpers."""
import json, os, re, struct, subprocess, sys
from pathlib import Path

def sh(cmd, log=None):
    r = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    if log:
        open(log, "wb").write(r.stdout)
    if r.returncode != 0:
        sys.stderr.write("FAIL: %s\n%s\n" % (" ".join(cmd), r.stdout.decode("utf-8", "replace")[:4000]))
        sys.exit(1)
    return r.stdout

def patch_spv(path):
    """DXC (this build) emits OpCopyLogical with identical result/operand types
    for struct members holding RWByteAddressBuffer. OpCopyObject (83) is the
    correct opcode for a same-type copy; rewrite in place."""
    data = bytearray(open(path, "rb").read())
    if struct.unpack("<I", data[:4])[0] != 0x07230203:
        sys.exit("bad spirv: " + path)
    off = 20
    n = 0
    while off < len(data):
        w0 = struct.unpack("<I", data[off:off + 4])[0]
        op, wc = w0 & 0xFFFF, w0 >> 16
        if wc == 0:
            break
        if op == 400:  # OpCopyLogical
            struct.pack_into("<I", data, off, (wc << 16) | 83)
            n += 1
        off += wc * 4
    open(path, "wb").write(data)
    return n

BIND_RE = re.compile(
    r"(constant|device|const device|const constant)\s+[\w:<>,\*\s]+?&?\s*(\w+)\s*\[\[buffer\((\d+)\)\]\]"
    r"|texture2d<[^>]*>\s*(\w+)\s*\[\[texture\((\d+)\)\]\]"
    r"|sampler\s+(\w+)\s*\[\[sampler\((\d+)\)\]\]")

def parse_signature(metal_src, entry):
    """Return resources of the kernel whose body follows `kernel void <entry>`."""
    m = re.search(r"kernel\s+void\s+%s\s*\((.*?)\)\s*\{" % re.escape(entry),
                  metal_src, re.S)
    if not m:
        sys.exit("kernel %s not found in generated MSL" % entry)
    args = m.group(1)
    bufs, texs, samps = [], [], []
    for mm in BIND_RE.finditer(args):
        if mm.group(3) is not None:
            bufs.append([int(mm.group(3)), mm.group(2)])
        elif mm.group(5) is not None:
            texs.append([int(mm.group(5)), mm.group(4)])
        elif mm.group(7) is not None:
            samps.append([int(mm.group(7)), mm.group(6)])
    return bufs, texs, samps

def wgsize(spv_path, entry, spirv_cross):
    out = sh([spirv_cross, spv_path, "--reflect"]).decode()
    for ep in json.loads(out)["entryPoints"]:
        if ep["name"] == entry:
            return ep["workgroup_size"]
    sys.exit("entry %s not in reflect output" % entry)

# --- shadow include tree -----------------------------------------------------
# Two HLSL-level transforms are applied to copies of the AMD sources (the
# originals stay untouched):
#
# 1) [unroll]/[unroll(n)] -> [loop].  The INT8 fused operators fully unroll
#    their channel loops; the resulting ~500KB kernels exceed the 40s GPU
#    watchdog when the paravirtual driver JIT-compiles them.  [loop] is a pure
#    scheduling hint: iteration order and arithmetic are identical.
# 2) The SPIR-V backend rejects the eight template assertions in the INT8
#    fused block. Disable them in the shadow copy used for either unroll mode.
INT8_FUSED_HEADER = "ml2code_runtime/operators/int8_NHWC/Fused/FNB_CT2D_ADD.hlsli"

def source_files(root):
    import glob
    files = [os.path.abspath(__file__)]
    for d in ["patches/hlsl", "third_party/fsr4"]:
        files += glob.glob(os.path.join(root, d, "**", "*"), recursive=True)
    return [f for f in files if os.path.isfile(f)]

def source_mtime(root):
    return max(os.path.getmtime(f) for f in source_files(root))

def build_shadow_tree(root, builddir, keep_unroll=False):
    import glob
    srcroots = [  # include roots, mirroring the -I layout
        os.path.join(root, "third_party/fsr4/dx12"),
        os.path.join(root, "third_party/fsr4/include/gpu"),
        os.path.join(root, "third_party/fsr4/include/gpu/fsr4"),
        os.path.join(root, "third_party/fsr4/api/internal/gpu"),
    ]
    # keep_unroll: same tree (patched copies included) with the [unroll]
    # hints left in place — used for the small pre/post/rcas kernels, where
    # the rolled loops keep per-thread arrays dynamically indexed (stack
    # traffic) and the watchdog concern of the fused model passes does not
    # apply.
    shadow = os.path.join(builddir, "hlsl_shadow_unroll" if keep_unroll else "hlsl_shadow")
    stamp = os.path.join(shadow, ".overlays-v2.done")
    # Rebuild the shadow when any input, including an overlay delta, changes.
    if os.path.exists(stamp) and os.path.getmtime(stamp) >= source_mtime(root):
        return shadow
    import shutil
    shutil.rmtree(shadow, ignore_errors=True)
    os.makedirs(shadow, exist_ok=True)
    n = 0
    for sr in srcroots:
        for f in glob.glob(sr + "/**/*.hls*", recursive=True) + \
                 glob.glob(sr + "/**/*.h", recursive=True):
            rel = os.path.relpath(f, sr)
            patched = os.path.join(root, "patches/hlsl", rel)
            has_patch = os.path.isfile(patched)
            with open(patched if has_patch else f, errors="replace") as source:
                txt = source.read()
            if rel == INT8_FUSED_HEADER:
                txt, count = re.subn(r"^([ \t]*)_Static_assert\(", r"\1// FSR4MAC-PATCH _Static_assert(", txt, flags=re.M)
                if count != 8:
                    raise ValueError(f"expected 8 template assertions in {rel}, found {count}")
            elif not has_patch and not re.search(r"\[\s*unroll\b", txt):
                continue
            if not keep_unroll:
                txt = re.sub(r"\[\s*unroll[^\]]*\]", "[loop]", txt)
            dst = os.path.join(shadow, rel)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            Path(dst).write_text(txt)
            n += 1
    Path(stamp).write_text("%d files\n" % n)
    return shadow
