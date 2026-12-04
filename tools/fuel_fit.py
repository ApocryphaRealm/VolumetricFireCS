"""Offline version of the renderer's "anchor": "fuel" log fit, with a picture.

For each NIF: the fuel shapes (by name, as Detection.ini FuelNames) are read, split into pieces (connected triangles, joined
where vertices coincide), the pieces that are not logs dropped (effect cards, embers, coal, stones, ash: by name, texture
and shape), each log fitted as a cylinder (PCA axis, length, radius, fit error), the core found where logs cross, and the
flames placed the way VolumetricFire::FuelRow places them. The picture shows the mesh, the fitted cylinders with their
axis and raised-end marker, the core, and the flame boxes, from the side and from above.

    py -3 fuel_fit.py --out DIR [--names coal,log,...] [--core W,D,H] LABEL=path.nif ...
"""
import argparse, json, math, os, struct, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nifread import Nif, SHAPES, apply  # noqa: E402

import numpy as np  # noqa: E402

FUEL_NAMES = ["coal", "log", "burningwood", "woodfire", "ash"]
NOT_LOG_NAMES = ["flame", "fire", "smoke", "glow", "ember", "spark", "card", "coal", "ash", "stone", "rock"]
NOT_LOG_TEXTURES = ["ember", "coal", "ash", "stone", "rock", "effects", "fxfire", "glow", "smoke"]
WOOD_WORDS = ["log", "wood", "bark", "branch", "timber"]
MAX_COPIES = 6  # Detection.ini MaxTiles (the game caps at it too)


def any_of(s, words):
    return any(w in s for w in words)


def read_tris(nif, i):
    """vertex positions (shape space, half or full precision) and triangles of a BSTriShape"""
    t, o0, size = nif.blocks[i]
    if t not in SHAPES or t == "BSDynamicTriShape":
        return None, None
    _, _, _, o = nif.av(i)
    o += 16 + 4 + 4 + 4  # bound, skin, shader, alpha
    desc = struct.unpack_from("<Q", nif.d, o)[0]; o += 8
    ntri = struct.unpack_from("<H", nif.d, o)[0]; o += 2
    nvert = struct.unpack_from("<H", nif.d, o)[0]; o += 2
    dsize = nif.u32(o); o += 4
    if dsize == 0 or nvert == 0:
        return None, None
    stride = (desc & 0xF) * 4
    flags = desc >> 44
    full = True  # a Skyrim SE nif (BS stream 100) stores positions as floats whatever VF_FULLPREC says (half floats are FO4)
    if not (flags & 1):
        return None, None
    v = np.zeros((nvert, 3))
    for k in range(nvert):
        p = o + k * stride
        v[k] = struct.unpack_from("<3f", nif.d, p) if full else struct.unpack_from("<3e", nif.d, p)
    o += nvert * stride
    tris = np.array(struct.unpack_from("<%dH" % (3 * ntri), nif.d, o), dtype=np.int64).reshape(-1, 3)
    return v, tris


def lit_texture(nif, shader):
    """(is a lit mesh, diffuse texture) from the shape's shader block"""
    if shader < 0 or shader >= len(nif.blocks):
        return False, ""
    t, o, _ = nif.blocks[shader]
    if t != "BSLightingShaderProperty":
        return False, ""
    try:
        o += 4  # shader type (SSE: before the name)
        _, _, o = nif.net(o)
        o += 4 + 4 + 8 + 8  # flags 1, 2, uv offset, uv scale
        ts = nif.i32(o)
        if 0 <= ts < len(nif.blocks) and nif.blocks[ts][0] == "BSShaderTextureSet":
            _, p, _ = nif.blocks[ts]
            n = nif.u32(p)
            if n:
                tex, _ = nif.sized(p + 4)
                return True, tex.lower()
    except Exception:
        pass
    return True, ""


def pieces(v, tris):
    parent = list(range(len(v)))

    def find(a):
        while parent[a] != a:
            parent[a] = parent[parent[a]]
            a = parent[a]
        return a

    def join(a, b):
        parent[find(a)] = find(b)

    for a, b, c in tris:
        if max(a, b, c) < len(v):
            join(a, b); join(a, c)
    spots = {}
    for i, p in enumerate(v):
        key = tuple(np.floor(p * 20.0).astype(np.int64))
        if key in spots:
            join(i, spots[key])
        else:
            spots[key] = i
    groups = {}
    for i in range(len(v)):
        groups.setdefault(find(i), []).append(i)
    return list(groups.values())


