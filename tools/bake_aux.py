"""bake_aux.py - write a baked kind's optional aux channel (aux_###.dds: rgb = velocity, a = fuel) for Volumetric Fire.

usage: python -I bake_aux.py <raw.npy> <kind folder> [--step 2] [--down 4] [--velocity-npy v.npy]

The velocity comes from the export's own velocity grid when one is given (--velocity-npy: (frames, Z, Y, X, 3) in the
main volume's voxels per second). Without one (none of our EmberGen exports so far ticked Velocity), it is ESTIMATED from
the flames between consecutive simulated frames (normal optical flow: -df/dt grad f / |grad f|^2, smoothed and weighted by
the gradient) - an approximation of the real field, good enough to carry the tip detail along the fire's own motion.
Fuel is not in the exports either: a = 0 unless --fuel-npy is given.

Output: one RGBA8 3D texture per kept frame (every --step-th simulated frame, as pack_dds.py keeps), --down times coarser
than the main volume, with a full mip chain, and the kind json updated: "aux": true, "velocityMax".
"""
import argparse, json, os, struct
import numpy as np
from scipy import ndimage

ap = argparse.ArgumentParser()
ap.add_argument("raw")
ap.add_argument("kind_dir")
ap.add_argument("--step", type=int, default=2)
ap.add_argument("--down", type=int, default=4)
ap.add_argument("--sim-fps", type=float, default=60.0)
ap.add_argument("--flame-channel", type=int, default=0, help="the raw's flames channel (bake_volume.py: R)")
ap.add_argument("--velocity-npy")
ap.add_argument("--fuel-npy")
a = ap.parse_args()

raw = np.load(a.raw, mmap_mode="r")  # (frames, Z, Y, X, 4) uint8
F = raw.shape[0]


def flames(i):
    return (raw[i % F, ..., a.flame_channel].astype(np.float32) / 255.0) ** 2


def estimate(i):
    """velocity (vz, vy, vx) in voxels per simulated frame at frame i, from frames i and i + 1"""
    f0 = ndimage.gaussian_filter(flames(i), 1.5)
    f1 = ndimage.gaussian_filter(flames(i + 1), 1.5)
    ft = f1 - f0
    g = np.stack(np.gradient(0.5 * (f0 + f1)))  # z, y, x
    g2 = (g * g).sum(0)
    w = g2 / (g2.max() + 1e-12)
    v = -ft * g / (g2 + 1e-4 * g2.max() + 1e-12)
    # smoothed, weighted by how well the gradient pins it down; clamped to a few voxels a frame
    sm = lambda x: ndimage.gaussian_filter(x, 3.0)
    v = np.stack([sm(v[k] * w) for k in range(3)]) / (sm(w) + 1e-6)
    return np.clip(v, -4.0, 4.0)


def down(x, n):
    z, y, xx = x.shape[-3:]
    x = x[..., : z // n * n, : y // n * n, : xx // n * n]
    s = x.shape[:-3] + (z // n, n, y // n, n, xx // n, n)
    return x.reshape(s).mean(axis=(-5, -3, -1))


def write_dds(path, vol):
    """RGBA8 UNORM 3D texture with a full mip chain (box-filtered)"""
    mips = [vol]
    while max(mips[-1].shape[:3]) > 1:
        m = mips[-1].astype(np.float32)
        d, h, w = (max(1, s // 2) for s in m.shape[:3])
        m = m[: d * 2 if m.shape[0] > 1 else 1, : h * 2 if m.shape[1] > 1 else 1, : w * 2 if m.shape[2] > 1 else 1]
        fd, fh, fw = (2 if s > 1 else 1 for s in m.shape[:3])
        m = m.reshape(d, fd, h, fh, w, fw, 4).mean(axis=(1, 3, 5))
        mips.append(np.round(m).astype(np.uint8))
    d, h, w, _ = vol.shape
    hdr = struct.pack("<4s7I44s", b"DDS ", 124, 0x1 | 0x2 | 0x4 | 0x1000 | 0x800000 | 0x20000, h, w, w * 4, d, len(mips), b"\0" * 44)
    pf = struct.pack("<2I4s5I", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    caps = struct.pack("<5I", 0x1000 | 0x8 | 0x400000, 0x200000, 0, 0, 0)
    dx10 = struct.pack("<5I", 28, 4, 0, 1, 0)  # R8G8B8A8_UNORM, TEXTURE3D
    with open(path, "wb") as f:
        f.write(hdr + pf + caps + dx10)
        for m in mips:
            f.write(np.ascontiguousarray(m).tobytes())


vel_src = np.load(a.velocity_npy, mmap_mode="r") if a.velocity_npy else None
fuel_src = np.load(a.fuel_npy, mmap_mode="r") if a.fuel_npy else None
kept = list(range(0, F, a.step))
vels = []
for i in kept:
    if vel_src is not None:
        v = np.moveaxis(np.asarray(vel_src[i], np.float32), -1, 0)[::-1] / a.sim_fps  # x, y, z -> z, y, x per frame
    else:
        v = estimate(i)
    vels.append(down(v, a.down) * a.sim_fps)  # voxels (of the main volume) per second
vmax = float(max(np.abs(v).max() for v in vels)) or 1.0
for n, (i, v) in enumerate(zip(kept, vels)):
    rgb = np.stack([v[2], v[1], v[0]], -1) / vmax * 0.5 + 0.5  # x, y, z
    fuel = down(np.asarray(fuel_src[i], np.float32), a.down) if fuel_src is not None else np.zeros(rgb.shape[:3], np.float32)
    vol = np.concatenate([rgb, fuel[..., None]], -1)
    write_dds(os.path.join(a.kind_dir, f"aux_{n:03d}.dds"), np.round(np.clip(vol, 0, 1) * 255).astype(np.uint8))
name = os.path.basename(os.path.normpath(a.kind_dir))
jp = os.path.join(a.kind_dir, name + ".json")
j = json.load(open(jp, encoding="utf-8"))
j["aux"] = True
j["velocityMax"] = round(vmax, 3)
j["auxSource"] = "velocity from the export's grid" if vel_src is not None else "velocity estimated from the flames (optical flow between simulated frames); fuel none"
json.dump(j, open(jp, "w", encoding="utf-8"), indent=1)
print(f"{len(kept)} aux frames at {vels[0].shape[1:]} (z, y, x), velocity max {vmax:.2f} voxels/s -> {a.kind_dir}")
