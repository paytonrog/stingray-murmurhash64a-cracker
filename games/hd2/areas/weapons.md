# Weapon files

Status: exhausted (leftovers have no seed)
Targets: unnamed hashes in the weapon archives (the 186 archives whose named files are mostly weapon files,
`packages/generated/loadout/<weapon>` and attachment deltas): **227** (105 materials, 84 textures, 29 particles,
4 units, 3 animations, 1 state machine; particles → particles.md).

## Known patterns
- Muzzle units: `primary_weapons/<w>/<w>_default_muzzle`, `attachment/muzzle/muzzle_<w>_default`.
- Materials `{X}/m_{X}_standard`; artist typos are real (`lever_action_rifle_01/materials/m_level_action_rifle_01_standard`).
- Attachment state machines: `attachment/animation/<slot>/<weapon folder>/<state>`
  (`underbarrel/assault_rifle_risk/{fire,idle,pump,reload,reload_fast}`).
- Mixed-case state names (64-bit `sm_state`): `Group_State/Unload_one_shell`, `Unload_two_shell_Onehand` (capital O).
- Breaker magazine: `attachment/animation/assault_shotgun/feeding_{box,drum}[_breach]` (in a gpusolve review
  file, ranked up by `scripts/revrank.py -p`: read old review files again after a merge).
- Double Freedom: `primary_weapons/shotgun_double_freedom/animation/fireselector_double`.
- Particles: `weapon/throwables/dynamite_flash_{5,15,60}_sec`, `weapon/support_weapons/flamethrower_fire_<NN>[_thick]`.
- Crosshairs: `optics/textures/crosshair_<lens or screen material word>[_mask]`.

## Ruled out
- Breaker magazine folder with 3–4 words, 2–3 words + ≤8 solved bytes, 1–2 words + 2 guessed chars + ≤8 solved
  (these shapes miss it; the name came from a review file).
- Bushwhacker/Constitution/Double Freedom: 137 animation folders × ≤3 words × ≤8 solved bytes (5.5e10).
- Effects particles: 367 folders × 2–3 words × solved ending; magazine materials (36M + 500M).

## Rules
`animations.py` R17 (un-/de- antonyms), R19 (family grid); `textures.py` crosshair;
`particles.py` NUMSIB (numbers 0–120 in named effect leaves).

## Open leads
- Constitution (1 animation): no siblings to seed from.
- Weapon effects (muzzle, tracer and impact particles, their flipbook textures) are counted and worked in
  particles.md, not here.

## Scripts
`games/hd2/delta_leaves.py` (run by hand, not part of the loop): names unnamed entity deltas (attachments, paint
schemes, ammo) from their `packages/generated/deltas/<leaf>` packages and the leaves of named deltas, placed in known
delta folders (`--deep`: one folder token more). `python games/hd2/delta_leaves.py [--out hits.tsv] [--deep]
[--merge]`.
