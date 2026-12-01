# Armor LUTs (per set, defaults, capes, presets, patterns)

Status: open (lead 1: the default LUTs' neighbour textures are named)
Targets (kit LUTs from `work/hd2/context/armor/pieces.tsv`, written by `armor.py extract`):
- per-set armor/helmet material LUTs: 1,022, **34** unnamed;
- the two default LUTs, both unnamed (`a82e6cf51fa31c88`: material_lut of every customization base shader;
  `d5de8752df2d65c0`: material_lut of the cape shaders);
- cape kits: material_lut 112 (2 unnamed), cape_lut 16x5 116 (4), decal_scalar_fields 512² RGBA8 120 (2), 2048²
  decal sheets 9 (1): **9** unnamed;
- material presets in `global_resources` (23x1, one-row material presets): 64, none named (not recounted per build);
- pattern LUTs: complete (43/43).

## Known patterns
- Set LUTs are colour strips in the set folder: `content/fac_helldivers/armor/<set>/material_strips/<sub>/<leaf>`
  with `<sub>` = `standard`, `black_standard`, `black_veteran`, ... (`dune_strider_medium/material_strips/black_standard/
  black_standard_shoulder_r`, `warbond_shark_2/material_strips/standard/warbond_shark_2_torso`); `armor.py`
  MATERIAL_STRIPS builds them.
- Cape LUTs: `capes/cape_strips/`, `capes/material_strips/<cape name>` (`cape_07`, `cape_community_pressf`),
  `capes/id_alpha_maps/` (decal scalar fields); `armor.py` CAPE_FOLDERS.
- Named cape textures: `capes/textures/cape_gradient_<core>`, `cape_<core>_gradient` (`cape_warbond_17_2_gradient`
  = spec_ops), `capes/medium_cape/textures/cape_gradient_01`.
- Shared base-shader textures use the dummy style in `content/art_shared/textures/` (`dummy_all_grey`,
  `<colour>_all_channels_dummy`, `id_dummy_array`, `normal_xy_ao_rough_dummy`, `50_gray`); the splatter/weathering
  textures of the same base shaders are `blood_tiler_generic_data`, `mud_tiler_00_data`, `dirt_tiler_00_data`,
  `cobweb_tiler` there.
- The two cape meshes use LUTs of other kits crosswise (`m_standard_medium_cape` → shocktrooper_cape_01's LUTs).
- Pattern library: `pattern_library/mat_lut_pattern_helldiver_<colour words>[_NN]`; colour words come from a plain
  English dictionary and a colour-name list (`work/hd2/wordlists/CN.txt`, single tokens), not from known names
  (`helldiver_blue_ultramarine_02`, `helldiver_orange_desaturated`, `helldiver_bonewhite_03`). Pixel colours
  confirm each (read the 3x1 GPU data: col 0 = RGB).
- Material library: `global_resources` holds three LUT families of one shape: pattern 3x1 (named), camo 5x1
  (named), material 23x1 (the presets); 182 armor LUT rows are exact preset rows.

## Facts
- The hash is case-sensitive; the NVTT tag is the engine's compile step (not an artist mark); per-kit
  pixel-identical copies suggest a tool made the armor LUTs; LUT names exist nowhere in the game data (every type,
  all tables, game.dll); colour variants are told apart by warbond colour words (08 chemical_yellow, 09 truth_black,
  nacho chief_green, ...).

## Ruled out (every search re-found its plants)
- Library form `mat_lut_<lead><colour><colour><setname+ending>` in 5 customization libraries — 4.8e10
- Defaults: 66 roots × 71k lead words × 341 stems × 1.07M endings — 1.7e15 (gpumitm); 12 base folders × 11.6k
  folder tokens × lead word × stems × endings — 1.4e15; dummy-style 2–4 words — 5.6e12 + CPU
- Capes: 14 cape/library folders × prefixes × 970 cores × endings — ~7e13; the cape meshes' six set LUTs — 6.3e15
- Material leaves / texture stems / set_id strings / codename folders / generated and central kit folders with 1-2
  words + ≤8 solved bytes (~230G gpusolve); presets in 6 customization folders × 20 prefixes × 2 dictionary words
  (7.5e13 gpuprod); ~30 material_library spellings × 1 common word.
- Armor with the dictionary: set stems × dictionary word × 12 endings (3.4e11) and trimmed stems × common word ×
  dictionary word (7.7e13); presets × colour names × dictionary (2.8e13).

## Open leads
1. **Defaults from their neighbours:** the splatter/weathering textures of the same base shaders are named
   (`content/art_shared/textures/{blood_tiler_generic_data,mud_tiler_00_data,dirt_tiler_00_data}`): try the
   defaults in that folder with the `_data` / `_tiler` shapes and the base-shader words.
2. The 34 set LUTs: MATERIAL_STRIPS with new `<sub>` folders and leaves of the sets they belong to.
3. Capes: seed the remaining per-kit textures with the gradient's core (spec_ops_2 = `cape_warbond_17_2`);
   warbond-number cores for named-warbond capes (number map from loc keys or old patches).
4. Presets: names in the material library folder with colour-name and material words.
