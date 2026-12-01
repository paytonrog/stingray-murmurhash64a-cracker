# Wwise names

Status: open (the cheap leads are used up; the rest needs a GPU port of `fnvmitm`)
Targets: 21,024 Wwise ids (FNV-1 32 of the lowercase name), each paired with the Stingray thin32 of the same name in
the game's hash lookup, so every hit is confirmed by two hashes. **14,985** unnamed (6,039 named,
`games/hd2/names/wwise.tsv`).

Id list: `python games/hd2/extract.py --only wwise` writes `work/hd2/wwise_ids.tsv` (`<decimal id><TAB><thin32 hex>`,
the targets format of `tools/fnvmitm` and of `scripts/export_names.py --wwise-ids`). Source: the `hash_lookup`
resource `b9ee36888ef19818` (type hash `e3f2851035957af5`), kept in the snapshot's `content/` by the snapshot step.
Its main part is a u32 count (65,536) and then table 0: that many u64 slots, each `wwise id << 32 | thin32` (0 =
empty); 21,024 slots are filled. A second table of the same shape follows (not used).

## Known patterns
- Stems: every leading part of a known name up to an underscore (`wep_melee_hand_axe_`) × known word × known ending
  — the most productive shape.
- Weapon switch/state values: `_NN_[_]<class>_<codename>` (`_08__primary_ma5c_assault_rifle`,
  `_07__support_double_freedom`, `_22_melta_mine`), also under `set_state__player_equipped_weapon_` + value.
  Codename spellings vary (`smg72_pummeler`, `sta52`, `ar_19_liberator`).
- `support_<designation>_<name>_{draw,drop,holster,pickup,firemode_select}` (`support_mg_101_heavy_machinegun_*`).
- State groups: `group__value`, `_group__none`, `set_state__group_value`.

## Vocabulary
`games/hd2/vocab/wwise_tokens.txt`: the tokens of the named Wwise names, one per line, for `tools/fnvmitm` parts
(stems, middle words, endings).

## Ruled out
- Stems × word × word × ending with `fnvmitm` (CPU) — almost nothing (the two-unknown-word middle is used up)
- `wep_` + 1–7 letters + weapon ending — nothing new
- Bank names `content/audio/[us/]<stem><chunk>_<chunk>` vs resource targets — 5.4e12, 0 hits

## Notes
- 226 of the 244 hit-effect audio events are named (thin32); used as effect names they found no particles
  (see particles.md). A GPU FNV-1 tool would also confirm thin32 events (an independent second hash).

## Open leads
1. A GPU port of `fnvmitm` (estimated 30–50× over the CPU `fnvmitm`): stems × one unknown 6–8 character
   word × known ending; full `[a-z0-9_]` strings up to 10 characters.
2. Bank structure: unnamed Stop/Set events pointing at the same object as a named Play event predict `_stop`,
   `_loop_stop` and state siblings.
3. Feed weapon codenames from new resource names into the switch family.
4. One seed per family that has none yet (RTPCs, buses, mix states).
