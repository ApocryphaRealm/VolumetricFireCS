# Volumetric Fire - Community Shaders: prior art (checked 2026-12-01)

## Nexus
- Search "volumetric fire" (Skyrim SE): no results. Community Shaders' feature list (2.0.1, Nexus 86492) has volumetric
  lighting, fog, clouds, aurora - no fire volume.
- Embers XD (Nexus 37085) is the fire mesh/texture standard: flat crossed flame cards with a scrolling greyscale atlas and
  a palette. Our "Simulated Flames for Embers XD" retextures those cards. Neither ray-marches a 3D fire.

## GitHub
- `gh search repos "volumetric fire skyrim"`, `"skyrim volumetric flames"`: no results.
- community-shaders/skyrim-community-shaders pull requests mentioning fire: #2574 "feat(effect11): fire detection\support"
  (merged 2026-07-24) and #3115 (palette-mapped bolts treated as fire) - Effects11 classifies and shades fire EFFECT-SHADER
  cards (bloom/colour); it draws no volume. No open or closed PR adds a volumetric fire pass.
- No CS fork found with a fire ray-march.

## Conclusion
Nothing existing draws baked 3D fire volumes in Skyrim. This is a new Community Shaders feature ("Volumetric Fire", our
fork branch `volumetric-fire` at D:\Dev\skyrim-community-shaders, GPL-3) plus a data add-on (baked volumes + json).
