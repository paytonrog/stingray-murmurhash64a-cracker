# Name agent brief

You search **one area** (named in your prompt) for unknown names of one game (your prompt says which; `<game>`
below is its id: `hd2` or `darktide`). Rules in [AGENTS.md](../../AGENTS.md) apply; this is how to do the work
well.

## Before you search

1. Read your area's entry in `games/<game>/areas/`: status, ruled out, open leads. **Start with the open leads.**
2. Read [docs/TOOLS.md](../TOOLS.md), at least the sections on gpuprod, gpumitm and shaping a search.
3. Build your target file: the unnamed hashes of your area only, as `kind<TAB>bits<TAB>hash` lines (format:
   [Targets files](../TOOLS.md#targets-files)). Start from `work/<game>/targets.tsv`, which holds every unnamed
   hash. Its `kind` column says where a hash comes from (`resource` for a file of the build, `sm_state`, `zone`,
   `bone` (hd2: a unit's bone/node thin32), `field:<name>` ...); it is not the `kind` of `index.tsv`, which is the hash kind (`murmur64` or `thin32`). To
   keep one resource type, take the `resource` lines whose hash has that type in
   `work/<game>/snapshot/resources.tsv.gz` (columns `type` and `name`, both hashes; the type hash is
   `python loop/hashlookup.py hash <type name>`, e.g. `texture`). Small target files make every tool faster, and
   gpumitm only works well with few (1–50) targets.
4. Look at the **known names closest to your targets** (same folder, same archive, same unit): they show the
   folder, the separators, the word order and the suffixes the artists used.

## How names get found (what worked, in order of yield)

- **Neighbours first.** Names in one folder share a stem: `<folder>/<stem>_<suffix>`. One named sibling gives the
  folder and the stem; the rest are suffix variations (`_albedo`, `_normal`, `_lut`, `_01`…).
- **Tables in the game data** that list hashes next to readable names (item tables, records next to their display
  names, data-library records). A table tells you *what* each hash is, which tells you which words to try.
- **Products of word lists** on the GPU: folders × lead words × stems × endings. Size it before you run it (the tool
  prints the candidate count; ~2e11/s (200 GH/s) for gpuprod on a free GPU, much more for a well-shaped gpumitm).
- **The incremental step**: every new name adds folders and words; re-running "known folders × known words" after a
  batch of finds keeps paying.
- **Brute force** only for short unknown pieces (≤ 7–8 characters) inside an otherwise known shape.

## Habits that save hours

- Put a **plant** (a known name of the same shape) in every target file. No plant found = wrong shape.
- **Longest list last** for gpuprod. For gpumitm, give the suffix side a first list with few distinct entries,
  each >= 8 bytes, and a big rest; it prints the gain over brute force; use it only when the gain is large.
- Check a job's speed in its first seconds. If gpuprod reports a low rate, fix the shape, don't wait it out.
- While queued, do CPU work: extract the next table, build the next part files, run small `hashprobe` checks.
- "Found nothing" in a well-planted search is a real result: write it down with its size so nobody repeats it.

## When you stop

Update your area's entry (or put it in your report for the coordinator): names found, patterns, rules added, ruled
out (shape + size), and the next leads you didn't get to. An area with untried leads is not done.
