# The cracking tools

This guide covers the programs in `tools/` (built into `bin/`) and the few scripts that work directly with their
output. Each section takes its usage, flags and behaviour from the tool's source; the header comment at the top of
each `main.go` is the reference when this guide and the code disagree.

## What the tools are for

A Stingray game stores every resource name only as a hash: MurmurHash64A with seed 0 of the path without its
extension, for example `content/fac_helldivers/armor/.../torso`. A **target** is such a hash whose name is not known
yet. The tools generate candidate names, hash them, and report the candidates whose hash is a target. A reported
name whose full 64-bit hash matches is called a **hit**.

Some resources are referred to by a **thin32** hash instead: the top 32 bits of the same MurmurHash64A. Helldivers 2
also uses Wwise ids for sounds, which are FNV-1 32 hashes of the lowercased name.

Most tools search a **product of word lists**: you give several part files, one string per line, and the tool tries
every concatenation of one line from each part, in order. With parts `{a/, b/}`, `{x, y}` and `{_1, _2}` the
product is `a/x_1, a/x_2, a/y_1, ..., b/y_2`. A line `<empty>` stands for the empty string. The first parts together
form the **beginning** (or prefix) of a name, and the last part is the **last part** (or suffix list).

The tools differ in how much of the name they guess and how much they compute:

- **Brute force** (`gpuprod`, `cpuprod`, `gputhin`, `namehash product`): every candidate is hashed.
- **Meet in the middle** (`gpumitm`, `mitm`, `fnvmitm`): every step of the hash can be undone, so the beginnings are
  hashed forward, the targets are run backward through the endings, and the two meet in the middle. This costs about
  (beginnings + targets x endings) instead of beginnings x endings.
- **Solving** (`gpusolve`, `gpulen`, `gpupeel`): the unknown bytes are computed from the target instead of
  being guessed.
- **Short sweeps** (`gpukey`, `lockey`): every short string over a character set, for 32-bit ids.

Every tool re-hashes what it reports with the full hash, so a reported 64-bit hit is a real preimage of the target.
Whether it is the *real name* is a separate question for the solvers and for 32-bit hashes (see each section and
[READING.md](READING.md)).

