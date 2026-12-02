# Volumetric Fire - Community Shaders (add-on data + bake tools)

The feature's code lives in our Community Shaders fork: D:\Dev\skyrim-community-shaders, branch `volumetric-fire`
(src/Features/VolumetricFire.*, features/Volumetric Fire/). This folder holds what the add-on ships beside it and the
tools that make it:

- `data/Shaders/VolumetricFire/<Kind>/` - one BC7 3D texture per frame (`frame_###.dds`, not in git - rebuild them) and
  `<Kind>.json` (frames, fps, box size in game units, model patterns, flame-card textures, the look).
- `tools/bake_volume.py` (Blender, openvdb): a prepared EmberGen loop (C:\JangaFX\exports\_prepped\<kind>, made by
  D:\Dev\OwnGame\work\vdbfire\src\prep_vdb.py) -> work/<kind>_raw.npy + meta.
- `tools/pack_dds.py`: raw -> BC7 frames with mips (texconv) + the kind json.
- `tools/check_frame.py`: decodes a packed frame and compares it with the raw bake (side-view png).
- `tools/mo2_swap_cs.py`: ticks a CS build folder in Njordlinger Test and unticks the CS add-ons it bundles.

Rebuild the campfire:
  CROP_XY=0.6 CROP_Z=0.7 blender -b --factory-startup --python tools/bake_volume.py -- C:/JangaFX/exports/_prepped/campfire work campfire 80 80 144
  python -I tools/pack_dds.py work campfire data "<texconv.exe>" 60

Only our own EmberGen exports are read; no preset .ember file is used or shipped (JangaFX EULA).

## Licence
GPL-3.0 (LICENSE), the same as Community Shaders. The baked volumes are rendered from our own EmberGen simulation exports;
no EmberGen preset, binary or shader is included or derived from.
