"""check_frame.py - decode one packed BC7 frame back to RGBA (texconv) and compare it with the bake's raw values.
usage: python -I check_frame.py <work_folder> <kind> <data_folder> <texconv.exe> <frame> <out.png>"""
import sys, os, subprocess, tempfile, shutil
import numpy as np

work, kind, data, texconv, fi, png = sys.argv[1], sys.argv[2], sys.argv[3], sys.argv[4], int(sys.argv[5]), sys.argv[6]
raw = np.load(os.path.join(work, kind + "_raw.npy"), mmap_mode="r")[fi]          # (Z, Y, X, 4)
Kind = kind[:1].upper() + kind[1:]
src = os.path.join(data, "Shaders", "VolumetricFire", Kind, "frame_%03d.dds" % fi)
tmp = tempfile.mkdtemp(prefix="vf_chk_")
try:
    subprocess.run([texconv, "-nologo", "-y", "-f", "R8G8B8A8_UNORM", "-m", "1", "-o", tmp, src], check=True, capture_output=True)
    b = open(os.path.join(tmp, os.path.basename(src)), "rb").read()
    off = 148 if b[84:88] == b"DX10" else 128
    dec = np.frombuffer(b[off:off + raw.size], np.uint8).reshape(raw.shape)
finally:
    shutil.rmtree(tmp, ignore_errors=True)
err = np.abs(dec[..., :3].astype(int) - raw[..., :3].astype(int))
print("mean abs error per channel (0..255):", err.reshape(-1, 3).mean(0), "max:", err.reshape(-1, 3).max(0))
print("non-empty voxels:", int((raw[..., 0] > 2).sum()), "flames,", int((raw[..., 2] > 2).sum()), "smoke")
# a side view: max over Y of each channel, z up
from PIL import Image
side = lambda a: np.flipud(a.max(axis=1))
img = np.concatenate([np.stack([side(raw[..., c])] * 3, -1) for c in range(3)] + [np.stack([side(dec[..., c])] * 3, -1) for c in range(3)], 1)
Image.fromarray(img.astype(np.uint8)).resize((img.shape[1] * 3, img.shape[0] * 3), Image.NEAREST).save(png)
print("wrote", png)
