"""gen_fire_meshes.py - write FireMeshes.json, Volumetric Fire's translation table: for every fire mesh, the volume(s) that
replace its flame cards, in the mesh's own space. The game places them through each reference's own transform, once, when
its 3D loads - nothing is measured at run time, so nothing can jump.

usage: python -I gen_fire_meshes.py --kind <Campfire.json> --out <FireMeshes.json> [--tune <tune.json>]
                                    --source "<label>=<folder holding meshes\\...>" [--source ...]

  --source      a mesh tree to read, e.g. vanilla=<extracted BSA folder>, "Embers XD 3.3.0=<mod folder>". Each mesh path
                gets one variant per distinct mesh found under that path; a variant is pinned to its mesh by a hash of its
                geometry names (the same hash the feature computes from the loaded 3D), so vanilla and Embers XD rows of one
                path never get mixed up. A path only one source has keeps an unpinned row too (any mesh at that path).
  --kind        the round fire kind's json (its size, flame band and flame width set the drawn size)
  --tune        hand corrections, applied last: {"meshes": {path: {"scale": f, "offset": [dx,dy,dz], "suppress": bool,
                "volumes": [...]}}, "references": {"plugin|localid": row}}

How a row is made (the same rules the feature's detection uses, Detection.ini defaults):
  flame cards  effect-shader shapes whose source / palette texture names a flame texture, or palette-mapped scrolling cards
               named flame / fire; not glow / smoke / ember / coal / heat-haze cards
  extent       a card mesh's vertices; a particle flame's emitter (its footprint) and rise (speed x life + a particle, at
               least 1.25 x the emitter's width);
               cards much larger than the rest (a coal base) are left out
  bed          the mesh's own burning wood / coals / ash shapes (not the stones): the fire covers 70 % of them (at least
               the cards' footprint)
  volumes      copies of the kind TILED across the bed, never one stretched: the middle copy's flames as tall as the
               original flames (75 % of a card's height, a particle's rise), capped at the bed's narrower side and at
               130 units; the outer copies a little lower (90 % at the edge of a grid, 92 % at the ends of a row); the kind at its
               own proportions, copies about 1.5 flame widths apart - a long bed (a hearth) one row along its length, a
               wide one a grid (checkerboard from 3 x 3); each its own turn and point of the loop
  fallback     a path with variants also gets an unpinned row (the vanilla one where there is one): a variant no source
               here has (a patched mesh) still uses the path's placement rather than being measured
  torches      torch-sized fires get a "measure" row (no volumes): the feature measures them from their card, once, as
               before, and draws the row's fire ("defaultfire": the Default Fire's torch-sized copy)
  fire         every row says which fire draws it, one word to switch: "translated" (large fires) or "defaultfire"
"""
import argparse, copy, json, math, os, sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from nifread import Nif, SHAPES, PARTICLES, apply, emitters, IDENTITY  # noqa: E402
import translate_look  # noqa: E402

FLAME_TEXTURES = ["fireatlas", "gradflame"]
IGNORE_TEXTURES = ["vaportile", "smoke", "glow"]
IGNORE_NAMES = ["glow", "coal", "ember", "smoke"]
FLAME_NAMES = ["flame", "fire"]
SMALL = ["fireatlas06t", "torch", "candle", "lantern", "sconce"]
IGNORE_PATHS = ["magic\\", "actors\\", "weapons\\", "impacteffects\\", "trailerfx\\", "effects\\ambient\\"]  # + effects that are not placed fires
MIN_FLAME_HEIGHT = 40.0
TILE_RATIO = 1.8
MAX_TILES = 12
WIDTH_CAP = 1.5
CARD_VISIBLE = 0.75
GEOMETRY = SHAPES + PARTICLES + ("NiTriShape", "NiTriStrips", "BSSegmentedTriShape")
BED_NAMES = ["coal", "burningwood", "wood", "log", "ash"]
BED_NOT = ["flame", "smoke", "glow", "warp", "heat", "land"]
BED_FILL = 0.7       # the flames cover this share of the bed
SPACING = 1.5        # copies this many flame widths apart
MAX_GRID = 9         # copies on a wide bed (a line keeps MAX_TILES)
HEIGHT_CAP = 1.0     # a copy's flames no taller than this x the bed's narrower side
MAX_HEIGHT = 130.0   # ... and never taller than this (game units, in the mesh's space): a giant's campfire stays below the trees
EDGE_HEIGHT = 0.9    # the outermost copies' height against the middle one (a gentle peak in the middle)
ROW_EDGE_HEIGHT = 0.92  # ... at the ends of a row (a hearth)
SMALL_KIND = "DefaultFireTorch"  # the Default Fire's torch-sized copy (its frames one mip down): torch-sized fires


