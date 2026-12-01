# Packages

Status: open (videos and mission packages have leads)
Targets: `package` resources: **215** unnamed (3,417 of 3,632 named).

## Known patterns
- **Boot resource `0x7056bc19c69f0f07` (`hash_lookup`) maps each source resource to its package:** stamp level →
  `packages/generated/stamps/<leaf>[/<faction>]`; region → `regions/region_<x>_shared[/bugs|/cyborg|/desert|/illumin]`
  (the Illuminate variant is truncated to `/illumin`); scenario id → `scenario_settings/<leaf>`; location group →
  `location_groups/<group>[/<faction|biome>]`; entity-delta add_path → `deltas/<leaf>`.
- `packages/generated/deltas/<leaf>`: attachments (unit leaf), `paint_scheme_*`, vehicle skins `<vehicle>_<colour>`
  (each holds exactly that skin's LUTs), ammo `ammo_<pistol|rifle|shotgun|rocket>_<calibre>_<abbr>[_alternate]`.
- game.dll tables: video records `{id, type, bk2, package}` with id = thin32(first word) << 32 | thin32(leaf);
  terrain projectors `packages/content/[minimap_]<x>_projector`; `base_environments_override_se_corp_<corp>`.
- Kits are irregular: `armor_kits/mechpilot_cape_01`, `armor_kits/armorset_super_warbond_7_2` (kit id
  `armor_super_warbond_7_2`).

## Ruled out (plants found)
- Zones (87 + 81 faction variants): `packages/{generated,content,}/<1–2 folder words>/<prefix>/<leaf>` (3.9e13).
- Kits: `armor_kits/` + 4 words of 513 kit/set/loc tokens (gpusolve 6.9e10), `armorset_`/`helmetset_` forms.
- Videos: prefixes × 34k × 34k × 3k words. Missions/objective audio: 2–3 words.

## Rules
`other.py` `gen_packages2` (P1–P7).

## Open leads
1. Videos (6): leaf thin32s known (45b2c360, cd18db90, 156014ed, e8fc297b, 0ee8e3d3, 8cd21628).
2. Mission packages: game.dll slot neighbours (`il_*` between `il_prevent_invasion_foothold` and `il_raise_flag_city`).
3. Kits: 4 kit ids and 3 kit packages are left (`work/hd2/context/armor/kits.tsv`); a cracked thin32 kit id gives
   the package (a 64-bit package hash confirms each).
