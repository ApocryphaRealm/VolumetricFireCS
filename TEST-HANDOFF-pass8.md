# Volumetric Fire pass 8 - look fixes + PR-readiness soak (Njordlinger Test)

Build: `Community Shaders 2.0.1 volumetric-fire (own build)` = fork 10f535a29 (PR polish: tuning settings removed, resources
named, ships as Beta), data `Volumetric Fire - Community Shaders` (Torch refFlameHeight 50 - offline check: flame ~30 units
at a card radius of 50, about 1:1 with the Embers card above the basket).

Profile needs (MO2 closed; restore after): as 999b - mo2_swap_cs.py to the volumetric-fire build, tick `Volumetric Fire -
Community Shaders`, DTD 1.3 unticked (CS 2.0.1 blocks it), `*TerrainHelper.esp` before `*DynDOLOD.esp`; console
`setini "fAutoVanityModeDelay:Camera" 99999`, `tgm`. VRAM/RAM readings with
`powershell -File tools\mem.ps1 -Label <spot>` (in this repo)
(Skyrim's dedicated GPU memory from the GPU perf counter, system RAM, HrimlandSaga running).

## A. Look checks (BEFORE = Enabled false | AFTER, pairs)
1. Torch close-up: coc HaemarsShame01, tai, tcai, player 5900,434,-150, angle z 270, x -5. EXPECTED: the flame sits on the
   basket, about the Embers card's height, yellow core, orange edges.
2. Bannered Mare hearth (x -120 y -680 z 10, z 0, x 5). EXPECTED: no tongue leaning out at either end; ends fade.
3. Day-time exterior camp: a bandit/hunter camp campfire at gamehour 13 (e.g. coc Riverwood, set gamehour to 13, the
   placed 35F49 at 17225,-47204 / camera 17310,-47640,-110, z 0, x 6). EXPECTED: flames visible but not glaring in daylight,
   smoke faint, no white blob.
4. A forge: Whiterun Warmaiden's or Eorlund's Skyforge (coc WhiterunExterior / WhiterunSkyforge area; report which fire
   meshes the log detects there and how they look). EXPECTED: forge fire drawn as Campfire or Hearth, inside the forge.

## B. PR-readiness soak (feature on)
5. 20 cell changes mixing interiors and exteriors: Whiterun exterior, WhiterunDragonsreach, Riverwood,
   RiverwoodSleepingGiantInn, HaemarsShame01, WhiterunBanneredMare (repeat the loop). VRAM/RAM reading after every 4th.
6. 5 save loads (save at 2 spots, load each, repeat).
7. Fast travel twice (map travel, or `player.moveto` a map marker if the map is unusable from automation).
8. 10 minutes of play near fires (walk, turn, combat with tcai off once).
EXPECTED: no crash, no `[E]` line from VolumetricFire in CommunityShaders.log, no fire logged with bounds 0 x 0 x 1,
VRAM/RAM table (ours is a fixed 184.8 MB; game-wide growth expected).

Send back: PAIR images, the soak log (cell, time, VRAM, RAM), crash logs if any, every `[VolumetricFire]` warning/error.
