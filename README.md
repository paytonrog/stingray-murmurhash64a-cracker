# stingray-murmurhash64a-cracker

Tools and a search loop for recovering **resource names of Stingray (Bitsquid) engine games**, with the names
recovered so far. Two games are set up: **Helldivers 2** and **Warhammer 40,000: Darktide**.

Stingray games refer to every resource by a hash of its name: `content/fac_helldivers/armor/.../torso` is stored
only as a 64-bit number. Extractors and mod tools show a raw hash for every resource whose name nobody knows. This
repo guesses paths, checks them against those hashes, and keeps what matches.

Both games use the same hash (MurmurHash64A, seed 0, of the path without its extension), so the crackers and the
search loop are shared. Some things are referred to by a **thin32** hash instead: the top 32 bits of the same 64-bit
MurmurHash64A, used for bones, material slots, state-machine states and events, and localization keys. What differs
per game is in `games/<id>/`: how to list the game's files, where the public name lists are, and the search rules.

**This repo is agent-first.** Most of the guessing is done by groups of AI agents, each searching one area, with a
coordinator. Agents (and people) start at [AGENTS.md](AGENTS.md).

**Platform: Windows; run from Git Bash.** `build.sh` is a bash script, and the GPU tools and the GPU queue are
Windows programs.

## Games

