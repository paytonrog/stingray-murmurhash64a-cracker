# Stamps and levels

Status: exhausted (70 levels left with no seed)
Targets: `level` resources (stamp levels) plus their terrain units, `_hmap`, `_mat0` and stamp packages.
Levels: **70** unnamed (1,847 of 1,917 named).

## Known patterns
- A terrain unit's physics file stores the **last 23 characters** of the level leaf: use it as the known ending
  (gpusolve: folder × 2-token prefix × [token] × 2 brute chars, ending = the tail; or gpuprod folder × head × tail).
- Heads of 3–4 tokens are common (`gen_objective_destroy_`, `bug_sub_retrieve_se_`).
- Families: `world/colony_bug/wall/se_colony_wall_bug_*`, `world/colony_cyborg/{wall,residential}/se_colony_cyborg_*`,
  `world/colony/markings/se_colony_roadmarking_*`, `world/city/city_se_downtown_54x54m_plaza_NN`,
  `objectives/horde_mode/se_objective_horde_colony_NN`, `content/env_bugs/stamps/bug/{hive,hiveworld,bug_wastes}/`.
- Packages: `packages/generated/stamps/<level leaf>[/cyborg|/illuminate|/bugs]`.
- **Every location group has `packages/generated/location_groups/<group name>`**, so a 64-bit package hit confirms a
  32-bit group name (`horde`, `crossing`, `delivery`, `satellites_bug_shriekernest`).

## Ruled out (plants found)
- Cyborg factory biome stamps (~37): `<biome>_cyborg_factory_*` under 450k roots × two folder words (7.9e13).
- `cy_factory_city_outpost_*` (7): folder-solve with 3 brute chars under city_factory/, outposts/, world/, locations/.
- Briefcase (3), shriekernest (2): heads of ≤5 tokens. Warbond showrooms (26), vistas (3): `content/levels`,
  env_ship, showroom folders × 600 × 600 × 19.6k words.
- 15 unnamed zone archives: zone-group package folders, group ids, numeric zone sweeps, 3-token location_groups.

## Rules
`other.py` B2 `gen_stamps2_families` (families + sizes + terrain units + packages + location_groups/<name>).

## Open leads
None with a seed. A single cyborg factory or zone name would unlock its family.
