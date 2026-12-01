# Games: what is shared, what is per game, and how to add one

The crackers and the loop only need three things from a game:

1. **A hash they know.** Every tool here is built for MurmurHash64A, seed 0, of the resource path without its
   extension, lowercase as the game stores it. That is stock Stingray / Bitsquid. Helldivers 2 and Darktide both
   use it. A game with a different seed or a different hash needs tool changes, not just a profile.
2. **A resource list:** the type hash and name hash of every file in the game.
3. **Known names** to learn folders, words and endings from. More known names means better rules.

Everything else (archives, sizes, game tables, strings from the executable) makes more rules possible but is optional.

## What is in a game folder

```
games/<id>/
  game.json        settings (below)
  sources.json     the public name lists to download (below; optional)
  extract.py       builds work/<id>/snapshot/resources.tsv.gz and work/<id>/targets.tsv from the game
  rules/           rule modules; loop/gpuloop.py runs every .py here except common.py and __init__.py
  names/           index.tsv (recovered names); rejected.tsv (chance matches kept out), created by hand when first needed
  areas/           the search board: one file per area, or a table in README.md
  *.py             optional helper modules next to extract.py (hd2: below)
  data/            optional: game data the rules read (hd2: the data-library tables in data/datalib/<build>/)
  tools/           optional: Go sources of the game's own archive readers, built by build.sh
  vocab/           optional: word lists for searches
```

`loop/paths.py` puts `games/<id>/` and `games/<id>/rules/` on `sys.path`, so a rule module can `import` the game's
helper modules by name.

### game.json

Keys the code reads:

| Key | Read by | Meaning |
|---|---|---|
| `id` | tests | must equal the folder name |
| `build` | `loop/paths.py` | the build the counts were measured on; also names the folder of shipped data (`data/datalib/<build>/`) |
| `install_default` | `loop/paths.py` | where the game usually is; override per machine with `"install"` in `config.local.json` under the game id |
| `data_subdir` | `mine_strings.py extract`; hd2 `extract.py`, `nxa.py` | the folder inside the install that holds the archives |
| `executables` | `mine_strings.py extract` | files scanned for strings (paths inside the install) |
| `scan_install` | `mine_strings.py extract` | `false` when a raw byte scan of the archives is useless (compressed bundles); default `true` |
| `string_dirs` | `mine_strings.py extract` | folders under `work/<id>/` that are also scanned for strings, e.g. a checkout of the game's Lua |
| `path_roots` | `mine_strings.py` | top-level folders of resource paths; the layer-prefix rule leaves them alone |
| `mirror_dirs` | `mine_strings.py` | `[[from, to], ...]`: folder trees that repeat under another root (hd2: `content/` under `content/effects/`) |
| `extract` | tests | path of the game's extract script (checked to exist) |

Informational only (for people; no code reads them): `title`, `engine`, `steam_app`, `hashes` (which hash each kind
of id uses), `resource_lister` (where the file list comes from).

### sources.json

What `scripts/fetch_public_names.py --game <id>` downloads. It writes the files under `work/<id>/public/` and builds
`work/<id>/public/name-hashes.tsv` (`kind<TAB>hash<TAB>name<TAB>source`); every hash is recomputed from the name.
A game without public lists has no `sources.json`.

```json
{"repos": {"<owner>/<repo>": {"host": "github", "pinned": "<commit>", "branch": "<branch>"}},
 "name_files": [["<owner>/<repo>", "<path>"]],
 "pair_files": [["<owner>/<repo>", "<path>"]],
 "dl_files":   [["<owner>/<repo>", "<path>"]],
 "tree_files": [["<owner>/<repo>", "<folder>", "<ending>"]]}
```

| Key | Meaning |
|---|---|
| `repos` | every repo the lists come from. `host` is `github` (default) or `gitlab`. Files are fetched at `pinned` (a commit); with `--latest`, or without `pinned`, at `branch` |
| `name_files` | files with one name per line (`//` and `#` lines skipped); each name gives a `murmur64` and a `thin32` row |
| `pair_files` | files of `<hash> <name>` or `<name> <hash>` lines; only the name is kept, hashed like `name_files` |
| `dl_files` | data-library type names, one per line, hashed with dlsum (`dlsum` rows; hd2 only) |
| `tree_files` | every file of a repo folder with the given ending, downloaded only (not hashed); hd2 uses filediver's `datalibrary/*.go` struct definitions |

