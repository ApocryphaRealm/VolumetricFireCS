"""preview.py - an offline side view of a baked fire kind, with the same per-sample maths as VolumetricFire.hlsl (orthographic,
looking along +Y, no scene behind), so the look can be tuned before a game launch.
usage: python -I preview.py <work_folder> <kind> <kind.json> <frame> <out.png> [key=value ...]
key=value overrides the json's look (e.g. Intensity=0.004 Peak=2) plus Exposure (the display scale before the tone curve).
Prints the raw radiance's percentiles so the in-game Intensity can be set to land the flames in the display range."""
import sys, os, json
import numpy as np
from PIL import Image

work, kind, kjson, fi, out = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4]), sys.argv[5]
kv = dict(a.split("=", 1) for a in sys.argv[6:])
K = json.load(open(kjson))
L = dict(K["look"]); L.update({k: float(v) for k, v in kv.items() if k not in ("Gradient", "Axis", "Format", "Bg")})
exposure = float(kv.get("Exposure", 1.0))
raw = np.load(os.path.join(work, kind + "_raw.npy"), mmap_mode="r")[fi].astype(np.float32) / 255.0   # (Z, Y, X, 4)
if kv.get("Format", "1") == "2":               # data format 2 (r temperature, g flames): back to the bake's order
    raw = raw[..., [1, 0, 2, 3]]
if kv.get("Axis", "y") == "x":                 # look along +X instead (a line of fire from its side)
    raw = np.ascontiguousarray(raw.transpose(0, 2, 1, 3))
NZ, NY, NX = raw.shape[:3]


def mip(a, m):
    """a box-filtered copy at mip m, sampled back at full resolution (nearest): the shader's SampleLevel(mip)"""
    if m <= 0:
        return a
    f = 2 ** int(round(m))
    z, y, x = (a.shape[0] // f) * f, (a.shape[1] // f) * f, (a.shape[2] // f) * f
    b = a[:z, :y, :x].reshape(z // f, f, y // f, f, x // f, f, -1).mean(axis=(1, 3, 5))
    b = b.repeat(f, 0).repeat(f, 1).repeat(f, 2)
    o = np.zeros_like(a); o[:b.shape[0], :b.shape[1], :b.shape[2]] = b
    return o


def srgb_to_lin(c):
    c = c / 255.0
    return np.where(c <= 0.04045, c / 12.92, ((c + 0.055) / 1.055) ** 2.4)


G = np.array(K["look"]["Gradient"], np.float32)
gt, gc = G[:, 0], srgb_to_lin(G[:, 1:])


def gradient(u):
    return np.stack([np.interp(u, gt, gc[:, c]) for c in range(3)], -1)


def sharpen(v, b, amt):
    return np.maximum(0.0, v + amt * (v - b))


s0, s1 = raw, mip(raw, L["SharpMip"])
fpk, dpk = K["flamePeak"], K["densityPeak"]
fl = sharpen(s0[..., 0] ** 2 * fpk * L["FlameGain"], s1[..., 0] ** 2 * fpk * L["FlameGain"], L["SharpFlames"])
tk = sharpen(s0[..., 1], s1[..., 1], L.get("SharpTemp", 0.0))
u = np.clip(tk, 0, 1) ** L.get("RemapRamp", 1.0) * L.get("GradEnd", 1.0)
col = gradient(u)
col[..., 1] = np.maximum(col[..., 1], col[..., 1] + (0.6 * col[..., 0] - col[..., 1]) * L["Yellow"] * np.clip((u - L["YellowLo"]) / (L["YellowHi"] - L["YellowLo"]), 0, 1)[...])
ef = col * (fl ** L["ShapePow"])[..., None] * L["Emission"]
ef = ef / (1.0 + L["CoreKnee"] * ef.max(-1, keepdims=True))
d = sharpen(s0[..., 2] ** 2 * dpk, s1[..., 2] ** 2 * dpk, L["SharpSmoke"]) / (1.0 + L["SmokeClear"] * fl)
vox_cm = K["voxelCm"]
dt = vox_cm                                         # one voxel per step along Y (cm)
# dark shading (as the shader): the cool flame (u under CoolLo..CoolHi) absorbs the light behind it
cool_abs = 1.0 - np.clip((u - L.get("CoolLo", 0.05)) / max(1e-3, L.get("CoolHi", 0.35) - L.get("CoolLo", 0.05)), 0, 1)
cool_abs = cool_abs * cool_abs * (3 - 2 * cool_abs)
sigma = d * L["SmokeAbsorb"] + fl * L["FlameAbsorb"] + fl * L.get("CoolAbsorb", 0.0) * cool_abs
tr = np.exp(-sigma * dt)
flb = mip(raw, L["ScatterMip"])[..., 0] ** 2 * fpk * L["FlameGain"]
ls = L["SmokeAlbedo"] * (L["SmokeAmbient"] + np.array(L["ScatterColour"]) * (flb * L["ScatterGain"])[..., None])  # no shadow taps
T = np.ones((NZ, NX), np.float32); Lr = np.zeros((NZ, NX, 3), np.float32)
for y in range(NY):                                 # front to back along +Y
    Lr += T[..., None] * (ef[:, y] * dt + ls[:, y] * (1.0 - tr[:, y])[..., None])
    T *= tr[:, y]
Lr *= L["Intensity"]
peak = L.get("Peak", 0.0)
if peak > 0:                                        # the shader's hue-keeping soft limit on the pixel's radiance
    m = Lr.max(-1, keepdims=True)
    Lr = np.where(m > 1e-6, Lr * peak * (1.0 - np.exp(-m / peak)) / np.maximum(m, 1e-6), Lr)
m = Lr.max(-1)
print("radiance max-channel percentiles 50/90/99/max:", [round(float(np.percentile(m[m > 1e-4], q)), 3) for q in (50, 90, 99)] if (m > 1e-4).any() else None, round(float(m.max()), 3))
bg = np.array([0.02, 0.025, 0.04], np.float32)      # a night background behind
if kv.get("Bg") == "day":                           # a bright daylight wall with a checker: what shows through the flame
    zz, xx = np.mgrid[0:NZ, 0:NX]
    chk = ((zz // 8 + xx // 8) % 2).astype(np.float32)
    bg = (np.array([0.55, 0.6, 0.68], np.float32) * (0.55 + 0.45 * chk)[..., None])
img = Lr * exposure + bg * T[..., None]
img = img / (1.0 + img)                             # a plain Reinhard tone curve per channel
img = np.where(img <= 0.0031308, img * 12.92, 1.055 * np.power(np.clip(img, 0, 1), 1 / 2.4) - 0.055)
im = Image.fromarray((np.clip(img[::-1], 0, 1) * 255).astype(np.uint8))   # z up
im.resize((NX * 4, NZ * 4), Image.BILINEAR).save(out)
print("wrote", out)