Hits go into the game's name index with `python loop/mine_strings.py --game <id> merge-hits <file>` (64-bit lines
in the form `kind<TAB>hash<TAB>name`, 16 hex digits) or `merge-thin` (thin32 lines, see
[Merging thin32 hits](#merging-thin32-hits)). merge-hits refuses 32-bit (8-hex) lines, names the merge-thin command
to use instead, and exits with status 1 when it refused any. Every merge that changes the index re-exports the
friendly lists (`names/murmur64.tsv`, `thin32.tsv`, `wwise.tsv`, and `names/filediver/` where that folder exists) on
its own; `--no-export` skips that. `python scripts/verify.py --game <id>` checks the index (format, kind, no
duplicates, every row re-hashes) and that the exported lists match it: `murmur64.tsv` and `thin32.tsv` hold exactly
the index's names, `wwise.tsv` only thin32 names of the index. It exits 0 when all is well, 1 on a bad line, 2 on a
usage error.

### Platform

Windows only; run the tools and scripts from Git Bash.

- **The GPU tools** (`gpuprod`, `gputhin`, `gpusolve`, `gpukey`, `gpulen`, `gpupeel`, `gpumitm`) run on **Windows
  with an NVIDIA GPU**. They are pure Go and call the CUDA driver (`nvcuda.dll`, installed with the NVIDIA driver)
  through `tools/cuda`. Their kernels are embedded as PTX, so no CUDA toolkit is needed to build or run them.
  NVRTC (NVIDIA's runtime compiler library) is needed only to recompile a kernel after editing it.
- **`gpuq`** uses Windows job objects and runs on Windows only.
- **`cpuprod`** and the CPU tools (`namehash`, `hashprobe`, `mitm`, `fnvmitm`, `lockey`) do not use the GPU.

### Targets files

Most tools read targets as `kind<TAB>bits<TAB>hash` lines, for example `work/<game>/targets.tsv`, which
`loop/mine_strings.py targets` writes. `kind` is where the hash comes from (`resource`, `sm_state`, `entity`,
`field:<name>` for 64-bit; `zone`, `bone` for 32-bit), not the resource type: to keep one resource type, join the hashes with the game snapshot's
`resources.tsv.gz`, whose type column is the hash of the type name (`python loop/hashlookup.py hash texture`).
`bits` is `64` or `32`, and `hash` is 16 or 8 hex digits. The 64-bit tools take the `64` lines and also accept bare 16-hex-digit lines. `namehash` and
`hashprobe` read both bit sizes; they skip blank lines and `#` lines, take a bare 16-hex line as a 64-bit target of
kind `resource`, and stop with an error (and the line number) on any other line with fewer than three columns or
with a hash that is not hex. gpuprod, cpuprod and gpusolve skip hash 0 as a target (it is the hash of the empty
name); gputhin searches thin32 target `00000000` like any other.

`bone` targets (hd2) are the unnamed bone/node name hashes of every unit, from `work/hd2/unit_bone_hashes.txt` (one
8-hex hash per line, all of them, named or not; written by `python games/hd2/extract.py --only bones` with
`bin/unitbones.exe`). There are tens of thousands of them, so a 32-bit hit on one is often chance: namehash hits on
`bone` targets go to the probable file (`work/<game>/context/thin32-probable.tsv`), never straight into the index,
and every other search on them needs the chance check of `merge-thin --tried N` (see games/hd2/areas/bones.md). The
same step writes `work/hd2/unit_bones.tsv` (unit, joint pairs); `games/hd2/rules/bones.py run` checks its candidates
against each unit's own joints only, which keeps the chance small enough for the index (gpuloop runs it that way).

**Fewer targets is faster for every tool**, and for gpusolve and gpumitm it is the main cost. Cut the targets file
down to the family you are after (one folder's textures, one armor set's materials).

## Building

From Git Bash, in the repository root:

```
./build.sh                    # the 14 tools plus hd2's archive readers (reslist, resdump, unitbones) into bin/
./build.sh gpuprod gpuq       # only these
./build.sh --no-cgo           # all but the cgo tools (cpuprod), for a machine without gcc (or STINGRAY_NO_CGO=1)
./build.sh kernels            # recompile the GPU kernels: tools/<tool>/kernel.cu -> kernel.ptx (needs NVRTC)
```

- Go 1.25 or newer builds everything. Only `cpuprod` uses cgo and needs gcc on PATH (for example
  `scoop install gcc`; as a convenience, build.sh adds scoop's gcc folder to PATH when it exists).
- `games/<game>/tools/` holds a game's own archive readers (hd2: `reslist`, `resdump`, `unitbones`); build.sh builds them too.
- The `.ptx` files are committed, so `./build.sh kernels` is needed only after editing a `kernel.cu` or a
  `kernel.h`. It runs `python tools/cuda/mkptx.py [tool ...]`, which looks for NVRTC in `NVRTC_DIR`, then in
  `work/_cuda/nvrtc` (install it there with
  `python -m pip install --target work/_cuda/nvrtc nvidia-cuda-nvrtc-cu12`), then in an installed CUDA toolkit
  (`CUDA_PATH`), then in the current Python's packages. `MKPTX_ARCH` (default `compute_61`), `MKPTX_OPTS` and
  `MKPTX_OUT` change the architecture, add options and change the output name, for experiments.
- Windows Defender may scan newly built `.exe` files, which can slow their first run, and it may flag a freshly
  built Go binary as `Bearfoos!ml`, a false positive. An exclusion for the repository's `bin` folder avoids both
  (build.sh's header has the command).

## Shared GPU behaviour

- **Launch length.** Each GPU tool sizes its kernel launches to roughly 0.15 to 0.6 seconds, growing or shrinking
  them as it goes. The display stays responsive, and the Windows GPU watchdog, which resets the driver when one
  launch runs for about 2 seconds, never fires.
- **`CUDA_SCHED`** chooses how the host thread waits for the GPU: `auto` (the default: spin when there are spare
  CPU cores, otherwise yield), `spin` (lowest latency, one core at 100%), `yield`, or `block` (sleep until the GPU
  is done: least CPU, about 0.1 ms more per wait). gpuprod and gputhin set `block` when the variable is unset; at
  their launch lengths it gives the same rate without a busy core.
- **One GPU job at a time.** Two GPU jobs at once slow each other down. Run every GPU job through `gpuq`.
- **Settings are checked.** In every GPU tool (and in cpuprod), an integer environment variable that is set to
  something other than an integer is an error, and so is a block size (`*_LOCAL`, `*_BLOCK`) outside 1 to 1024. A
  switch (`*_STATS`, `GPUSOLVE_NOWARM`) is on for `1` (or `true`, `yes`, `on`) and off when unset, empty or `0` (or
  `false`, `no`, `off`); any other value is an error.
- **Git Bash path conversion.** Git Bash rewrites a command-line argument that starts with `/` into a Windows path
  (`/x` becomes a path inside the Git for Windows install folder) before the program sees it. The tools cannot tell. Set
  `MSYS_NO_PATHCONV=1` for a run whose arguments start with `/`, for example `gpulen -suffix /textures`.

## gpuq: the GPU queue

`gpuq` lets several searches share one GPU: each job waits its turn, runs alone, and releases the GPU.

```
bin/gpuq.exe [-priority] [-max-min N] <command...>     wait for the turn, run the command, release
bin/gpuq.exe status                                    show the running job and the waiting queue
```

```
bin/gpuq.exe bin/gpuprod.exe targets.tsv out.tsv p1.txt p2.txt
bin/gpuq.exe -max-min 10 bash -c "cmd1; cmd2"          several commands under one turn
```

- The flags come before the command. The command's output and exit code are passed through. gpuq's own exit
  codes are 2 (usage), 124 (time limit), 127 (the command could not be started) and 130 (interrupted while
  waiting).
- **Order.** Jobs run in arrival order. While waiting, gpuq prints its position on stderr. `-priority` puts the job
  ahead of every normal waiter (first in, first out among priority jobs); use it for a driver of many short jobs
  such as `loop/gpuloop.py`. The running job is never interrupted.
- **Time limit.** `-max-min N` limits the run time to N minutes (default 30, or `GPUQ_MAX_MIN`; `0` means no
  limit; a value of either that is not a number is a usage error). Time spent waiting in the queue does not count.
  When the limit is reached, gpuq kills the job's whole process tree, prints `gpuq: TIME LIMIT ...`, releases the
  GPU and exits with 124.
- **Process tree.** The job runs inside a Windows job object that is killed when gpuq exits. This catches
  grandchild processes that Git Bash detaches from their parent, and it means that killing gpuq kills its job too.
  Background processes a job leaves behind are killed when it ends.
- **State** lives in the queue folder: the folder holding `gpuq.exe` (`bin/`), or `GPUQ_DIR`.
  - `gpu.lock/` is the lock, taken with an atomic `mkdir`. A plain shell loop
    `until mkdir gpu.lock; do sleep 3; done; ...; rmdir gpu.lock` shares it safely, without taking part in the
    queue order.
  - `gpu.lock/owner` records gpuq's PID and start time, the child's PID and start time, and the command.
  - `gpuq.d/` holds one ticket file per waiting or running job, named by arrival time and PID, so sorted names give
    the order.
- **Crash recovery.** A ticket or lock whose recorded processes are all gone (the PID is dead, or it belongs to a
  newer process with a different start time) is removed by whichever gpuq notices it. A `gpu.lock` without an
  owner file (a plain `mkdir` user) is reclaimed only after `GPUQ_FOREIGN_STALE` (a positive Go duration such as
  `30m`, default `20m`; any other value is a usage error, also for `gpuq status`), except when it holds only an
  `owner.tmp<pid>` file of a gpuq that is gone: that lock is reclaimed at once.
  Writing and removing the owner file are retried, because Windows refuses a rename or delete while another
  process is reading the file.
- `gpuq status` prints `running:` with the PID, start time and command (or `external mkdir lock` with its age, or
  `(none)`), then the waiting jobs in order.

## gpuprod: brute force over a product

```
bin/gpuprod.exe <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]
bin/gpuprod.exe -batch <targets.tsv> <out.tsv> <batch.txt>
```

Hashes every candidate of the product on the GPU and checks it against the 64-bit targets.

**Input.** Part files: one string per line; blank lines are skipped, `<empty>` is the empty string, and lines over
255 bytes are skipped (a warning counts them; a line over 1 MB is an error). At most 13 parts on the command line;
with one part, the beginning is empty.

**Batch mode** runs many products with one GPU setup. The batch file is one string per line, a line holding only
the byte `0x01` ends a part, and a line holding only `0x02` ends a product (the same format as `namehash batch`).
Unlike a part file, a batch file keeps blank lines: a blank line is the empty string, like `<empty>`.
Products of up to `GPUPROD_CPUMAX` candidates (default 10,000) are hashed on the host. A product with more than 13
parts has its leading parts joined, as long as the joined list stays at or under 4M lines; if no pair fits, the run
stops with an error (such a product has over 4e39 candidates). A short last part (under `GPUPROD_SHORTLAST` lines,
default 2,000) is joined with the part before it only when that is cheaper (in practice a last part under about 100
lines below a big beginning side).

**Output.** Hits are appended to `out.tsv` as `kind<TAB>hash<TAB>name` and echoed to stdout. In both modes a name is
written once per run, even when several combinations of the parts or several products reach it. On stderr it prints
the part count, the number
of candidates, targets and length groups at the start, a progress line every 10 seconds (percent, GH/s, hits) and
`done <time>, <rate> GH/s, <n> hits` at the end. Batch mode prints the product count every 10 seconds and
`batch done ...` at the end.

**How to shape a fast search.**

- **Put the longest list last.** Each GPU thread takes one combination of the other parts and loops over a slice of
  the last part. The beginning is hashed once per length group of the last part.
- **A tiny last part is slow**: with a last part of a few dozen lines, the per-thread beginning work dominates. Join
  short trailing lists into the list before them (word + suffix), or let batch mode decide.
- **A long last part is fine.** The last part is cut into slices of about 6,000 entries and the threads running at
  the same time read the same slice, so it stays in the GPU's cache. A last part of millions of lines runs about as
  fast as one of thousands.
- The number of targets matters less than for the other tools, but fewer is still faster.

**Speed:** about 2e11 candidates per second (200 GH/s) on an RTX 4090 for a well-shaped product (longest list
last). To budget a run, divide the candidate count it prints by 2e11 for seconds.

**Limits.** A last-part entry over about 2,000 bytes, or a last part over 4G words in total, is an error. A launch
with more than `GPUPROD_MAXHITS` hits is rerun in smaller launches.

**Environment** (all optional; the defaults are the measured best):

| Variable | Effect | Default |
|---|---|---|
| `GPUPROD_LOCAL` | threads per block, 1 to 1024 | 512 |
| `GPUPROD_LBITS` | bits of the shared-memory bitmap, 5 to 18 | 17 |
| `GPUPROD_GBM` | `0` turns off the global bitmap | on |
| `GPUPROD_LSPLIT` | slices of the last part | entries / 6000 (at least 2^20 threads, at least 512 entries per slice) |
| `GPUPROD_LAUNCH_MS` | a launch shorter than this doubles the next; one over 4x this halves it | 150 |
| `GPUPROD_MAXHITS` | hits kept per launch before a rerun | 65536 |
| `GPUPROD_STATS` | `1` prints a STATS line: where the time went | off |
| `GPUPROD_REST` | `S,P`: pause P seconds after every S seconds of GPU time (any other form is an error) | no pauses |
| `GPUPROD_SHORTLAST` | batch mode: a last part under this many lines may be joined | 2000 |
| `GPUPROD_FOLD` | batch mode: `always` or `never` join a short last part | when it pays |
| `GPUPROD_CPUMAX` | batch mode: products up to this many candidates run on the host | 10000 |

`tools/gpuprod/batch_check.py [--game <id>] <batch.txt>` plants random candidates of a batch file's products among
the game's targets and requires gpuprod to find all of them (needs the GPU; it runs through `bin/gpuq.exe`).

### Dictionaries

Word lists built from known names cannot contain the words the missing names use.
`python scripts/fetch_wordlists.py --game <id>` downloads public lists and builds, in `work/<game>/wordlists/`,
`D2.txt` (English words, every alphabetic token of the known names, single colour words) and `CN.txt` (colour names
as single tokens, both `burnt_sienna` and `burntsienna`). Use them as gpuprod parts: gpuprod tests whole names
exactly, with no chance hits, so even two dictionary words in a row (`D2.txt` x `D2.txt`) are affordable for a
handful of beginnings.

## cpuprod: the same search on the CPU

```
bin/cpuprod.exe <targets.tsv> <out.tsv> <part1.txt> [part2.txt ...]
```

gpuprod's search on CPU threads, for a machine without a free NVIDIA GPU. Same input, same output format
(`kind<TAB>hash<TAB>name`, appended), longest list last. It does not need gpuq. At most 17 parts; lines over 255
bytes are skipped, and a line over 1 MB is an error; a name is written once. There is no batch mode.

The inner loops are C (`kernel.c`) with an AVX2 path that tests 4 candidates per vector; a scalar C path runs where
AVX2 is missing. A tiny last part is slow here too, for the same reason as in gpuprod. Every hit is kept: a chunk
of about 2M candidates with more hits than the hit buffer holds (16,384 at first) grows the buffer and runs again.

| Variable | Effect | Default |
|---|---|---|
| `CPUPROD_THREADS` | worker threads (not an integer is an error; 0 means the default) | all logical CPUs |
| `CPUPROD_LBITS` | bits of the first bitmap, 6 to 32 (any other value is an error) | about 32 per target, 15 to 24 |
| `CPUPROD_GBM` | `0` skips the second (2^27-bit) bitmap | on |
| `CPUPROD_AVX2` | `0` uses the scalar path | AVX2 when present |
| `CPUPROD_FILTER` | `direct`, `gather` or `prefetch`: how the AVX2 path tests the first bitmap | `direct` |

**Test:** `python tools/cpuprod/difftest.py bin [--gpu]` runs 60 random part shapes (empty strings, every
alignment, 1 to 5 parts) with planted names and requires cpuprod to report exactly the planted ones. A clean run
prints `difftest: 60 cases, 0 mismatches` and exits with status 0. `--gpu` also runs gpuprod on the same input; it
needs the GPU, and the script does not call gpuq itself, so wrap such a run in it:
`bin/gpuq.exe python tools/cpuprod/difftest.py bin --gpu`.

## gputhin: brute force for thin32 names

```
bin/gputhin.exe [-anynode] [-tmpl templates.txt] [-unconf unconf.tsv] <groups.tsv> <out.tsv> <part1> [part2 ...]
bin/gputhin.exe -single <targets.tsv> <out.tsv> <part1> [part2 ...]
```

The same product search as gpuprod (longest list last; lines over 255 bytes, counted in a warning, and repeated
lines are skipped; at most 13 parts), checked against thin32 hashes. A random string matches a 32-bit target with
chance 1 in 4.3 billion, so a search of 13 billion candidates gives about 3 chance matches per target. gputhin
therefore confirms a match with a
second hash where it can.

- **Group mode** (the default). `groups.tsv` lines: `unit<TAB>primary<TAB>node,node,...` (8-hex thin32 hashes; the
  node list may or may not contain the primary; groups with fewer than 2 distinct hashes are ignored). A candidate X
  counts only when thin32(X) is a group's primary **and** some derived string T(X) from the template list hits
  another node of the same group. Templates are one per line with `{}` for X (for example `g_{}_shadow`); without
  `-tmpl` it uses 21 built-in mesh and unit forms. `-anynode` lets X match any node, not only the primary.
  A confirmed X is written as `thin32<TAB>hash<TAB>X<TAB>unit<TAB>T(X)`, and T(X) as its own line
  `thin32<TAB>hash<TAB>T(X)<TAB>unit<TAB>confirms X`. `-unconf FILE` also writes primary-only matches (chance level)
  as `thin32<TAB>hash<TAB>X<TAB>unit<TAB>?`. Every one of these lines is written once per run, even when several
  combinations of the parts give X.
- **`-single`**: targets are `kind<TAB>32<TAB>hash` lines or bare 8-hex lines. Every matching string is written
  once per run (even when several combinations of the parts give it) as `kind<TAB>hash<TAB>X`, chance matches
  included; the expected chance count (candidates x targets / 2^32) is printed at the start, and the `done` line
  gives the number of lines written.

A target or group hash `00000000` is searched like any other.

Output is appended. Example speed on an RTX 4090: 304 GH/s with a 1M-line last part.

| Variable | Effect | Default |
|---|---|---|
| `GPUTHIN_LOCAL` | threads per block, 1 to 1024 (in `GPUPROD_LOCAL` too) | `GPUPROD_LOCAL` if set, else 512 |
| `GPUTHIN_LBITS` | bits of the shared-memory bitmap, 5 to 18 | 18 |
| `GPUTHIN_LSPLIT` | slices of the last part | entries / 6000 (at least 2^20 threads, at least 512 entries per slice) |
| `GPUTHIN_STATS` | `1` prints a STATS line | off |

### Merging thin32 hits

```
python loop/mine_strings.py --game <id> merge-thin --tried N [--confirmed] [--source S] <hit files>
```

N is the number of candidates tried per target. A random match is expected about N / 2^32 times per target. Hits
confirmed by a second, independent hash (`--confirmed`), or with a chance under 0.001, go into the index; the others
go to `work/<game>/context/thin32-probable.tsv`, which is only vocabulary for 64-bit searches (where a hit confirms
itself).

## gpusolve: solve the end of a name

```
bin/gpusolve.exe [-ends FILE] [-charset S] [-min N] [-max N] [-vocab FILE] [-group FILE] <targets.tsv> <out.tsv> <part1> [part2 ...]
bin/gpusolve.exe [-charset S] [-vocab FILE] [-group FILE] -batch JOBS
```

A name is `<beginning> <U> <ending>`:

- **beginning**: every concatenation of one line from each part file, as in gpuprod;
- **U**: 1 to 8 unknown bytes inside one 8-byte block of the name, **computed, not tried**;
- **ending**: one line of the `-ends` file (known text after U); without `-ends`, U ends the name.

MurmurHash64A can be undone block by block. For each ending, alignment and target, the host runs the target
backward through the finalizer and the ending; the GPU runs the beginning forward; U's block is then one XOR (and an
unmix for a full block) of the two states. That is one operation per (beginning, ending, length, target) instead of
37^u guesses. A solved block counts when its bytes from the beginning and from the ending match exactly and the
unknown bytes are all in `-charset`.

**Flags.**

| Flag | Meaning | Default |
|---|---|---|
| `-charset S` | allowed bytes for U | `a-z0-9_` (37 characters) |
| `-min N`, `-max N` | fewest and most unknown bytes, 1 to 8 | 1, 8 |
| `-ends FILE` | known endings after U, one per line, read like a part file | none |
| `-vocab FILE` | word list for the readability gate (below) | none: every hit goes to review |
| `-group FILE` | `hash<TAB>group` per line (the columns may be swapped): two-hash confirmation into `<out.tsv>.group.tsv` (below) | none |
| `-batch JOBS` | one job per line, tab separated: `targets, out.tsv, ends file or -, min, max, part1 [, part2 ...]`; `-charset`, `-vocab` and `-group` apply to every job; `-ends`, `-min`, `-max` or positional arguments next to `-batch` are a usage error (each job line has its own) | none |

Part files: `<empty>` is the empty string; blank lines are dropped; at most 12 parts. Lines over 255 bytes in the
part, `-ends`, `-vocab` and `-group` files are dropped with a warning that counts them. Targets:
`kind<TAB>64<TAB>hash` lines or bare 16-hex lines. The backward table (endings x 9 x targets x 8 bytes) must fit in
3/4 of the GPU's memory; otherwise the job stops with an error before allocating it (run fewer endings or targets
per run).

**Reach: U must lie inside one aligned 8-byte block.** U starts at `r = len(beginning) % 8`, so at most `8 - r` bytes
can be solved: 8 when the beginning ends on a block boundary, 1 when it is 7 bytes past one. The same holds with
`-ends`: the ending can start anywhere in U's block or after it, but U itself must fit in the block. For a longer
unknown, put brute-force parts at the end of the beginning (a part with every character, or a word list): the GPU
guesses those bytes and solves the rest. Each solved byte is about 37 times less work. Work out the reach from
`len(beginning) % 8` before a run: padding characters add reach only once beginning plus padding crosses a block
boundary.

**Cost** is beginnings x endings x lengths x targets. Keep targets few (up to about 100) and ending lists short.

**Chance names are expected.** Every solve is an exact preimage of the target, so for every beginning that reaches,
some U exists; what filters is whether U is made of allowed characters, which happens at about
(charset size / 256)^u per try (1 in 5 million for 8 bytes, 1 in 2,300 for 4), times 1/256 for every known byte
that shares U's block. The `-vocab` gate sorts hits:

- A hit goes to `out.tsv` when its **last path part** splits on `_` into pieces that are each a vocabulary word of 2
  or more characters, a number of up to 3 digits, or a vocabulary word of 3 or more letters with up to 3 digits
  attached (`beige1`). `__` is allowed only before `array`.
- Every other hit goes to `<out.tsv>.solve.tsv`, the **review file**. Never merge the review file blindly; rank it
  with `scripts/revrank.py` (below). Without `-vocab`, every hit goes to the review file.
- The gate looks only at the last path part. When U is in a folder name, or in a middle-solve whose ending is the
  known leaf, the known leaf passes the gate and chance names land in `out.tsv`. Check every folder word of those
  yourself.
- Two targets whose names differ only inside the solved block get solved bytes with a fixed difference from **any**
  beginning, so a matching pair of solves proves nothing there; read the solved bytes.

**`-group FILE`: confirmation by two targets.** When at least two targets of the same group solve from the same
beginning with at least 3 solved bytes each, their names are written to `<out.tsv>.group.tsv` as
`group:<g><TAB>hash<TAB>name` (appended, and printed on stdout). The group check uses no vocabulary: the solved bytes
only have to be in `-charset`, as for every solve. The normal `-vocab` sorting still applies to every hit, so the
same names also go to `out.tsv` or the review file. Use it for families that must share a stem (pixel-identical
copies, armor and helmet pairs, `_01`/`_02` siblings). Behaviour to know:

- gpusolve writes each name once per job and skips repeats **before** it checks the 3-byte minimum. If a name is
  first solved with 1 or 2 bytes (from a longer beginning), its later 3-byte solve is a repeat and never counts
  for the group. Use `-min 3` with `-group` (follows from the code; not re-checked on the GPU).
- With 3 or more solved bytes in one block, a group can confirm only for beginnings of length 0 to 5 mod 8.
- Names that differ only inside the solved block "confirm" each other from any beginning (see above), so group mode
  is useless for true siblings of that kind. At about 10^9 beginnings, `-group` also confirms chance pairs, because
  each member needs only 3 solved bytes in `-charset` (not re-checked): read every `group:` line; a real one reads
  as words.

**`<empty>` in an `-ends` file** is the empty ending, which is the same as running without `-ends` (from the code; not
re-checked on the GPU).

**Output and messages.** `out.tsv` and `<out.tsv>.solve.tsv` get `kind<TAB>hash<TAB>name` lines (appended); the
`out.tsv` lines are also printed on stdout. With `-group`, `<out.tsv>.group.tsv` gets the `group:` lines. On stderr: the work size at the start
(`N beginnings x E endings x a-b unknown bytes x T targets`), a progress line every 10 seconds, a warning if one
launch overflows the hit buffer (use a larger `-min` or a smaller charset), and
`done ..., N hits, M for review in <out>.solve.tsv` per job.

**Example times** on an RTX 4090 (20 targets unless noted, 1 to 8 solved bytes):

| Shape | Time |
|---|---|
| 525M beginnings (3 parts) | 0.25 s |
| 7.5e9 beginnings (3 parts) | 0.81 s |
| beginnings x 4 one-character parts, 30 endings, 5 targets, `-max 7` | 0.77 s |
| `-batch` file of 1,200 small jobs | 0.4 s of tool time |

| Variable | Effect | Default |
|---|---|---|
| `GPUSOLVE_WORK` | most solves per GPU thread (small jobs get lighter threads, down to 256) | 4096 |
| `GPUSOLVE_CHUNK` | GPU threads in a job's first launch | 1048576 |
| `GPUSOLVE_BLOCK` | threads per block, 1 to 1024 | 128 |
| `GPUSOLVE_STATS` | `1` prints thread, slice and launch counts and per-phase times | off |
| `GPUSOLVE_NOWARM` | `1`: in `-batch` mode, do not pre-open the input files in the background | pre-open |

**Test the shape with a plant.** Before a large run, hide one known name of the same family (remove it from the
lists that would produce it whole) and check that the run solves it back. A plant made of words that are already in
your lists measures nothing.

## gpukey: short sweeps against 32-bit ids

```
bin/gpukey.exe [-prefix a,b] [-suffix x,y] [-min N] [-max N] [-charset S] [-vocab FILE] <targets.tsv>
```

A candidate is `<prefix><n characters of -charset><suffix>` for every n from `-min` to `-max`, for every listed
prefix and suffix (comma-separated). It is checked against thin32 ids: `targets.tsv` holds one id per line as 8 hex
digits, optionally followed by a tab and a label.

| Flag | Default |
|---|---|
| `-prefix`, `-suffix` | empty |
| `-min`, `-max` | 1, 6 (at most 12) |
| `-charset` | `a-z0-9_` (empty is an error) |
| `-vocab` | none |

The **prefix tail** is the prefix's bytes after its last full 8-byte block (the full blocks are hashed once on the
host). Prefix tail + swept characters + suffix must fit in 64 bytes, a suffix in 40, and charset size ^ `-max` must be
under 2^63 (the GPU numbers candidates with a 64-bit index); otherwise the run stops with an error.

**Output** on stdout: `id<TAB>name<TAB>label<TAB>READABLE` (or an empty last column). With `-vocab`, a match is
READABLE when the swept part splits on `_` into vocabulary words or numbers of up to 4 digits. A 32-bit id matches
by chance about candidates x targets / 4.3e9 times; gpukey prints that number for every (prefix, length, suffix)
combination, and when it is 200 or more, prints only the READABLE matches of that combination. stderr ends with
`done, C candidates, R readable matches, O others`.

Example speed on an RTX 4090: 9.5e10 candidates (7 swept characters, 8 targets) in 0.16 s.

| Variable | Effect | Default |
|---|---|---|
| `GPUKEY_SPREAD` | target bitmap bits per target | 256 |
| `GPUKEY_MAXBITS` | largest target bitmap in bits, at most 2^31 (larger than 64 KB runs 2 to 4 times slower) | 524288 |
| `GPUKEY_BLOCK` | threads per block, 1 to 1024 | 256 |
| `GPUKEY_STATS` | `1` prints the launch count and bitmap size | off |

## gpulen: one or two gaps shared by names of different lengths

```
bin/gpulen.exe [-prefix P] [-mid M] [-suffix T] -a LO-HI [-c LO-HI] [-p R] [-charset S] [-iters N]
               [-maxitems N] [-maxsolve N] [-dfs] [-part i/n] <obs.tsv> <out.tsv>
bin/gpulen.exe -batch [options] <jobs.tsv> <out.tsv>
```

For a family of names that share unknown text and differ only in a known ending:

```
name_j = P + F + M + X + T + ending_j        (obs.tsv: hash<TAB>ending_j per row)
```

F (`-a` characters) and X (`-c` characters) are unknown and the same in every row; the endings must have several
different lengths. Because MurmurHash64A mixes the name length into its start state, rows of different lengths give
independent equations, and the unknown blocks are found bit by bit from bit 0 up, pruned by every row. When more than
3 blocks hold unknown bytes, the bytes of the blocks with the fewest unknowns are enumerated, and each value is one
GPU work item; cost is charset^(enumerated bytes) items.

| Flag | Meaning | Default |
|---|---|---|
| `-prefix P`, `-mid M`, `-suffix T` | known text | empty |
| `-a LO-HI` | length range of F (required) | |
| `-c LO-HI` | length range of X | 0 |
| `-p R` | only cases with `(len(P)+a+len(M)+c+len(T)) % 8 == R` | all |
| `-charset S` | characters of F and X | `a-z0-9_` |
| `-iters N` | depth-first search steps per item, at least 1; items that run out are retried with 32x, four times | 16384 |
| `-maxitems N` | skip cases with more work items | 3e9 |
| `-maxsolve N` | solved blocks, 1 to 3 (other values are an error) | 3 |
| `-dfs` | use the depth-first kernel for every case | breadth-first where it applies |
| `-part i/n` | run only slice i of n of each case's items, to fit a time limit | `0/1` |
| `-batch` | `<obs.tsv>` is a job list: `prefix<TAB>suffix<TAB>a range<TAB>hash:ending,...` per line | |

In batch mode `-prefix`, `-suffix` and `-a` come from each job line, while `-mid` and `-c` apply to every job.
The `-a` and `-c` ranges must be `0 <= LO <= HI`, `-p` -1 to 7, and `-charset` not empty. Rows (or job lines) that
cannot be read are skipped with a warning that counts them.

**Search orders.** Breadth-first (the default for a case with at most 4 lengths and 8 blocks between the first and
last solved block) runs the items in batches of 2^20 and keeps every live node of a bit position on the GPU. A batch
whose live nodes overflow the lists is halved; at 4,096 items or fewer it runs depth-first instead. Depth-first
(`-dfs`, and every other case) gives each item one GPU thread and `-iters` search steps. A batch or launch with more
solutions than the hit buffer holds is run again in smaller pieces, down to one item, so no solution is lost unless
one item has over 4M of them (then a warning says how many were kept).

**When it reports a name.** A name is printed (`HIT a=.. c=.. <name> (k of n rows match)`) and written to `out.tsv`
(`murmur64<TAB>hash<TAB>name` per matching row, appended) only when rows of **at least two different lengths**, and
of every length used, match. So:

- a run with rows of only one length never reports anything;
- one wrong row whose length no other row has sinks the whole run; rows that share a length are tried one choice at
  a time (up to 64 combinations), so a wrong row next to a right one of the same length is tolerated.

**Skipped cases.** A case is skipped, with a `skipped (...)` message on stderr, when:

- the rows' endings differ inside the last unknown block (give a `-suffix` of at least 7 characters to cover that
  block and avoid it);
- its unknown text spans more than 16 blocks (from the first to the last block holding an unknown byte);
- it would enumerate more than 12 bytes;
- it has more than `-maxitems` work items.

**Git Bash:** a `-prefix`, `-mid` or `-suffix` value that starts with `/` is rewritten into a Windows path before
gpulen sees it, and the run finds nothing. Set `MSYS_NO_PATHCONV=1`. Include `/` in `-charset` when the unknown part
contains folders.

**Messages.** One summary line per case on stderr (blocks, solved and enumerated bytes, lengths, items, time), a
`time:` line for cases over 0.2 s, and `gpulen: done, N hits (CPU time ...)` at the end.

**Example times** on an RTX 4090: a case with 4 lengths, 3 solved blocks and 6 enumerated bytes (2.57e9 items, run as
`-part 0/8`) takes 1.8 s breadth-first and 4.8 s with `-dfs`; a 2-length case of 6.9e7 items takes 1.6 s.

Environment: `CUDA_SCHED` only.

## gpupeel: sibling kits that differ in two blocks

```
bin/gpupeel.exe -tail T -last L [-charset S] [-m 1,2,3] [-iters N] <kits.tsv>
```

```
bin/gpupeel.exe -tail an_ -last _veter -m 1 kits.tsv      last block ??_veter, then an_<word>
bin/gpupeel.exe -tail _ -last "" kits.tsv                 the kits differ in the early block only
```

For sibling kits whose names have the same length and differ in exactly two places: an early block (anything) and
the last full block before a known tail. Each name is
`<shared text> <early block, per kit> <m shared blocks> <last block> <tail><word>`.

- `kits.tsv`: `kit<TAB>hash<TAB>ending word`, one row per (kit, name length). 2 to 4 kits, each with 2 to 4 rows,
  and every kit needs the same ending words.
- `-tail` and `-last` are required, because they belong to one name family. `-tail` is the known text between
  the last full block and the ending word (it may be given empty, `-tail ""`).
- The last block is `8 - len(-last)` unknown characters followed by the known text `-last` (4 to 8 characters); the
  unknown characters are enumerated for every kit, so there are charset^(unknown x kits) work items per m. An empty
  `-last ""` means the kits differ in the early block only and the last block is shared (nothing is enumerated).
- For each m in `-m` (1 to 3 shared blocks), the m shared blocks are solved bit by bit on the GPU; an item still
  searching after `-iters` steps is given up.

| Flag | Default |
|---|---|
| `-tail` | required |
| `-last` | required |
| `-charset` | `a-z0-9_/` |
| `-m` | `1,2,3` |
| `-iters` | 16384 |

**Output.** stdout: `PASS m=M  shared middle text "..."  last blocks: kit="..." ...`, only when all 8 x m solved
bytes are name characters. stderr: a header, one line per m (items, bit-level solutions, items given up, time) and
`done, N pass`.

Example speed on an RTX 4090: 2 kits, 4 lengths, 2.1e6 items per m: 0.94 s for m = 1, 2, 3.

| Variable | Effect | Default |
|---|---|---|
| `GPUPEEL_QUICK` | steps per item in a first pass; items still searching are rerun with the full `-iters` | 2048 (`0` = one full pass) |
| `GPUPEEL_BLOCK` | threads per block, 1 to 1024 | 256 |
| `GPUPEEL_STATS` | `1` prints the launch count | off |

## gpumitm: meet in the middle for huge products

```
bin/gpumitm.exe [-split K] [-vram GB] [-load F] [-filter BITS] <targets.tsv> <out.tsv> <part1> ... <partN>
```

Same candidates and part files as gpuprod. Parts 1..K form the **prefix** side (default K = N-1), the rest the
**suffix** side. The GPU builds a table in VRAM holding, for every target, prefix alignment (length mod 8) and
suffix, the state the target must have had before the suffix; then one thread per prefix hashes it forward and
probes the table once per distinct **chunk** (the suffix's bytes that fall in the block the prefix leaves open) of
each suffix length. A table hit names the prefix and the chunk; the host rebuilds the matching candidates and
verifies each with a full hash.

| Flag | Meaning | Default |
|---|---|---|
| `-split K` | number of prefix parts (each side 1 to 12 parts) | N-1 |
| `-vram GB` | VRAM for the table | 6 |
| `-load F` | table load factor, over 0 and at most 0.9 | 0.5 |
| `-filter BITS` | log2 of the bits of the filter bitmap in front of the table, 10 to 36 (`0` = none; any other value is an error) | 28 (32 MB) |

The longest lines of the prefix parts may add up to at most 248 bytes (otherwise the run stops with an error);
suffixes over 250 bytes are skipped with a warning; part lines over 200 bytes are
dropped with a warning that counts them. If targets x 8 alignments x suffixes does not fit in `-vram`, the suffix
product is processed in batches of its first part, each batch repeating the forward pass. The filter is switched
off on its own when it would pass most probes (over about 1.6 table entries per filter bit). A name that ends on a
block boundary with an empty suffix (a `<empty>` line in every suffix part) is found too.

**Before the run it prints** the candidate count (prefixes x suffixes), the targets, the probes per prefix, the
**gain over brute force** = suffixes / (distinct (length, chunk) pairs per alignment), the table size and batches,
and the share of probes that pass the filter. The effective speed is roughly the gain times the forward probe rate
(about 7 billion probes per second for a table over ~100 MB on an RTX 4090). Use gpumitm only when the gain is
large (hundreds or more); otherwise gpuprod is faster.

**How to shape a fast search.**

- **Few targets.** The table grows with targets x suffixes; 1 to 50 targets per run is a good size.
- **The suffix side should be a big product whose first list has few distinct entries, each >= 8 bytes.** The chunk
  is the first bytes of the suffix; when the first suffix list has few entries of 8 or more bytes (set names, long
  folder words), many suffixes share a chunk and the gain is high. Short first words (`blue_`) spill into the next
  list, nearly every chunk is unique, and the gain collapses.
- **Make the prefix side big.** Each table batch costs a table build and a forward pass; with few prefixes the GPU
  spends its time on table builds.

**Output.** Names that are members of the product go to `out.tsv` (`kind<TAB>hash<TAB>name`, appended) and stdout.
After each batch with matches it prints `<M> GPU matches: <new> new, <repeat> repeat, <cross> cross-suffix,
<unresolved> unresolved`:

- **new**: a product member, written to `out.tsv`.
- **repeat**: a name already found in this run through another split of its words. Nothing to do.
- **cross-suffix**: a string with the exact target hash that is not a member of the product (the head of one suffix
  joined with the tail of another). It goes only to `<out.tsv>.cross.tsv`. Judge each line by hand; never merge that
  file blindly.
- **unresolved**: a table match that no candidate explains (chance equality); logged to the same side file.

At the end it prints the time per phase and `done <s>, <rate> effective H/s, <n> hits`.

**Example times** on an RTX 4090:

| Prefixes x suffixes | Candidates | Targets | Gain | Batches | Time | Effective rate |
|---|---|---|---|---|---|---|
| 22.6M x 1.92M | 4.3e13 | 10 | ~2,017x | 1 | 1.9 s | 2.3e13 /s |
| 1.88M x 23M | 4.3e13 | 6 | ~16,218x | 9 | 2.6 s | 1.65e13 /s |
| 1.88M x 1.92M | 3.6e12 | 10 | ~2,017x | 10 | 0.4 s | 8.2e12 /s |
| 15M x 192k | 2.9e12 | 300 | ~202x | 2 | 3.4 s | 8.6e11 /s |

The same gain gives a lower effective rate with a small prefix side (third row against the first).

Environment: `GPUMITM_REST` (`every,pause`: after every `every` seconds of running, sleep `pause` seconds; checked
between suffix batches; default no pauses; a malformed value is an error) and `CUDA_SCHED`.

## CPU tools

### namehash

```
bin/namehash.exe <strings.txt> <targets.tsv> <dirs.txt> <hits.tsv> [workers]                     full round
bin/namehash.exe <strings.txt> <targets.tsv> <dirs.txt> <hits.tsv> <workers> -incr <state dir> [-gpu-parts <dir>]
bin/namehash.exe product <targets.tsv> <hits.tsv> <workers> <part1> [part2 ...]
bin/namehash.exe batch <targets.tsv> <hits.tsv> <workers> <batch file>
```

Hashes strings from the game files, and pieces and combinations of them, against the 64-bit targets and their thin32
halves. `loop/mine_strings.py` and the rule loop drive it; you rarely run the full or incremental round by hand.

- **Full round**: phase 1 strings, variants, path prefixes and tokens; phase 2 folder x name token; phase 3 pairs of
  common tokens; phases 4 to 7 use optional files next to `targets.tsv` (`prefixes.txt`, `focus_dirs.txt`,
  `zone_words.txt`, `archive_groups.txt`, `suffixes.txt`), plus `extra_strings.txt` and `strings_more.txt`. Hits:
  `kind<TAB>bits<TAB>hash<TAB>phase<TAB>string`; the file is overwritten. `workers` defaults to the CPU count.
- **`-incr <state dir>`**: tries only what is new since the last round. With `-gpu-parts <dir>`, phase 2 is written
  as part files and a `jobs.txt` for gpuprod instead of being run. After the hits file, the state is replaced by the
  current inputs; a state file that cannot be written is reported on stderr and the exit status is 1.
- **`product`** and **`batch`**: the candidates of gpuprod's search on CPU threads (batch file format as in
  [gpuprod](#gpuprod-brute-force-over-a-product)). The work is split over the first part, so put the **longest list
  first** (the reverse of gpuprod). Each hash keeps one name (the last found), and the hits file is **overwritten**
  with `kind<TAB>hash<TAB>name` lines. For large products use cpuprod, which has gpuprod's algorithm, an AVX2 path
  and the longest-list-last order.

`workers` must be a number of at least 1. Targets: see [Targets files](#targets-files) (blank and `#` lines are
skipped, bare 16-hex lines are 64-bit targets). A line over 1 MB in an input file (strings, dirs, product part
files, the optional files next to `targets.tsv`) is an error; a batch file allows lines up to 64 MB.

### hashprobe

```
python gen.py | bin/hashprobe.exe <targets.tsv> [-thin]
```

Reads candidate names on stdin, one per line, and prints those whose MurmurHash64A is a 64-bit target as
`kind<TAB>hash<TAB>name` (each hash once). `-thin` also prints thin32 matches as `kind<TAB>hash8<TAB>name` (not
deduplicated). stderr gets `N candidates, M hits`. A candidate line over 1 MB is an error. Targets: see
[Targets files](#targets-files). The rule modules pipe their candidates through it.

### mitm

```
bin/mitm.exe [-split K] [-maxtable N] <targets.tsv> <out.tsv> <part1> ... <partN>
```

The CPU version of gpumitm, on all cores, with the suffix product held in memory. `-split` defaults to N-1;
`-maxtable` (default 4e8 entries = targets x alignments x suffixes) is a hard limit. It prints the candidates, the
table size, probes per prefix and the gain, progress every 10 seconds, and `done`. Hits are appended to `out.tsv` as
`kind<TAB>hash<TAB>name` and printed. A name that ends on a block boundary with an empty suffix is found too. A part
line over 1 MB is an error. Useful for small checks of a gpumitm split.

### fnvmitm: Wwise names

```
bin/fnvmitm.exe [-split K] [-mem N] [-confirm forms] [-need N] [-nopair] [-maxraw N] <targets> <out.tsv> <part1> ... <partN>
```

Meet in the middle for Wwise ids (FNV-1 32 of the lowercased name) over a product of word lists, on CPU threads.
FNV-1 has no length term and no finalizer, so the split between the prefix side (parts 1..K, default K = N-1) and
the suffix side can fall at any byte. Cost is about prefixes + targets x suffixes steps; the smaller side goes into a
table (batched above `-mem` entries, 1 to 2^32-1, default 2^28), the other side streams. **Keep the suffix side
small and the prefix side big.** Part lines are lowercased; a part line over 1 MB is an error.

32-bit ids collide by chance (about prefixes x suffixes x targets / 2^32 raw hits), so hits are confirmed:

- **Pair column** (used when present, unless `-nopair`): a targets line `<wwise id> <thin32 hex>` pairs the id with
  the Stingray thin32 of the same name (Helldivers 2 keeps such pairs in a hash-lookup resource). A hit counts only
  if the name's thin32 equals the pair. For hd2 the extract step `wwise` (`python games/hd2/extract.py --only wwise`)
  writes these pairs to `work/hd2/wwise_ids.tsv` (`<decimal id><TAB><thin32 hex>`), ready as an fnvmitm targets file;
  `scripts/export_names.py` reads the same file for `wwise.tsv`.
- **`-confirm "play_%s,stop_%s,play_=>stop_"`**: companion forms (`%s` is the candidate; `a=>b` replaces the
  candidate's first `a` with `b`); a hit counts when at least `-need` forms also hash to a target. `-need` is at
  least 1 (default 1) and at most the number of forms.

Without any confirmation every raw hit is written, up to `-maxraw` (default 100,000). With a pair column but no
`-confirm`, the ids without a pair have no confirmation: their raw hits are written, marked `raw`, up to `-maxraw`
of them, while the paired ids keep running. Output lines: `wwise<TAB>hex8<TAB>name<TAB>decimal id<TAB>how`
(`pair`, `forms:...` or `raw`). Targets file: one id per line, decimal or `0x` hex, optionally followed by the
thin32 pair, or `kind<TAB>32<TAB>hex8` lines; `#` lines and blank lines are skipped, and a line whose id or pair
does not parse is an error. A `pair`-confirmed name is a confirmed thin32 name too: merge it with
`merge-thin --tried N --confirmed`. `names/wwise.tsv` is exported from the index (the Wwise ids whose name is a
thin32 name of the index), so it is never edited by hand.

### lockey: localization key pairs

```
bin/lockey.exe <pairs.tsv> <prefix> <sufA> <sufB> <workers> <part1> [part2 ...]
```

A localized string id is the thin32 of a key such as `armorset_<core>_name`, and the same core also gives
`armorset_<core>_desc`. For every core c in the product of the part files, lockey checks thin32(prefix + c + sufA)
against the A ids and, on a match, thin32(prefix + c + sufB) against that entry's B ids, so a hit agrees on 64 bits.
`pairs.tsv`: `<A id hex><TAB><B id hex>[,<B id hex>...]<TAB><label>` per line. Hits are printed as
`<label><TAB><core>`. The work is split over the first part's lines. A part line `<empty>` is the empty string; an
empty part file makes the product empty (no cores, no hits), and a part line over 1 MB is an error. `workers` must
be at least 1, and a pairs line with a bad hex id is an error.

## Helper scripts

### scripts/revrank.py: rank a gpusolve review file

```
python scripts/revrank.py --game <id> [-n 20] [-p] <out.tsv>.solve.tsv [...]
```

Real names with one word outside the vocabulary land in the review file, among many chance solves. revrank prints,
per file, (1) the lines whose words all appear in known names, and (2) the lines with exactly one unseen word of 3+
letters, ranked by how word-like that word is under a letter-trigram model trained on the words of known names. Real
words rank above solver filler such as `lightwalherryex`. `-n` sets the lines per list (default 20). `-p` looks at
the words of the whole path instead of the last part: use it for runs that solve a folder name. Read the top of both
lists by hand; a ranked line is a candidate, not a hit.

### loop/hashlookup.py: hash a name, look up a hash

```
python loop/hashlookup.py [--game <id>] hash NAME [...]        murmur64 and thin32 of each name
python loop/hashlookup.py [--game <id>] find HASH [...] [--le] names of the hashes (repo index + public lists)
python loop/hashlookup.py [--game <id>] grep TEXT              known names containing TEXT (repo index + public lists)
python loop/hashlookup.py dlsum NAME [...]                     data-library type hash
```

`find` and `grep` search the repo's names (`games/<game>/names/index.tsv`) and the public lists
(`work/<game>/public/name-hashes.tsv`, built by `scripts/fetch_public_names.py`), and print which file each match
came from. `--le` reads the hashes as little-endian hex, as in a hex view of a file.

### scripts/blocktool.py: hash siblings on the CPU

MurmurHash64A XORs a name's final partial 8-byte block into the state before the finalizer. So for a beginning that
ends on a block boundary, the 1 to 7 character tail of every target it could complete drops out of one table lookup,
and same-length names that differ only in that block have pre-finalizer states that differ only there.

```
python scripts/blocktool.py [--game <id>] sweep [--swaps K] [--out FILE]   every block-aligned beginning of every known name
                                                                            (+ digit swaps, + K sibling-word swaps) -> tails
python scripts/blocktool.py [--game <id>] closure FILE [--out FILE]        gender, number and sibling-word variants of FILE's names
python scripts/blocktool.py [--game <id>] fill HASH "A1|A2" "t1|t2"        the 8 characters between beginning A and ending t
python scripts/blocktool.py [--game <id>] table [--out DIR]                sibling families of unnamed hashes
```

`--swaps` defaults to 0 (no sibling-word swaps; 40 is a good value). `fill` needs beginnings whose length is a
multiple of 8 bytes and endings of 1 to 7 characters; it prints only verified names on stdout (the count goes to
stderr) and exits with status 1 on an error. `sweep`, `closure` and `fill` write `kind<TAB>hash<TAB>name` lines
(merge-hits format; the kind column holds the resource type), every name re-hashed with murmur64, so the output goes
straight to `merge-hits`. The resources and word list come from the game's work folder, or from
`STINGRAY_RESOURCES` and `STINGRAY_WORDS`. The tail check rejects mixed letter and digit pieces and needs
dictionary words of 3+ letters (2-letter words only if known names use them); a 3 or 4 character tail can still be
chance, so look at each before merging. Run `sweep` and `closure` again after a big merge: new names are new
beginnings. `sweep` reads `work/<game>/wordlists/D2.txt` ([Dictionaries](#dictionaries)).

**Two "unnamed" counts.** blocktool prints `unnamed resources N` on stderr: the distinct name hashes of
`resources.tsv.gz` that are in neither the index nor the public lists. The extract step's
`resources: X named, Y unnamed` (and the README's "Files named") counts resource rows (type + name) instead, so a
name hash used by several types (a unit and its physics, for example) counts once in blocktool's number and once per
type in the other: blocktool's number is the smaller one.

### loop/sibling_step.py: the sibling solve

gpusolve without a vocabulary, as a step of the rule loop. For each unnamed resource, its siblings are the named
resources of the same type that share an archive with it. Every sibling name is cut at `/` and `_` into beginnings
and endings, and gpusolve solves 1 to 10 free characters between any beginning and any ending of the group
(group = type + archive set). `loop/gpuloop.py` runs it after the big jobs, for up to `--sibling-min` minutes per
round (default 10); `--no-sibling` skips it.

```
python loop/sibling_step.py --game <id> run [--minutes M]       run the step on its own
python loop/sibling_step.py --game <id> status                  groups, groups pending, queue rows by status
python loop/sibling_step.py --game <id> plan                    planned work on the real data (no GPU)
python loop/sibling_step.py --game <id> plant [n]               GPU known-answer test on temporary files
```

- Jobs go through `bin/gpuq.exe -max-min N bin/gpusolve.exe -batch <file>`, about 60 seconds each, with one
  single-character part file per guessed character.
- The state (`work/<game>/gpuloop/sibling_state.json`) is incremental: a later run solves only new cells (new
  targets, new beginnings or endings, deeper levels); an unchanged group runs nothing.
- **Matches are mostly chance** and are never merged automatically. They go to
  `work/<game>/gpuloop/sibling_queue.tsv` with the expected number of chance matches of their group at that length
  (beginnings x endings x targets x 37^n / 2^64; `SIB_QUEUE` names another queue file, and every write to the queue
  is locked, so it is never edited by hand). They are read through `scripts/review_queue.py` like the gpusolve
  review files (`build`, `collect`, `reread`, `lots`, `accept`; the sibling step itself has no reading commands):
  `build` puts the queue rows into the reading chunks, and
  `python scripts/review_queue.py --game <id> accept <keepfile>` (one kept name per line) re-hashes each name, appends
  it to `work/<game>/review/accepted.tsv` and sets its queue rows to status `accepted`. Then merge with
  `python loop/mine_strings.py --game <id> merge-hits work/<game>/review/accepted.tsv`. [READING.md](READING.md)
  has the reading workflow.
- The group sizes, budgets and test overrides are environment variables listed in the script's header (`SIB_*`).

## Which tool for which shape

| What you know | Tool |
|---|---|
| Lists of words for every part of the name, 64-bit targets | `gpuprod` (`cpuprod` without a GPU) |
| The same, but the product is huge (10^15 and more) and the targets are few | `gpumitm` |
| The beginning; the unknown end is 1 to 8 bytes in the last block | `gpusolve` |
| The beginning and the ending; 1 to 8 unknown bytes between them | `gpusolve -ends` |
| Longer unknowns | `gpusolve` with brute-force parts at the end of the beginning |
| Unknown text shared by several names whose known endings have different lengths | `gpulen` |
| Equal-length sibling kits that differ in an early block and the last full block | `gpupeel` |
| A beginning that ends on a block boundary; 1 to 7 tail characters; many targets at once | `scripts/blocktool.py sweep` / `fill` |
| Unnamed files whose archive mates are named | `loop/sibling_step.py` (through the loop), read with `scripts/review_queue.py` |
| thin32 targets, word lists, a second hash to confirm | `gputhin` |
| thin32 ids of short names (a few characters around a known prefix or suffix; no second-hash confirmation) | `gpukey` |
| Localization keys that come in `_name` / `_desc` pairs | `lockey` |
| Wwise ids | `fnvmitm` |
| A generator script's candidates | `hashprobe` |
