"""pair.py <before.jpg> <after.jpg> <out.jpg> [title] - a labelled BEFORE | AFTER side-by-side (the owner's standard)."""
import sys
from PIL import Image, ImageDraw
a, b = Image.open(sys.argv[1]).convert("RGB"), Image.open(sys.argv[2]).convert("RGB")
title = sys.argv[4] if len(sys.argv) > 4 else ""
b = b.resize(a.size)
o = Image.new("RGB", (a.width * 2 + 8, a.height + 34), "black")
o.paste(a, (0, 34)); o.paste(b, (a.width + 8, 34))
d = ImageDraw.Draw(o)
d.text((10, 10), "BEFORE (Embers XD flame cards)  " + title, fill="white")
d.text((a.width + 18, 10), "AFTER (Volumetric Fire)  " + title, fill="white")
o.save(sys.argv[3], quality=92)
print("wrote", sys.argv[3])