def fit_piece(pts):
    mean = pts.mean(axis=0)
    d = pts - mean
    cov = d.T @ d
    val, vec = np.linalg.eigh(cov)
    order = np.argsort(val)[::-1]
    val, vec = val[order], vec[:, order]
    axis = vec[:, 0] / np.linalg.norm(vec[:, 0])
    along = d @ axis
    across = np.linalg.norm(d - np.outer(along, axis), axis=1)
    radius = across.mean()
    spread = across.std()
    lo, hi = along.min(), along.max()
    return dict(mean=mean, axis=axis, lo=lo, hi=hi, length=hi - lo, radius=radius,
                error=spread / max(radius, 1e-3), round=val[2] / max(val[1], 1e-9))


def closest(a0, a1, b0, b1):
    d1, d2, r = a1 - a0, b1 - b0, a0 - b0
    a, e, f = d1 @ d1, d2 @ d2, d2 @ r
    s = t = 0.0
    if a > 1e-6 and e > 1e-6:
        c, b = d1 @ r, d1 @ d2
        den = a * e - b * b
        s = min(max((b * f - c * e) / den, 0.0), 1.0) if den > 1e-6 else 0.0
        t = (b * s + f) / e
        if t < 0:
            t, s = 0.0, min(max(-c / a, 0.0), 1.0)
        elif t > 1:
            t, s = 1.0, min(max((b - c) / a, 0.0), 1.0)
    return a0 + d1 * s, b0 + d2 * t


def fit_model(path, names):
    nif = Nif(open(path, "rb").read())
    logs, dropped, mesh = [], [], []
    shapes = npieces = 0
    for i, t, name, parent, xf, flags in nif.walk():
        if t not in SHAPES:
            continue
        _, _, shader, _ = nif.shape(i)
        v, tris = read_tris(nif, i)
        if v is None:
            continue
        w = np.array([apply(xf, list(p)) for p in v])
        lname = name.lower()
        lit, tex = lit_texture(nif, shader)
        if lit:
            mesh.append((w, tris, any_of(lname, names)))
        if not any_of(lname, names):
            continue
        shapes += 1
        wood = any_of(lname, WOOD_WORDS)
        if not lit and not wood:
            dropped.append("%s (an effect card)" % name); continue
        if not wood and (any_of(lname, NOT_LOG_NAMES) or any_of(tex, NOT_LOG_TEXTURES)):
            dropped.append("%s (name / texture: not wood)" % name); continue
        for members in pieces(w, tris):
            npieces += 1
            if len(members) < 12:
                dropped.append("%s: %d vertices" % (name, len(members))); continue
            f = fit_piece(w[members])
            why = ""
            if f["radius"] < 1.0:
                why = "too thin"
            elif f["length"] < 3.0 * f["radius"]:
                why = "not long (%.0f, r %.1f)" % (f["length"], f["radius"])
            elif f["round"] < 0.2:
                why = "flat (%.2f)" % f["round"]
            elif f["error"] > 0.35:
                why = "not a cylinder (error %.2f)" % f["error"]
            if why:
                dropped.append("%s: %s" % (name, why)); continue
            low, high = f["mean"] + f["axis"] * f["lo"], f["mean"] + f["axis"] * f["hi"]
            if low[2] > high[2]:
                low, high = high, low
            logs.append(dict(low=low, high=high, radius=f["radius"], error=f["error"], shape=name))
    apex, crossed, best = None, False, -1e30
    for a in range(len(logs)):
        for b in range(a + 1, len(logs)):
            p, q = closest(logs[a]["low"], logs[a]["high"], logs[b]["low"], logs[b]["high"])
            if np.linalg.norm(p - q) > 1.5 * (logs[a]["radius"] + logs[b]["radius"]):
                continue
            m = (p + q) * 0.5
            if m[2] > best:
                best, apex, crossed = m[2], m, True
    if not crossed and logs:
        apex = np.mean([(l["low"] + l["high"]) * 0.5 for l in logs], axis=0)
        apex[2] = max(max(l["low"][2], l["high"][2]) + l["radius"] for l in logs)
    return dict(logs=logs, apex=apex, crossed=crossed, dropped=dropped, mesh=mesh, shapes=shapes, pieces=npieces)


