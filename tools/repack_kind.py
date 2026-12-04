"""repack_kind.py - write a baked fire kind as Volumetric Fire's data format 2: BC1 3D frames, every Nth frame kept (the
shader blends neighbouring frames), optionally at a lower resolution (the performance pack).

usage: python -I repack_kind.py <work_folder> <kind> <kind.json> <out_data_folder> <texconv.exe> [--step 2] [--res X,Y,Z]
                                [--jobs 4]
  <work_folder>/<kind>_raw.npy   bake_volume.py's frames (frames, Z, Y, X, 4) uint8: r = sqrt(flames), g = temperature,
                                 b = sqrt(smoke)
  <kind.json>                    the kind's current json (its look, sizes and anchors are kept; frames, fps, resolution,
                                 voxelCm and the format fields are rewritten)
Output: <out_data_folder>/Shaders/VolumetricFire/<Kind>/frame_###.dds + <Kind>.json

Format 2 (what the shader reads): BC1_UNORM, r = temperature, g = sqrt(flames), b = sqrt(smoke). BC1 is half a byte per
voxel (BC7 was one); the flames go in green, BC1's 6-bit endpoint channel, so their faint edges keep BC7's precision.
"""
import sys, os, json, struct, subprocess, shutil, tempfile, argparse
from concurrent.futures import ThreadPoolExecutor
import numpy as np

ap = argparse.ArgumentParser()
ap.add_argument("work"); ap.add_argument("kind"); ap.add_argument("kindjson"); ap.add_argument("data"); ap.add_argument("texconv")
ap.add_argument("--step", type=int, default=2)
ap.add_argument("--res", default="")
ap.add_argument("--jobs", type=int, default=4)
a = ap.parse_args()

raw = np.load(os.path.join(a.work, a.kind + "_raw.npy"), mmap_mode="r")    # (frames, Z, Y, X, 4)
F, NZ, NY, NX, _ = raw.shape
K = json.load(open(a.kindjson))
Kind = K.get("kind") or (a.kind[:1].upper() + a.kind[1:])
out = os.path.join(a.data, "Shaders", "VolumetricFire", Kind)
os.makedirs(out, exist_ok=True)
for old in os.listdir(out):
    if old.startswith("frame_") and old.endswith(".dds"):
        os.remove(os.path.join(out, old))

RX, RY, RZ = (int(v) for v in a.res.split(",")) if a.res else (NX, NY, NZ)


def resample_matrix(n_in, n_out):
    """area-weighted: each output cell averages the input cells it covers"""
    m = np.zeros((n_out, n_in), np.float32)
    s = n_in / n_out
    for o in range(n_out):
        a0, a1 = o * s, (o + 1) * s
        for i in range(int(np.floor(a0)), min(int(np.ceil(a1)), n_in)):
            w = min(a1, i + 1) - max(a0, i)
            if w > 0:
                m[o, i] = w
        m[o] /= max(m[o].sum(), 1e-9)
    return m


MZ, MY, MX = resample_matrix(NZ, RZ), resample_matrix(NY, RY), resample_matrix(NX, RX)


def shrink(v):  # (Z, Y, X) float -> (RZ, RY, RX)
    v = np.tensordot(MZ, v, axes=(1, 0))
    v = np.tensordot(MY, v, axes=(1, 1)).transpose(1, 0, 2)
    v = np.tensordot(MX, v, axes=(1, 2)).transpose(1, 2, 0)
    return v


def frame_rgba(i):
    """frame i in format 2's channel order, resampled if asked (flames and smoke averaged in linear space, then sqrt again)"""
    f = raw[i].astype(np.float32) / 255.0
    fl, te, sm = f[..., 0] ** 2, f[..., 1], f[..., 2] ** 2
    if (RX, RY, RZ) != (NX, NY, NZ):
        fl, te, sm = shrink(fl), shrink(te), shrink(sm)
    o = np.empty(fl.shape + (4,), np.uint8)
    o[..., 0] = np.round(np.clip(te, 0, 1) * 255)
    o[..., 1] = np.round(np.sqrt(np.clip(fl, 0, 1)) * 255)
    o[..., 2] = np.round(np.sqrt(np.clip(sm, 0, 1)) * 255)
    o[..., 3] = 255
    return o


def write_rgba_volume(path, vol):
    d, h, w, _ = vol.shape
    hdr = struct.pack("<4s7I44s", b"DDS ", 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x800000, h, w, w * 4, d, 1, b"\0" * 44)
    pf = struct.pack("<2I4s5I", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    caps = struct.pack("<5I", 0x1000 | 0x8, 0x200000, 0, 0, 0)
    dx10 = struct.pack("<5I", 28, 4, 0, 1, 0)   # R8G8B8A8_UNORM, TEXTURE3D
    with open(path, "wb") as f:
        f.write(hdr + pf + caps + dx10)
        f.write(np.ascontiguousarray(vol).tobytes())


kept = list(range(0, F, a.step))
tmp = tempfile.mkdtemp(prefix="vf_repack_")


def pack(j):
    i = kept[j]
    src = os.path.join(tmp, "frame_%03d.dds" % j)
    write_rgba_volume(src, frame_rgba(i))
    r = subprocess.run([a.texconv, "-nologo", "-nogpu", "-y", "-f", "BC1_UNORM", "-m", "0", "-bc", "d", "-o", out, src],
                       capture_output=True, text=True)
    os.remove(src)
    dst = os.path.join(out, "frame_%03d.dds" % j)
    if r.returncode != 0 or not os.path.exists(dst):
        raise RuntimeError("texconv failed on frame %d: %s %s" % (i, r.stdout[-400:], r.stderr[-400:]))
    return os.path.getsize(dst)


try:
    with ThreadPoolExecutor(a.jobs) as ex:
        total = sum(ex.map(pack, range(len(kept))))
finally:
    shutil.rmtree(tmp, ignore_errors=True)

src_fps = float(K.get("fps", 60.0)) * float(K.get("frameStep", 1))
K.update({
    "kind": Kind, "format": 2, "frames": len(kept), "frameStep": a.step, "fps": src_fps / a.step,
    "resolution": [RX, RY, RZ],
    "voxelCm": float(K["voxelCm"]) * float(K["resolution"][2]) / RZ,
    "encoding": "BC1: r = (T-temp_lo)/(temp_hi-temp_lo), g = sqrt(flame/flame_peak), b = sqrt(density/density_peak)",
})
json.dump(K, open(os.path.join(out, Kind + ".json"), "w"), indent=1)
print("REPACKED", Kind, len(kept), "frames", [RX, RY, RZ], "%.1f MB on disk" % (total / 1048576.0), "->", out)
