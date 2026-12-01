# Super Destroyer / hangar

Status: exhausted (no seed anywhere in the game data)
Targets: unnamed units, markers, holo buildings, screens and base-colour textures of the ship and hangar
(`content/env_ship/...`, `content/fac_super_earth/...`).

## Known patterns
- Asset-folder textures whose stem is a token run or reordering of the asset folder's words (rule TOKRUN in
  `textures.py`).
- Hangar prefabs `env_ship/prefabs/hangar_static` and `hangar_dynamic`, and `ship_hub`, reference ~60 unnamed units.

## Ruled out (plants found)
- Remaining heads, markers, holo buildings, screens and base-colour textures: every folder × word shape tried;
  hangar units under each prefab neighbour's folders with English and common folder words.

## Open leads
- Needs an outside path (a patch that names a neighbour, or a new data source). Dictionary words are untried.
