# Unit bone and node names (thin32)

Status: open (per-unit rule dry; leads below)
Targets: the bone/node name hashes (thin32) of every unit resource: the joints that filediver's `unit.LoadInfo`
reads (meshes `g_*`, LOD and shadow nodes, joints, attach points, collision nodes). Build 26568081: 8,019 units,
**40,548** distinct hashes, **30,039** named (74.1%), **10,509** unnamed (index + public lists, after the bones-file
merge and the per-unit rule). 2,442 units have at least one unnamed node. 8,391 of the unnamed hashes occur in one
unit only; 132 occur in 10 or more units.

Lists: `python games/hd2/extract.py --only bones` writes `work/hd2/unit_bone_hashes.txt` (every hash, named or not,
one 8-hex per line) and `work/hd2/unit_bones.tsv` (`<unit hex><TAB><bone hex>`, one line per unit and joint, from
`bin/unitbones.exe <data dir>`), then `--only targets` puts the unnamed ones in `work/hd2/targets.tsv` as kind
`bone`, width 32 (4 of them are also zone hashes and stay kind `zone`).

## Where the names come from
- **Bones files** (type `bones`, `18dead01056b72e9`, one per skinned unit, same name hash): they store each node
  name next to its thin32 (layout in `games/hd2/extract.py`, `bones_names`). 681 files, 6,889 distinct names, every
  one hashes to its own slot. The 1,138 that are in no public list are in the index as confirmed thin32 (source
  "bones file (name stored next to its hash) (confirmed)"); the rest are already public. 6,442 of the 6,889 are unit
  node hashes; the other 447 are bones nodes that no unit lists as a joint. The extract step merges them again on
  every run (idempotent).
- **Per-unit rule** `games/hd2/rules/bones.py` (4,571 names, 2026-11-30): candidates made for one unit are checked
  against that unit's own unnamed joints only, so the expected false hits of a unit are candidates x unnamed / 2^32
  (the whole run: 42M candidates, 0.098 expected false hits in total). Sources: (1) siblings of the unit's known names
  (series, side swaps, stems, learned endings/prefixes), (2) the unit's own 64-bit name in learned wrappers
  (`g_{L}`, `g_{L}_LOD1`, `c_{L}_01`...), (3) series/side/stem variants of the names of similar units (folder-mates or
  Jaccard neighbours) and their leaves. Hits of a unit under 1e-3 expected false go to the index (source
  "bones rule: per-unit sibling/unit-name/neighbour (p<..)"), the rest to the probable file. Run: `python
  games/hd2/rules/bones.py run` (gpuloop runs it each round as this module's gen step); `rediscover` measures it.
- **filediver** `thinhashes` (23,729 of the named unit hashes), **HD2SDK** `bonehash.txt` (615), Helldivers2-Hashlist
  (37); these overlap. 1,089 named unit hashes are named only by this repo's index (the bones files).

## Known patterns (from the bones files and the named nodes)
- Mesh nodes: `g_<asset leaf>[_LOD1|_LOD2|_LOD3]`, `g_<leaf>_shadow[_LODn]`, `g_<leaf>_shadowmesh`
  (`g_habs_spherical_tank_large_01_shadow_LOD2`, `g_bug_membrane_door_shadow_LOD1`, `g_body_shadowmesh`). Measured over
  the named units: `g_<unit leaf>` in 3,818 units, `_LOD1` 3,583, `_LOD2` 3,511, `_shadow` 3,337, the bare leaf
  2,305, `grp_<leaf>` 1,951, `c_<leaf>` 252, `<leaf>_culling` 111, `g_<leaf>_debris_NN`, `_rubble[_LODn]`.
- Collision / control nodes: `c_<part>` (`c_muzzle`, `c_blade`, `c_r_front_top_panel_3`), `c_head000_jnt`.
- Groups: `grp_<part>_<sub>` (`grp_legs_hips_undergarment_male`).
- Numbered series: `antenna_extend_1..4`, `gun_left_cable_2`, `bullet_3_scale`, `banner_02`.
- Damage parts: `arm_1_end_damage_broad_1`; aim helpers: `aim`, `aim_pilot_head`.
- Side/position affixes: `l_`/`r_`, `_left`/`_right`, `front`/`back`, `top`/`bottom` (`l_front_engine_pitch`,
  `stringwrangler_r`).
- Faction/biome prefixes in mesh names: `se_`, `il_`, `cy_`, `bug_`, `habs_`, `colony_`.

## Ruled out
- The per-unit rule as it stands is dry (third run: 0 new; 29M candidates over the 2,442 units left, 0.076 expected
  false hits). Re-run it after any new names land (gpuloop does).
- Copying the known joint names of other units unchanged can never hit: a known name's hash is known everywhere.
  Source 3 therefore varies them (series, sides, stems).

## Rediscovery (the per-unit rule, 2026-11-30)
Fully named units held out, their joints that occur in < 10 units hidden everywhere (unnamed globally and out of the
learned vocabulary). Recall = hidden names re-found; false = hits on a hidden hash with another name.

| held out | hidden | sibling | unitname | neighbour | all | false (expected) |
|---|---|---|---|---|---|---|
| 254 units, seed 1, all rare joints | 1,697 | 34 (2.0%) | 1,104 (65.1%) | 379 (22.3%) | 1,227 (72.3%) | 0 (0.0034) |
| 269 units, seed 3, all rare joints | 1,888 | 41 (2.2%) | 1,253 (66.4%) | 507 (26.9%) | 1,369 (72.5%) | 0 (0.0039) |
| 187 units, seed 2, 30% of rare joints | 540 | 467 (86.5%) | 323 (59.8%) | 153 (28.3%) | 493 (91.3%) | 0 (0.0016) |

Every rediscovered hit was the true name and under the 1e-3 threshold. Source 1 needs named siblings in the unit
(low when every rare joint is hidden, 86% when 30% are).

## Open leads
1. **Probable:** unit `423ff97d57ab04f5` has `{l,r}_wheel_0{1..5}_rotate_vfx` (10 hits, a full coherent series) at
   1.03e-3 expected false each, just above the threshold: in the probable file. A second hash (another unit's joint
   or a state machine) would confirm them.
2. **Unnamed units** (772 of the 8,019 have no 64-bit name): source 2 can't run there; a unit name found by a 64-bit
   search gives its mesh nodes at once (rerun the rule).
3. **Shared rig names** (the 132 hashes in 10+ units): joint vocabulary from HD2SDK `bonehash.txt` and the named
   nodes x side affixes x numbers, checked per unit (each such hash is in many units: the chance adds up per unit).
4. **gputhin** with the ~30k known node names split into tokens as the vocabulary (prefix x middle x suffix), against
   the `bone` targets of one unit family at a time.
5. **Wider learned vocabulary for source 1** in units with few unnamed joints (the chance budget there allows
   ~100x more candidates): two learned endings, prefix x stem x ending.

Every 32-bit hit needs a chance check (AGENTS.md rule 5): merge with `merge-thin --tried N` (N = candidates per
target), and use `--confirmed` only when a second hash or the unit's own structure confirms it. namehash hits on
`bone` targets go to `work/hd2/context/thin32-probable.tsv`, never straight into the index: with ~15k targets and
37M strings per round, many of them are chance.
