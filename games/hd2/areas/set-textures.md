# Remaining armor-set textures and materials

Status: open
Targets: unnamed textures/materials of the armor sets: **63** textures / **21** materials (unnamed textures and
materials in the archives of the armor and helmet kits, `work/hd2/context/armor/kits.tsv` package = archive id, kit
LUTs excluded: those are in armor-luts.md).

## Known patterns
- Part-first, fused words (`warmachine_armor_*`, `vipercommando_*`), weight-first, British `armour`, `id_<base>_<part>_array`,
  `pattern_mask_<part>__array`, typos (`undergament`, `undergarmet`).
- Retool kits: `<set>_armor_retool_{helmet,shoulder}{_nac,__array}`, `m_<set>_retool_<part>_standard`.
- Reordered folder words: `generic_military_medic/textures/military_generic_medic_<part>`.
- `warbond` → `store`, zero-padded: `super_warbond_10_1/textures/super_store_10_01_<part>`.
- Parent-set word with a tag after the part: `federation_variant_medium/textures/veteran_{helmet,shoulders}_alt__array`.
- Real finds come as a `_nac` + `__array` pair: pair review lines by stem.

## Ruled out (plants found)
- Set base + [part] + ≤8 solved (300 / 3k / 15k middle words); unknown base + part last; part first; parent stem +
  tag; retool/reskin/retex/v2/variant/alt tags with 2–3 brute chars before the base; B-01 variation tag and folder;
  shared gib/hellpad/kit textures under 1,429–2,641 folders; LUT/skin shapes. gputhin 30.3G slot names (≈ chance).

## Rules
`armor.py` set_textures, set_textures2, set_retool, pieces.

## Open leads
experimental (12) + _variant (6), dune_strider (14), standard_medium B-01 variations (13 + 13 materials),
chem_trooper_alt (9), eradicator (5), battle_hardened_variant (4), combat_engineer_fire (4), federation_variant base
textures (2): find each variant set's parent-style word (as `veteran`), then `<word>_<part>_alt*`.
