"""mip_kind.py - a lower-resolution copy of a baked fire kind: every frame's top mip level(s) dropped (BC1 3D DDS, legacy
header), the kind's json copied with its resolution and voxel size adjusted. The same fire, smaller in memory: the
Default Fire's torch-sized copy (DefaultFireTorch) is the Campfire kind one mip down.

usage: python -I mip_kind.py <kind folder> <out folder> <new kind name> <mips to drop> [json key=value ...]
"""
import json, os, struct, sys


def drop_mips(data, n):
    """a legacy-header DXT1 volume DDS without its top n mips"""
    assert data[:4] == b"DDS " and data[84:88] == b"DXT1", "not a legacy DXT1 DDS"
    h, w = struct.unpack_from("<2I", data, 12)
    d = struct.unpack_from("<I", data, 24)[0]
    mips = struct.unpack_from("<I", data, 28)[0]
    assert mips > n
    off = 128
    for m in range(n):
        mw, mh, md = max(w >> m, 1), max(h >> m, 1), max(d >> m, 1)
        off += ((mw + 3) // 4) * ((mh + 3) // 4) * 8 * md
    nw, nh, nd = max(w >> n, 1), max(h >> n, 1), max(d >> n, 1)
    head = bytearray(data[:128])
    struct.pack_into("<2I", head, 12, nh, nw)
    struct.pack_into("<I", head, 20, ((nw + 3) // 4) * ((nh + 3) // 4) * 8)  # linear size of the top level
    struct.pack_into("<I", head, 24, nd)
    struct.pack_into("<I", head, 28, mips - n)
    return bytes(head) + data[off:], (nw, nh, nd)


def main():
    src, out, name, n = sys.argv[1], sys.argv[2], sys.argv[3], int(sys.argv[4])
    os.makedirs(out, exist_ok=True)
    kj = json.load(open(os.path.join(src, os.path.basename(src.rstrip("/\\")) + ".json")))
    total = 0
    for i in range(kj["frames"]):
        data, res = drop_mips(open(os.path.join(src, "frame_%03d.dds" % i), "rb").read(), n)
        open(os.path.join(out, "frame_%03d.dds" % i), "wb").write(data)
        total += len(data)
    kj["kind"] = name
    kj["resolution"] = [res[0], res[1], res[2]]
    kj["voxelCm"] = kj.get("voxelCm", 1.0) * (2 ** n)
    kj["source"] = "%s, every frame %d mip level(s) down (tools/mip_kind.py): the same fire, %d x %d x %d" % (kj.get("source", ""), n, *res)
    for kv in sys.argv[5:]:
        k, v = kv.split("=", 1)
        kj[k] = json.loads(v)
    open(os.path.join(out, name + ".json"), "w", newline="").write(json.dumps(kj, indent=1).replace("\n", "\r\n") + "\r\n")
    print("%s: %d frames, %d x %d x %d, %.2f MB" % (name, kj["frames"], res[0], res[1], res[2], total / 1048576.0))


if __name__ == "__main__":
    main()
