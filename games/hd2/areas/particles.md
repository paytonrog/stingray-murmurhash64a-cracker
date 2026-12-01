# Particles, effect materials and textures

Status: exhausted (hit/surface/code-spawned effects need a folder seed)
Targets: `particles` resources: **1,465** unnamed (1,597 of 3,062 named), plus the effect materials and textures
they use.

## Known patterns
- **Base shaders:** every effect material points by hash to a parent material. Named this way:
  `effects/base_shaders/{unlit_additive_flipbook[_distortion|_space], mesh_particle_doublesided[_dither], ...}`,
  `effects/base_shaders/unique/...`, `art_shared/base_shaders/{character_doublesided, m_bug_master_doublesided,
  m_bug_master_cloaking, ...}`, `art_shared/base_shaders/customization/*`.
- Hidden texture folders: `effects/textures/ramps/<x>_lut_NN` (colour ramps), `effects/textures/decal/`,
  `effects/textures/dirt/`.
- Families: `gore/cyborg_damage_<enemy>_{minor,severe}`, `weapon/tracer_<faction>_<weapon>`,
  `stratagems/explosion_<x>[_fallback]`, `hellpod/smoke_cold_*`, `planet_desert_magma/magma_lava_geyser_*`.
- Real names with one new word sit in gpusolve review files (e.g. cold, swirl, stunbomb, chimney).

## Ruled out (plants found)
- Hit effects: 129 folders × 3 hit words + last word (2e11); named after their 226 thin32 audio events over 56k
  folder guesses. Surface impacts: 56k folders × impact/surface strings (1.4e10; they have no audio fields).
- Big base shaders (ded20067 175 children, b88ddc33, aae6d28d, fb183029) with 4–5 words, including vocab from their
  shader variable names, in base_shaders[/unique] and 62 category subfolders.
- effects_generated / effects_base (3.9e11).

## Rules
`particles.py` BASESHADER, DAMAGESEV, RECPERM, LODVAR, RAMPLUT, TEXNUM, NUMSIB (+ EFFID, MATTEX, GORE).

## Open leads
- Hit effects (134), surface impacts (414), code-spawned effects (~110): need a folder seed.
- Material `cd08ddea6886d206` (textures `dirt/debris_chunk_01`, `rocks_atlas_01[_nrm]`; used by 132 surface impacts).
