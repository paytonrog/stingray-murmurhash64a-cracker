# Reading review files

gpusolve computes the bytes that make a hash fit instead of guessing them. Every beginning has a solution, so most
of what it prints is chance: a guessed beginning plus a few bytes that happen to be printable. With `-vocab`, hits
whose last path part splits into known words go to `<out>.tsv`; everything else goes to `<out>.tsv.solve.tsv`, the
**review file**. The real names in a review file are exactly the ones a word list cannot find: a name with a new
word (`post_mortem`, `m_legs_prostetic`, `blob_03_additive_tiny_farfade`).

`scripts/revrank.py` ranks one review file and is worth running after every job. This page is the other method:
read **every** line, with cheap LLM readers first and a stronger model second.

The gpuloop sibling step writes the same kind of lines to `work/<id>/gpuloop/sibling_queue.tsv` (a known name with
one short piece solved); `review_queue.py build` reads that file too. `scripts/review_queue.py` is the one reading
flow for both kinds of file, from building the queue to accepting the names that survive.

## The method in short

- **One reader, one chunk, one read.** Each first-pass reader is a fresh agent that gets one 500-line chunk, reads
  it with a single Read call, writes its flag file and ends. A reader never gets a second chunk: context built up
  over earlier lines is what makes long reads sloppy.
- **A planted real name in every chunk.** One known name per chunk, at a fixed pseudo-random position. A chunk
  whose plant was not flagged was not read properly and goes back for a re-read.
- **Many readers at once.** The chunks are independent, so run as many readers in parallel as the agent runner
  allows (48 at once on the sibling run below, as three workflows of 16).
- **Lenient first pass, strict second.** The first pass flags anything that could be real; a stronger model (or you,
  when the flags are few) judges the flags.

## Example run: the sibling queue (Helldivers 2)

| | |
|---|---|
| Lines | 37,079 sibling-step matches, covering 5,106 unnamed files |
| First pass | 75 Claude Haiku readers, 500 lines each, one read each, 48 at once |
| Plants found | 75 of 75 |
| Lines flagged | 30 (0.8 per 1,000) |
| Second pass | read by the coordinator (Opus); all 30 had a random solved piece |
| Kept | 0 |
| Cost and time | about 5M first-pass tokens (about 66K per reader); under 2 minutes |

## Example run: the first full run (Helldivers 2)

| | |
|---|---|
| Review files | 2,723 |
| Candidate lines for still-unnamed files | 6,242,720, covering 10,519 files |
| First pass | Claude Haiku readers, 1,000 lines each |
| Lines flagged | 7,024 |
| Second pass | Claude Opus, 21 lots of 350, two readers per lot |
| Kept by the second pass | 10 |
| Merged after the coordinator's check | 10 |
| Cost | about 450M first-pass tokens, 2.5M second-pass tokens |

## Steps

```
python scripts/review_queue.py --game <id> build             # queue: 500-line chunks (the default), one plant each
  ... first-pass readers, one per chunk, write work/<id>/review/flags/flag_NNNN.txt
python scripts/review_queue.py --game <id> collect           # plant check + candidates.tsv
python scripts/review_queue.py --game <id> reread            # chunks that missed their plant, reshuffled
  ... readers again, into review/reread_flags/
python scripts/review_queue.py --game <id> collect reread
python scripts/review_queue.py --game <id> lots 350          # lots for the second pass
  ... second-pass readers, two per lot (review/pass2/lot_NN.txt and lot_NN_r.txt), each returning the
      lines it would keep as "likely" or "possible"
  ... check each survivor yourself (below); write the names you keep to a keep file, one full name per line
python scripts/review_queue.py --game <id> accept <keepfile>
python loop/mine_strings.py --game <id> merge-hits work/<id>/review/accepted.tsv
```

`accept` reads the keep file (blank lines and `#` lines are skipped), re-hashes each name, and refuses a name whose
hash is not a candidate of the queue (`review/candidates*.tsv` or the sibling queue). The rest go to
`work/<id>/review/accepted.tsv` as `kind<TAB>hash<TAB>name` lines (the merge-hits format; a name already there is
not added twice), and their rows in `work/<id>/gpuloop/sibling_queue.tsv` get the status `accepted`, so the sibling
step does not offer them again. Refused names are listed and the command exits with status 1. It prints the next
step, `merge-hits`, which re-hashes every line once more, writes the index and re-exports the lists in `names/`.

## What was measured

- **Chunk size.** With 3,000 lines per reader (read in 1,000-line pieces) readers found 97.4% of the planted
  names and flagged 0.7 lines per 1,000. With 1,000 lines per reader (two 500-line pieces) they found 99.1% and
  flagged 1.1 to 2.2 per 1,000. With 500 lines per reader in a single read (the sibling run) they found 75 of 75.
  Per line, 500-line readers cost more than 1,000-line ones (about 130K tokens per 1,000 lines against 80K),
  because every reader pays for its brief and start-up once; in return no reader re-sends earlier pieces.
