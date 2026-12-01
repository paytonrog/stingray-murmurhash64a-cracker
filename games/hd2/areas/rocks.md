# Rock-variant materials

Status: exhausted (no seed in the fully decoded game data)
Targets: ~380 per-planet rock-variant materials reachable only through the planet-override packages and table;
**543** unnamed materials with a rock parent shader in total (`art_shared/base_shaders/rock_default` 394,
`rock_snow` 73, `rock_default_vista_new[_emissive]` 48, `rock_emissive` 18, `m_arctic_vista_parent` 10; parents
from `work/hd2/context/materials/materials.tsv`).

## Known patterns
- All 44 override packages: `packages/generated/planet_overrides/<override name>` (`moor_shared`,
  `glacier_coldrocky`); each package hash is also its archive id.
- Overrides swap `dummy_rock_*` / `dummy_weathering_*` for per-planet textures:
  `planet_forest_primordial/assets/rocks/textures/primordial_rock_weathering_{albedo_graded,nar}`,
  `planet_forest_moor/assets/variation_arid/rocks/textures/moor_rock_detail_{albedo,normal}_array`,
  `planet_superearth/assets/terrain_materials/texture_packed/superearth_weathering_*` (`texture_packed`, singular).
- Materials: `env_shared/assets/rocks/northern/materials/m_rock_peak_01` (texture stem with `rock_` inserted),
  `m_<biome>_rock_parent` (arctic/northern, sandy/utah, oasis/smooth).
- Shared variants hint at folders: coniferous+deciduous+rift share one (likely `env_shared_forest`), sandy+oasis
  (`env_shared_desert`), cyberstan+coldrocky; glacier_base, primordial, moor, magma, swamp each have their own.

## Ruled out (plants re-found)
- 30 predicted folders × `[m_]` + 3 vocabulary words + number suffix — 5.9e12
- 48 planet/env roots × 2 folder levels (2,970 words) × `[m_]` × A leaf with a biome tag — 1.1e13
- Every known folder × one word inserted into or replacing a word of the A leaf / texture stem — 3e9
- Generated-path shapes (override name as suffix, folder or prefix) — 0.85M
- Detail textures 446f54f59e001763 / 9b1a5b248d634c3b (forest moss, used by 72 variants), 818290350acb662b /
  cfce5b4556acbb87 (deciduous), 9540f144d5785436 / bdb435e0e5dd5c02 (superearth): roots × 3 words × stem × suffix
  — 1.4e13

## Notes
- The ~380 variant materials and 19 detail textures resist 4-word gpumitm (5.7e17), gpusolve and every folder
  sweep. The planet-override table (base material -> `replace_with` variant per override) is the pairing;
  adjacent-field edits of the base names in the table find nothing.
- Untried: the real English dictionary (`scripts/fetch_wordlists.py`): variant names may use words no known name
  contains, as the pattern LUTs did.

## Open leads
1. Forest-moss detail texture with another stem grammar (moss/lichen/forest words without `rock_detail`,
   `detail_moss` order); the shared forest variants' material folder is probably next to it.
2. 4-word leaves in the single most likely folder per group with gpumitm, e.g. `env_shared_desert/assets/rocks/
   materials/` against its 36 targets, with a long first suffix word (`cliff_face_`, `mountain_wall_`).
3. The override table's 54 unknown units and 56 prefabs, and the stamp levels using the 15 primordial variants:
   one named neighbour could give the folder.
4. One-offs: 2 magma floor materials (`rock_emissive`, texture `magma_floor_nad`), central-core variants, ice vistas.
