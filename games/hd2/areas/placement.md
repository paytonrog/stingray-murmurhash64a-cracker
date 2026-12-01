# Model placement (known leaf, unknown folder)

Status: exhausted (~435 units with a known leaf still have no folder)
Targets: unit/physics/entity hashes whose leaf is known (thin32 scene or mesh node, physics tail, package name) but
whose folder isn't. 772 units, 169 physics and 101 entities are unnamed in total; ~435 of the units have a known
leaf.

## Known patterns
- Folders built from a leaf token: `<token>_<word>/` (`chainlink_fence`, `cyborg_oil_pipelines`, `tutorial/floor_assets`),
  `<token>s/` (`effects/meshes/glass_pieces`), or `<leaf>/<leaf>`
  (`fac_helldivers/equipment/permanent_gear/<leaf>/<leaf>`, `permanent_gear/knife/knife_standard/knife_standard`).
- **A package that references only 1–4 unknown units usually names one of them** (36 minimap projectors:
  `env_shared/assets/terrain_projectors/generated/minimap_<x>_projector`).
- Physics tails of moved units still show the old path (only the leaf is trustworthy).
- Search from the material side: where units have no seed, their materials can lead to the folder, e.g.
  `content/env_space/planets/materials/` (`mission_planet_<biome>[_<variant>][_hologram]`, `unique_planet_*`) and
  `env_space/planets/textures/common/`.

## Ruled out (plants found)
- Known dir × English word × leaf; known dir × common folder word × English word × leaf (both orders); token
  folders `<token>_{assets,props,kit,...}`; hangar units under each prefab neighbour's dirs; map pieces and planet
  units with their material/package words.

## Rules
`other.py` `gen_placement` (known thin32 names and package leaves into the 16 folders found).

## Open leads
- ~50 space-planet units (each sits next to its `packages/content/space_planet_<x>` in the planet table), 45
  hologram map pieces (single-node names unconfirmed), ~25 hangar props. No seed yet.