- **Order.** The queue is sorted, so junk lines sit in look-alike runs. On chunks re-read in shuffled order, plant
  recall fell to 91.7% (88 of 96). The sorted order makes the first pass easier than it looks.
- **Plants are easy.** They are ordinary known names. The 99% figure says readers pay attention; it does not say
  how many odd-word names they catch.
- **What a line shows.** Only the part of the name after its known folders (about 45 characters). Readers judged
  full paths in big lots worse than short pieces.
- **Lenient first pass.** A first-pass brief that said "be fairly strict" flagged one line in 63,000. Tell the first
  pass that a wrong flag costs nothing; let the second pass be the strict one.

## First-pass brief

One fresh reader per chunk; fill in the two paths. In a workflow, give each chunk its own agent call with this brief
(a cheap model such as Haiku, a general-purpose agent type, and a small output schema of `last_line_read` and
`flagged`), and let a fixed number of worker slots pull chunk numbers from a shared list until it is empty. A reader
that reports a last line well short of the chunk's length skimmed; read that chunk again.

```
You are a reader. Judge a list of strings by READING them. Do not write or run any script, Grep, Python, shell
command or other filter; use only the Read tool (and the Write tool once, for your result).

Input file: <queue>/chunk_NNNN.txt
It has about 500 lines. Read ALL of it in one Read call (offset 1, limit 600). Read every line; no sampling, no
stopping early.

Background: each line is a candidate for the last part of a file path in a video game: a file name, sometimes with
one or more folders in front of it (separated by /). A hash solver produced them. Almost every line is noise: it
has a run of random characters somewhere in it, at the start, in the middle or at the end, for example
  03q92rrb0hurench_wall_medium_3m_x2
  done_fire_alarm_wield_rvo3r5vx
  ranger_3ao66dzfs0h_variant_torsos_nac
A few lines may be real. A real line reads, from its first character to its last, as something a game developer
would type: words, abbreviations and short numbers joined by underscores (or fused), with NO random run of
characters anywhere. Real examples:
  m_magma_floors_hot
  post_mortem
  trenchgun_bayonet/m_attachment_nac
  hunter_limp_walk_5mps_left_right_fwd
  combat_tactitian_light_torso
A real name can contain a misspelled, made-up or cut-off word (tactitian, panely, habstack, fwdlft), short codes
(nac, cfd, mra, lod1, 01, 5mps) and double underscores. What it cannot contain is a random run such as rvo3r5vx,
zbhh5zyg26, 3ao66dzfs0h. A line that is real words plus one random run is noise.

Flag every line that could be real. Do NOT be strict: you are a first pass, and a stronger reviewer checks every
flag afterwards, so a wrong flag costs nothing and a missed real name is lost for good. When in doubt, flag. Only
pass over a line when it clearly contains a random run of characters.

Write your result with the Write tool to <flags>/flag_NNNN.txt, one flagged line per row: the line number, a TAB,
the line copied exactly, a TAB, a one-phrase reason. Write the file even if you flag nothing (then write a single
empty line). Create or edit no other file.

Final answer: the last line number you read and how many lines you flagged.
```

Use the game's own examples: real names and noise lines taken from that game's files.

## Second-pass brief

Two readers per lot, one on `lot_NN.txt` and one on `lot_NN_r.txt`. They get the full path, are told where the
lines come from, and may compare a promising line with the known names in its folder (a search of
`games/<id>/names/index.tsv` and the public list). They return each line they would keep as "likely" or
"possible". Tell them to expect few or none.

Signs of noise to list in the brief: a fragment that is not a word or a sensible code; a pile of unrelated
dictionary words that make no sense together or in that folder; a leaf whose words belong to a different part of
the game than its folder; a trailing underscore; junk in a folder name.

## Checking a survivor

A survivor is an exact preimage by construction, so re-hashing proves nothing. What counts:

- **How many bytes were solved, and what was guessed.** Find the job that wrote the line. Eight solved bytes that
  spell a fitting word are strong; three are not. If the beginning was built from a named sibling, the fit to that
  sibling is not evidence either, only the solved part is.
- **Type and folder agree.** A material in a materials folder, a colour strip in a strip folder.
- **Named siblings follow the same pattern** in the same folder.
- **Physical facts**, when the name states one: a `1x8` sheet should be eight times wider than tall; a `_nolegs`
  unit should have less mesh than its sibling; a texture named `_nrm` should sit in a material slot that holds
  normal maps elsewhere.
- **Check claims about the index against the name column**, not the whole line: index lines end with a source
  column, so a search anchored on the end of the line matches nothing.
