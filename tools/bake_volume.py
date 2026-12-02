"""bake_volume.py - bake one fire kind's prepared OpenVDB loop into Volumetric Fire's D3D11 volume set.
Run inside Blender (for its openvdb module):
  blender -b --factory-startup --python bake_volume.py -- <prepped_folder> <out_folder> <kind> [NX NY NZ]

Input: <prepped_folder>/fire_####.vdb, our own EmberGen export prepared by work/vdbfire/src/prep_vdb.py (grids density, flame,
temperature; one shared transform, voxel size in cm; the loop's seam already cross-faded).
Output (<out_folder>):
  <kind>_raw.npy     uint8 (frames, NZ, NY, NX, 4): R = flames, G = temperature remapped TempLo..TempHi, B = smoke density, A = 0
  <kind>_meta.json   voxel size, box, scales (consumed by pack_dds.py, which writes the BC7 .dds frames and the kind's json)
Only our own export data is read; no .ember file, no EmberGen binary.
"""
import sys, os, re, glob, json
import numpy as np
try:
    import openvdb as vdb
except ImportError:
    import pyopenvdb as vdb

a = sys.argv[sys.argv.index("--") + 1:]
src, dst, kind = a[0], a[1], a[2]
NX, NY, NZ = (int(a[3]), int(a[4]), int(a[5])) if len(a) > 5 else (64, 64, 128)
TEMP_LO = float(os.environ.get("TEMP_LO", "2054.507"))
TEMP_HI = float(os.environ.get("TEMP_HI", "8000"))
os.makedirs(dst, exist_ok=True)

files = sorted(glob.glob(os.path.join(src, "fire_*.vdb")), key=lambda p: int(re.search(r"(\d+)\.vdb$", p).group(1)))
if not files:
    sys.exit("no fire_####.vdb in " + src)

# pass 1: the union of every frame's active box (so the volume never clips) and each grid's peak
lo = [1 << 30] * 3; hi = [-(1 << 30)] * 3
peak = {"density": 0.0, "flame": 0.0}
vox = None
for p in files:
    grids, _ = vdb.readAll(p)
    for g in grids:
        b0, b1 = g.evalActiveVoxelBoundingBox()
        if b1[0] < b0[0]:
            continue
        if g.name in ("density", "flame"):
            lo = [min(lo[k], b0[k]) for k in range(3)]; hi = [max(hi[k], b1[k]) for k in range(3)]
            peak[g.name] = max(peak[g.name], float(g.evalMinMax()[1]))
        if vox is None:
            t = g.transform
            o = t.indexToWorld((0, 0, 0)); x = t.indexToWorld((1, 0, 0))
            vox = sum((x[k] - o[k]) ** 2 for k in range(3)) ** 0.5
dims = [hi[k] - lo[k] + 1 for k in range(3)]
print("BOX", lo, hi, "dims", dims, "voxel_cm", vox, "peaks", peak, flush=True)
# CROP_XY (fraction of the width kept, centred) and CROP_Z (fraction of the height kept, from the bottom): the flames get
# the voxels and the high smoke is cut; the cut sides fade to 0 over FADE of the kept size so no hard wall shows
CROP_XY = float(os.environ.get("CROP_XY", "1"))
CROP_AX = [float(os.environ.get("CROP_X", CROP_XY)), float(os.environ.get("CROP_Y", CROP_XY))]   # per axis (a line of fire: a short piece of its length)
CROP_Z = float(os.environ.get("CROP_Z", "1"))
FADE = float(os.environ.get("FADE", "0.08"))
if min(CROP_AX) < 1 or CROP_Z < 1:
    for k in range(2):
        keep = int(round(dims[k] * CROP_AX[k])); c = (lo[k] + hi[k]) // 2
        lo[k] = c - keep // 2; hi[k] = lo[k] + keep - 1
    hi[2] = lo[2] + int(round(dims[2] * CROP_Z)) - 1
    dims = [hi[k] - lo[k] + 1 for k in range(3)]
    print("CROP", lo, hi, "dims", dims, flush=True)


def edge_fade(n, fade_lo, fade_hi):
    f = np.ones(n, np.float32); m = max(1, int(round(n * FADE)))
    r = (np.arange(m, dtype=np.float32) + 0.5) / m
    if fade_lo: f[:m] = np.minimum(f[:m], r)
    if fade_hi: f[n - m:] = np.minimum(f[n - m:], r[::-1])
    return f


