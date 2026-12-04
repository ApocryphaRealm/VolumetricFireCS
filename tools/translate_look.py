"""The translated look of a fire mesh: what its own flame card is made of, read from the NIF, for the feature's translated
mode (the flame drawn as a volume from the original card's texture, palette, scroll and vertex colours).

look = {
  "tex": the card's flame texture, "pal": its palette (greyscale -> colour / alpha),
  "u": [u0, u1], "v": [v0, v1]   the texture window one card shows (its first quad),
  "period": seconds              the V scroll's loop (the texture rises through the card once per period),
  "alpha": [4], "red": [4]       the card's vertex alpha / red (the palette rows they index) at 0, 1/3, 2/3, 1 of its height,
  "aspect": width / height of the card, "mult": emissive multiple, "base": base colour rgba,
  "source": "card" | "particles"
}
"""
import math, struct

from nifread import apply

VOFFSET, UOFFSET = 8, 6


def _controllers(nif, effect_block):
    """the effect property's float controllers: [(variable, frequency, keys)]"""
    out = []
    _, o, _ = nif.blocks[effect_block]
    _, ctrl, _ = nif.net(o)
    seen = set()
    while 0 <= ctrl < len(nif.blocks) and ctrl not in seen:
        seen.add(ctrl)
        t, co, _ = nif.blocks[ctrl]
        nxt = nif.i32(co)
        if t == "BSEffectShaderPropertyFloatController":
            freq = nif.f32(co + 6)
            interp = nif.i32(co + 26)
            var = nif.u32(co + 30)
            keys = []
            if 0 <= interp < len(nif.blocks) and nif.blocks[interp][0] == "NiFloatInterpolator":
                io = nif.blocks[interp][1]
                data = nif.i32(io + 4)
                if 0 <= data < len(nif.blocks):
                    do = nif.blocks[data][1]
                    nk = nif.u32(do)
                    kt = nif.u32(do + 4) if nk else 0
                    stride = {1: 8, 2: 16, 3: 20, 5: 8}.get(kt, 8)
                    keys = [struct.unpack_from("<2f", nif.d, do + 8 + k * stride) for k in range(nk)]
            out.append((var, freq, keys))
        ctrl = nxt
    return out


def _effect(nif, i):
    """source, palette, base colour, emissive multiple of a BSEffectShaderProperty"""
    _, o, _ = nif.blocks[i]
    _, _, o = nif.net(o)
    o += 8 + 16
    src, o = nif.sized(o)
    o += 4 + 16
    base = struct.unpack_from("<4f", nif.d, o); o += 16
    mult = nif.f32(o); o += 8
    grey, o = nif.sized(o)
    return src.lower(), grey.lower(), [round(c, 3) for c in base], round(mult, 3)


def _vertices(nif, i):
    """BSTriShape (SSE): [(position, uv, rgba 0..1)]"""
    _, _, _, o = nif.av(i)
    o += 16 + 4 + 4 + 4
    desc = struct.unpack_from("<Q", nif.d, o)[0]; o += 8
    o += 2
    nvert = struct.unpack_from("<H", nif.d, o)[0]; o += 2
    dsize = nif.u32(o); o += 4
    if dsize == 0:
        return []
    vsize = (desc & 0xF) * 4
    uvo = ((desc >> 8) & 0xF) * 4
    colo = ((desc >> 24) & 0xF) * 4
    flags = desc >> 44
    out = []
    for k in range(nvert):
        b = o + k * vsize
        p = struct.unpack_from("<3f", nif.d, b)
        uv = struct.unpack_from("<2e", nif.d, b + uvo) if flags & 0x2 else (0.0, 0.0)
        c = [x / 255.0 for x in nif.d[b + colo:b + colo + 4]] if flags & 0x20 else [1.0] * 4
        out.append((p, uv, c))
    return out


def _ramp(samples, at):
    """the samples' value near height at (0..1): the card's middle, not its feathered sides - the largest value within
    0.2 of that height (the volume's own round envelope feathers the sides)"""
    near = [v for h, v in samples if abs(h - at) <= 0.2]
    if not near:
        return min(samples, key=lambda s: abs(s[0] - at))[1]
    return max(near)