def lower(s):
    return s.lower().replace("/", "\\")


def any_of(s, pats):
    return any(p and p in s for p in pats)


def signature(names):
    h = 2166136261
    for ch in "|".join(sorted(lower(n) for n in names)).encode("latin1"):
        h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
    return h


def h32(*parts):
    h = 2166136261
    for ch in "|".join(str(p) for p in parts).encode("utf-8"):
        h = ((h ^ ch) * 16777619) & 0xFFFFFFFF
    return h


def read_mesh(path, model):
    nif = Nif(open(path, "rb").read())
    objs = nif.walk()
    xf_of = {i: xf for i, t, name, par, xf, fl in objs}
    names, cards, small, bed = [], [], False, []
    looks = []  # (preference, look): the translated mode's flame, a flame-atlas card first
    emit = emitters(nif)
    for i, t, name, par, xf, fl in objs:
        if t not in GEOMETRY:
            continue
        names.append(name)
        if t not in SHAPES + PARTICLES:
            continue
        centre, radius, sh, verts = nif.shape(i)
        own = lower(name)
        if verts and any_of(own, BED_NAMES) and not any_of(own, BED_NOT) and ("rock" not in own or "burningwood" in own):
            w = [apply(xf, v) for v in verts]
            bed.append(([min(p[k] for p in w) for k in range(3)], [max(p[k] for p in w) for k in range(3)]))
        fx = nif.effect(sh)
        if not fx:
            continue
        src, grey, f1, ctrl = lower(fx[0]), lower(fx[1]), fx[2], fx[3]
        own = lower(name)
        if any_of(src, IGNORE_TEXTURES) or any_of(own, IGNORE_NAMES):
            # not a flame card for the placement, but a heat-haze card drawn through the flame palette is part of the
            # fire's look (the glow it stands in): the translated volume's second layer
            if verts and "vaportile" in src and any_of(grey, FLAME_TEXTURES) and not any_of(own, ["smoke", "glow", "warp"]):
                try:
                    lk = translate_look.card_look(nif, i, sh, xf)
                    if lk:
                        looks.append((3, lk))
                except Exception:
                    pass
            continue
        flame = any_of(src, FLAME_TEXTURES) or any_of(grey, FLAME_TEXTURES)
        if not flame and ctrl and (f1 & 0x30) == 0x30:
            flame = any_of(own + "|" + lower(par), FLAME_NAMES)
        if not flame:
            continue
        if any_of(src + "|" + grey, SMALL):
            small = True
        if verts:
            w = [apply(xf, v) for v in verts]
            lo = [min(p[k] for p in w) for k in range(3)]
            hi = [max(p[k] for p in w) for k in range(3)]
            hi[2] = lo[2] + CARD_VISIBLE * (hi[2] - lo[2])
            cards.append((name, lo, hi, "card"))
            try:
                lk = translate_look.card_look(nif, i, sh, xf)
                if lk:
                    looks.append((0 if "atlas" in lk["tex"] else 1, lk))
            except Exception:
                pass
        elif i in emit:
            if emit[i]:
                looks.append((0 if "atlas" in src else 1, translate_look.particle_look(nif, sh, emit[i][0][4])))
            for obj, et, dims, speed, life, prad in emit[i]:
                at = apply(xf_of.get(obj, xf), [0.0, 0.0, 0.0])
                half = 0.5 * max(dims[0], dims[1]) + 0.25 * prad
                rise = max(speed * life + prad, 1.25 * max(dims[0], dims[1]), 4.0)  # a short-lived flame puff still licks above its emitter
                cards.append((name, [at[0] - half, at[1] - half, at[2]], [at[0] + half, at[1] + half, at[2] + rise], "particles"))
        elif radius > 0.5:
            c = apply(xf, centre)
            r = radius * xf[2]
            cards.append((name, [c[0] - r, c[1] - r, c[2] - r], [c[0] + r, c[1] + r, c[2] - r + 2 * CARD_VISIBLE * r], "sphere"))
    # a flame-named heat-haze card drawn through the flame palette is the flame when there is no other (vanilla
    # fxfirewithembers01_lite: the Dragonsreach throne braziers) - the feature's rule too
    if not cards:
        for i, t, name, par, xf, fl in objs:
            if t not in SHAPES:
                continue
            centre, radius, sh, verts = nif.shape(i)
            fx = nif.effect(sh)
            own = lower(name)
            if fx and verts and "flame" in own and not any_of(own, IGNORE_NAMES + ["warp"]) and any_of(lower(fx[1]), FLAME_TEXTURES):
                w = [apply(xf, v) for v in verts]
                lo = [min(p[k] for p in w) for k in range(3)]
                hi = [max(p[k] for p in w) for k in range(3)]
                hi[2] = lo[2] + CARD_VISIBLE * (hi[2] - lo[2])
                cards.append((name, lo, hi, "haze card"))
                try:
                    lk = translate_look.card_look(nif, i, sh, xf)
                    if lk:
                        looks.append((2, lk))
                except Exception:
                    pass
    look = None
    if looks:
        # the translated flame: the mesh's main flame card, and its second card of another texture (the haze / base
        # glow under it) as the volume's second layer - an original fire is usually two kinds of card
        look = dict(min(looks, key=lambda x: x[0])[1])
        other = [lk for p, lk in sorted(looks, key=lambda x: x[0]) if lk["tex"] != look["tex"]]
        if other:
            look["second"] = other[0]
    return signature(names), cards, small or any_of(model, SMALL), bed, look


