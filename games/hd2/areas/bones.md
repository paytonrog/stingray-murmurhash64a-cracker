# Unit bone and node names (thin32)

Status: open
Targets: the bone/node name hashes (thin32) of every unit resource: the joints that filediver's `unit.LoadInfo`
reads (meshes `g_*`, LOD and shadow nodes, joints, attach points, collision nodes). Build 26568081: 8,019 units,
**40,548** distinct hashes, **25,468** named, **15,080** unnamed (index + public lists, after the bones-file merge).
4,054 units have at least one unnamed node. 12,496 of the unnamed hashes occur in one unit only; 189 occur in 10 or
more units (shared rig and helper names: the best first targets).

Lists: `python games/hd2/extract.py --only bones` writes `work/hd2/unit_bone_hashes.txt` (every hash, named or not,
one 8-hex per line; `bin/unitbones.exe <data dir>` prints `<unit hex><TAB><bone hex>` pairs if you need the unit of a
hash), then `--only targets` puts the unnamed ones in `work/hd2/targets.tsv` as kind `bone`, width 32 (4 of them are
also zone hashes and stay kind `zone`).

## Where the names come from
- **Bones files** (type `bones`, `18dead01056b72e9`, one per skinned unit, same name hash): they store each node
  name next to its thin32 (layout in `games/hd2/extract.py`, `bones_names`). 681 files, 6,889 distinct names, every
  one hashes to its own slot. The 1,138 that are in no public list are in the index as confirmed thin32 (source
  "bones file (name stored next to its hash) (confirmed)"); the rest are already public. 6,442 of the 6,889 are unit
  node hashes; the other 447 are bones nodes that no unit lists as a joint. The extract step merges them again on
  every run (idempotent).
- **filediver** `thinhashes` (23,729 of the named unit hashes), **HD2SDK** `bonehash.txt` (615), Helldivers2-Hashlist
  (37); these overlap. 1,089 named unit hashes are named only by this repo's index (the bones files).

## Known patterns (from the bones files and the named nodes)
- Mesh nodes: `g_<asset leaf>[_LOD1|_LOD2|_LOD3]`, `g_<leaf>_shadow[_LODn]`, `g_<leaf>_shadowmesh`
  (`g_habs_spherical_tank_large_01_shadow_LOD2`, `g_bug_membrane_door_shadow_LOD1`, `g_body_shadowmesh`). The leaf looks
  like an asset leaf (often, it seems, the unit's own; not measured yet).
- Collision / control nodes: `c_<part>` (`c_muzzle`, `c_blade`, `c_r_front_top_panel_3`), `c_head000_jnt`.
- Groups: `grp_<part>_<sub>` (`grp_legs_hips_undergarment_male`).
- Numbered series: `antenna_extend_1..4`, `gun_left_cable_2`, `bullet_3_scale`, `banner_02`.
- Damage parts: `arm_1_end_damage_broad_1`; aim helpers: `aim`, `aim_pilot_head`.
- Side/position affixes: `l_`/`r_`, `_left`/`_right`, `front`/`back`, `top`/`bottom` (`l_front_engine_pitch`,
  `stringwrangler_r`).
- Faction/biome prefixes in mesh names: `se_`, `il_`, `cy_`, `bug_`, `habs_`, `colony_`.

## Ruled out
Nothing yet.

## Open leads
1. **Unit-leaf mesh names:** for every unit with unnamed nodes whose 64-bit name is known, `g_<leaf>` and
   `g_<leaf>_{LOD1,LOD2,LOD3,shadow,shadow_LOD1,shadow_LOD2,shadowmesh}`, plus the leaf's pieces (drop the faction
   prefix or the `_01` number). Very few candidates per unit, so hits are near-certain; check them against that
   unit's own node hashes only (pairs from `bin/unitbones.exe`), which keeps the chance tiny.
2. **Siblings of bones-file names:** numbered series (`antenna_extend_1..4` → `_5.._12`, `_01`/`_1` spellings),
   `_LODn`/`_shadow` variants of every named `g_` node, left/right/front/back swaps of named nodes, per unit.
3. **Shared rig names** (the 189 hashes in 10+ units): joint vocabulary from HD2SDK `bonehash.txt` and the named
   nodes × side affixes × numbers.
4. **gputhin** with the ~25k known node names split into tokens as the vocabulary (prefix × middle × suffix), against
   the `bone` targets of one unit family at a time.

Every 32-bit hit needs a chance check (AGENTS.md rule 5): merge with `merge-thin --tried N` (N = candidates per
target), and use `--confirmed` only when a second hash or the unit's own structure confirms it. namehash hits on
`bone` targets go to `work/hd2/context/thin32-probable.tsv`, never straight into the index: with ~15k targets and
37M strings per round, many of them are chance.
