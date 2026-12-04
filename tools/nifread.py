"""nifread.py - just enough of a Skyrim SE .nif (20.2.0.7, BS stream 100) to find a mesh's flame cards: the node tree with
its transforms, each shape's bounding sphere and vertex positions, and its effect shader's textures, flags and controller.

Engine conventions (CommonLib's NiMatrix3 / NiTransform): a rotation is read row by row and applied to column vectors,
p' = R (s p) + t; a child's transform composes as parent * child. The root node's own transform is NOT applied: in game
the root takes the reference's placement, so mesh space here = the reference's local space.
"""
import struct

SHAPES = ("BSTriShape", "BSDynamicTriShape", "BSSubIndexTriShape", "BSMeshLODTriShape", "BSLODTriShape")
PARTICLES = ("NiParticleSystem", "BSStripParticleSystem", "NiMeshParticleSystem", "NiParticles")
SLSF1_PALETTE_COLOR = 1 << 4
SLSF1_PALETTE_ALPHA = 1 << 5


def matmul(a, b):
    return [[sum(a[r][k] * b[k][c] for k in range(3)) for c in range(3)] for r in range(3)]


def apply(xf, p):
    R, t, s = xf
    return [R[r][0] * p[0] * s + R[r][1] * p[1] * s + R[r][2] * p[2] * s + t[r] for r in range(3)]


def compose(parent, child):
    Rp, tp, sp = parent
    Rc, tc, sc = child
    return (matmul(Rp, Rc), apply(parent, tc), sp * sc)


IDENTITY = ([[1, 0, 0], [0, 1, 0], [0, 0, 1]], [0.0, 0.0, 0.0], 1.0)