def card_look(nif, shape, effect_block, xf):
    src, grey, base, mult = _effect(nif, effect_block)
    verts = _vertices(nif, shape)
    if not verts:
        return None
    # the first quad: the rows of v from the lowest, through the visible rows, to the next fully transparent row
    vs = sorted({round(uv[1], 3) for _, uv, _ in verts})
    row_alpha = {v: max(c[3] for _, uv, c in verts if abs(round(uv[1], 3) - v) < 1e-4) for v in vs}
    first, seen = [vs[0]], row_alpha[vs[0]] > 0.02
    for v in vs[1:]:
        first.append(v)
        if row_alpha[v] > 0.02:
            seen = True
        elif seen:
            break
    quad = [(p, uv, c) for p, uv, c in verts if first[0] - 1e-3 <= uv[1] <= first[-1] + 1e-3]
    world = [apply(xf, list(p)) for p, _, _ in quad]
    zs = [w[2] for w in world]
    z0, z1 = min(zs), max(zs)
    xs = [math.hypot(w[0], w[1]) for w in world]
    height = max(z1 - z0, 1e-3)
    # height up the card: from the positions (a card standing up) or, flat on the ground in its own space (a billboard
    # turned toward the camera), from v (the top row is the lowest v)
    standing = height > 0.25 * (max(xs) - min(xs) + 1e-3)
    if standing:
        hs = [(w[2] - z0) / height for w in world]
        # the card's width over its height: its horizontal reach against its rise
        wx = max(w[0] for w in world) - min(w[0] for w in world)
        wy = max(w[1] for w in world) - min(w[1] for w in world)
        aspect = math.hypot(wx, wy) / height
    else:
        hs = [1.0 - (uv[1] - first[0]) / max(first[-1] - first[0], 1e-3) for _, uv, _ in quad]
        # flat in its own space (a billboard): up is where v falls, across is the other way in its plane
        pts = [w for w in world]
        cx = sum(p[0] for p in pts) / len(pts); cy = sum(p[1] for p in pts) / len(pts)
        cv = sum(uv[1] for _, uv, _ in quad) / len(quad)
        ux = sum((p[0] - cx) * -(uv[1] - cv) for p, (_, uv, _) in zip(pts, quad))
        uy = sum((p[1] - cy) * -(uv[1] - cv) for p, (_, uv, _) in zip(pts, quad))
        n = math.hypot(ux, uy) or 1.0
        ux, uy = ux / n, uy / n
        along = [(p[0] - cx) * ux + (p[1] - cy) * uy for p in pts]
        across = [-(p[0] - cx) * uy + (p[1] - cy) * ux for p in pts]
        aspect = (max(across) - min(across)) / max(max(along) - min(along), 1e-3)
    alpha = [round(_ramp([(h, c[3]) for h, (_, _, c) in zip(hs, quad)], t), 3) for t in (0.0, 1 / 3, 2 / 3, 1.0)]
    red = [round(_ramp([(h, c[0]) for h, (_, _, c) in zip(hs, quad)], t), 3) for t in (0.0, 1 / 3, 2 / 3, 1.0)]
    us = [uv[0] for _, uv, _ in quad]
    period = 0.0
    for var, freq, keys in _controllers(nif, effect_block):
        if var == VOFFSET and len(keys) >= 2 and keys[-1][0] > keys[0][0]:
            dv = keys[-1][1] - keys[0][1]
            if abs(dv) > 1e-3:
                period = (keys[-1][0] - keys[0][0]) / abs(dv) / max(freq, 1e-3) * math.copysign(1.0, dv)
    if not period:      # no V scroll of its own (driven from elsewhere): the vanilla flame card's loop
        period = 4.267
    return {"source": "card", "tex": src, "pal": grey, "u": [round(min(us), 3), round(max(us), 3)],
            "v": [round(first[0], 3), round(first[-1], 3)], "period": round(period, 3), "alpha": alpha, "red": red,
            "aspect": round(min(max(aspect, 0.3), 3.0), 3), "mult": mult, "base": base}


def particle_look(nif, effect_block, life):
    src, grey, base, mult = _effect(nif, effect_block)
    # a particle flame shows one tile of its atlas at a time: fxfireatlas02 is 4 x 2 tiles
    tiles = (4, 2) if "atlas02" in src else (1, 1)
    return {"source": "particles", "tex": src, "pal": grey, "u": [0.0, round(1.0 / tiles[0], 3)], "v": [0.0, round(1.0 / tiles[1], 3)],
            "period": round(max(life, 0.5), 3), "alpha": [0.6, 1.0, 0.7, 0.0], "red": [0.35, 0.25, 0.12, 0.0],
            "aspect": 0.8, "mult": mult, "base": base}
