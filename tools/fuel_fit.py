"""Offline version of the renderer's "anchor": "fuel" log fit, with a picture.

For each NIF: the fuel shapes (by name, as Detection.ini FuelNames) are read, split into pieces (connected triangles, joined
where vertices coincide), the pieces that are not logs dropped (effect cards, embers, coal, stones, ash: by name, texture
and shape), each log fitted as a cylinder (PCA axis, length, radius, fit error), the core found where logs cross, and the
flames placed the way VolumetricFire::FuelRow places them (one body over the pile, licks inside it). The picture shows
the mesh, the fitted cylinders with their axis and raised-end marker, the core, the flame boxes, and the merged flame
envelope from above and from the side. --export-obj writes the log cylinders and the raw fuel shapes as OBJ (metres, Z up)
for an EmberGen mesh emitter, with a json to map the baked volume back onto the mesh.

    py -3 fuel_fit.py --out DIR [--table FireMeshes.json] [--kind Campfire.json] [--blend 0.3] [--export-obj] LABEL=path.nif ...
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
        if lit or any_of(lname, names):  # lit meshes, and every fuel shape (a burning log may be an effect shader)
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
    apex, crossed, best, crossings = None, False, -1e30, []
    for a in range(len(logs)):
        for b in range(a + 1, len(logs)):
            p, q = closest(logs[a]["low"], logs[a]["high"], logs[b]["low"], logs[b]["high"])
            if np.linalg.norm(p - q) > 1.5 * (logs[a]["radius"] + logs[b]["radius"]):
                continue
            m = (p + q) * 0.5
            crossings.append(m)
            if m[2] > best:
                best, crossed = m[2], True
    if crossed:  # the core: the middle of every crossing, at the highest crossing's height
        apex = np.mean(crossings, axis=0)
        apex[2] = best
    if not crossed and logs:
        apex = np.mean([(l["low"] + l["high"]) * 0.5 for l in logs], axis=0)
        apex[2] = max(max(l["low"][2], l["high"][2]) + l["radius"] for l in logs)
    return dict(logs=logs, apex=apex, crossed=crossed, dropped=dropped, mesh=mesh, shapes=shapes, pieces=npieces)


def place(fit, tallest=0.0, width_per_height=0.88, max_copies=MAX_COPIES):
    """the flame volumes (flames' bottom centre, (w, d, h)) as FuelRow places them: one body over the whole pile, centred
    on the core, and licks on the logs inside it"""
    logs, apex = fit["logs"], fit["apex"]
    if not logs:
        return []
    minz = min(l["low"][2] for l in logs)
    mean_r = sum(l["radius"] for l in logs) / len(logs)
    reach = max(max(np.linalg.norm((l["high"] - apex)[:2]), np.linalg.norm((l["low"] - apex)[:2])) for l in logs)
    body_h = 1.6 * reach / width_per_height
    body_h = min(max(body_h, tallest), 1.6 * tallest) if tallest > 0 else min(max(body_h, 16.0), 160.0)
    body_w = body_h * width_per_height
    bottom = min(minz + 0.5 * mean_r, apex[2])
    out = [(np.array([apex[0], apex[1], bottom]), (body_w, body_w, body_h))]
    licks = []
    for l in logs:
        d = l["high"] - l["low"]
        length = np.linalg.norm(d)
        rise = min(max(d[2] / max(length, 1e-3), 0.0), 1.0)
        h = min(0.55 * body_h * (0.85 + 0.3 * rise), 0.7 * body_h)
        w = h * width_per_height
        inside = max(0.0, 0.9 * (0.5 * body_w - 0.5 * w))
        best, best_d = None, -1.0
        for s in range(21):
            p = l["low"] + d * (s / 20.0)
            dist = np.linalg.norm((p - apex)[:2])
            if dist <= inside and dist > best_d:
                best, best_d = p, dist
        if best_d < 0.15 * body_w:
            continue
        if any(np.linalg.norm((o[0] - best)[:2]) < 0.5 * w for o in licks):
            continue
        licks.append((np.array([best[0], best[1], max(best[2], bottom)]), (w, w, h)))
    licks.sort(key=lambda s: -s[1][2])
    return (out + licks)[:max_copies]


def flame_field(copies, grid, blend):
    """a stand-in for each copy's flame density on a grid: a teardrop as wide as 60 % of the copy's box at its base,
    narrowing to its top; merged by the renderer's smooth union (blend > 0) or the plain maximum"""
    X, Y, Z = grid
    union = np.zeros_like(X)
    plain = np.zeros_like(X)
    first = np.ones_like(X, dtype=bool)
    for bottom, (w, _, h) in copies:
        f = (Z - bottom[2]) / h
        r = 0.3 * w * np.clip(1.0 - f, 0.0, 1.0) ** 0.7 + 1e-3
        dist = np.hypot(X - bottom[0], Y - bottom[1])
        dens = np.clip(1.0 - dist / r, 0.0, 1.0) * ((f >= 0) & (f <= 1)) * np.clip(4.0 * f + 0.4, 0.0, 1.0)
        plain = np.maximum(plain, dens)
        if blend > 0:
            on = dens > 0.004
            hh = np.clip(0.5 + 0.5 * (dens - union) / blend, 0.0, 1.0)
            smooth = union + (dens - union) * hh + blend * hh * (1.0 - hh)
            union = np.where(on, np.where(first, dens, smooth), union)
            first = first & ~on
        else:
            union = plain
    return np.clip(union, 0.0, None), plain


def cylinder_mesh(low, high, r, sides=16):
    """a closed cylinder (caps included) as vertices and triangles"""
    d = high - low
    n = d / np.linalg.norm(d)
    a = np.cross(n, [0, 0, 1.0])
    if np.linalg.norm(a) < 1e-3:
        a = np.cross(n, [1.0, 0, 0])
    a /= np.linalg.norm(a)
    b = np.cross(n, a)
    ring = [r * (math.cos(2 * math.pi * k / sides) * a + math.sin(2 * math.pi * k / sides) * b) for k in range(sides)]
    verts = [low + e for e in ring] + [high + e for e in ring] + [low, high]
    tris = []
    for k in range(sides):
        k2 = (k + 1) % sides
        tris += [(k, k2, sides + k2), (k, sides + k2, sides + k), (2 * sides, k2, k), (2 * sides + 1, sides + k, sides + k2)]
    return np.array(verts), tris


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


def box(ax, bottom, size, colour, lw=1.2):
    w, dp, h = size
    x0, x1 = bottom[0] - w / 2, bottom[0] + w / 2
    y0, y1 = bottom[1] - dp / 2, bottom[1] + dp / 2
    z0, z1 = bottom[2], bottom[2] + h
    for (a, b) in [((x0, y0, z0), (x1, y0, z0)), ((x1, y0, z0), (x1, y1, z0)), ((x1, y1, z0), (x0, y1, z0)), ((x0, y1, z0), (x0, y0, z0)),
                   ((x0, y0, z1), (x1, y0, z1)), ((x1, y0, z1), (x1, y1, z1)), ((x1, y1, z1), (x0, y1, z1)), ((x0, y1, z1), (x0, y0, z1)),
                   ((x0, y0, z0), (x0, y0, z1)), ((x1, y0, z0), (x1, y0, z1)), ((x1, y1, z0), (x1, y1, z1)), ((x0, y1, z0), (x0, y1, z1))]:
        ax.plot(*zip(a, b), color=colour, lw=lw)


def render(label, fit, copies, out, blend):
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt
    from mpl_toolkits.mplot3d.art3d import Poly3DCollection
    colours = ["#1f77b4", "#2ca02c", "#9467bd", "#8c564b", "#17becf", "#bcbd22", "#e377c2", "#7f7f7f"]
    fig = plt.figure(figsize=(18, 12), dpi=100)
    pts = [w for w, _, _ in fit["mesh"]]
    allp = np.vstack(pts + ([np.array([b + np.array([0, 0, s[2]]) for b, s in copies])] if copies else []))
    lo, hi = allp.min(axis=0), allp.max(axis=0)
    c, r = (lo + hi) / 2, (hi - lo).max() / 2
    # 3D: mesh, cylinders, core, boxes
    ax = fig.add_subplot(2, 2, 1, projection="3d")
    for w, tris, fuel in fit["mesh"]:
        tris = tris[(tris < len(w)).all(axis=1)]
        if len(tris) > 6000:
            tris = tris[:: len(tris) // 6000 + 1]
        ax.add_collection3d(Poly3DCollection(w[tris], facecolor=("#d9a066" if fuel else "#bbbbbb"), edgecolor="none", alpha=0.25 if fuel else 0.12))
    for k, l in enumerate(fit["logs"]):
        cylinder(ax, l["low"], l["high"], l["radius"], colours[k % len(colours)])
        ax.plot(*zip(l["low"], l["high"]), color="black", lw=2.0)
        ax.scatter(*l["high"], color="red", marker="^", s=70, depthshade=False)
    if fit["apex"] is not None:
        ax.scatter(*fit["apex"], color="gold", edgecolor="black", marker="*", s=300, depthshade=False)
    for k, (bottom, size) in enumerate(copies):
        box(ax, bottom, size, "#ff4500" if k == 0 else "#ff9f1a")
    ax.set_xlim(c[0] - r, c[0] + r); ax.set_ylim(c[1] - r, c[1] + r); ax.set_zlim(c[2] - r, c[2] + r)
    ax.view_init(elev=20, azim=-60)
    ax.set_title("logs, core, the body (red) and licks (orange)")
    # the merged envelope: top (max over z) and side (max over y), smooth union filled, plain max dashed
    if copies:
        n = 90
        xs = np.linspace(c[0] - r, c[0] + r, n); ys = np.linspace(c[1] - r, c[1] + r, n); zs = np.linspace(c[2] - r, c[2] + r, n)
        grid = np.meshgrid(xs, ys, zs, indexing="ij")
        union, plain = flame_field(copies, grid, blend)
        for idx, (title, proj, plane, ex) in enumerate([("top (x, y): merged flame envelope", 2, (xs, ys), (0, 1)), ("side (x, z): merged flame envelope", 1, (xs, zs), (0, 2))]):
            ax2 = fig.add_subplot(2, 2, 3 + idx)
            U, P = union.max(axis=proj), plain.max(axis=proj)
            A, B = np.meshgrid(plane[0], plane[1], indexing="ij")
            ax2.contourf(A, B, U, levels=[0.15, 0.35, 0.6, 0.85, 2.0], colors=["#ffd9a0", "#ffb04d", "#ff7a1a", "#e04000"], alpha=0.85)
            ax2.contour(A, B, U, levels=[0.15], colors="#b03000", linewidths=2.0)
            ax2.contour(A, B, P, levels=[0.15], colors="black", linewidths=0.8, linestyles="dashed")
            for k, l in enumerate(fit["logs"]):
                ax2.plot([l["low"][ex[0]], l["high"][ex[0]]], [l["low"][ex[1]], l["high"][ex[1]]], color="#5a3a1a", lw=max(1.0, l["radius"] * 0.6), solid_capstyle="round", alpha=0.8)
                ax2.scatter(l["high"][ex[0]], l["high"][ex[1]], color="red", marker="^", s=40, zorder=5)
            if fit["apex"] is not None:
                ax2.scatter(fit["apex"][ex[0]], fit["apex"][ex[1]], color="gold", edgecolor="black", marker="*", s=220, zorder=6)
            ax2.set_aspect("equal"); ax2.set_xlim(plane[0][0], plane[0][-1]); ax2.set_ylim(plane[1][0], plane[1][-1])
            ax2.set_title(title + " (filled: smooth union, blend %.2f; dashed: plain max)" % blend, fontsize=9)
    # 3D from above
    ax3 = fig.add_subplot(2, 2, 2, projection="3d")
    for k, l in enumerate(fit["logs"]):
        cylinder(ax3, l["low"], l["high"], l["radius"], colours[k % len(colours)])
        ax3.scatter(*l["high"], color="red", marker="^", s=60, depthshade=False)
    for k, (bottom, size) in enumerate(copies):
        box(ax3, bottom, size, "#ff4500" if k == 0 else "#ff9f1a")
    ax3.set_xlim(c[0] - r, c[0] + r); ax3.set_ylim(c[1] - r, c[1] + r); ax3.set_zlim(c[2] - r, c[2] + r)
    ax3.view_init(elev=89, azim=-90)
    ax3.set_title("from above: every lick inside the body")
    fig.suptitle("%s - %d log(s) fitted (%s); core %s; one body + %d lick(s), one march, shared loop point"
                 % (label, len(fit["logs"]), "logs cross" if fit["crossed"] else "no crossing",
                    "none" if fit["apex"] is None else "(%.0f, %.0f, %.0f)" % tuple(fit["apex"]), max(len(copies) - 1, 0)), fontsize=11)
    fig.savefig(out, bbox_inches="tight")
    plt.close(fig)


UNITS_PER_METRE = 70.0  # Skyrim: 1 unit = 1/70 m (1.428 cm)


def write_obj(path, parts, comment):
    """parts: [(name, vertices (game units), triangles)] -> an OBJ in metres, Z up, around the mesh's origin"""
    with open(path, "w", encoding="utf-8", newline="\n") as f:
        f.write("# %s\n# metres, Z up, origin = the mesh's own origin (Skyrim units / %.0f)\n" % (comment, UNITS_PER_METRE))
        base = 1
        for name, v, tris in parts:
            f.write("o %s\n" % name)
            for p in v:
                f.write("v %.5f %.5f %.5f\n" % tuple(np.asarray(p) / UNITS_PER_METRE))
            for t in tris:
                f.write("f %d %d %d\n" % (t[0] + base, t[1] + base, t[2] + base))
            base += len(v)


def export_obj(label, fit, copies, out_dir):
    os.makedirs(out_dir, exist_ok=True)
    name = label.replace(" ", "-").lower()
    logs = []
    for k, l in enumerate(fit["logs"]):
        v, t = cylinder_mesh(l["low"], l["high"], l["radius"])
        logs.append(("log%02d" % k, v, t))
    write_obj(os.path.join(out_dir, "%s_logs.obj" % name), logs, "%s: the fitted log cylinders only (the emitter)" % label)
    fuel = [("fuel%02d" % k, w, tris[(tris < len(w)).all(axis=1)]) for k, (w, tris, is_fuel) in enumerate(fit["mesh"]) if is_fuel]
    write_obj(os.path.join(out_dir, "%s_fuel.obj" % name), fuel, "%s: the raw fuel shapes as in the mesh" % label)
    allv = np.vstack([v for _, v, _ in logs]) if logs else np.zeros((1, 3))
    lo, hi = allv.min(axis=0), allv.max(axis=0)
    meta = {
        "mesh": label,
        "units_per_metre": UNITS_PER_METRE,
        "metres_per_unit": 1.0 / UNITS_PER_METRE,
        "up_axis": "Z",
        "origin": "the NIF's own origin (the reference's position in game); nothing is recentred",
        "logs_bounds_m": {"min": [round(float(x) / UNITS_PER_METRE, 4) for x in lo], "max": [round(float(x) / UNITS_PER_METRE, 4) for x in hi]},
        "core_m": None if fit["apex"] is None else [round(float(x) / UNITS_PER_METRE, 4) for x in fit["apex"]],
        "renderer_body": None if not copies else {"bottom_centre_units": [round(float(x), 2) for x in copies[0][0]], "size_units": [round(float(x), 2) for x in copies[0][1]]},
        "map_back": ("An EmberGen volume baked around these logs maps back onto the mesh as: offset (units) = the volume's "
                     "bottom centre in metres x units_per_metre (the OBJ's own frame = the mesh's), size (units) = the "
                     "domain size in metres x units_per_metre. Write that as the mesh's FireMeshes.json volume (offset = "
                     "the flames' bottom centre, size [w, d, h] = the flame band) with anchor 'table'. EmberGen is Y-up: "
                     "import with Z-up conversion (or rotate -90 deg about X) and convert back on export."),
    }
    with open(os.path.join(out_dir, "%s.json" % name), "w", encoding="utf-8", newline="\n") as f:
        json.dump(meta, f, indent=1)
    return os.path.join(out_dir, "%s_logs.obj" % name)


def kind_width_per_height(path):
    """a baked kind's box width per flame-band height (the renderer keeps a baked kind's proportions)"""
    if not path:
        return 0.88
    k = json.load(open(path, encoding="utf-8-sig"))
    band = max((k.get("flameTop", 0.56) - k.get("flameBase", 0.0)) * k["sizeUnits"][2], 1.0)
    return k["sizeUnits"][0] / band


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--out", required=True)
    ap.add_argument("--names", default=",".join(FUEL_NAMES))
    ap.add_argument("--tallest", type=float, help="the row's tallest volume height (else from --table, else sized from the logs)")
    ap.add_argument("--table", help="FireMeshes.json: each model's row's tallest volume (as in game)")
    ap.add_argument("--kind", help="the row's baked kind json (its proportions); default width/height 0.88")
    ap.add_argument("--blend", type=float, default=0.3, help="the smooth union's width (the row's \"blend\")")
    ap.add_argument("--export-obj", action="store_true", help="also write <out>/embergen/<name>_logs.obj, _fuel.obj and .json")
    ap.add_argument("models", nargs="+", help="LABEL=path.nif")
    a = ap.parse_args()
    os.makedirs(a.out, exist_ok=True)
    names = [n.strip().lower() for n in a.names.split(",") if n.strip()]
    wph = kind_width_per_height(a.kind)
    table = json.load(open(a.table)).get("meshes", {}) if a.table else {}
    report = {}
    for m in a.models:
        label, path = m.split("=", 1)
        fit = fit_model(path, names)
        tallest = a.tallest or 0.0
        key = os.path.normpath(path).lower()
        cut = key.rfind("meshes" + os.sep)
        key = key[cut + 7:] if cut >= 0 else key
        rows = table.get(key)
        if rows and not a.tallest:
            vols = (rows[0] if isinstance(rows, list) else rows).get("volumes", [])
            if vols:
                tallest = max(v["size"][2] for v in vols)
        copies = place(fit, tallest, wph)
        out = os.path.join(a.out, "fuel-fit-%s.png" % label.replace(" ", "-").lower())
        render(label, fit, copies, out, a.blend)
        obj = export_obj(label, fit, copies, os.path.join(a.out, "embergen")) if a.export_obj else None
        report[label] = dict(
            image=out, obj=obj, shapes=fit["shapes"], pieces=fit["pieces"],
            logs=[dict(shape=l["shape"], length=round(float(np.linalg.norm(l["high"] - l["low"])), 1), radius=round(float(l["radius"]), 1),
                       tilt=round(math.degrees(math.asin(min(1.0, (l["high"][2] - l["low"][2]) / max(np.linalg.norm(l["high"] - l["low"]), 1e-3)))), 1),
                       error=round(float(l["error"]), 2), raised=[round(float(x), 1) for x in l["high"]]) for l in fit["logs"]],
            core=None if fit["apex"] is None else [round(float(x), 1) for x in fit["apex"]], crossed=fit["crossed"],
            flames=[dict(bottom=[round(float(x), 1) for x in b], size=[round(float(x), 1) for x in s]) for b, s in copies],
            dropped=fit["dropped"][:20])
        print("%s: %d log(s), core %s, body %s + %d lick(s) -> %s%s" % (label, len(fit["logs"]), report[label]["core"],
              report[label]["flames"][0]["size"] if copies else None, max(len(copies) - 1, 0), out, (", " + obj) if obj else ""))
    json.dump(report, open(os.path.join(a.out, "fuel-fit.json"), "w"), indent=1)


if __name__ == "__main__":
    main()
