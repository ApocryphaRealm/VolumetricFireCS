"""mo2_swap_cs.py - Njordlinger Test: tick a Community Shaders build folder in place of the CS currently enabled, and untick the
separate CS feature add-ons that build bundles (newer versions inside the AIO). MO2 must be closed. Backups are made by the caller.
usage: python -I mo2_swap_cs.py <mod folder name to enable> [<mod folder name to disable> ...]
The enabled folder goes directly above "CS Water Mod" (higher priority), so CS's own WaterEffects shaders win over that mod's
older includes."""
import sys

p = r"D:\modlists\Njordlinger\profiles\Njordlinger Test\modlist.txt"
enable = sys.argv[1]
off = set(sys.argv[2:])
lines = open(p, newline="").read().split("\r\n")
lines = [l for l in lines if l[1:] != enable]
out, done = [], set()
for l in lines:
    if l[:1] == "+" and l[1:] in off:
        l = "-" + l[1:]
        done.add(l[1:])
    elif l[:1] == "-" and l[1:] in off:
        done.add(l[1:])
    if l in ("+CS Water Mod", "-CS Water Mod"):
        out.append("+" + enable)
    out.append(l)
missing = off - done
if missing:
    sys.exit("not in modlist: %s" % sorted(missing))
if "+" + enable not in out:
    sys.exit("CS Water Mod line not found")
open(p, "w", newline="").write("\r\n".join(out))
print("ok", enable, "enabled; disabled", sorted(off))