def make_row(model, cards, kind, bed=()):
    sizes = sorted(max(hi[0] - lo[0], hi[1] - lo[1], hi[2] - lo[2]) for _, lo, hi, _ in cards)
    limit = 2.5 * sizes[len(sizes) // 2]
    kept = [c for c in cards if max(c[2][0] - c[1][0], c[2][1] - c[1][1], c[2][2] - c[1][2]) <= limit] or cards
    lo = [min(c[1][k] for c in kept) for k in range(3)]
    hi = [max(c[2][k] for c in kept) for k in range(3)]
    height = max(hi[2] - lo[2], 1.0)
    # the footprint: 70 % of the bed (its own wood / coals), at least the cards'; centred on the bed
    cx, cy = 0.5 * (lo[0] + hi[0]), 0.5 * (lo[1] + hi[1])
    fx, fy = max(hi[0] - lo[0], 1.0), max(hi[1] - lo[1], 1.0)
    bed_note = ""
    if bed:
        blo = [min(b[0][k] for b in bed) for k in range(2)]
        bhi = [max(b[1][k] for b in bed) for k in range(2)]
        bx, by = BED_FILL * (bhi[0] - blo[0]), BED_FILL * (bhi[1] - blo[1])
        if bx * by > fx * fy:
            cx, cy = 0.5 * (blo[0] + bhi[0]), 0.5 * (blo[1] + bhi[1])
        fx, fy = max(fx, bx), max(fy, by)
        bed_note = "; bed %.0f x %.0f" % (bhi[0] - blo[0], bhi[1] - blo[1])
    band = (kind["flameTop"] - kind["flameBase"]) * kind["sizeUnits"][2]
    flame_w = 2.0 * kind["refFlameRadius"]
    h = min(height, HEIGHT_CAP * min(fx, fy)) if bed else height
    h = min(h, MAX_HEIGHT)
    s = h / band
    w = flame_w * s                     # a copy's flame width
    nx = max(1, round(fx / (SPACING * w)))
    ny = max(1, round(fy / (SPACING * w)))
    line = max(fx, fy) > TILE_RATIO * min(fx, fy)
    if line:                            # a hearth: one row along its length
        if fx >= fy:
            nx, ny = min(nx, MAX_TILES), 1
        else:
            nx, ny = 1, min(ny, MAX_TILES)
    cells = [(i, j) for i in range(nx) for j in range(ny)]
    if nx >= 3 and ny >= 3:
        cells = [(i, j) for i, j in cells if (i + j) % 2 == 0]
    while len(cells) > (MAX_TILES if line else MAX_GRID):
        nx, ny = max(1, nx - (nx >= ny)), max(1, ny - (ny > nx))
        cells = [(i, j) for i in range(nx) for j in range(ny)]
        if nx >= 3 and ny >= 3:
            cells = [(i, j) for i, j in cells if (i + j) % 2 == 0]
    vols = []
    pos = []
    for t, (i, j) in enumerate(cells):
        hh = h32(model, t)
        px = cx + ((i + 0.5) / nx - 0.5) * fx
        py = cy + ((j + 0.5) / ny - 0.5) * fy
        if len(cells) > 1:              # a little off the grid
            px += ((hh % 101) / 100.0 - 0.5) * 0.2 * fx / nx
            py += (((hh >> 7) % 101) / 100.0 - 0.5) * 0.2 * fy / ny
        pos.append((px, py))
    rmax = max(math.hypot(px - cx, py - cy) for px, py in pos) or 1.0
    for t, (i, j) in enumerate(cells):
        hh = h32(model, t)
        px, py = pos[t]
        r = math.hypot(px - cx, py - cy) / rmax
        # a gentle lift in the middle: the outer copies keep nearly the full height (a bed of flames, not a few tongues)
        edge = EDGE_HEIGHT if not line else ROW_EDGE_HEIGHT
        st = s * (1.0 - (1.0 - edge) * r * r) * (0.97 + 0.03 * ((hh >> 3) % 1000) / 1000.0) if len(cells) > 1 else s
        v = {"offset": [round(px, 1), round(py, 1), round(lo[2], 1)],
             "size": [round(st * flame_w, 1), round(st * flame_w, 1), round(st * band, 1)],
             "yaw": round(((hh >> 8) % 360) if len(cells) > 1 else 0.0, 1)}
        if t > 0:
            v["phase"] = round(7.3 * t, 1)
            v["gain"] = round(0.85 + 0.25 * ((hh // 1000) % 1000) / 1000.0, 2)
        vols.append(v)
    note = "%d card(s) %s; flames %.0f x %.0f x %.0f%s; %d copy(ies) %d x %d over %.0f x %.0f" % (
        len(kept), "/".join(sorted({c[3] for c in kept})), hi[0] - lo[0], hi[1] - lo[1], height, bed_note, len(cells), nx, ny, fx, fy)
    return {"kind": kind["kind"], "volumes": vols, "note": note}


# a log pile's copies (round 8, the Riverwood campfire seen close: the fire split into clumps left and right of the pile, its
# core nearly empty): copies set where the corner flame emitters were, round a centre copy. The centre copy is the pile's
# core - the tallest and widest; the side copies are pulled in toward it and lower, so the flames rise from the middle
PILE_CENTRE_H = 1.3    # the centre copy's height x the tallest copy's
PILE_CENTRE_W = 1.6    # its width x its own
PILE_SIDE_H = 0.6      # the side copies' height x their own
PILE_PULL = 0.55       # the side copies' distance from the centre x their own


def pile(row, model):
    vols = row.get("volumes") or []
    if len(vols) < 3:
        return
    cx = sum(v["offset"][0] for v in vols) / len(vols)
    cy = sum(v["offset"][1] for v in vols) / len(vols)
    dist = [((v["offset"][0] - cx) ** 2 + (v["offset"][1] - cy) ** 2) ** 0.5 for v in vols]
    c = min(range(len(vols)), key=lambda i: dist[i])
    ring = [d for i, d in enumerate(dist) if i != c]
    if not ring or dist[c] > 0.3 * min(ring) or min(ring) < vols[c]["size"][0]:
        return  # not a centre with copies round it (a line of copies along a hearth keeps its own)
    top = max(v["size"][2] for v in vols)
    centre = vols[c]
    ox, oy = centre["offset"][0], centre["offset"][1]
    for i, v in enumerate(vols):
        if i == c:
            continue
        v["offset"] = [round(ox + (v["offset"][0] - ox) * PILE_PULL, 1), round(oy + (v["offset"][1] - oy) * PILE_PULL, 1), v["offset"][2]]
        v["size"] = [v["size"][0], v["size"][1], round(v["size"][2] * PILE_SIDE_H, 1)]
    centre["size"] = [round(centre["size"][0] * PILE_CENTRE_W, 1), round(centre["size"][1] * PILE_CENTRE_W, 1), round(top * PILE_CENTRE_H, 1)]
    row["note"] = row.get("note", "") + "; pile: centre copy tallest, side copies pulled in and lower"
    print("pile:", model, row.get("signature"), "centre", centre["size"], "sides", len(vols) - 1)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--source", action="append", required=True)
    ap.add_argument("--kind", required=True)
    ap.add_argument("--out", required=True)
    ap.add_argument("--tune")
    a = ap.parse_args()
    kind = json.load(open(a.kind))
    if kind.get("flameTop", -1) <= kind.get("flameBase", 0) + 0.05:
        kind["flameTop"] = 0.45
    found = {}   # model -> {signature: (label, row)}
    skipped = []
    for src in a.source:
        label, folder = src.split("=", 1)
        meshes = os.path.join(folder, "meshes")
        for dirpath, _, files in os.walk(meshes):
            for f in files:
                if not f.lower().endswith(".nif"):
                    continue
                full = os.path.join(dirpath, f)
                model = lower(os.path.relpath(full, meshes))
                if any_of(model, IGNORE_PATHS) or model.startswith("mps\\"):
                    continue
                try:
                    sig, cards, small, bed, look = read_mesh(full, model)
                except Exception as e:  # an odd mesh: left to the feature's measuring
                    skipped.append("%s (%s: %s)" % (model, label, e))
                    continue
                if not cards:
                    continue
                if small or max(c[2][2] for c in cards) - min(c[1][2] for c in cards) < MIN_FLAME_HEIGHT / 4:  # small meshes may be placed scaled up (Dragonsreach: x2)
                    # a torch-sized fire: placed in game from its own card (measure), drawn as the Default Fire at torch size
                    row = {"fire": "defaultfire", "kind": SMALL_KIND, "measure": True, "volumes": [],
                           "note": "torch-sized (%s): measured in game from its flame card" % next((p for p in SMALL if p in model or p in (look or {}).get("tex", "")), "small flame"),
                           "source": label}
                    if look:
                        row["look"] = look
                    found.setdefault(model, {}).setdefault(sig, row)
                    continue
                row = make_row(model, cards, kind, bed)
                row = {"fire": "translated", **row}
                row["source"] = label
                if look:
                    row["look"] = look
                found.setdefault(model, {}).setdefault(sig, row)
    out = {"comment": "Volumetric Fire - FireMeshes.json: the volumes that replace each fire mesh's flame cards, in the mesh's own space "
                      "(offset = the flames' bottom centre, size = w, d, h of the drawn flames, yaw in degrees, phase in seconds); "
                      "look = the mesh's own flame card (texture, palette, texture window, scroll period, vertex alpha / red ramps, "
                      "width / height, emissive multiple, base colour; second = the haze / glow card under it), drawn as the volume "
                      "in the translated mode. fire = which fire draws this mesh, a one-word choice: 'translated' (the mesh's own "
                      "flame made volumetric, from look) or 'defaultfire' (the Default Fire, the baked EmberGen fire; torch-sized "
                      "meshes use its torch-sized copy). measure = placed in game from the mesh's own flame card (torches). "
                      "Generated by tools/gen_fire_meshes.py from the meshes' own flame cards, then tools/fire_meshes_tune.json.",
           "format": 1, "meshes": {}, "references": {}}
    for model in sorted(found):
        variants = found[model]
        rows = []
        for sig, row in variants.items():
            r = copy.deepcopy(row)
            r["signature"] = "%08x" % sig
            rows.append(r)
        # the unpinned fallback: the only variant, else the vanilla one, else the first
        base = next((r for r in variants.values() if r.get("source") == "vanilla"), next(iter(variants.values())))
        r = copy.deepcopy(base)
        r["note"] += "; any other mesh at this path"
        rows.append(r)
        for r in rows:
            pile(r, model)
        out["meshes"][model] = rows
    if a.tune:
        tune = json.load(open(a.tune))
        for model, t in tune.get("meshes", {}).items():
            model = lower(model)
            for r in out["meshes"].get(model, []):
                if t.get("source") and r.get("source") != t["source"]:
                    continue
                if "volumes" in t:
                    r["volumes"] = t["volumes"]
                for v in r["volumes"]:
                    if "scale" in t:
                        v["size"] = [round(x * t["scale"], 1) for x in v["size"]]
                    if "offset" in t:
                        v["offset"] = [round(v["offset"][k] + t["offset"][k], 1) for k in range(3)]
                if t.get("fire"):     # the fire chosen for this mesh after seeing it in game (one word)
                    r["fire"] = t["fire"]
                if t.get("suppress"):
                    r["suppress"] = True
                    r["volumes"] = []
                r["note"] += "; tuned: " + t.get("why", "by hand")
        out["references"] = {lower(k): v for k, v in tune.get("references", {}).items()}
    json.dump(out, open(a.out, "w"), indent=1)
    n = sum(len(v) for v in out["meshes"].values())
    print("wrote %s: %d mesh path(s), %d row(s), %d reference row(s); %d mesh(es) unreadable" % (a.out, len(out["meshes"]), n, len(out["references"]), len(skipped)))
    for s in skipped[:20]:
        print("  unreadable:", s)


if __name__ == "__main__":
    main()
