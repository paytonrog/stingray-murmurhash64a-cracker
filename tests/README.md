# Tests

Standard-library `unittest`, no installs; pytest also collects them. The tests check invariants and contracts, never
content: no name counts, no specific names, no speeds. Games, rule modules, tools, Go folders and names files are
discovered when the tests run, so they keep passing as names are found and cover new games and tools on their own.

## Running

```
python tests/run.py                 # CPU suite, with a summary of skips and known bugs
python tests/run.py --quick         # skips the names re-hash and the build / vet / PTX tests
python tests/run.py --gpu           # adds the GPU tool tests (needs nvidia-smi; runs through the GPU queue)
python tests/run.py -k engine -v    # a subset, one line per test
python -m unittest discover -s tests -t .      # the same suite without the summary
```

Environment variables (`run.py` sets the first two from its flags):

| Variable | Effect |
|---|---|
| `STINGRAY_TEST_QUICK=1` | skip the slow parts (names re-hash, Go build/vet/test, PTX) |
| `STINGRAY_TEST_GPU=1` | run `test_tools_gpu.py` (also needs `nvidia-smi` on PATH) |
| `STINGRAY_GPUQ=<gpuq.exe>` | the queue the GPU tests go through (default `bin/gpuq.exe`): every run is `<gpuq> -max-min 1 <tool> <args>` |
| `STINGRAY_TEST_BIN=<dir>` | take tool binaries from this folder (CI sets it to `bin` after `build.sh`) |
| `STINGRAY_TEST_NETWORK=1` | let `go build` download modules; otherwise `GOPROXY=off`, and a folder that needs a download is skipped |

**Tool binaries.** A test that needs a tool uses `bin/<tool>.exe` if it is newer than every file of the tool's
sources (and of a local `replace` module such as `tools/cuda`). Otherwise it builds the tool with `go build` into a
temp folder that is deleted when the run ends. The tests never write to `bin/`.

**What they touch.** Nothing in `games/*/names/` or `work/<game>/` is written. The engine test needs a game folder,
because `loop/paths.py` only finds games under `games/`. It creates `games/_testgame_<pid>_<n>/` and
`work/_testgame_<pid>_<n>/` and removes both afterwards, even when the test fails. A later run also removes any that
a killed run left behind. The PTX check writes `tools/<tool>/_test_kernel_<pid>.ptx` and deletes it. Everything
else goes to the system temp folder. Nothing needs the network: a build test that would need a module download
is skipped unless `STINGRAY_TEST_NETWORK=1` (CI sets it).

## Files

| File | Covers |
|---|---|
| `support.py` | discovery, reference hashes (MurmurHash64A, thin32, FNV-1 32, dlsum, written from the published algorithms), tool building, subprocess helpers, the index checker, the temp game |
| `toolcases.py` | the shared tool harness: random product shapes with planted candidates, and the check against the reference |
| `test_hashes.py` | fixed vectors for the reference; the Python hash functions (`loop/hashlookup.py`, and any other found in `loop/`, `scripts/` and `games/<id>/` with its `rules/`), compared with the reference on ASCII and non-ASCII names; raw-byte inputs are covered through the Go tools: the Go tools' hashes through their command lines (hashprobe 64/-thin, namehash product, cpuprod, mitm, lockey, fnvmitm) on edge inputs: empty, every tail length, 255/256/4000 bytes, non-UTF-8 |
| `test_names.py` | every `games/<id>/names/index.tsv`: each line re-hashes, no (kind, hash) twice, nothing from `rejected.tsv`; `murmur64.tsv`/`thin32.tsv` equal the index; `wwise.tsv` ids hash right and are thin32 names of the index; `filediver/*.txt` hold only index names; `scripts/verify.py` passes. Also feeds broken copies to the checker |
| `test_games.py` | each `game.json` and `sources.json` parses and has the keys and types the code reads; `loop/paths.py` resolves each game by `--game` and by `STINGRAY_GAME`; an unknown game is refused; every module imports in a fresh process for every game |
| `test_rules.py` | one test per rule module of every game: `gen` output is well-formed, `gen-batch` (where supported) gives the same candidates on a bounded sample, and a module that needs absent data is skipped with its reason (and then must not write gen-batch products either) |
| `test_engine.py` | a fake game end to end: `mine_strings.py targets`, the generic rules through `hashprobe`, `merge-hits`. Every plant is found and merged, a rejected name stays out, a line with a wrong hash is dropped, the index verifies, and a second round merges nothing. Also checks that `generic_rules.py` count, gen and gen-batch agree |
| `test_tools_cpu.py` | namehash (product, batch), hashprobe, cpuprod, mitm, fnvmitm (raw and thin32-paired), lockey: they find planted names in random shapes (empty strings, one part, single-entry parts, 8/16-byte entries, many lengths, names over 255 bytes, a line over 255 bytes, five parts), report only real product members, each once; target file formats |
| `test_tools_gpu.py` | gpuprod (single product compared with cpuprod, and `-batch`), gpumitm, gputhin (`-single` and group mode), gpusolve (end and `-ends` middle solve), gpukey, gpulen, gpupeel, each on planted inputs |
| `test_build.py` | every Go folder (`tools/*`, `games/*/tools/*`) builds and passes `go vet` (the default analyzers, then `go vet -unsafeptr`, which the default set leaves out); `go test` where there are tests; `build.sh --no-cgo` (and `STINGRAY_NO_CGO=1`) skips the cgo tools; each `kernel.ptx` equals what NVRTC compiles from `kernel.cu` (comment lines ignored). cpuprod is skipped without gcc, the PTX check without NVRTC |
| `test_hygiene.py` | no tracked or new (not ignored) file has a banned term (other projects, earlier implementations; stored only as hashes; multi-word terms also when written with a space, `.` or `/` between the words), a user-profile path, a session id (a UUID next to the word "session", or anywhere in prose: `.md` files and `.py` comments) or a drive-letter path outside `game.json`'s `install_default`. UTF-16 files (with a byte-order mark) are read too |
| `run.py` | runs everything and prints the summary |

**Known bugs** are tests marked `unittest.expectedFailure`, with a `BUG` comment that describes the bug. When a bug
is fixed, the test shows up as an *unexpected success* and the run fails. Then remove the decorator, or the
`KNOWN_BUGS` entry for a rule module in `test_rules.py`.

## Adding things

- **A game:** add `games/<id>/` with a `game.json` (see [docs/GAMES.md](../docs/GAMES.md)). The game-folder, import, names and
  rule-module tests pick it up. Its rule modules are tested one by one. A module that needs data the machine doesn't
  have must print nothing, or exit with a `skipped: ...` line or a missing-file error. The test then skips it.
- **A rule module:** drop it in `games/<id>/rules/`. It gets its own test, `test_<game>__<module>`.
- **A tool:** add `tools/<tool>/` with a `go.mod`. The build, vet and go-test checks cover it. To check that it
  finds names, add a test in `test_tools_cpu.py` or `test_tools_gpu.py` built on `toolcases.product_cases()` and
  `toolcases.check()`, and get the binary with `support.tool('<tool>')`. GPU runs go through
  `support.run_gpu()`, which uses the queue.
- **A hash implementation in Python:** a top-level `murmur64`, `thin32`, `fnv1_32` or `dlsum` (or `<name>_hex`)
  function in `loop/`, `scripts/` or `games/<id>/` is found and compared with the reference automatically.