def place(fit, core=None):
    """the flame boxes (bottom centre, size) as FuelRow places them"""
    logs, apex = fit["logs"], fit["apex"]
    if not logs:
        return []
    minz = min(l["low"][2] for l in logs)
    mean_r = sum(l["radius"] for l in logs) / len(logs)
    reach = max(max(np.linalg.norm((l["high"] - apex)[:2]), np.linalg.norm((l["low"] - apex)[:2])) for l in logs)
    if not core:
        w = min(max(reach, 8.0), 80.0)
        core = (w, w, 1.3 * w)
    out = [(np.array([apex[0], apex[1], min(minz + 0.5 * mean_r, apex[2])]), core)]
    cw = max(core[0], core[1])
    sides = []
    for l in logs:
        d = l["high"] - l["low"]
        length = np.linalg.norm(d)
        rise = min(max(d[2] / max(length, 1e-3), 0.0), 1.0)
        for i in range(2 if length > 1.6 * cw else 1):
            t = 0.7 if i == 0 else 0.35
            p = l["low"] + d * t
            if np.linalg.norm((p - apex)[:2]) < 0.35 * cw:
                continue
            h = min(core[2] * (0.45 + 0.25 * rise) * (1.0 if i == 0 else 0.7), 0.7 * core[2])
            w = min(max(2.4 * l["radius"], 4.0), 0.7 * cw)
            sides.append((p, (w, w, max(h, w))))
    sides.sort(key=lambda s: -s[1][2])
    return (out + sides)[:MAX_COPIES]


def cylinder(ax, low, high, r, colour):
    d = high - low
    n = d / np.linalg.norm(d)
    a = np.cross(n, [0, 0, 1.0])
    if np.linalg.norm(a) < 1e-3:
        a = np.cross(n, [1.0, 0, 0])
    a /= np.linalg.norm(a)
    b = np.cross(n, a)
    th = np.linspace(0, 2 * np.pi, 16)
    for t in np.linspace(0, 1, 5):
        c = low + d * t
        ring = np.array([c + r * (math.cos(x) * a + math.sin(x) * b) for x in th])
        ax.plot(ring[:, 0], ring[:, 1], ring[:, 2], color=colour, lw=0.6)
    for x in th[::4]:
        e = r * (math.cos(x) * a + math.sin(x) * b)
        ax.plot(*zip(low + e, high + e), color=colour, lw=0.6)


def box(ax, bottom, size, colour):
    w, dp, h = size
    x0, x1 = bottom[0] - w / 2, bottom[0] + w / 2
    y0, y1 = bottom[1] - dp / 2, bottom[1] + dp / 2
    z0, z1 = bottom[2], bottom[2] + h
    for (a, b) in [((x0, y0, z0), (x1, y0, z0)), ((x1, y0, z0), (x1, y1, z0)), ((x1, y1, z0), (x0, y1, z0)), ((x0, y1, z0), (x0, y0, z0)),
                   ((x0, y0, z1), (x1, y0, z1)), ((x1, y0, z1), (x1, y1, z1)), ((x1, y1, z1), (x0, y1, z1)), ((x0, y1, z1), (x0, y0, z1)),
                   ((x0, y0, z0), (x0, y0, z1)), ((x1, y0, z0), (x1, y0, z1)), ((x1, y1, z0), (x1, y1, z1)), ((x0, y1, z0), (x0, y1, z1))]:
        ax.plot(*zip(a, b), color=colour, lw=1.2)


