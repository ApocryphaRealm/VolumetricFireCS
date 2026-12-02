# VolumetricFireCS (Volumetric Fire - Community Shaders) - changelog

Written as changes happen, not reconstructed afterwards (rule 61). Each version carries its
**version-ledger status**, so this file cannot quietly claim more than the ledger does:

* **working** - observed running in game
* **untested** - built and packaged, not yet confirmed
* **failed** - built but crashed or malfunctioned; the number was reclaimed
* **scratch** - a hypothesis-test build that never held a real number

## 1.0.0 - 2026-12-01 - untested

### Added
- The Volumetric Fire feature for Community Shaders 2.0.1 (fork branch `volumetric-fire`): nearby campfires drawn as
  ray-marched, animated volumes of flame and smoke after the deferred composite, against the scene depth, blended into the
  HDR image before upscaling. Settings: enable, max distance, quality, max fires, intensity, size, hide mesh flames.
- The campfire volume: a 138-frame loop baked from our own simulated campfire (64x64x128 per frame, BC7 3D textures with
  mips, 79 MB), and its kind file (size, frame rate, colour gradient and look).
- Fires are found by model (Embers XD / vanilla campfires and fxfirewithembers flames); their flame cards are hidden while
  the volume draws and shown again beyond the draw distance, so distant fires keep Embers XD.