class Nif:
    def __init__(self, data: bytes):
        self.d = data
        nl = data.index(b"\n")
        if b"20.2.0.7" not in data[:nl]:
            raise ValueError("not a Skyrim SE nif")
        o = nl + 1
        o += 4 + 1  # version, endian
        self.user_version = struct.unpack_from("<I", data, o)[0]; o += 4
        nblocks = struct.unpack_from("<I", data, o)[0]; o += 4
        self.bs = struct.unpack_from("<I", data, o)[0]; o += 4
        if self.bs != 100:
            raise ValueError("BS stream %d (only SSE's 100 is read)" % self.bs)
        for _ in range(3):
            o += 1 + data[o]
        ntypes = struct.unpack_from("<H", data, o)[0]; o += 2
        types = []
        for _ in range(ntypes):
            ln = struct.unpack_from("<I", data, o)[0]; o += 4
            types.append(data[o:o + ln].decode("latin1")); o += ln
        tidx = struct.unpack_from("<%dH" % nblocks, data, o); o += 2 * nblocks
        sizes = struct.unpack_from("<%dI" % nblocks, data, o); o += 4 * nblocks
        nstr = struct.unpack_from("<I", data, o)[0]; o += 8
        self.strings = []
        for _ in range(nstr):
            ln = struct.unpack_from("<I", data, o)[0]; o += 4
            self.strings.append(data[o:o + ln].decode("latin1")); o += ln
        ngroups = struct.unpack_from("<I", data, o)[0]; o += 4 + 4 * ngroups
        self.blocks = []
        for i in range(nblocks):
            self.blocks.append((types[tidx[i] & 0x7FFF], o, sizes[i]))
            o += sizes[i]

    # --- primitives
    def u32(self, o): return struct.unpack_from("<I", self.d, o)[0]
    def i32(self, o): return struct.unpack_from("<i", self.d, o)[0]
    def f32(self, o): return struct.unpack_from("<f", self.d, o)[0]

    def string(self, o):
        i = self.i32(o)
        return self.strings[i] if 0 <= i < len(self.strings) else ""

    def sized(self, o):
        ln = self.u32(o)
        return self.d[o + 4:o + 4 + ln].decode("latin1"), o + 4 + ln

    # --- NiObjectNET / NiAVObject
    def net(self, o):
        name = self.string(o); o += 4
        n = self.u32(o); o += 4 + 4 * n
        ctrl = self.i32(o); o += 4
        return name, ctrl, o

    def av(self, i):
        t, o, _ = self.blocks[i]
        name, ctrl, o = self.net(o)
        flags = self.u32(o); o += 4
        tr = list(struct.unpack_from("<3f", self.d, o)); o += 12
        m = struct.unpack_from("<9f", self.d, o); o += 36
        s = self.f32(o); o += 4
        o += 4  # collision object
        return name, flags, ([list(m[0:3]), list(m[3:6]), list(m[6:9])], tr, s), o

    def children(self, i):
        t, o, _ = self.blocks[i]
        if not t.endswith("Node") and t not in ("NiNode", "BSFadeNode", "BSLeafAnimNode", "BSTreeNode", "NiSwitchNode", "NiLODNode", "NiBillboardNode", "BSMultiBoundNode", "BSOrderedNode", "BSValueNode", "BSDamageStage", "BSBlastNode", "BSDebrisNode", "BSMasterParticleSystem"):
            return []
        _, _, _, o = self.av(i)
        n = self.u32(o); o += 4
        return [c for c in struct.unpack_from("<%di" % n, self.d, o) if c >= 0]

    def walk(self):
        """(block index, type, name, parent name, mesh-space transform) for every object under the root"""
        out = []

        def rec(i, xf, parent_name, depth):
            if depth > 64:
                return
            t = self.blocks[i][0]
            name, flags, local, _ = self.av(i)
            here = xf if depth == 0 else compose(xf, local)  # the root's own transform is the reference's
            out.append((i, t, name, parent_name, here, flags))
            for c in self.children(i):
                if 0 <= c < len(self.blocks) and self._is_av(c):
                    rec(c, here, name, depth + 1)

        rec(0, IDENTITY, "", 0)
        return out

    def _is_av(self, i):
        t = self.blocks[i][0]
        return t.endswith("Node") or t in SHAPES + PARTICLES + ("NiTriShape", "NiTriStrips", "BSSegmentedTriShape", "BSMasterParticleSystem")

    # --- geometry
    def shape(self, i):
        """bound sphere (centre, radius), shader ref, local vertex positions (or None)"""
        t, o0, size = self.blocks[i]
        _, _, _, o = self.av(i)
        centre = list(struct.unpack_from("<3f", self.d, o)); radius = self.f32(o + 12); o += 16
        o += 4  # skin
        shader = self.i32(o); o += 4
        o += 4  # alpha
        verts = None
        if t in SHAPES:
            desc = struct.unpack_from("<Q", self.d, o)[0]; o += 8
            ntri = struct.unpack_from("<H", self.d, o)[0]; o += 2
            nvert = struct.unpack_from("<H", self.d, o)[0]; o += 2
            dsize = self.u32(o); o += 4
            vsize = (desc & 0xF) * 4
            vflags = desc >> 44
            if dsize > 0 and vsize >= 12 and (vflags & 1):
                verts = [list(struct.unpack_from("<3f", self.d, o + k * vsize)) for k in range(nvert)]
            elif t == "BSDynamicTriShape":
                o += dsize + 6 * ntri
                o += 4  # particle data size (SSE)
                if o + 4 <= o0 + size:
                    dyn = self.u32(o); o += 4
                    n = dyn // 16
                    verts = [list(struct.unpack_from("<3f", self.d, o + 16 * k)) for k in range(n)]
        return centre, radius, shader, verts

    def effect(self, i):
        """BSEffectShaderProperty: (source texture, greyscale texture, flags1, has controller); None for other shaders"""
        if i < 0 or i >= len(self.blocks) or self.blocks[i][0] != "BSEffectShaderProperty":
            return None
        _, o, _ = self.blocks[i]
        _, ctrl, o = self.net(o)
        f1 = self.u32(o); o += 8
        o += 16  # uv offset, scale
        src, o = self.sized(o)
        o += 4 + 16 + 16 + 4 + 4  # clamp/influence/lod/unused, falloff, emissive colour, multiple, soft depth
        grey, o = self.sized(o)
        return src, grey, f1, ctrl >= 0

EMITTERS = ("NiPSysBoxEmitter", "NiPSysSphereEmitter", "NiPSysCylinderEmitter", "NiPSysMeshEmitter")


def emitters(nif):
    """{particle system block: [(emitter object block, kind, dims, speed, lifespan, radius)]}"""
    out = {}
    for i, (t, o, size) in enumerate(nif.blocks):
        if t not in EMITTERS:
            continue
        o += 4                      # name
        o += 4                      # order
        target = nif.i32(o); o += 4
        o += 1                      # active
        speed, _, _, _, _, _ = struct.unpack_from("<6f", nif.d, o); o += 24
        o += 16                     # initial colour
        radius, _, life, _ = struct.unpack_from("<4f", nif.d, o); o += 16
        if t == "NiPSysMeshEmitter":
            continue
        obj = nif.i32(o); o += 4
        if t == "NiPSysBoxEmitter":
            dims = struct.unpack_from("<3f", nif.d, o)    # width (x), height (y), depth (z)
        elif t == "NiPSysSphereEmitter":
            r = nif.f32(o); dims = (2 * r, 2 * r, 2 * r)
        else:
            r, h = struct.unpack_from("<2f", nif.d, o); dims = (2 * r, 2 * r, h)
        out.setdefault(target, []).append((obj, t, dims, speed, life, radius))
    return out