def render(label, fit, boxes, out):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    fig = plt.figure(figsize=(16, 8), dpi=110)
    colours = ["#1f77b4", "#2ca02c", "#9467bd", "#8c564b", "#17becf", "#bcbd22", "#e377c2", "#7f7f7f"]
    pts = []
    for view, (elev, azim) in enumerate([(20, -60), (89, -90)]):
        ax = fig.add_subplot(1, 2, view + 1, projection="3d")
        for w, tris, fuel in fit["mesh"]:
            tris = tris[(tris < len(w)).all(axis=1)]
            if len(tris) > 6000:
                tris = tris[:: len(tris) // 6000 + 1]
            poly = Poly3DCollection(w[tris], facecolor=("#d9a066" if fuel else "#bbbbbb"), edgecolor="none", alpha=0.25 if fuel else 0.12)
            ax.add_collection3d(poly)
            pts.append(w)
        for k, l in enumerate(fit["logs"]):
            c = colours[k % len(colours)]
            cylinder(ax, l["low"], l["high"], l["radius"], c)
            ax.plot(*zip(l["low"], l["high"]), color="black", lw=2.0)
            ax.scatter(*l["high"], color="red", marker="^", s=70, depthshade=False)
        if fit["apex"] is not None:
            ax.scatter(*fit["apex"], color="gold", edgecolor="black", marker="*", s=300, depthshade=False)
        for k, (bottom, size) in enumerate(boxes):
            box(ax, bottom, size, "#ff4500" if k == 0 else "#ff9f1a")
        allp = np.vstack(pts + [np.array([b + np.array([0, 0, s[2]]) for b, s in boxes])] if boxes else pts)
        lo, hi = allp.min(axis=0), allp.max(axis=0)
        c, r = (lo + hi) / 2, (hi - lo).max() / 2
        ax.set_xlim(c[0] - r, c[0] + r); ax.set_ylim(c[1] - r, c[1] + r); ax.set_zlim(c[2] - r, c[2] + r)
        ax.view_init(elev=elev, azim=azim)
        ax.set_title("side" if view == 0 else "top")
    fig.suptitle("%s - %d log(s) fitted (%s); core %s; %d flame box(es)\nblack: log axis, red triangle: raised end, gold star: core, red box: tallest flame, orange: side flames; tan: fuel shapes, grey: other lit shapes"
                 % (label, len(fit["logs"]), "logs cross" if fit["crossed"] else "no crossing", "none" if fit["apex"] is None else "(%.0f, %.0f, %.0f)" % tuple(fit["apex"]), len(boxes)), fontsize=10)
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--names", default=",".join(FUEL_NAMES))
    ap.add_argument("--core", help="the row's tallest volume W,D,H (else sized from the logs)")
    ap.add_argument("--table", help="FireMeshes.json: each model's row's tallest volume is its core flame (as in game)")
    ap.add_argument("models", nargs="+", help="LABEL=path.nif")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    names = [n.strip().lower() for n in a.names.split(",") if n.strip()]
    core = tuple(float(x) for x in a.core.split(",")) if a.core else None
    table = json.load(open(a.table)).get("meshes", {}) if a.table else {}
    report = {}
    for m in a.models:
        label, path = m.split("=", 1)
        fit = fit_model(path, names)
        model_core = core
        key = os.path.normpath(path).lower()
        cut = key.rfind("meshes" + os.sep)
        key = key[cut + 7:] if cut >= 0 else key
        rows = table.get(key)
        if rows and not core:
            vols = (rows[0] if isinstance(rows, list) else rows).get("volumes", [])
            if vols:
                model_core = tuple(max(vols, key=lambda v: v["size"][2])["size"])
        boxes = place(fit, model_core)
        out = os.path.join(a.out, "fuel-fit-%s.png" % label.replace(" ", "-").lower())
        render(label, fit, boxes, out)
        report[label] = dict(
            image=out, shapes=fit["shapes"], pieces=fit["pieces"],
            logs=[dict(shape=l["shape"], length=round(float(np.linalg.norm(l["high"] - l["low"])), 1), radius=round(float(l["radius"]), 1),
                       tilt=round(math.degrees(math.asin(min(1.0, (l["high"][2] - l["low"][2]) / max(np.linalg.norm(l["high"] - l["low"]), 1e-3)))), 1),
                       error=round(float(l["error"]), 2), raised=[round(float(x), 1) for x in l["high"]]) for l in fit["logs"]],
            core=None if fit["apex"] is None else [round(float(x), 1) for x in fit["apex"]], crossed=fit["crossed"],
            flames=[dict(bottom=[round(float(x), 1) for x in b], size=[round(float(x), 1) for x in s]) for b, s in boxes],
            dropped=fit["dropped"][:20])
        print("%s: %d log(s), core %s, %d flame(s) -> %s" % (label, len(fit["logs"]), report[label]["core"], len(boxes), out))
    json.dump(report, open(os.path.join(a.out, "fuel-fit.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
