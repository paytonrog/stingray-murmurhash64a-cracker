# Darktide search areas

Build 26101089. 240,910 of 297,942 files named (80.9%), counting the public dictionaries plus this repo's 106
names (`work/darktide/coverage.tsv`, written by `python games/darktide/extract.py coverage`). Nothing here has had a
GPU job yet; only the generic rules have run, on the CPU.

| Area | Status | Unnamed | Notes |
|---|---|---|---|
| Materials | open (not started) | 19,519 of 26,133 | the largest gap; 27,203 textures are named |
| Textures | open (not started) | 12,913 of 40,116 | |
| Wwise streams | open (not started) | 9,198 of 151,112 | |
| Animations | open (not started) | 7,093 of 25,005 | |
| Units | open (not started) | 5,860 of 14,964 | |
| Packages | open (not started) | 1,247 of 15,759 | |
| Type `0x23ee957dd4b1bb94` | open | 512 of 512 | the type name itself is unknown |
| Wwise events, particles, bones, state machines, levels, shading environments | open (not started) | 643 together | |
| Flow, IES, vector fields, Lua, plugin | open (not started) | 47 together | |

## Done

- **Generic rules** (`rules/generic.py`, the rules of `loop/generic_rules.py`): ~13.5M candidates a round, about
  8 s on the CPU (example timing); run until a round found nothing.

## Open leads

- **Material names from texture names.** In Helldivers 2 a material and its textures predict each other
  (`<material folder>/textures/<material without m_>_<suffix>`). Untested here. Measure the pattern on the named
  materials first.
- **Archive membership.** limn's hash dump lists files without their bundles. With bundle membership in the
  resource list (the `archives` column), the sibling solve and the archive phase of the incremental step would run.
  Either extend the dump or read `bundle_database.data`; neither has been tried.
- **A string source.** The incremental step multiplies strings found in game files with known folders. Nothing is
  set up for Darktide: the bundles are compressed, so a raw scan finds nothing. Put a checkout of the game's Lua
  under `work/darktide/lua-source/` (game.json already lists that folder) and run
  `python loop/mine_strings.py --game darktide extract`. Untested.
- **gpusolve from named siblings** in the same folder, by hand, on the materials.
- **thin32 names** (node, bone, event ids): not looked at for this game.

## Template

Copy `games/hd2/areas/README.md`'s template for a new area file: what it covers, status, ruled out (shape and
candidate count), open leads.