Every list is optional except `repos`; a list that fails to download is reported and skipped.

### The resource list

`work/<id>/snapshot/resources.tsv.gz`, tab-separated, with this header:

```
type  name  sha1_main  sha1_stream  sha1_gpu  size_main  size_stream  size_gpu  archives
```

`type` and `name` are 16 hex digits. Only those two are required. Give `-` for an unknown checksum, `0` for an
unknown size and `-` for unknown archives. `archives` is a comma-separated list of the archives (bundles, packages)
that contain the file. Two steps group files by shared archive and do nothing without it: the incremental step's
"archive folder + neighbour name" phase and the sibling solve.

## Helldivers 2 helper modules

Next to `games/hd2/extract.py`:

| File | What |
|---|---|
| `build_snapshot.py` | the snapshot step of extract.py: resource and archive lists, content copies and build metadata from the install, read-only |
| `steam_manifest.py` | reads Steam depot manifests (offline) to tell which files and byte ranges a build changed |
| `nxa.py` | read-only lister and extractor for the NxStorage archives (`data/bundles*.nxa`) |
| `datalib_decode.py` | decodes the data-library tables into named JSON with the build's typelib, and diffs builds |
| `datalib_records.py` | flattens the decoded entities and settings tables into the record cache the rules read |
| `content_rules.py` | exact names read from the unnamed resources' own bytes (objective markers, POI prefabs, physics files); run each round through `rules/content.py` |
| `neighbor.py` | adjacent-field edits over the data-library tables: thin32 names next to known ones (merge with `merge-thin`) |
| `delta_leaves.py` | names entity deltas from their generated package names; run by hand |
| `vocab/` | word lists for searches (`wwise_tokens.txt`: tokens of Wwise names) |
| `tools/` | Go sources of `reslist`, `resdump` and `unitbones`, the archive readers built by `build.sh` |

## What works on each game today

| Step | hd2 | darktide |
|---|---|---|
| Public names, targets, coverage | yes | yes |
| Generic rules (`loop/generic_rules.py`) | covered by its own modules | yes: 106 names |
| Game-specific rule modules | 11 | none yet |
| Incremental string step (`namehash -incr`) | yes | not tried: no string source is set up (no install scan, no Lua checkout) |
| Sibling solve | yes | no: the file list has no archive membership |
| gpusolve, gpuprod and the other tools by hand | yes | yes (same hash); not run yet |
| thin32 names | yes | not measured |

The Darktide numbers come from one hash dump (build 26101089) and CPU-only runs. No GPU job has been run against
Darktide from this repo yet.

## Adding a game

1. **Check the hash.** Take a few names you are sure of from a public list, hash them with
   `python loop/hashlookup.py hash <name>`, and look for the results among the game's file name hashes (after
   `fetch_public_names.py`, `python loop/hashlookup.py --game <id> find <hash>` looks a hash up in the public lists).
2. **`games/<id>/game.json`** and, if public lists exist, **`sources.json`** (both above).
3. **`extract.py`:** write the resource list in the format above, then call
   `python loop/mine_strings.py --game <id> targets`. Reading the archives yourself is the hard part; if a
   community tool already lists type and name hashes, start from its output, as `games/darktide/extract.py` does.
   Copying that file is a good start: it takes the game id from its folder, so the copy needs no edit for that.
4. **Rules:** copy `games/darktide/rules/generic.py` to `games/<id>/rules/` for the generic rules; it also takes the
   game id from its folder, so no edit is needed. Run them:
   `python games/<id>/rules/generic.py gen | bin/hashprobe work/<id>/targets.tsv > hits.tsv`, read the hits,
   then `python loop/mine_strings.py --game <id> merge-hits hits.tsv` (it re-exports the lists in `names/`).
   Repeat until a round finds nothing.
5. **Then the loop:** `python loop/gpuloop.py --game <id>` (add `--no-sibling` without archive membership).
6. Write game-specific modules as you learn the game's naming. `loop/rulelib.py` documents the module commands;
   the Helldivers 2 modules are worked examples of rules that read game tables.

## Bootstrap for a script anywhere in the repo

```python
import os, sys
_d = os.path.dirname(os.path.abspath(__file__))
while not os.path.isfile(os.path.join(_d, 'loop', 'paths.py')):
    _d = os.path.dirname(_d)
sys.path.insert(0, os.path.join(_d, 'loop'))
import paths            # picks the game; adds loop/, games/<id>/ and games/<id>/rules/ to sys.path
```
