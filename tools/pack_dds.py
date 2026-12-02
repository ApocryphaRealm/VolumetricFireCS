"""pack_dds.py - write a baked fire kind (bake_volume.py's <kind>_raw.npy + <kind>_meta.json) as Volumetric Fire's runtime files:
  <data>/Shaders/VolumetricFire/<Kind>/frame_###.dds   one BC7 3D texture per frame, full mip chain (texconv)
  <data>/Shaders/VolumetricFire/<Kind>/<Kind>.json     the kind: frames, fps, box size in game units, look settings
usage: python -I pack_dds.py <work_folder> <kind> <data_folder> <texconv.exe> [fps]
"""
import sys, os, json, struct, subprocess, shutil, tempfile
import numpy as np

work, kind, data, texconv = sys.argv[1:5]
fps = float(sys.argv[5]) if len(sys.argv) > 5 else 60.0
raw = np.load(os.path.join(work, kind + "_raw.npy"))        # (frames, Z, Y, X, 4) uint8
meta = json.load(open(os.path.join(work, kind + "_meta.json")))
F, NZ, NY, NX, _ = raw.shape
Kind = kind[:1].upper() + kind[1:]
out = os.path.join(data, "Shaders", "VolumetricFire", Kind)
os.makedirs(out, exist_ok=True)

DXGI_R8G8B8A8_UNORM = 28
DDSD = 0x1 | 0x2 | 0x4 | 0x1000 | 0x800000                    # caps, height, width, pixelformat, depth
CAPS = 0x1000 | 0x8                                            # texture, complex
CAPS2_VOLUME = 0x200000


def write_rgba_volume(path, vol):
    """an uncompressed DX10 DDS volume (R8G8B8A8_UNORM, one mip) for texconv to compress"""
    d, h, w, _ = vol.shape
    hdr = struct.pack("<4s7I44s", b"DDS ", 124, DDSD, h, w, w * 4, d, 1, b"\0" * 44)
    pf = struct.pack("<2I4s5I", 32, 0x4, b"DX10", 0, 0, 0, 0, 0)
    caps = struct.pack("<5I", CAPS, CAPS2_VOLUME, 0, 0, 0)
    dx10 = struct.pack("<5I", DXGI_R8G8B8A8_UNORM, 4, 0, 1, 0)   # format, TEXTURE3D, misc, arraySize, misc2
    with open(path, "wb") as f:
        f.write(hdr + pf + caps + dx10)
        f.write(np.ascontiguousarray(vol).tobytes())


tmp = tempfile.mkdtemp(prefix="vf_pack_")
total = 0
try:
    for i in range(F):
        src = os.path.join(tmp, "frame_%03d.dds" % i)
        write_rgba_volume(src, raw[i])
        r = subprocess.run([texconv, "-nologo", "-y", "-f", "BC7_UNORM", "-m", "0", "-bc", "q", "-o", out, src],
                           capture_output=True, text=True)
        dst = os.path.join(out, "frame_%03d.dds" % i)
        if r.returncode != 0 or not os.path.exists(dst):
            sys.exit("texconv failed on frame %d: %s %s" % (i, r.stdout[-400:], r.stderr[-400:]))
        total += os.path.getsize(dst)
        os.remove(src)
        print("PACK", i, os.path.getsize(dst), flush=True)
finally:
    shutil.rmtree(tmp, ignore_errors=True)

size_units = [round(c * 0.7, 2) for c in meta["size_cm"]]
# EmberGen's Fire Color Gradient for the campfire preset as sampled from its UI (sRGB 0..255, t) - the look of our own renders
gradient = [[0.000, 71, 25, 0], [0.042, 247, 86, 0], [0.110, 232, 90, 25], [0.184, 203, 92, 35], [0.280, 219, 101, 34],
            [0.393, 237, 110, 31], [0.506, 254, 118, 28], [0.605, 222, 143, 60], [0.701, 254, 186, 92], [0.788, 232, 164, 88],
            [0.901, 198, 126, 81], [0.958, 138, 88, 56], [1.000, 49, 30, 19]]
kindjson = {
    "kind": Kind,
    "frames": F,
    "fps": fps,
    "resolution": [NX, NY, NZ],
    "sizeUnits": size_units,                                   # box size in game units (x, y, z) at scale 1 (1 unit = 1/0.7 cm)
    "originUnits": [0.0, 0.0, 0.0],                            # the box's bottom-centre offset from the fire's anchor (units, scale 1)
    "voxelCm": meta["size_cm"][2] / NZ,                        # the baked voxel's height in cm (the look's values are per cm)
    # anchor and scale come from the mesh's flame cards (effect-shader geometry using one of flameTextures): anchor = their
    # bound's centre - anchorDrop x its radius, scale = radius / refFlameRadius. Model patterns: lower case, any slash
    "refFlameRadius": 50.0,
    "anchorDrop": 0.8,
    "models": ["clutter/woodfires/campfire01burning", "clutter/woodfires/campfire01landburning", "clutter/giant/giantcampfire01burning",
               "effects/fxfirewithembers"],
    "flameTextures": ["fireatlas"],
    "flamePeak": meta["flame_peak"], "densityPeak": meta["density_peak"],
    "encoding": meta["encoding"],
    "look": {
        "FlameGain": 1.1, "Emission": 1.5, "ShapePow": 2.2, "Intensity": 1.0,
        "SharpFlames": 2.0, "SharpSmoke": 1.5, "SharpMip": 1,
        "SmokeAbsorb": 0.35, "SmokeAlbedo": 0.25, "SmokeAmbient": 0.3, "FlameAbsorb": 0.0,
        "ScatterGain": 6.0, "ScatterMip": 2.7, "ShadowDensity": 1.0, "ShadowSteps": 3, "ShadowVox": 5,
        "ScatterColour": [1.0, 0.42, 0.12],
        "Yellow": 0.6, "CoreKnee": 3.0, "YellowLo": 0.2, "YellowHi": 0.45, "SmokeClear": 2.0,
        "StepVox": 1.25, "Gradient": gradient,
    },
    "source": "our own EmberGen export campfire_logs_temp (prepared loop, %d frames), voxel %.3f cm" % (F, meta["voxel_cm"]),
}
json.dump(kindjson, open(os.path.join(out, Kind + ".json"), "w"), indent=1)
print("PACKDONE", F, "frames", round(total / 1048576.0, 1), "MB on disk ->", out)
