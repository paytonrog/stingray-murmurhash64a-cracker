# AGENTS.md — start here

This repo is built to be worked by **groups of AI agents guessing names**, with a coordinator (human or agent)
assigning areas. Read this file first, then the doc for your role:

- **Name agent** (you search one area): [docs/agents/NAME-AGENT.md](docs/agents/NAME-AGENT.md)
- **Coordinator** (you run a group of name agents): [docs/agents/COORDINATOR.md](docs/agents/COORDINATOR.md)
- **Tool details** (any role): [docs/TOOLS.md](docs/TOOLS.md)
- **Reading review files** (reader briefs, measured recall): [docs/READING.md](docs/READING.md)
- **How a game is set up, and adding one:** [docs/GAMES.md](docs/GAMES.md)

## What the work is

Stingray games name their resources by hash. We guess names, hash them, and keep the ones that match. Two games
are set up: Helldivers 2 (`hd2`) and Darktide (`darktide`). Your prompt says which one; pass `--game <id>` to every
script (the default is `hd2`). Below, `<game>` is that id.

A 64-bit match from a normal search is certain. A 32-bit match needs a second confirmation. A 64-bit match whose
last bytes were solved by gpusolve needs reading: every beginning has a solution, so only solved bytes that read as
a name count. Everything is checked by `python scripts/verify.py --game <game>` (the index and the exported lists).

## The board

`games/<game>/areas/` has one file per search area, or a table in the area README until areas are split out
(Darktide): what each area covers, its status (`open`, `claimed`, `exhausted`), what has been **ruled out** (with
sizes, so nobody repeats an empty search) and the **open leads**. Before you search anything, read your area's
entry. When you stop, update it: names found, ruled out, leads left.

## Rules for every agent

1. **GPU jobs go through the queue:** `bin/gpuq.exe -max-min 15 <command...>`. Never start a GPU tool outside `gpuq`,
   keep each job at 15 minutes or less, and have one running job and at most two queued tickets of your own. Do CPU
   work (part files, small checks) while you wait. `-priority` is for the coordinator only.
2. **Stream, never materialize.** Generators write candidates line by line to a file or a pipe. Never build a list
   or set of more than ~2M strings in memory, and keep every process under ~3 GB: several agents share one
   machine, and one process that grows past that can exhaust its RAM for all of them. `namehash product` loads its
   part files into memory: keep them under ~1M lines or use `gpuprod`.
3. **Prove the shape first.** Every search includes a known name of the same shape (a "plant") in its targets. If
   the run doesn't re-find the plant, the search is wrong, not empty.
4. **Push leads that hit; don't spray variants.** One hit usually opens a family: expand around it at once
   (siblings, the same pattern across the folder).
5. **Merge only verified names:** `python loop/mine_strings.py --game <game> merge-hits <hits.tsv>` (re-hashes
   every line, then writes `games/<game>/names/index.tsv`; lines are `kind<TAB>hash<TAB>name` with 16-hex hashes;
   it refuses 32-bit lines). **thin32 names go through
   `python loop/mine_strings.py --game <game> merge-thin --tried N [--confirmed] <hits>`** (N = candidates tried per
   target): it puts confirmed or near-certain names in the index and the rest in
   `work/<game>/context/thin32-probable.tsv` (vocabulary only). Both merges re-export the lists in `names/` on
   their own. Never merge a gpumitm `<out>.cross.tsv` file or a
   gpusolve `*.solve.tsv` review file blindly: read review files with `scripts/revrank.py` or the reading queue
   ([docs/READING.md](docs/READING.md)), and check anything you take from them as that page describes.
6. **A name that turns out to be chance** goes in `games/<game>/names/rejected.tsv` (kind, hash, name, reason;
   create it by hand if the game has none yet). The next merge removes it from the index (and the exported lists)
   and keeps it out for good.
7. **Work in your own folder** `work/<game>/<area>/` (gitignored). Don't edit other agents' folders.
8. **Kill only your own processes, by PID.** Never by image name: other agents run the same executables.
9. **No game files in commits** beyond the tables already in `games/hd2/data/`: no archives, extracted strings,
   game binaries or keys. A rule that needs a file from the machine (configured in `config.local.json`) must switch
   itself off when it is missing.
10. **Readers judge by reading.** A reader that screens candidate names reads every line and uses no script, grep
    or word list as a filter. First-pass readers flag generously; a stronger model judges their flags.

## Report format (end of every agent run)

Names found (count before → after for your area, with a few examples), patterns learned, rules added, ruled out
(shape + candidate count), and best next ideas. Concise. The coordinator copies it into your area's file.
