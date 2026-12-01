# Search areas

One file per area. A coordinator assigns areas; a name agent reads its file first and updates it when it stops.

| Area | Status | Unnamed (build 26568081) | File |
|---|---|---|---|
| Armor LUTs (per set, defaults, capes, presets, patterns) | open | 34 set LUTs, 2 defaults, 9 cape-kit textures, 64 presets (patterns complete) | [armor-luts.md](armor-luts.md) |
| Animations and state-machine names | open | 3,087 of 10,855 animations, 3,203 of 6,826 states | [animations.md](animations.md) |
| Packages | open | 215 of 3,632 | [packages.md](packages.md) |
| Remaining armor-set textures | open | 63 textures, 21 materials | [set-textures.md](set-textures.md) |
| Wwise names | open | 14,985 of 21,024 ids | [wwise.md](wwise.md) |
| Unit bone/node names (thin32) | open | 15,080 of 40,548 hashes | [bones.md](bones.md) |
| Data-library type names | open | 140 of 167 | [datalib-types.md](datalib-types.md) |
| Particles and effects | exhausted (needs a folder seed) | 1,465 of 3,062 particles | [particles.md](particles.md) |
| Stamps and levels | exhausted | 70 of 1,917 levels | [stamps-levels.md](stamps-levels.md) |
| Model placement (known leaf, unknown folder) | exhausted | ~435 units (772 units unnamed in total) | [placement.md](placement.md) |
| Weapon files | exhausted | 227 in the weapon archives | [weapons.md](weapons.md) |
| UI textures | exhausted | 718 textures, 563 materials | [ui-textures.md](ui-textures.md) |
| Rock-variant materials | exhausted | 543 | [rocks.md](rocks.md) |
| Super Destroyer / hangar | exhausted | — | [ship.md](ship.md) |

Counts: unnamed = not in this repo's index (`games/hd2/names/index.tsv`) nor in the public lists
(`work/hd2/public/name-hashes.tsv`), over the build's resource list (`work/hd2/snapshot/resources.tsv.gz`), the
same test `loop/mine_strings.py targets` uses; each area file says which subset it counts. The overall count is in
the top-level README.

"Exhausted" means every lead with a seed was tried (each search re-found its plant); the area reopens when a new
seed turns up: a named neighbour, a patch, or new vocabulary. **Real dictionaries** (`scripts/fetch_wordlists.py`)
find names that word lists built from known names cannot; most "exhausted" areas have not been retried with them.

Not written up as its own area: the brute force of short leaves (every known folder + a leaf of 1-6 characters
from `[a-z0-9_]`, and up to 8-9 characters in a few folders of short-named files). Treat short whole leaves as
tried: brute-force pieces belong inside a known shape (docs/agents/NAME-AGENT.md).

## Template

```
# <Area>
Status: open | claimed (by whom) | exhausted (why)
Targets: what the unnamed hashes are and how to list them; counts.
Known patterns: folder and leaf shapes, with real examples.
Ruled out: shape — candidate count. Every line is a search that re-found its plant and found nothing else.
Open leads: concrete next searches, best first.
```