| | Helldivers 2 (`hd2`) | Darktide (`darktide`) |
|---|---|---|
| Build measured | 26568081 | 26101089 |
| Files named | 69,819 of 81,683 (85.5%) | 240,910 of 297,942 (80.9%) |
| Recovered here | 37,999 names + 15,300 thin32 | 106 names (the generic rules) |
| File list from | the archives, read directly (`reslist`, built from `games/hd2/tools/`) | a hash dump made with [limn](https://github.com/manshanko/limn) |
| Public lists | filediver, HD2SDK, Helldivers2-Hashlist | qasikfwn's Bitsquid Blender Tools dictionaries |
| Rules | 11 modules (`games/hd2/rules/`) | the generic rules (`games/darktide/rules/generic.py`) |
| Search board | [games/hd2/areas/](games/hd2/areas/) | [games/darktide/areas/](games/darktide/areas/) |

"Files named" counts public lists plus this repo's names, per resource (type + name hash), as the extract step
prints it. `scripts/blocktool.py` prints a smaller `unnamed resources` number: it counts distinct name hashes, so a
name shared by several types (a unit and its physics) counts once. Pick the game with `--game <id>` on any script (default
`hd2`), with `STINGRAY_GAME`, or with `"game"` in `config.local.json`. Adding a third game: [docs/GAMES.md](docs/GAMES.md).

## The names

Per game, in `games/<id>/names/`:

| File | What |
|---|---|
| `index.tsv` | `kind<TAB>hash<TAB>name<TAB>source` (kind `murmur64` or `thin32`): the master list every tool reads and merges into |
| `rejected.tsv` | names judged to be chance matches (kind, hash, name, reason). Created by hand when the first one is rejected; the next merge removes them from the index and every merge keeps them out |
| `murmur64.tsv`, `thin32.tsv`, `wwise.tsv` | (hd2) the index exported per hash kind (`scripts/export_names.py`); every merge re-exports them. `wwise.tsv` takes its ids from `work/hd2/wwise_ids.tsv`, which the extract step writes from the game's hash-lookup resource |
| `dl-type-names.txt` | (hd2) data-library type and enum names recovered here |
| `filediver/` | (hd2) the names filediver's lists don't have yet, in its format |

A full 64-bit match found by a normal search is practically certain. Two kinds of match are **not**: a thin32
match, and a 64-bit match whose last bytes were *solved* by gpusolve (any beginning has a solution, so the only
evidence is whether the solved bytes read as a name). Both go through extra checks before they are merged; see
[docs/READING.md](docs/READING.md). Names are merged with `python loop/mine_strings.py merge-hits` (64-bit lines
only; it refuses 32-bit lines) or `merge-thin --tried N [--confirmed]` (thin32), which re-export the lists above on
their own. `python scripts/verify.py` checks the index (every row re-hashes) and that the exported lists match it.
To hash a name or look up a hash: `python loop/hashlookup.py hash <name>`, `python loop/hashlookup.py find <hash>`
(`find` and `grep` search the repo's names and the public lists, and say which one matched).

The community's public lists aren't copied here. The rules use them as vocabulary, so download them once:

```
python scripts/fetch_public_names.py --game hd2          # -> work/hd2/public/name-hashes.tsv
python scripts/fetch_public_names.py --game darktide
python scripts/fetch_wordlists.py --game hd2             # optional: English and colour word lists -> work/hd2/wordlists/
```

## The tools

All of them work on any game that names files with MurmurHash64A, seed 0, except the two Helldivers 2 archive
readers at the end.

| Tool | Hash | What it does |
|---|---|---|
| `gpuprod` | MurmurHash64A | GPU brute force over the product of word lists (every concatenation of one line from each list); ~2e11/s (200 GH/s) on an RTX 4090 |
| `cpuprod` | MurmurHash64A | the same search on CPU threads (C + AVX2), for a machine without a free GPU |
| `gpumitm` | MurmurHash64A | GPU meet-in-the-middle for huge products against few targets |
| `gpusolve` | MurmurHash64A | solves the last 1–8 bytes of a name from its known beginning instead of guessing them; also solves a gap before a known ending |
| `gpulen` | MurmurHash64A | solves one or two unknown gaps shared by several names of different lengths |
| `gpupeel` | MurmurHash64A | sibling names of equal length that differ in two blocks |
| `gputhin` | thin32 | GPU product search for thin32 names, confirmed by a second hash where possible |
| `gpukey` | thin32 | GPU sweep of short strings around a known prefix or suffix; no second-hash confirmation |
| `lockey` | thin32 | localization key pairs (`<core>_name` / `<core>_desc`) |
| `fnvmitm` | FNV-1 32 (Wwise) | CPU meet-in-the-middle for Wwise event names |
| `namehash` | MurmurHash64A | CPU product search and the incremental "strings × known folders" step |
| `hashprobe` | MurmurHash64A | checks a stream of candidate names (stdin) against a target list |
| `gpuq` | | a small GPU queue with per-job time limits, so several searches can share one GPU |
| `mitm` | MurmurHash64A | CPU reference for gpumitm |
| `reslist` | | (hd2) lists the resources of given types from the game's archives (sources in `games/hd2/tools/reslist/`) |
| `resdump` | | (hd2) writes the raw data of listed resources to a folder (sources in `games/hd2/tools/resdump/`) |
| `unitbones` | | (hd2) prints every unit's bone/node name hashes (thin32; sources in `games/hd2/tools/unitbones/`) |

Build from Git Bash with Go 1.25+. The GPU tools are pure Go and use CUDA through the NVIDIA driver, so they need
an NVIDIA GPU and nothing else installed; only `cpuprod` needs gcc on PATH (e.g. `scoop install gcc`):

```
./build.sh            # all tools into bin/
./build.sh --no-cgo   # all but the cgo tools (cpuprod), without gcc; or STINGRAY_NO_CGO=1
```

How to use them, how to shape a search so it runs fast, and what each tool prints: [docs/TOOLS.md](docs/TOOLS.md).

## Setup and the search loop

Python 3.9+ with the packages in [requirements.txt](requirements.txt)
(`python -m pip install -r requirements.txt`); the tests need only the standard library.

Machine settings go in `config.local.json` in the repo root (gitignored). Set your install folder before the
extract step; the Darktide hash dump can go here too. Every key is described in the docstring of
[loop/paths.py](loop/paths.py):

```json
{"game": "hd2",
 "hd2":      {"install": "<Steam library>/steamapps/common/Helldivers 2"},
 "darktide": {"install": "<Steam library>/steamapps/common/Warhammer 40,000 DARKTIDE",
              "hash_dump": "<folder>/hashes.bin"}}
```

Without it, the `install_default` of `games/<id>/game.json` is used. `STINGRAY_CONFIG=<file>` reads another config
file instead. Older configs with `install` or `decrypted_dll` at the top level get a warning: those keys belong under
the game (`"hd2": {...}`).

Two environment variables point the scripts at other tool folders: `CRACKER_BIN=<dir>` (where the built tools are;
default `bin/`) and `GPUQ_DIR=<dir>` (gpuq's queue folder; default the folder holding `gpuq.exe`). Set `GPUQ_DIR` to
one folder in several clones or workspaces so they all share one GPU queue.

Helldivers 2:

```
./build.sh
python scripts/fetch_public_names.py --game hd2
python games/hd2/extract.py                    # work/hd2/ from your install (~20+ minutes, most of it the strings
                                               # step, which scans the whole install; close the game first)
python loop/gpuloop.py --game hd2              # rounds of every rule module + the incremental step, until dry
```

Darktide (the loop flow below is **untested**: no full loop or GPU run has been made against Darktide from this
repo yet):

```
./build.sh
python scripts/fetch_public_names.py --game darktide
limn -i "<Darktide>/bundle" --dump-hashes      # limn, built from source; writes hashes.bin. Run it in a folder
                                               # without a dictionary.txt
python games/darktide/extract.py --hash-dump hashes.bin
python loop/gpuloop.py --game darktide --no-sibling
```

- `loop/gpuloop.py` runs the rules in `games/<id>/rules/` round after round on the GPU through `bin/gpuq.exe`: big
  jobs in resumable slices, and each round's small jobs (up to `--cpu-max`, 5e9 candidates) collected into one
  `gpuprod -batch` (run on the CPU with `namehash batch` only when the whole batch is at most `--cpu-batch-max`, 1e8).
  Only the new candidates of a rule whose inputs grew are tried. A canary checks gpuprod, `gpuprod -batch` and
  `namehash batch` find a known name before each run. New names are merged into `games/<id>/names/index.tsv` and the
  lists re-exported once per round. The loop exits 3 when a rule's generator failed (the last line names it); a
  `gen-batch` module's stdout is kept in `hits/r<N>-gen-<module>.tsv.genout`.
- **Budget:** the loop stops after `--budget-min` minutes of wall time (default 120). Each GPU slice is planned at
  `--slice-min` minutes of GPU time (default 9) and capped at `--job-min` (default 15); a slice is also capped at the
  time left in the budget (logged as CAPPED), and no slice starts once the budget is spent. Unfinished jobs resume on the next
  run.
- After the big jobs the loop runs the **sibling solve** (`loop/sibling_step.py`): for each unnamed file it takes
  the named files that share an archive with it and solves 1–10 free characters between their beginnings and
  endings. It needs to know which archive each file is in, which the Darktide file list does not give yet
  (`--no-sibling` there).
- `scripts/review_queue.py` turns gpusolve's review files and the sibling queue into a reading queue for LLM
  readers: [docs/READING.md](docs/READING.md).
- Every location is in `loop/paths.py`.

### Tests

```
python tests/run.py              # CPU suite: hashes, names files, games, rule modules, engine, tools, build
python tests/run.py --quick      # without the names re-hash and the Go build / PTX checks
python tests/run.py --gpu        # also the GPU tools, through the GPU queue (STINGRAY_GPUQ, default bin/gpuq.exe)
```

The tests find games, rule modules and tools on their own and check contracts, not content, so a new game or tool is
covered without touching them. What each file covers and how to add one: [tests/README.md](tests/README.md). CI
runs the CPU suite on Windows (`.github/workflows/tests.yml`).

## Layout

```
tools/                 crackers (any game)            build.sh -> bin/
loop/                  the engine: gpuloop, mine_strings (targets, incremental step, merge), sibling_step,
                       generic_rules, rulelib, hashlookup, paths
scripts/               verify, export, fetch lists, review queue, small helpers
games/<id>/            game.json, sources.json, extract.py, rules/, names/, areas/
games/hd2/             also: helper modules, data/ (the data-library tables in data/datalib/<build>/), tools/
                       (reslist, resdump, unitbones), vocab/
docs/                  TOOLS.md, GAMES.md, READING.md, agents/
work/<id>/             everything generated (gitignored)
```

## Credits

- Code dependency for Helldivers 2: [filediver](https://github.com/xypwn/filediver) (BSD 3-Clause). The two archive
  readers in `games/hd2/tools/` are built on its Go packages, and the data-library decoder takes field names from
  its struct definitions.
- Python packages: [capstone](https://github.com/capstone-engine/capstone) (BSD),
  [pefile](https://github.com/erocarrera/pefile) (MIT), [python-lz4](https://github.com/python-lz4/python-lz4)
  (BSD, optional).
- Word lists fetched by `scripts/fetch_wordlists.py` (downloaded, not re-hosted):
  [dwyl/english-words](https://github.com/dwyl/english-words) (Unlicense),
  [meodai/color-names](https://github.com/meodai/color-names) (MIT), and the
  [xkcd colour survey](https://xkcd.com/color/rgb.txt) (CC0).
- Helldivers 2 name lists this work started from: [filediver](https://github.com/xypwn/filediver) (xypwn,
  RiderAnton and contributors), [HD2SDK Community Edition](https://github.com/Boxofbiscuits97/HD2SDK-CommunityEdition),
  [Helldivers2-Hashlist](https://github.com/HW12Dev/Helldivers2-Hashlist),
  [hd2-name-db](https://github.com/dtzxporter/hd2-name-db), [Hellextractor](https://github.com/Xaymar/Hellextractor).
- Darktide: [limn](https://github.com/manshanko/limn) (manshanko) for reading the bundles, and qasikfwn's
  dictionaries in [Bitsquid Blender Tools](https://gitlab.com/qasikfwn/bitsquid-blender-tools).
- Prior cracking work: MurmurHash64A modes in [hashcat](https://hashcat.net/hashcat/) 7.0 (`-m 34201`, `-m 34211`),
  and [hd2-hash-cracker](https://github.com/xypwn/hd2-hash-cracker).

## License

BSD 3-Clause, see [LICENSE](LICENSE). The names are facts and free to use; a credit is appreciated.