FADEMASK = None
if min(CROP_AX) < 1 or CROP_Z < 1:
    fx = edge_fade(dims[0], CROP_AX[0] < 1, CROP_AX[0] < 1); fy = edge_fade(dims[1], CROP_AX[1] < 1, CROP_AX[1] < 1)
    fz = edge_fade(dims[2], False, CROP_Z < 1)
    FADEMASK = fx[:, None, None] * fy[None, :, None] * fz[None, None, :]


def resample_matrix(n_in, n_out):
    """area-weighted resampling matrix (n_out, n_in): each output cell averages the input cells it covers"""
    m = np.zeros((n_out, n_in), np.float32)
    s = n_in / n_out
    for o in range(n_out):
        a0, a1 = o * s, (o + 1) * s
        i0, i1 = int(np.floor(a0)), int(np.ceil(a1))
        for i in range(i0, min(i1, n_in)):
            w = min(a1, i + 1) - max(a0, i)
            if w > 0:
                m[o, i] = w
        m[o] /= max(m[o].sum(), 1e-9)
    return m


MX, MY, MZ = resample_matrix(dims[0], NX), resample_matrix(dims[1], NY), resample_matrix(dims[2], NZ)


def dense(g, fade=True):
    arr = np.zeros(dims, np.float32)
    g.copyToArray(arr, ijk=tuple(lo))
    if fade and FADEMASK is not None:
        arr *= FADEMASK
    return arr


def shrink(arr):  # (X, Y, Z) -> (NX, NY, NZ)
    arr = np.tensordot(MX, arr, axes=(1, 0))                     # (NX, Y, Z)
    arr = np.tensordot(MY, arr, axes=(1, 1)).transpose(1, 0, 2)  # (NX, NY, Z)
    arr = np.tensordot(MZ, arr, axes=(1, 2)).transpose(1, 2, 0)  # (NX, NY, NZ)
    return arr


out = np.zeros((len(files), NZ, NY, NX, 4), np.uint8)
# 8-bit storage: flames and density as sqrt(v / peak) (more steps in the faint wisps), temperature linear over the remap range
for i, p in enumerate(files):
    grids, _ = vdb.readAll(p)
    gd = {g.name: g for g in grids}
    fl = shrink(dense(gd["flame"])) if "flame" in gd else np.zeros((NX, NY, NZ), np.float32)
    de = shrink(dense(gd["density"])) if "density" in gd else np.zeros((NX, NY, NZ), np.float32)
    if "temperature" in gd:
        te = dense(gd["temperature"], fade=False)
        te = np.clip((te - TEMP_LO) / (TEMP_HI - TEMP_LO), 0.0, 1.0)  # the gradient's remap, before the average (as the shader would)
        te = shrink(te)
    else:
        te = np.zeros_like(fl)
    for c, v in enumerate((np.sqrt(np.clip(fl / max(peak["flame"], 1e-9), 0, 1)), te, np.sqrt(np.clip(de / max(peak["density"], 1e-9), 0, 1)))):
        out[i, :, :, :, c] = np.round(v.transpose(2, 1, 0) * 255.0).astype(np.uint8)   # (Z, Y, X) = D3D depth, row, column
    print("BAKE", i, os.path.basename(p), "fl", float(fl.max()), "te", float(te.max()), "de", float(de.max()), flush=True)

np.save(os.path.join(dst, kind + "_raw.npy"), out)
meta = {
    "kind": kind, "frames": len(files), "res": [NX, NY, NZ], "src_dims": dims, "src_box": [lo, hi], "voxel_cm": vox,
    "size_cm": [dims[k] * vox for k in range(3)], "flame_peak": peak["flame"], "density_peak": peak["density"],
    "temp_lo": TEMP_LO, "temp_hi": TEMP_HI, "encoding": "R = sqrt(flame/flame_peak), G = (T-temp_lo)/(temp_hi-temp_lo), B = sqrt(density/density_peak)",
}
json.dump(meta, open(os.path.join(dst, kind + "_meta.json"), "w"), indent=1)
print("BAKEDONE", len(files), json.dumps(meta))
