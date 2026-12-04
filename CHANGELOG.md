# VolumetricFireCS (Volumetric Fire - Community Shaders) - changelog

Written as changes happen, not reconstructed afterwards (rule 61). Each version carries its
**version-ledger status**, so this file cannot quietly claim more than the ledger does:

* **working** - observed running in game
* **untested** - built and packaged, not yet confirmed
* **failed** - built but crashed or malfunctioned; the number was reclaimed
* **scratch** - a hypothesis-test build that never held a real number

## 1.0.0 - 2026-12-01 - untested

### Changed (2026-12-04, CS PR branch volumetric-fire-pr-dev fd9c2e39c)
- Data format 2: BC1 frames (r temperature, g flames, b smoke), every other frame kept and blended in the shader; kinds load when a fire of that kind is in range and are released after; full pack 46 MB (was 185 MB), performance pack 23 MB.
- Flames absorb the light behind them and their cool parts darken it (the Hrimland fire renderer's shading, per-kind values); Quality gains Ultra; far fires sample a coarser mip.
- A trial campfire baked from EmberGen's Default Fire (packs/full-df) for an in-game comparison.

### Changed (2026-12-03, CS fork a82efe5da)
- Fires are anchored to the wood or coal they burn on: fires on the same fuel are one volume, sized to the fuel's
  footprint and the original flame's height (Detection.ini [Fuel]: MergeGap, MergeTop, HeightCap). Debug boxes off.

### Fixed
- A possible crash on cell change: the fire list held references to fires' 3D, keeping an unloaded cell's scene
  graph alive so its destruction ran inside the fire pass; it now only observes the 3D while it is loaded.
- Fires seen while their cell is still attaching (no bounds yet) are no longer sized at zero; they are checked again.
- Switching the feature off with Community Shaders' own on/off left the mesh flames hidden.

### Added
- Torch kind (placed torches and sconces, own budget), Hearth kind (fireplaces and fire pits, a line of fire laid
  along the hearth), per-kind video memory in the log.
- Fires are found from their own flame cards, not from a list of meshes: effect-shader geometry with a known flame
  texture (Detection.ini: fireatlas / gradflame, covering vanilla and Embers XD) or a palette-mapped scrolling card named
  as a flame. Size, footprint, emissive gain, scroll speed and tint are read off the cards; long hearths and fire pits
  are drawn as several volumes along their length, each at its own point of the loop. Every detected fire is logged once;
  torches and candles are detected and logged but keep their cards for now.
- Settings: Highlight Limit (keeps flame cores yellow instead of white); Core Knee and Flame Sharpen overrides (debug).
- The campfire volume re-baked with the flames given the voxels: box cropped to 190 x 190 x 370 cm, 80x80x144 per frame
  (139 MB), sharper flame tongues, less yellow/white saturation.
- The Volumetric Fire feature for Community Shaders 2.0.1 (fork branch `volumetric-fire`): nearby campfires drawn as
  ray-marched, animated volumes of flame and smoke after the deferred composite, against the scene depth, blended into the
  HDR image before upscaling. Settings: enable, max distance, quality, max fires, intensity, size, hide mesh flames.
- The campfire volume: a 138-frame loop baked from our own simulated campfire (64x64x128 per frame, BC7 3D textures with
  mips, 79 MB), and its kind file (size, frame rate, colour gradient and look).
- Fires are found by model (Embers XD / vanilla campfires and fxfirewithembers flames); their flame cards are hidden while
  the volume draws and shown again beyond the draw distance, so distant fires keep Embers XD.
