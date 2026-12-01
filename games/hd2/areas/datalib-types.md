# Data-library type names

Status: open (string-mined names are in; the CamelCase search has not been run)
Targets: 167 data-library type-name hashes with their exact name length (from
[hd2-hash-cracker](https://github.com/xypwn/hd2-hash-cracker) `stdlib/target_datalib.txt`, `hash##length`, BSD-3):
**27 named, 140 open**. Hash: `dlsum` in loop/hashlookup.py (djb2 from 5381, minus 5381, 32-bit).
Named: [`games/hd2/names/dl-type-names.txt`](../names/dl-type-names.txt) holds 38 names recovered from game strings
(hash and exact length both match); 27 of them are in the 167 targets, the other 11 name types and enums of the
current typelib that are not in that list. All 38 are also in filediver's `hashes/dl_type_names.txt`.

## Known patterns
CamelCase type names: `GuardForceDetectorComponent`, `HitReactDirection`, `IlluminateAttackShipComponentData`,
`ObjectivePreventInvasionSiteComponent`, `FilmableComponent`, `MountFiringComponent`. Common words: Component,
Data, Settings, Objective, Type, Direction. A component type usually comes with `<Name>Data`.

## Open leads
1. CPU search with the exact length as a filter: CamelCase words from game strings and known type names, 2–5
   words, keep only candidates of the target's length. The GPU tools are MurmurHash-only.
