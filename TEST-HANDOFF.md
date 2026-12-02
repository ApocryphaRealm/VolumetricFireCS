# Volumetric Fire 1.0.0 (look pass 2) - in-game test, Njordlinger Test

Builds (both already in D:\modlists\Njordlinger\mods, unticked):
- `Community Shaders 2.0.1 volumetric-fire (own build)` - CS 2.0.1 + Volumetric Fire (fork commit f91cf126d): fires are
  now DETECTED FROM THEIR FLAME CARDS (no mesh list - the owner, 22:12), long hearths/pits tiled into several volumes,
  toggle-off fix, Highlight Limit, overlap merge, Max Fires 16, default Intensity 0.15. Every detected fire is logged once:
  `[VolumetricFire] fire <ref> base <base> '<name>' model '<path>': N card(s) [...]; bounds ...; tiles N; gain; speed; drawn|too small`
- `Volumetric Fire - Community Shaders` - campfire volume re-baked: flames get the voxels (box cropped to 190 x 190 x 370
  cm, 80x80x144 per frame, 139 MB), sharper flame tongues, less yellow/white saturation

Profile needs (MO2 closed; put back after the run):
`py -3 "D:\Claude output\6. current wip mods\VolumetricFireCS\tools\mo2_swap_cs.py" "Community Shaders 2.0.1 volumetric-fire (own build)"
"test Community Shaders 1.9.1" "Community Shaders 2.0.1 (own build)" "HDR - Community Shaders 1.2.2" "Upscaling - Community Shaders"
"Terrain Variation - Community Shaders" "Terrain Blending - Community Shaders" "Hair Specular - Community Shaders" "Wetness Effects"
"test Effects 11 1.0.0" "test Dynamic Terrain Deformation skse 1.3"`, tick `+Volumetric Fire - Community Shaders` (keep CRLF -
no `sed -i` on modlist.txt), add `*TerrainHelper.esp` before `*DynDOLOD.esp` in plugins.txt and loadorder.txt.
CS 2.0.1 refuses to run with DTD's NMN_DeformableTerrain.dll, so DTD stays unticked for this run.

Settings are driven with TestBench `communityshaders.feature` (shortName VolumetricFire): `set` with the whole settings
object, e.g. `{"Enabled":true,"HideFlameCards":true,"Intensity":0.15,"Highlight":1.5,"CoreKnee":-1,"FlameSharpen":-1,
"MaxDistance":2500,"MaxFires":16,"Quality":1,"ShowBounds":false,"SizeScale":1.0}`. BEFORE = `"Enabled":false`.
Camera: TestBench `camera {action:setPov, pov:first}` right before each shot (the idle vanity camera takes over).

## A. Dragonsreach great hall fire pit (the owner, 22:06: "go to Dragon's Reach and look at the main fire pit inside")
Cell editor ID `WhiterunDragonsreach` (Skyrim.esm 0165A3). The great-hall pit is the long pit at x = -385, y = 1930..2250,
z = -100 (Embers XD + JK's Dragonsreach fires along it: FXfireWithEmbersLight04 / Logs01 / Logs04 / Light).
1. `coc WhiterunDragonsreach`. EXPECTED: no crash; CS log shows `[VolumetricFire] kind Campfire: 138 frames`.
2. Hall floor, eye level: `player.setpos x -130`, `y 2080`, `z -95`, `player.setangle z 270`, `setangle x 5` (facing
   the pit from its east side). Shots: BEFORE (Enabled false) | AFTER (Enabled true). EXPECTED after: the pit burns as
   a row of volumetric flames (yellow core, orange tongues, smoke rising), flat Embers cards gone, no hard box edges,
   no single white blob.
3. Throne end: `player.setpos x -385`, `y 2800`, `z -40`, `setangle z 180`, `setangle x 8` (looking down the pit's
   length from the throne). BEFORE | AFTER. EXPECTED: flames along the whole pit, neighbouring volumes not flickering in
   sync, no stacked over-bright spots where Embers placed several fires on one spot.
4. Look sweep at the step-2 spot (AFTER only, one shot each): Intensity 0.08 / 0.15 / 0.3 with Highlight 1.5, then
   Highlight 0.75 / 3 at Intensity 0.15. Report which reads closest to
   D:\Claude output\4. plans\own-game-unreal-20261125\walk-test\int1201\tests_20261201-1108-int\p28_campfire_night.png.
5. GPU: `communityshaders.inspect {kind:profiler}`, pass `VolumetricFire` avg/p95 at the step-3 view.

## B. Outdoor campfire (same Riverwood spot as the last run)
6. `coc Riverwood`, `set gamehour to 23`; player at x 17225 y -47204 z -120: `player.placeatme 35F49 1`; player at
   x 17400 y -47230: `player.placeatme 33DA9 1`. Camera spot: `setpos x 17310 y -47560 z -110`, `setangle z 0`,
   `setangle x 6`. BEFORE | AFTER at the default settings. EXPECTED: as step 2.
7. Toggle-fix check: CS menu Volumetric Fire feature switched off with CS's own on/off (TestBench
   `communityshaders.feature {action:toggle, shortName:VolumetricFire, enabled:false}`). EXPECTED: the Embers flame
   cards come back at once (last build: they stayed hidden). Toggle on again: volumes back, cards hidden.

## C. Detection survey (owner 22:12: hearth, brazier, torch - report what it detects even if torches are not drawn)
9. `coc WhiterunBanneredMare`: the central hearth (its mesh comes from `test CS Particle Patch 1.5.2` with vanilla
   FXFireAtlas04 textures - the texture rule must still catch it). BEFORE | AFTER from the floor at eye level.
10. Brazier: outdoors (Riverwood spot), `player.placeatme 8278D 1` (WRBrazier01) and `player.placeatme 93A89 1`
   (WHfirebrazier01). BEFORE | AFTER. A brazier without flame cards in its mesh is not a fire - say so from the log.
11. Torch: `player.placeatme 1D4EC 1` (a dropped lit torch) and look at any wall torch sconce in Dragonsreach. EXPECTED:
   logged as "too small - keeps its cards", drawn as the normal torch.
12. Paste every `[VolumetricFire] fire ...` log line (it is one line per detected reference).

## D. Simulated Flames 20ba before-shots (same launch, after B)
13. Volumetric Fire Enabled false; the 20ba B shots need the Simulated Flames mod UNTICKED, which needs a relaunch - if
   the batch has a second launch: untick `Simulated Flames for Embers XD`, repeat the step-6 camera on 35F49 / 33DA9
   (B2/B3) with Volumetric Fire Enabled false.

Send back: every BEFORE|AFTER pair as image paths (pair them side by side), the sweep shots with their values, the
profiler numbers, CommunityShaders.log [VolumetricFire] lines and errors.
