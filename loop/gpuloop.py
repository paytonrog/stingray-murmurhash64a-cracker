#!/usr/bin/env python3
"""GPU rule loop: the rule system (games/<game>/rules/*.py) and the incremental string step as GPU work,
round after round, until a round finds nothing new.

Per round:
  1. rebuild the targets (`mine_strings.py targets`, writes work/<game>/targets.tsv and the known-name inputs)
  2. incremental step (`namehash -incr`): new strings, tokens, folders, prefixes, zone words and archive groups
     since the last round (`namehash -incr ... -gpu-parts DIR`). The 64-bit
     product phases are written as GPU work: folders x names (`d/n`, `d/n/n`) and layer prefixes x tokens as part
     files (run like big jobs: sliced, or in the small-job batch), the archive groups (folder x base x suffix) as
     batch files for `gpuprod -batch` (`namehash batch` on the CPU when tiny). Only the strings, tokens and
     zone-word affixes (32-bit thin hashes too, small) are hashed by namehash itself. The GPU jobs are kept in
     state.json as pending until they finish, so a cut-off or a crash doesn't lose them; namehash writes the round's
     new state into DIR/state/ and it is moved into the state folder only after the jobs are recorded as pending.
  3. CPU threads: every module's cheap `gen` stream -> hashprobe, --gen-par streams at once (the Python generators,
     ~1-2M lines/s each, are the bottleneck, not hashprobe at ~13M/s). A module that has `gen-batch` (a top-level
     gen_batch function, or a wrapper that hands its command line to a module that has one: rulelib.module_has)
     writes its stream as products instead, hashed by gpuprod -batch (namehash batch with --gen-cpu); its stdout goes
     to hits/r<N>-gen-<module>.tsv.genout (kept when not empty). A gen-batch that exits 0 without writing a fresh
     batch file counts as a broken generator (the text stream runs instead); an old file is never hashed. hashprobe's
     stderr lines are logged with a timestamp and the module name. Streams cut
     by --gen-min are listed at the end of the round and kept in state.json (`gen_capped`). A module that checks its
     own candidates (a top-level per_unit_run function: hd2 rules/bones.py, thin32 names checked per unit) is run as
     `<module>.py run --no-export` instead: it merges by itself and prints `new names: N` (own_run).
     GPU (main thread): pending incremental jobs, then every module's `big` product jobs, smallest first.
  4. merge the hits after each job (`mine_strings.merge_hits`, under its lock); the names files (names/*.tsv,
     filediver/) are exported once at the end of a round that merged anything

Small jobs: a product job of at most --cpu-max candidates (5e9) is not run on its own (a GPU ticket and a gpuprod
start, or seconds of CPU, per job): the round's small jobs are written into one batch file and run as one
`gpuprod -batch` through gpuq, or as `namehash batch` when they add up to at most --cpu-batch-max (1e8: there the
GPU setup, 0.13 s, would dominate). The batch runs before the next job that is not small, at the end of the
incremental and big steps, and when it reaches 1 GB of part files. Each hit is given back to the job whose product
holds it, so every job keeps its own source tag and state entry. (First e2e run: 336 small jobs, 106G candidates,
took 4 minutes one by one on the CPU; as one gpuprod -batch they take 3.6 s, the same hits.)

Big jobs: each module's `big` command writes part files and prints `namehash.exe product <targets> <hits> <thr>
<part1> ...` lines. The driver keeps the part order (a concatenation: order is meaning) and makes the LAST part long
for gpuprod by folding trailing parts into one list (streamed to disk, <= --fold-cap lines).

Only the new candidates: after a big job (module + label) completes, its part files are copied to
gpuloop/prev/<module>__<label>/. Next time, if the targets are a subset of that run's and every part is <= 2M lines,
only the candidates with at least one new line run: for each part i with new lines, (old lines of parts < i) x
(new lines of part i) x (all lines of parts > i). Byte-identical jobs against a target subset are skipped outright.

Slices: a job is split into slices of about --slice-min of GPU time (from the measured gpuprod rate), by line ranges
of its leading parts (the last part is never split). Each slice is one `gpuq -max-min <--job-min + 1>` ticket; done
slices are recorded in state.json, so a capped or interrupted job resumes where it stopped (later rounds and later
runs). A capped slice halves the rate estimate, so the job is re-planned into smaller slices.

GPU sharing: every GPU run goes through gpuq (`--priority` puts our tickets ahead of normal waiters; give it to
one main loop only). The per-slice cap (--job-min) starts once gpuq holds gpu.lock (its owner file names our gpuq
pid); a capped slice is killed by PID (`taskkill /T` on our own gpuq, which takes its gpuprod child).

Memory: every list that grows with a product is streamed to disk; folds are capped (--fold-cap); exact delta sets are
only built for parts <= 2M lines (bigger parts are diffed by 64-bit line digests, and only for jobs >= 2e10 candidates).

Checks and housekeeping:
  canary     once per run, a known name must come back through gpuq + gpuprod, gpuq + gpuprod -batch (on the GPU) and
             namehash batch, against a copy of the real targets; if it doesn't, the run stops before doing anything.
  failures   a gen stream whose generator or hashprobe exits non-zero is reported (FAILED) per round and at the end,
             not counted as a dry stream; the loop then exits with status 3.
  labels     a job label longer than 60 characters keeps a hash of the full label (it keys prev/<module>__<label>).
  sources    merged names are tagged `rule: <module> big (<job label>)`.
  chunk-fold a short last part (< 2000 lines) of a big job is folded with its neighbour into chunk files of
             --fold-best lines, each run as the last part in turn.
  dry        the loop ends "done (DRY)" only when a round found nothing new AND tried everything: a
             budget cut, a capped or failed gen stream, a module `big` that failed / timed out, a missing part file,
             a failed incremental step or CPU job, a job skipped by --max-cands or for a too-big fold (recorded as
             `skipped` in state.json, never as done) all make it end "STOPPED (not dry)" with the reasons.
             Module stderr is kept (hits/r<N>-gen-<module>.tsv.err) and logged even when the module exits 0.
  sibling    after the big jobs, `loop/sibling_step.py` runs the pending sibling-solve groups
             (free characters between same-archive sibling beginnings and endings, gpusolve -batch) for up to
             --sibling-min. Its matches are mostly chance: they go to gpuloop/sibling_queue.tsv for readers and are
             never merged or counted as new names. Groups left over are a note (not dry). --no-sibling skips it.
  sweep      at startup parts/ is emptied (except the part folders of pending incremental jobs), hit files older than
             7 days, state entries older than 14 days and unused target sets are removed; run.lock allows one loop.

  python loop/gpuloop.py                         # all modules + incremental step, until dry
  python loop/gpuloop.py --budget-min 60 --modules armor,textures --no-incr
  python loop/gpuloop.py --list --modules animations   # show the big jobs and their sizes only
Exit status: 0, or 3 when gen streams FAILED (the final line names them); other errors stop it with a message.
Options: --no-gen / --no-big / --no-incr, --gen-min N, --gen-par N, --max-cands 5e12 (skip bigger big jobs),
  --cpu-max N / --cpu-batch-max N (small jobs, above),
  --targets FILE --no-rebuild (fixed targets, e.g. tests), --no-merge (report hits only), --max-rounds N, --priority.
Environment: CRACKER_BIN and GPUQ_DIR (loop/paths.py), GPULOOP_REST="every,pause" (rest the GPU `pause` seconds after
  every `every` seconds of GPU time), GPULOOP_GEN_SHORTLAST (gpuprod fold threshold for gen batches, default 100).
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import argparse
import array
import bisect
import glob
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
import time
from concurrent.futures import ThreadPoolExecutor

ROOT = paths.ROOT
WORK = paths.WORK
RULES = paths.RULES
OUT = os.path.join(WORK, 'gpuloop')
PREV = os.path.join(OUT, 'prev')
BIN = paths.BIN    # build.sh output (CRACKER_BIN)
HASHPROBE = paths.HASHPROBE
import mine_strings  # noqa: E402
from hashlookup import murmur64  # noqa: E402
from rulelib import module_has  # noqa: E402

PRINT_LOCK = threading.Lock()
DELTA_MAX_LINES = 2_000_000  # exact delta sets (sets of strings) only for parts up to this size (memory rule)
DELTA_BIG_MIN = 2e10         # jobs with a bigger part: diff by 64-bit line digests, and only if the job is at least
                             # this many candidates (hashing ~10M lines costs more than re-running a 2G job)
CPU_MAX_BYTES = 400 << 20    # a small job's parts are loaded into memory by the batch tools: small path only up to
                             # this size (the incremental step's "new folders x 15.6M names" jobs are 105-209 MB)
SMALL_CPU_MAX = 1e8          # a small-job batch (or incremental batch file) of at most this many candidates in all runs
                             # on the CPU (namehash batch), a bigger one on the GPU (gpuq + gpuprod -batch). Measured
                             # (RTX 4090, 32 threads, 14.7k targets, real products): gpuq + gpuprod -batch costs
                             # 0.13 s wall whatever the size up to 1e9; namehash batch takes 0.11 s for 3.3e7, 0.30 s
                             # for 1.3e8, 1.7 s for 9.1e8, 57 s for 2.5e10 (gpuprod -batch: 0.65 s)
SMALL_BATCH_BYTES = 1 << 30  # a small-job batch file is run once its parts add up to this much
MIN_LAST = 2000              # a last part shorter than this is in gpuprod's slow range (32 lines: 82 GH/s, 4.5k: 232)
RATE_FLOOR = 1e8             # lowest rate estimate (candidates/s): a CPU-only box runs cpuprod at ~3e9, an RTX 4090 at ~1e11
CHUNK_MIN_CANDS = 5e11       # chunk-fold a short last part only for jobs at least this big (each chunk is a launch)
_REST = [0.0]                # GPU seconds since the last rest (GPULOOP_REST)
KEEP_DAYS_STATE = 14        # state.json entries and hit files older than this are dropped at startup
KEEP_DAYS_HITS = 7


def rm(files):
    for p in files:
        try:
            os.remove(p)
        except OSError:
            pass


def line_digest(s):
    return int.from_bytes(hashlib.blake2b(s.encode('utf-8'), digest_size=8).digest(), 'little')


def pid_alive(pid):
    try:
        r = subprocess.run(['tasklist', '/FI', 'PID eq %d' % pid, '/NH', '/FO', 'CSV'], capture_output=True, text=True)
        return '"%d"' % pid in r.stdout
    except OSError:
        return False


def log(*a):
    with PRINT_LOCK:
        print(time.strftime('%H:%M:%S'), *a, flush=True)


def modules(only):
    out = []
    for f in sorted(os.listdir(RULES)):
        if f.endswith('.py') and f not in ('common.py', '__init__.py'):
            m = f[:-3]
            if not only or m in only:
                out.append((m, module_has(os.path.join(RULES, f), 'big')))
    return out


def iter_part(path):
    """Lines as gpuprod reads them: skip blank, `<empty>` = '', drop lines > 255 bytes. Streams."""
    with open(path, encoding='utf-8', errors='replace') as f:
        for l in f:
            l = l.rstrip('\r\n')
            if not l:
                continue
            if l == '<empty>':
                l = ''
            if len(l.encode('utf-8')) <= 255:
                yield l


def read_part(path):
    return list(iter_part(path))


def count_part(path):
    n = 0
    with open(path, 'rb') as f:
        for l in f:
            l = l.rstrip(b'\r\n')
            if l and len(l) <= 255 or l == b'<empty>':
                n += 1
    return n


def write_part(path, lines):
    """Stream lines to a part file; returns the count."""
    n = 0
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for l in lines:
            f.write((l or '<empty>') + '\n')
            n += 1
    return n


def job_files(job):
    """The files of a pending incremental job: its part files, or its batch file."""
    return [job['batch']] if job.get('batch') else job.get('parts', [])


INCR_SOURCES = {'p2': 'incr: folders x names', 'p4': 'incr: state layer + word',
                'p7': 'incr: archive folder + neighbour name + suffix'}


def incr_source(job):
    return INCR_SOURCES.get(os.path.basename(job_files(job)[0])[:2], 'incr')


def prod(xs):
    n = 1
    for x in xs:
        n *= x
    return n


def in_product(s, sets, i=0):
    """True if s is a concatenation of one line from each of sets[i:] (the part files' lines as sets)."""
    if i == len(sets) - 1:
        return s in sets[i]
    p = sets[i]
    for k in range(0, min(len(s), 255) + 1):
        if s[:k] in p and in_product(s[k:], sets, i + 1):
            return True
    return False


def attribute(names, products, max_keys=2_000_000):
    """-> for each name, the index of the first product (a list of part files) that holds it, or None. Memory stays
    small whatever the part sizes: the part files are streamed and only lines that occur inside a name are kept
    (the names are taken in groups of at most max_keys substrings)."""
    res = [None] * len(names)
    todo = list(range(len(names)))
    while todo:
        group, keys = [], 0
        while todo and (not group or keys + len(names[todo[0]]) ** 2 // 2 <= max_keys):
            keys += len(names[todo[0]]) ** 2 // 2 + 1
            group.append(todo.pop(0))
        needed = {names[k][a:b] for k in group for a in range(len(names[k]) + 1)
                  for b in range(a, min(len(names[k]), a + 255) + 1)}
        for pi, parts in enumerate(products):
            left = [k for k in group if res[k] is None]
            if not left:
                break
            sets = [{l for l in iter_part(p) if l in needed} for p in parts]
            for k in left:
                if in_product(names[k], sets):
                    res[k] = pi
    return res


def write_batch(path, products):
    """Products (lists of part files) as one `gpuprod -batch` / `namehash batch` file, lines read like part files.
    Streams."""
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for parts in products:
            for p in parts:
                for l in iter_part(p):
                    f.write((l or '<empty>') + '\n')
                f.write('\x01\n')
            f.write('\x02\n')


def target_set(path):
    s = set()
    for line in open(path, encoding='utf-8', errors='replace'):
        p = line.rstrip('\n').split('\t')
        h = p[-1]
        if len(h) == 16 and (len(p) < 3 or p[1] == '64'):
            s.add(h.lower())
    return s


# ------------------------------------------------------------------------------------------------ big jobs
def resolve(p):
    return p if os.path.isabs(p) else os.path.join(ROOT, p)


def rejoin(toks):
    """Some modules print unquoted paths with spaces ("<a folder with spaces>\\..."): glue neighbouring tokens back
    together when the glued string is an existing file."""
    out, i = [], 0
    while i < len(toks):
        for j in range(min(len(toks), i + 8), i + 1, -1):
            if os.path.exists(resolve(' '.join(toks[i:j]))):
                out.append(' '.join(toks[i:j]))
                i = j
                break
        else:
            out.append(toks[i])
            i += 1
    return out


def big_jobs(mod, timeout=900, notes=None):
    """Run `<mod>.py big`, parse the printed product commands -> [(label, [part paths])]. A timeout, a failed module
    or an unreadable product line is appended to `notes` (the round is then not dry)."""
    notes = notes if notes is not None else []
    t0 = time.time()
    try:
        r = subprocess.run([sys.executable, os.path.join(RULES, mod + '.py'), 'big'], cwd=ROOT, capture_output=True,
                           text=True, encoding='utf-8', errors='replace', timeout=timeout)
    except subprocess.TimeoutExpired:
        log('  %s big: timed out writing part files' % mod)
        notes.append('%s big timed out' % mod)
        return []
    if r.returncode:
        log('  %s big failed: %s' % (mod, r.stderr.strip().splitlines()[-1:] or r.returncode))
        notes.append('%s big failed' % mod)
        return []
    err = [l.strip() for l in (r.stderr or '').splitlines() if l.strip()]
    if err:  # warnings of a module that still exited 0 (e.g. resdump: no game install here, old cache used)
        log('  %s big stderr (%d lines): %s' % (mod, len(err), err[-1][:300]))
    jobs, label, seen = [], None, set()
    for line in r.stdout.splitlines():
        s = line.strip()
        if s.startswith('#'):
            label = s.lstrip('# ').split(':')[0].strip()
            continue
        if ' product ' not in s:
            continue
        lx = shlex.shlex(s, posix=True)
        lx.whitespace_split, lx.escape = True, ''
        toks = rejoin(list(lx))
        i = toks.index('product')
        j = next((k for k in range(i + 2, len(toks)) if re.fullmatch(r'\d+', toks[k])), None)  # the thread count
        if j is None:
            log('  %s big: product line without a thread count, skipped: %s' % (mod, s[:200]))
            notes.append('%s big: unreadable product line' % mod)
            label = None
            continue
        hits, parts = ' '.join(toks[i + 2:j]), [resolve(p) for p in toks[j + 1:]]
        full = label or os.path.splitext(os.path.basename(hits))[0]
        name = re.sub(r'[^A-Za-z0-9_.-]+', '_', full)
        if len(name) > 60:  # a cut label must stay unique: it keys the job's previous-run snapshot (prev/<jid>)
            name = name[:51] + '_' + hashlib.sha1(full.encode('utf-8')).hexdigest()[:8]
        base, k = name, 1
        while name in seen:
            k += 1
            name = '%s_%d' % (base, k)
        seen.add(name)
        jobs.append((name, parts))
        label = None
    log('  %s big: %d jobs (%ds)' % (mod, len(jobs), time.time() - t0))
    return jobs


def job_key(parts):
    h = hashlib.sha1()
    for p in parts:
        with open(p, 'rb') as f:
            for chunk in iter(lambda: f.read(1 << 20), b''):
                h.update(chunk)
        h.update(b'\0|')
    return h.hexdigest()[:20]


class FoldTooBig(Exception):
    pass


def fold(parts, counts, key, cap, best=150_000, chunk_cap=None):
    """Fold trailing parts into one list of at most `best` lines (streamed to disk): gpuprod loops over the last part
    on the GPU, and it is fastest when that list is a few thousand to ~150k lines. Measured (RTX 4090,
    23.6k targets, ~100-byte paths): last part 32 lines 82 GH/s, 4.5k 232, 15k 243, 100k 224-254, 645k 98, 6.8M 36
    (a list that no longer fits the GPU's cache is read from memory for every candidate). gpuprod takes at most 13
    parts, so fold the front pair if needed (<= cap lines). Raises FoldTooBig if a needed fold exceeds cap.

    Chunk-fold: if the last part is still short (< MIN_LAST lines) because folding it with its neighbour would pass
    `best`, and the job is big enough to care, the pair is folded anyway (<= cap lines) and written as chunk files of
    `best` lines each. -> (parts, counts, chunks): chunks is None, or [(path, lines)]; then parts[-1] is the first
    chunk and counts[-1] the total over all chunks, and the caller runs each chunk as the last part in turn."""
    parts, counts = list(parts), list(counts)
    while len(parts) > 1 and counts[-2] * counts[-1] <= min(best, cap):
        a, b = read_part(parts[-2]), read_part(parts[-1])  # both small: product <= cap
        p = os.path.join(OUT, 'parts', '%s_f%d.txt' % (key, len(parts)))
        n = write_part(p, (x + y for x in a for y in b if len((x + y).encode('utf-8')) <= 255))
        parts[-2:], counts[-2:] = [p], [n]
    while len(parts) > 13:
        if counts[0] * counts[1] > cap:
            raise FoldTooBig('%d parts and the front pair would be %d lines' % (len(parts), counts[0] * counts[1]))
        a, b = read_part(parts[0]), read_part(parts[1])
        p = os.path.join(OUT, 'parts', '%s_h%d.txt' % (key, len(parts)))
        n = write_part(p, (x + y for x in a for y in b if len((x + y).encode('utf-8')) <= 255))
        parts[:2], counts[:2] = [p], [n]
    chunks = None
    if (len(parts) > 2 and counts[-1] < MIN_LAST and counts[-2] * counts[-1] <= (chunk_cap or cap)
            and prod(counts) >= CHUNK_MIN_CANDS):
        b = read_part(parts[-1])  # short
        chunks, f, n, total = [], None, 0, 0
        for x in iter_part(parts[-2]):  # streamed: up to cap lines in all, `best` per file
            for y in b:
                if len((x + y).encode('utf-8')) > 255:
                    continue
                if f is None:
                    cp = os.path.join(OUT, 'parts', '%s_c%d.txt' % (key, len(chunks)))
                    f = open(cp, 'w', encoding='utf-8', newline='\n')
                f.write((x + y or '<empty>') + '\n')
                n += 1
                if n >= best:
                    f.close()
                    chunks.append((cp, n))
                    total, f, n = total + n, None, 0
        if f is not None:
            f.close()
            chunks.append((cp, n))
            total += n
        if chunks:
            parts[-2:], counts[-2:] = [chunks[0][0]], [total]
        else:
            chunks = None
    return parts, counts, chunks


def plan_slices(parts, counts, budget):
    """-> list of slices; a slice is a list of (part index, start line, end line) ranges, empty = whole job.
    Split the first leading part whose (job / its lines) fits the budget; the last part is never split. If none fits,
    split part 0 line by line and recurse on the rest."""
    total = prod(counts)
    if total <= budget or len(parts) < 2:
        return [[]]
    for i in range(len(parts) - 1):
        rest = total // counts[i]
        if counts[i] > 1 and rest <= budget:
            chunk = max(1, int(budget // rest))
            return [[(i, s, min(s + chunk, counts[i]))] for s in range(0, counts[i], chunk)]
    if counts[0] <= 1:
        sub = plan_slices(parts[1:], counts[1:], budget)
        return [[(i + 1, s, e) for (i, s, e) in sl] for sl in sub]
    sub = plan_slices(parts[1:], counts[1:], budget)
    return [[(0, l, l + 1)] + [(i + 1, s, e) for (i, s, e) in sl] for l in range(counts[0]) for sl in sub]


def halve_slices(slices, done):
    """A slice hit the time cap: split every slice that is not done in two (its widest line range), keep the done ones.
    -> (new plan, new done indexes), or None if no undone slice has a range of two or more lines to split."""
    plan, ndone, split = [], [], False
    for si, sl in enumerate(slices):
        if si in done:
            ndone.append(len(plan))
            plan.append(sl)
            continue
        wide = [(e - s, k) for k, (i, s, e) in enumerate(sl) if i >= 0 and e - s > 1]
        if not wide:
            plan.append(sl)
            continue
        _, k = max(wide)
        i, s, e = sl[k]
        mid = (s + e) // 2
        plan.append(list(sl[:k]) + [(i, s, mid)] + list(sl[k + 1:]))
        plan.append(list(sl[:k]) + [(i, mid, e)] + list(sl[k + 1:]))
        split = True
    return (plan, ndone) if split else None


def slice_parts(parts, sl, key, si):
    """Materialize the line ranges of one slice as part files (streamed)."""
    out = list(parts)
    for (i, s, e) in sl:
        p = os.path.join(OUT, 'parts', '%s_s%d_p%d.txt' % (key, si, i))
        write_part(p, (l for k, l in enumerate(iter_part(parts[i])) if s <= k < e))
        out[i] = p
    return out


# ------------------------------------------------------------------------------------------------ GPU lock
class GpuRun:
    """Run one GPU command under the queue/lock; the cap starts once we hold the GPU. -> (exit code, capped, secs)"""

    def __init__(self, cmd, cap_s, deadline, stderr_log, priority, env=None):
        self.cmd, self.cap_s, self.deadline, self.log, self.priority = cmd, cap_s, deadline, stderr_log, priority
        self.env = env   # None: this process's environment

    def run(self):
        gpuq = paths.GPUQ
        # gpuq keeps its queue next to gpuq.exe unless GPUQ_DIR points at another one (e.g. a queue shared with
        # other tools on this GPU): look for the lock where gpuq does
        lockdir = paths.gpu_lock_dir()
        if not os.path.exists(gpuq):
            sys.exit('gpuloop: %s not found (every GPU run goes through the gpuq queue)' % gpuq)
        flags = (['-priority'] if self.priority else []) + ['-max-min', '%g' % (self.cap_s / 60 + 1)]
        p = subprocess.Popen([gpuq] + flags + self.cmd, cwd=BIN, stdout=subprocess.PIPE,
                             stderr=open(self.log, 'w'), text=True, env=self.env)
        out = []
        reader = threading.Thread(target=lambda: out.extend(p.stdout), daemon=True)
        reader.start()

        def kill():   # our own gpuq by PID, with its job (/T)
            subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True)
        # wait until gpuq holds the lock (its owner file names gpuq's pid), then start the clock
        t_wait, shown, ran = time.time(), 0, True
        while p.poll() is None:
            try:
                if 'pid=%d\n' % p.pid in open(os.path.join(lockdir, 'owner')).read():
                    break
            except OSError:
                pass
            if time.time() > self.deadline:  # budget spent while queued: leave the queue
                kill()
                ran = False
                break
            if time.time() - t_wait > shown + 60:
                shown += 60
                log('    waiting in the GPU queue (%ds) ...' % shown)
            time.sleep(0.1)  # every job pays this poll once: 1 s here would cost a second per GPU job
        waited = time.time() - t_wait
        t0, capped = time.time(), not ran
        while p.poll() is None:
            if time.time() - t0 > self.cap_s:
                capped = True
                kill()
                break
            time.sleep(0.1)
        p.wait()
        reader.join(5)
        self.out = out  # the job's stdout lines
        ran_s = time.time() - t0
        # GPULOOP_REST="120,30": after every 120 s of GPU time, rest 30 s (hardware pacing)
        rest = os.environ.get('GPULOOP_REST')
        if rest:
            every, pause = (float(x) for x in rest.split(','))
            _REST[0] += ran_s
            if _REST[0] >= every:
                log('    rest %.0fs after %.0fs of GPU time' % (pause, _REST[0]))
                time.sleep(pause)
                _REST[0] = 0.0
        return p.returncode, capped, ran_s, waited


# ------------------------------------------------------------------------------------------------ driver
class Loop:
    def __init__(self, a):
        self.a = a
        self.deadline = time.time() + a.budget_min * 60
        self.targets = os.path.abspath(a.targets or paths.TARGETS)
        for d in ('parts', 'hits', 'tsets', 'prev'):
            os.makedirs(os.path.join(OUT, d), exist_ok=True)
        self.state_path = os.path.join(OUT, 'state.json')
        try:
            self.state = json.load(open(self.state_path))
        except (OSError, ValueError):
            self.state = {}
        self.state_lock = threading.Lock()
        self.result_lock = threading.Lock()
        self.rate = float(self.state.get('_rate', 1e11))  # gpuprod candidates/s, measured
        self.gpuprod = a.gpuprod or paths.GPUPROD
        if getattr(a, 'cpu_max', None) is None:
            # Small jobs are not run one by one (a GPU ticket and a gpuprod start each, or seconds of CPU each): they
            # are collected into one batch file per round (flush_small). In the first e2e run 336 such jobs took 4
            # minutes on the CPU; as one gpuprod -batch they take 3.6 s.
            a.cpu_max = 5e9
        if getattr(a, 'cpu_batch_max', None) is None:
            a.cpu_batch_max = SMALL_CPU_MAX
        self.exported = True  # False after a merge added names: export_round re-exports the names files
        self.small = []      # small jobs waiting for this round's batch (run_job with then=, flush_small)
        self.failed = []
        self.cur = None      # this round's result dict (note() appends to its 'notdry' list)

    def note(self, why):
        """Something of this round was not tried (budget cut, skipped, failed, missing): the round is not dry."""
        with self.result_lock:
            if self.cur is not None:
                self.cur['notdry'].append(why)

    # --- one loop at a time (the startup sweep deletes scratch files another run would still be using)
    def lock(self):
        p = os.path.join(OUT, 'run.lock')
        try:
            pid = int(open(p).read().strip())
        except (OSError, ValueError):
            pid = 0
        if pid and pid != os.getpid() and pid_alive(pid):
            sys.exit('gpuloop: another gpuloop is running (pid %d, %s)' % (pid, p))
        with open(p, 'w') as f:
            f.write('%d\n' % os.getpid())

    def unlock(self):
        rm([os.path.join(OUT, 'run.lock')])

    def sweep(self):
        """Startup housekeeping. parts/ is scratch: nothing in it is needed by a later run except the part folders
        of pending incremental jobs (folds, slices and delta files are rewritten from the modules' own part files).
        Old hit files, old state entries and unreferenced target sets go too."""
        keep = set()
        for job in self.state.get('pending_incr', []):
            for p in job_files(job):
                keep.add(os.path.normcase(os.path.abspath(os.path.dirname(p))))
        pdir, freed, n = os.path.join(OUT, 'parts'), 0, 0
        for e in list(os.scandir(pdir)):
            if e.is_dir():
                if os.path.normcase(os.path.abspath(e.path)) in keep:
                    continue
                for root, _, files in os.walk(e.path):
                    for fn in files:
                        freed += os.path.getsize(os.path.join(root, fn))
                        n += 1
                shutil.rmtree(e.path, ignore_errors=True)
            else:
                freed += e.stat().st_size
                n += 1
                rm([e.path])
        now = time.time()
        old_hits = [e.path for e in os.scandir(os.path.join(OUT, 'hits'))
                    if e.is_file() and now - e.stat().st_mtime > KEEP_DAYS_HITS * 86400]
        rm(old_hits)
        cut = time.strftime('%Y-%m-%d %H:%M', time.localtime(now - KEEP_DAYS_STATE * 86400))
        stale = [k for k, v in self.state.items()
                 if isinstance(v, dict) and 'status' in v and v.get('when', '9999') < cut]
        for k in stale:
            del self.state[k]
        used = {v.get('tset') for v in self.state.values() if isinstance(v, dict)}
        for mp in glob.glob(os.path.join(PREV, '*', 'meta.json')) + glob.glob(os.path.join(PREV, '*', 'pending', 'meta.json')):
            try:
                used.add(json.load(open(mp)).get('tset'))
            except (OSError, ValueError):
                pass
        old_tsets = [e.path for e in os.scandir(os.path.join(OUT, 'tsets'))
                     if e.is_file() and e.name[:-4] not in used and now - e.stat().st_mtime > 86400]
        rm(old_tsets)
        if n or old_hits or stale or old_tsets:
            log('sweep: %d scratch part files (%.1f GB), %d old hit files, %d old state entries, %d unused target sets removed'
                % (n, freed / 1e9, len(old_hits), len(stale), len(old_tsets)))
        self.save_state()

    def canary(self):
        """Known-answer check, once per run: a known name's hash is added to a copy of the targets and a tiny
        product that contains the name runs through the same path as every job (gpuq + gpuprod, and namehash
        product for the CPU path). Without it a broken build or a targets file the tools can't read looks exactly
        like a dry round."""
        name = None
        for line in open(paths.CRACKED, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and p[0] == 'murmur64' and '/' in p[2] and len(p[2]) > 24 and p[2].isascii():
                name = p[2]
                break
        if not name:
            return
        ct = os.path.join(OUT, 'canary-targets.tsv')
        with open(ct, 'w', encoding='utf-8', newline='\n') as f:
            body = open(self.targets, encoding='utf-8', errors='replace').read()
            f.write(body + ('' if body.endswith('\n') or not body else '\n'))
            f.write('canary\t64\t%016x\n' % murmur64(name))
        cut = name.rfind('/') + 1
        a, b = os.path.join(OUT, 'parts', 'canary_a.txt'), os.path.join(OUT, 'parts', 'canary_b.txt')
        write_part(a, [name[:cut], name[:cut] + 'zz_'])
        write_part(b, [name[cut:], 'canary_decoy_01', 'canary_decoy_02'])
        bf = os.path.join(OUT, 'parts', 'canary_batch.txt')
        write_batch(bf, [[a, b]])
        genv = dict(os.environ, GPUPROD_CPUMAX='0')   # the batch's tiny product on the GPU, not on gpuprod's host path
        bad = []
        for label, run in (('gpuprod', lambda out: GpuRun([self.gpuprod, ct, out, a, b], 120, self.deadline,
                                                         os.path.join(OUT, 'gpuprod.log'), self.a.priority).run()),
                           ('gpuprod -batch', lambda out: GpuRun([self.gpuprod, '-batch', ct, out, bf], 120,
                                                                 self.deadline, os.path.join(OUT, 'gpuprod.log'),
                                                                 self.a.priority, env=genv).run()),
                           ('namehash batch', lambda out: subprocess.run(
                               [mine_strings.NAMEHASH, 'batch', ct, out, str(self.a.cpu_threads), bf],
                               capture_output=True, text=True, timeout=120))):
            out = os.path.join(OUT, 'hits', 'canary-%s.tsv' % re.sub(r'[^a-z]+', '_', label))
            open(out, 'w').close()
            try:
                run(out)
            except (OSError, subprocess.TimeoutExpired) as e:
                bad.append('%s (%s)' % (label, e))
                continue
            if name not in open(out, encoding='utf-8', errors='replace').read():
                bad.append(label)
        rm([a, b, bf, ct])
        if bad:
            sys.exit('gpuloop: canary FAILED for %s: the known name %s was not found. Nothing was run.'
                     % (', '.join(bad), name))
        log('  canary ok (gpuprod, gpuprod -batch and namehash batch all find a known name)')

    def left(self):
        return self.deadline - time.time()

    def save_state(self):
        with self.state_lock:
            self.state['_rate'] = self.rate
            tmp = self.state_path + '.tmp'
            with open(tmp, 'w') as f:
                json.dump(self.state, f, indent=1)
            # Windows refuses the replace while anyone (a scanner, a reader) has state.json open: retry briefly
            for attempt in range(50):
                try:
                    os.replace(tmp, self.state_path)
                    return
                except PermissionError:
                    time.sleep(0.2)
            log('  warning: could not save state.json (kept in %s)' % tmp)

    def tset_id(self, tset):
        h = hashlib.sha1('\n'.join(sorted(tset)).encode()).hexdigest()[:16]
        p = os.path.join(OUT, 'tsets', h + '.txt')
        if not os.path.exists(p):
            with open(p, 'w') as f:
                f.write('\n'.join(sorted(tset)) + '\n')
        return h

    def tset_covers(self, tid_old, tset):
        """True if today's targets are a subset of an earlier run's targets."""
        p = os.path.join(OUT, 'tsets', '%s.txt' % tid_old)
        if not os.path.exists(p):
            return False
        old = set(l.strip() for l in open(p) if l.strip())
        return tset <= old

    def covered(self, key, tset):
        st = self.state.get(key)
        return bool(st) and st.get('status') == 'done' and self.tset_covers(st['tset'], tset)

    def merge(self, path, source):
        """-> new names (merged, or with --no-merge: hits not yet in the cracked list)."""
        if not os.path.exists(path) or os.path.getsize(path) == 0:
            return 0, 0
        rows = [l.rstrip('\n').split('\t') for l in open(path, encoding='utf-8', errors='replace')]
        rows = [r for r in rows if len(r) >= 3]
        if self.a.no_merge:
            known = mine_strings.known_names()
            new = {(r[1], r[2]) for r in rows if ('murmur64', int(r[1], 16)) not in known}
            return len(new), len(rows)
        new = mine_strings.merge_hits([path], source=source, export=False)  # exported once per round (export_round)
        if new:
            self.exported = False
        return new, len(rows)

    def export_round(self):
        """The names files (names/*.tsv, filediver/) follow index.tsv: one export per round that merged anything,
        not one per merge (merges are per job)."""
        if self.exported or self.a.no_merge:
            return
        try:
            with mine_strings.cracked_lock():
                mine_strings.export_lists(log=lambda *x: log('  export:', *x))
            self.exported = True
        except Exception as e:  # the index is fine; the exported lists lag it until the next export
            log('  export FAILED: %r (run scripts/export_names.py)' % e)
            self.note('export of the names files failed (%s)' % type(e).__name__)

    def add(self, result, k, n):
        with self.result_lock:
            result[k] += n

    # --- CPU side: gen streams through hashprobe, several at once
    def gen_one(self, m, rnd, result):
        if self.left() < 5:
            log('  gen: budget spent, %s skipped' % m)
            self.note('gen %s skipped (budget)' % m)
            return
        out = os.path.join(OUT, 'hits', 'r%d-gen-%s.tsv' % (rnd, m))
        cap = min(self.a.gen_min * 60, self.left())
        t0 = time.time()
        if module_has(os.path.join(RULES, m + '.py'), 'per_unit_run'):
            return self.own_run(m, out, t0, cap, result)
        if module_has(os.path.join(RULES, m + '.py'), 'gen_batch'):
            # the module writes its stream as products (folders x names); namehash multiplies and hashes them.
            # Much faster than piping every candidate as a text line through hashprobe.
            bf = os.path.join(OUT, 'parts', 'genbatch-%s.txt' % m)
            glog = out + '.genout'   # the module's stdout: a log file, never held in memory
            capped, ok, step, gerr = False, False, 'generator', ''
            rm([bf])  # a file left by an earlier run must never be taken for this call's output
            try:
                t_call = time.time()
                with open(glog, 'wb') as fo:
                    r = subprocess.run([sys.executable, os.path.join(RULES, m + '.py'), 'gen-batch', bf], cwd=ROOT,
                                       stdout=fo, stderr=subprocess.PIPE, timeout=max(cap, 1))
                if not os.path.getsize(glog):
                    rm([glog])
                gerr = (r.stderr or b'').decode('utf-8', 'replace').strip()
                if gerr:  # the module's own warnings (kept even when it exits 0)
                    with open(out + '.err', 'w', encoding='utf-8') as fe:
                        fe.write(gerr + '\n')
                    log('  gen %s: generator stderr (%d lines, kept in %s): %s'
                        % (m, len(gerr.splitlines()), out + '.err', gerr.splitlines()[-1][:300]))
                if r.returncode == 0:
                    try:
                        # mtime resolution and clock skew: 2 s of slack (the file was removed before the call)
                        fresh = os.path.getmtime(bf) >= t_call - 2
                    except OSError:
                        fresh = False
                    if fresh:
                        step = 'hashing'
                    else:  # exit 0 without this call's batch file: a broken module, not an empty stream
                        gerr = ('gen-batch exited 0 but wrote no batch file (%s %s)'
                                % (bf, 'is older than the call' if os.path.exists(bf) else 'is missing'))
                if step == 'hashing' and not self.a.gen_cpu:
                    # GPU: gpuprod -batch reads the same product file; one GPU setup for the whole
                    # file, small products on one host thread. It waits its turn in the GPU queue like every job.
                    env = dict(os.environ)
                    if os.environ.get('GPULOOP_REST'):
                        env['GPUPROD_REST'] = os.environ['GPULOOP_REST']
                    # Gen batches hold products with a long first list and tiny lists after it (per-set rules joined
                    # across sets). At gpuprod's default fold threshold (2000) it builds every merged string on the
                    # host: armor 363 s, binary 325 s per round. Measured at 100: 18 s and 22 s, same
                    # candidates, planted check 320/320. Big jobs keep the default (they are tuned for it).
                    env.setdefault('GPUPROD_SHORTLAST', os.environ.get('GPULOOP_GEN_SHORTLAST', '100'))
                    if os.path.exists(out):
                        os.remove(out)
                    left = max(cap - (time.time() - t0), 1)
                    r = subprocess.run([paths.GPUQ] + (['-priority'] if self.a.priority else []) +
                                       ['-max-min', '%g' % (left / 60 + 1), self.gpuprod, '-batch', self.targets, out, bf],
                                       capture_output=True, text=True, encoding='utf-8', errors='replace',
                                       timeout=left + 1800, env=env)
                    ok = r.returncode == 0 and 'batch done' in r.stdout
                    if r.returncode == 124:  # gpuq's time limit (-max-min): the batch was cut, not broken
                        capped = True
                    if ok:
                        log('  gen %s: %s' % (m, r.stdout.strip().splitlines()[-1]))
                elif step == 'hashing':
                    r = subprocess.run([mine_strings.NAMEHASH, 'batch', self.targets, out, str(self.a.cpu_threads), bf],
                                       capture_output=True, text=True, timeout=max(cap - (time.time() - t0), 1))
                    ok = r.returncode == 0
                    if ok:
                        log('  gen %s: %s' % (m, r.stdout.strip().splitlines()[-1]))
            except subprocess.TimeoutExpired:
                capped = True
            rm([bf])
            if not ok and not capped:
                err = gerr if step == 'generator' else (
                    r.stderr if isinstance(r.stderr, str) else (r.stderr or b'').decode('utf-8', 'replace')).strip()
                if step == 'generator':
                    # gen-batch itself broke: the text stream is the same rules through another writer
                    log('  gen %s: gen-batch generator failed (exit %s: %s), trying the text stream instead'
                        % (m, r.returncode, err.splitlines()[-1][:200] if err else 'no message'))
                else:
                    # the product file was written but hashing it failed: the text stream regenerates every
                    # candidate (slow) and hashes it with hashprobe on the CPU
                    log('  gen %s: hashing the gen-batch products failed (%s exit %s: %s), '
                        'regenerating as a text stream for hashprobe'
                        % (m, 'namehash batch' if self.a.gen_cpu else 'gpuq/gpuprod -batch', r.returncode,
                           err.splitlines()[-1][:200] if err else 'no message'))
            if ok or capped:
                return self.gen_done(m, out, t0, cap, capped, result)
        errp = out + '.err'
        with open(out, 'w', encoding='utf-8') as fo, open(errp, 'w', encoding='utf-8') as fe:
            gen = subprocess.Popen([sys.executable, os.path.join(RULES, m + '.py'), 'gen'], cwd=ROOT,
                                   stdout=subprocess.PIPE, stderr=fe)
            probe = subprocess.Popen([HASHPROBE, self.targets], stdin=gen.stdout, stdout=fo, stderr=subprocess.PIPE)
            gen.stdout.close()
            # hashprobe's stderr (its summary line, warnings) goes to the log with a timestamp and the module name,
            # not straight to the console
            perr = threading.Thread(target=lambda: [log('  gen %s: hashprobe: %s' % (m, l.decode('utf-8', 'replace')
                                                                                      .rstrip()))
                                                    for l in probe.stderr if l.strip()], daemon=True)
            perr.start()
            capped = False
            while probe.poll() is None:
                if time.time() - t0 > cap:
                    capped = True
                    gen.kill()
                    probe.kill()
                    break
                time.sleep(0.5)
            probe.wait()
            gen.wait()
            perr.join(5)
        # A generator that crashes writes nothing more and hashprobe then ends normally: without this check a broken
        # rule module is indistinguishable from a dry one.
        try:
            err = [l.strip() for l in open(errp, encoding='utf-8', errors='replace') if l.strip()]
        except OSError:
            err = []
        if not capped and (gen.returncode or probe.returncode):
            log('  gen %s FAILED (generator exit %s, hashprobe exit %s): %s' % (
                m, gen.returncode, probe.returncode, err[-1][:300] if err else 'no message'))
            with self.result_lock:
                result['failed'].append(m)
        elif err:  # exit 0 with warnings (e.g. resdump: no game install here, the module used its old cache)
            log('  gen %s: generator stderr (%d lines, kept in %s): %s' % (m, len(err), errp, err[-1][:300]))
        if not err:
            rm([errp])
        self.gen_done(m, out, t0, cap, capped, result)

    def own_run(self, m, out, t0, cap, result):
        """A module that checks its own candidates (a top-level per_unit_run, e.g. hd2 rules/bones.py: thin32 names
        checked per unit, not against the global targets): `python <m>.py run [--no-merge] --no-export` generates,
        checks and merges by itself and prints `new names: N`. Its stdout is kept in <out>.runout."""
        log_path = out + '.runout'
        cmd = [sys.executable, os.path.join(RULES, m + '.py'), 'run', '--no-export'] + (
            ['--no-merge'] if self.a.no_merge else [])
        capped, new, rc, err = False, 0, None, ''
        try:
            with open(log_path, 'w', encoding='utf-8') as fo:
                r = subprocess.run(cmd, cwd=ROOT, stdout=fo, stderr=subprocess.PIPE, timeout=max(cap, 1))
            rc, err = r.returncode, (r.stderr or b'').decode('utf-8', 'replace').strip()
        except subprocess.TimeoutExpired:
            capped = True
        text = open(log_path, encoding='utf-8', errors='replace').read() if os.path.exists(log_path) else ''
        mt = re.findall(r'^new names: (\d+)', text, re.M)
        if mt:
            new = int(mt[-1])
        with self.result_lock:
            if capped:
                result['capped'].append(m)
            elif rc or not mt:
                result['failed'].append(m)
                log('  gen %s FAILED (run exit %s): %s' % (m, rc, (err.splitlines() or ['no "new names" line'])[-1][:300]))
        if new:
            self.exported = False
        self.add(result, 'gen', new)
        log('  gen %-11s run: %d new (%ds%s; log %s)' % (m, new, time.time() - t0, ', CAPPED' if capped else '',
                                                        log_path))

    def gen_done(self, m, out, t0, cap, capped, result):
        new, hits = self.merge(out, 'rule: %s' % m)
        self.add(result, 'gen', new)
        self.add(result, 'hits', hits)
        with self.state_lock:
            gc = self.state.setdefault('gen_capped', {})
            if capped:
                gc[m] = {'when': time.strftime('%Y-%m-%d %H:%M'), 'cap_s': round(cap)}
                result['capped'].append(m)
            else:
                gc.pop(m, None)
        self.save_state()
        log('  gen %-11s %4d hits, %d new (%ds%s)' % (m, hits, new, time.time() - t0, ', CAPPED' if capped else ''))

    def gen_thread(self, mods, rnd, result):
        with ThreadPoolExecutor(max_workers=max(1, self.a.gen_par)) as ex:
            list(ex.map(lambda m: self.gen_one(m, rnd, result), mods))

    # --- GPU: one job = sliced gpuprod runs, resumable
    def run_job(self, name, parts, tset, tid, source, then=None):
        """Run a product job in slices; -> (done, new names, hits). Done slices are kept in state.json.
        A small job (<= --cpu-max candidates) joins this round's small-job batch. With `then`, the call returns None
        and then(done, new, hits) is called when the job has run: at once, or when the batch runs (flush_small; a
        job that is not small, the end of the incremental and the big step, or a full batch). Without `then` a small
        job runs now, with whatever small jobs are waiting."""
        res = self.run_job_now(name, parts, tset, tid, source, then)
        if then is None:
            return res
        if res is not None:
            then(*res)

    def run_job_now(self, name, parts, tset, tid, source, then):
        counts = [count_part(p) for p in parts]
        n = prod(counts)
        if n == 0:
            return True, 0, 0
        key = job_key(parts)
        if self.covered(key, tset):
            log('    skip %s: done before against a superset of these targets' % name)
            return True, 0, 0
        size = sum(os.path.getsize(p) for p in parts)
        if n <= self.a.cpu_max and size <= CPU_MAX_BYTES:
            rec = {'name': name, 'parts': list(parts), 'key': key, 'n': n, 'tid': tid, 'source': source,
                   'size': size, 'then': then}
            self.small.append(rec)
            if (then is None or sum(r['size'] for r in self.small) >= SMALL_BATCH_BYTES
                    or sum(r['n'] for r in self.small) >= self.rate * self.a.slice_min * 60):
                self.flush_small()
            return rec['res'] if then is None else None
        self.flush_small()  # a GPU job is next: the small ones waiting run first, not behind it
        try:
            return self.run_job_keyed(name, parts, counts, n, key, tset, tid, source)
        finally:  # folds, chunks and slice files of this job: rewritten from the parts whenever it runs again
            rm(glob.glob(os.path.join(OUT, 'parts', key + '_*')))

    def flush_small(self):
        """Run the waiting small jobs as one batch file: `namehash batch` on the CPU when they add up to at most
        --cpu-batch-max candidates (GPU setup would dominate), else `gpuprod -batch` through the GPU queue. Each hit
        is given to the job whose product holds it, so every job keeps its own source tag, merge and state entry."""
        recs, self.small = self.small, []
        if not recs:
            return
        total = sum(r['n'] for r in recs)
        stamp = '%s-%d' % (time.strftime('%m%d%H%M%S'), os.getpid())
        bf = os.path.join(OUT, 'parts', 'small-%s.txt' % stamp)
        out = os.path.join(OUT, 'hits', 'small-%s.tsv' % stamp)
        t0 = time.time()
        write_batch(bf, [r['parts'] for r in recs])
        open(out, 'w').close()
        on_cpu = total <= self.a.cpu_batch_max
        waited = 0
        if on_cpu:
            try:
                r = subprocess.run([mine_strings.NAMEHASH, 'batch', self.targets, out, str(self.a.cpu_threads), bf],
                                   capture_output=True, text=True, encoding='utf-8', errors='replace', timeout=900)
                done_lines = [l.strip() for l in r.stdout.splitlines() if l.startswith('batch done')]
                ok, capped = r.returncode == 0 and bool(done_lines), False
                tail = done_lines[-1] if done_lines else 'exit %s: %s' % (r.returncode, r.stderr.strip()[-200:])
            except subprocess.TimeoutExpired:
                ok, capped, tail = False, True, 'timeout'
        else:
            cap = min(self.a.job_min * 60, max(self.left() - 5, 5))
            g = GpuRun([self.gpuprod, '-batch', self.targets, out, bf], cap, self.deadline,
                       os.path.join(OUT, 'gpuprod.log'), self.a.priority)
            code, capped, secs, waited = g.run()
            done_lines = [l.strip() for l in getattr(g, 'out', []) if l.startswith('batch done')]
            ok = code == 0 and not capped and bool(done_lines)
            tail = done_lines[-1] if done_lines else ('capped' if capped else 'exit %s' % code)
            if ok and secs > 20:
                self.rate = max(RATE_FLOOR, 0.5 * self.rate + 0.5 * total / secs)
        rm([bf])
        # hits -> jobs: a hit belongs to the (first) job whose product holds it
        rows = [l.rstrip('\n').split('\t') for l in open(out, encoding='utf-8', errors='replace')]
        rows = [x for x in rows if len(x) >= 3]
        mine = [[] for _ in recs]
        for x, i in zip(rows, attribute([x[2] for x in rows], [rc['parts'] for rc in recs])):
            if i is None:  # cannot happen (the tools only write members of a product): keep it, under the first job
                log('    small-job batch: hit %s %s is in none of the products, kept under %s'
                    % (x[1], x[2][:120], recs[0]['name']))
                i = 0
            mine[i].append(x)
        results, tnew = [], 0
        for i, rc in enumerate(recs):
            new = hits = 0
            if mine[i]:
                p = '%s.%d' % (out, i)
                with open(p, 'w', encoding='utf-8', newline='\n') as f:
                    f.write(''.join('\t'.join(x) + '\n' for x in mine[i]))
                new, hits = self.merge(p, rc['source'])
                rm([p])
                log('      %s: %d hits, %d new' % (rc['name'], hits, new))
            tnew += new
            results.append((ok, new, hits))
        if ok:
            with self.state_lock:
                for rc in recs:
                    self.state[rc['key']] = {'status': 'done', 'tset': rc['tid'], 'name': rc['name'], 'cands': rc['n'],
                                             'cpu': on_cpu, 'batch': True, 'when': time.strftime('%Y-%m-%d %H:%M')}
            self.save_state()
        else:
            self.note('small-job batch of %d jobs %s (from %s)' % (len(recs), 'capped' if capped else 'failed',
                                                                   recs[0]['name']))
        log('    small-job batch: %d jobs, %.3gG candidates on the %s: %d hits, %d new, %ds%s%s  [%s]' % (
            len(recs), total / 1e9, 'CPU' if on_cpu else 'GPU', len(rows), tnew, time.time() - t0,
            ' (+%ds queued)' % waited if waited >= 1 else '', '' if ok else (' CAPPED' if capped else ' FAILED'), tail))
        for rc, res in zip(recs, results):
            rc['res'] = res
            if rc['then']:
                rc['then'](*res)

    def run_job_keyed(self, name, parts, counts, n, key, tset, tid, source):
        try:
            gparts, gcounts, chunks = fold(parts, counts, key, self.a.fold_cap, self.a.fold_best, self.a.chunk_cap)
        except FoldTooBig as e:
            # not run: recorded as skipped (never as done, so neither prev/ nor a pending job forgets it)
            log('    SKIPPED %s: %s (raise --fold-cap)' % (name, e))
            with self.state_lock:
                if (self.state.get(key) or {}).get('status') != 'partial':  # keep done slices of an earlier plan
                    self.state[key] = {'status': 'skipped', 'why': 'FoldTooBig: %s' % e, 'tset': tid, 'name': name,
                                       'cands': n, 'when': time.strftime('%Y-%m-%d %H:%M')}
            self.save_state()
            self.note('%s: skipped, fold too big' % name)
            return False, 0, 0
        budget = self.rate * self.a.slice_min * 60
        st = self.state.get(key) or {}
        if (st.get('status') == 'partial' and st.get('plan') and st.get('gcounts') == gcounts
                and self.tset_covers(st.get('tset', ''), tset)):
            # resume: the same part files (key) and today's targets are a subset of the targets the done slices ran
            # against. Keep the stored slice plan: the measured rate (so a fresh plan) and the target set change
            # all the time, and re-planning would throw the done slices away.
            slices = st['plan']
        else:
            if chunks:
                # each chunk of the folded tail is the last part in turn: a pseudo-range (-1, k, k+1) picks chunk k
                lead = plan_slices(gparts, gcounts[:-1] + [chunks[0][1]], budget)
                slices = [list(sl) + [(-1, k, k + 1)] for k in range(len(chunks)) for sl in lead]
            else:
                slices = plan_slices(gparts, gcounts, budget)
            st = {'status': 'partial', 'plan': slices, 'gcounts': gcounts, 'done': []}
        st.update({'tset': tid, 'nslices': len(slices), 'name': name, 'cands': n,
                   'when': time.strftime('%Y-%m-%d %H:%M')})
        with self.state_lock:
            self.state[key] = st
        done = set(st['done'])
        total_new = total_hits = 0
        log('    %s: %.3gG candidates, parts %s -> gpuprod %s, %d slice(s) (%d done before)' % (
            name, n / 1e9, counts, gcounts, len(slices), len(done)))
        for si, sl in enumerate(slices):
            if si in done:
                continue
            if self.left() < 15:
                log('    budget spent: %s stops at slice %d/%d (resumes next run)' % (name, si + 1, len(slices)))
                self.note('%s: budget cut at slice %d/%d' % (name, si + 1, len(slices)))
                self.save_state()
                return False, total_new, total_hits
            pick = [x for x in sl if x[0] == -1]
            ranges = [x for x in sl if x[0] != -1]
            sparts = slice_parts(gparts, ranges, key, si) if ranges else list(gparts)
            if pick:
                if not chunks or pick[0][1] >= len(chunks):  # a stored plan that no longer fits: plan again next time
                    st.pop('plan', None)
                    st['done'] = []
                    self.save_state()
                    self.note('%s: stale slice plan, re-planned next time' % name)
                    return False, total_new, total_hits
                sparts[-1] = chunks[pick[0][1]][0]
            scount = prod(count_part(p) for p in sparts) if sl else prod(gcounts)
            out = os.path.join(OUT, 'hits', '%s-%s-s%d.tsv' % (time.strftime('%m%d%H%M%S'), re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:50], si))
            open(out, 'w').close()
            cap = min(self.a.job_min * 60, max(self.left() - 5, 5))
            code, capped, secs, waited = GpuRun([self.gpuprod, self.targets, out] + sparts, cap, self.deadline,
                                                os.path.join(OUT, 'gpuprod.log'), self.a.priority).run()
            if capped and secs < 1:
                log('    %s: not run, the budget ran out in the GPU queue (%ds)' % (name, waited))
                self.note('%s: budget ran out in the GPU queue' % name)
                self.save_state()
                return False, total_new, total_hits
            new, hits = self.merge(out, source)
            total_new += new
            total_hits += hits
            ok = code == 0 and not capped
            if ok:
                done.add(si)
                st['done'] = sorted(done)
                if secs > 20:  # a long enough run to measure the rate
                    self.rate = max(RATE_FLOOR, 0.5 * self.rate + 0.5 * scount / secs)
            elif capped:
                self.rate = max(RATE_FLOOR, self.rate / 2)  # re-plan smaller next time
                if cap >= self.a.job_min * 60 - 1:  # cut by the slice cap, not by the budget: this plan can't finish
                    halved = halve_slices(slices, done)
                    if halved:  # keep the done slices, halve the others (the next run resumes with these)
                        st['plan'], st['done'] = halved
                        st['nslices'] = len(halved[0])
                    else:  # nothing left to split: plan again from the (now halved) rate
                        st.pop('plan', None)
                        st['done'] = []
            tail = ''
            try:
                tail = [l for l in open(os.path.join(OUT, 'gpuprod.log')) if 'gpuprod:' in l][-1].strip()
            except (OSError, IndexError):
                pass
            log('    %s slice %d/%d: %d hits, %d new, %ds on GPU (+%ds queued)%s  [%s]' % (
                name, si + 1, len(slices), hits, new, secs, waited,
                ' CAPPED' if capped else (' exit %s' % code if code else ''), tail))
            self.save_state()
            rm(glob.glob(os.path.join(OUT, 'parts', '%s_s%d_p*.txt' % (key, si))))
            if not ok:
                self.note('%s: slice %d/%d %s' % (name, si + 1, len(slices), 'capped' if capped else 'exit %s' % code))
                return False, total_new, total_hits
        st['status'] = 'done'
        st.pop('plan', None)
        self.save_state()
        return True, total_new, total_hits

    # --- incremental step: namehash's CPU phases now, its product phases as pending GPU jobs
    def incr_round(self, rnd, result, tset, tid):
        d = os.path.join(OUT, 'parts', 'incr-%s' % time.strftime('%Y%m%d-%H%M%S'))
        # namehash writes work/<game>/hits.tsv; mine_strings.write() merges it (applying the thin32 / zone-affix rules)
        hits = os.path.join(WORK, 'hits.tsv')
        t0 = time.time()
        r = subprocess.run([mine_strings.NAMEHASH, os.path.join(WORK, 'strings.txt'), self.targets,
                            os.path.join(WORK, 'dirs.txt'), hits, str(self.a.cpu_threads), '-incr', mine_strings.STATE,
                            '-gpu-parts', d], capture_output=True, text=True, encoding='utf-8', errors='replace')
        if r.returncode:
            log('  incr: namehash failed (%s): %s' % (r.returncode, (r.stderr or r.stdout).strip()[-300:]))
            self.note('incr: namehash failed (exit %s)' % r.returncode)
            return
        for l in r.stdout.splitlines():
            if l.startswith(('incr:', 'phase 2', 'phase 4', 'phase 6', 'phase 7', 'phases 4/6/7')):
                log('  ' + l.strip())
        nh = sum(1 for _ in open(hits, encoding='utf-8', errors='replace')) if os.path.exists(hits) else 0
        new = 0
        if nh and not self.a.no_merge:
            before = len(mine_strings.read_cracked())
            mine_strings.write(export=False)  # exported once per round (export_round)
            new = len(mine_strings.read_cracked()) - before
            self.exported = False  # write() may also have replaced names: export (0.3 s) rather than guess
        self.add(result, 'incr', new)
        self.add(result, 'hits', nh)
        log('  incr CPU phases: %d hits, %d new (%ds)' % (nh, new, time.time() - t0))
        # jobs.txt: one job per line, part files separated by tabs, or `batch<TAB>file<TAB>candidates`
        jobs_txt, njobs = os.path.join(d, 'jobs.txt'), 0
        if os.path.exists(jobs_txt):
            with self.state_lock:
                pend = self.state.setdefault('pending_incr', [])
                for i, l in enumerate(open(jobs_txt, encoding='utf-8')):
                    f = [p for p in l.rstrip('\n').split('\t') if p]
                    name = 'incr-%s-%d' % (os.path.basename(d)[5:], i)
                    if f and f[0] == 'batch':
                        pend.append({'name': name, 'batch': f[1], 'cands': float(f[2])})
                    elif f:
                        pend.append({'name': name, 'parts': f})
                    njobs += bool(f)
            self.save_state()
        # only now (the jobs are pending in state.json) the round's state replaces the previous one: a crash before
        # this point leaves the old state, so the next round writes the same candidates again instead of losing them
        staged = os.path.join(d, 'state')
        if os.path.isdir(staged):
            try:
                os.makedirs(mine_strings.STATE, exist_ok=True)
                for fn in os.listdir(staged):
                    os.replace(os.path.join(staged, fn), os.path.join(mine_strings.STATE, fn))
                shutil.rmtree(staged, ignore_errors=True)
            except OSError as e:  # the old state stays (in part): the next round writes some candidates again
                log('  incr: could not move the new state into %s: %s' % (mine_strings.STATE, e))
                self.note('incr: state not saved (%s)' % e)
        log('  incr: %d GPU jobs pending' % njobs)
        if not njobs:  # nothing pending refers to the folder
            shutil.rmtree(d, ignore_errors=True)

    def run_batch_job(self, name, bf, cands, tset, tid, source):
        """One incremental batch file (many small products): `gpuprod -batch` through the GPU queue, or `namehash
        batch` on the CPU when it holds at most --cpu-batch-max candidates. Not sliced: namehash writes them at a few
        seconds of GPU time each.
        -> (done, new names, hits)"""
        key = job_key([bf])
        if self.covered(key, tset):
            log('    skip %s: done before against a superset of these targets' % name)
            return True, 0, 0
        out = os.path.join(OUT, 'hits', '%s-%s.tsv' % (time.strftime('%m%d%H%M%S'), re.sub(r'[^A-Za-z0-9_.-]+', '_', name)[:50]))
        open(out, 'w').close()
        t0 = time.time()
        on_cpu = cands <= self.a.cpu_batch_max and os.path.getsize(bf) <= CPU_MAX_BYTES  # GPU setup would dominate
        if on_cpu:
            try:
                r = subprocess.run([mine_strings.NAMEHASH, 'batch', self.targets, out, str(self.a.cpu_threads), bf],
                                   capture_output=True, text=True, timeout=900)
                ok, capped, tail = r.returncode == 0, False, (r.stdout.strip().splitlines() or [''])[-1]
            except subprocess.TimeoutExpired:
                ok, capped, tail = False, True, 'timeout'
            waited = 0
        else:
            cap = min(self.a.job_min * 60, max(self.left() - 5, 5))
            g = GpuRun([self.gpuprod, '-batch', self.targets, out, bf], cap, self.deadline,
                       os.path.join(OUT, 'gpuprod.log'), self.a.priority)
            code, capped, secs, waited = g.run()
            done_lines = [l.strip() for l in getattr(g, 'out', []) if l.startswith('batch done')]
            ok = code == 0 and not capped and bool(done_lines)
            tail = done_lines[-1] if done_lines else ''
            if ok and secs > 20:  # a long enough run to measure the rate
                self.rate = max(RATE_FLOOR, 0.5 * self.rate + 0.5 * cands / secs)
        new, hits = self.merge(out, source)
        if ok:
            with self.state_lock:
                self.state[key] = {'status': 'done', 'tset': tid, 'name': name, 'cands': cands, 'cpu': on_cpu,
                                   'when': time.strftime('%Y-%m-%d %H:%M')}
            self.save_state()
        else:
            self.note('%s: batch %s' % (name, 'capped' if capped else 'failed'))
        log('    %s: batch of %.3gG candidates on the %s: %d hits, %d new, %ds%s%s  [%s]' % (
            name, cands / 1e9, 'CPU' if on_cpu else 'GPU', hits, new, time.time() - t0,
            ' (+%ds queued)' % waited if waited >= 1 else '', '' if ok else (' CAPPED' if capped else ' FAILED'), tail))
        return ok, new, hits

    def run_pending_incr(self, result, tset, tid):
        def finish(job, done, new, hits):
            self.add(result, 'incr', new)
            self.add(result, 'hits', hits)
            if not done:
                return
            files = job_files(job)
            with self.state_lock:
                self.state['pending_incr'] = [j for j in self.state['pending_incr'] if j['name'] != job['name']]
                left = {os.path.dirname(p) for j in self.state['pending_incr'] for p in job_files(j)}
            self.save_state()
            for dd in {os.path.dirname(p) for p in files} - left:  # its part folder, once nothing waits on it
                if os.path.basename(dd).startswith('incr-') and os.path.dirname(dd) == os.path.join(OUT, 'parts'):
                    shutil.rmtree(dd, ignore_errors=True)
        try:
            for job in list(self.state.get('pending_incr', [])):
                if self.left() < 15:
                    self.note('incr: budget spent, %d pending GPU jobs left' % len(self.state.get('pending_incr', [])))
                    return
                files = job_files(job)
                if not all(os.path.exists(p) for p in files):
                    log('    pending %s: part files gone, dropped' % job['name'])
                    self.note('incr %s: part files gone, its candidates were never tried' % job['name'])
                    finish(job, True, 0, 0)
                elif job.get('batch'):
                    self.flush_small()
                    finish(job, *self.run_batch_job(job['name'], job['batch'], job.get('cands', 0), tset, tid,
                                                    incr_source(job)))
                else:  # a small part job joins the small-job batch; finish() runs when it has run
                    self.run_job(job['name'], job['parts'], tset, tid, incr_source(job),
                                 then=lambda d, n, h, job=job: finish(job, d, n, h))
        finally:
            self.flush_small()

    # --- rule modules' big jobs: only the new candidates, when possible
    def delta_terms(self, jid, parts, tset):
        """-> list of part lists covering only candidates with a new line, or None (run the full job)."""
        pdir = os.path.join(PREV, jid)
        try:
            meta = json.load(open(os.path.join(pdir, 'meta.json')))
        except (OSError, ValueError):
            return None
        if meta.get('nparts') != len(parts) or not self.tset_covers(meta.get('tset', ''), tset):
            return None
        counts = [count_part(p) for p in parts]
        if max(counts) > DELTA_MAX_LINES and prod(counts) < DELTA_BIG_MIN:
            return None  # hashing a multi-million-line part costs more than running a small job again
        terms, old_files, old_counts = [], [], []
        for i, p in enumerate(parts):
            prevp = os.path.join(pdir, 'p%d.txt' % i)
            if counts[i] <= DELTA_MAX_LINES and count_part(prevp) <= DELTA_MAX_LINES:
                prev = set(iter_part(prevp))  # exact
                has, seen = prev.__contains__, set()
            else:
                # big part: sorted 64-bit digests of the previous lines (8 bytes a line instead of a string each).
                # A new line whose digest equals an old one would be skipped: ~N^2 / 2^64, 5e-6 for 10M lines.
                prev = array.array('Q', sorted(line_digest(x) for x in iter_part(prevp)))

                def has(x, prev=prev):
                    h = line_digest(x)
                    k = bisect.bisect_left(prev, h)
                    return k < len(prev) and prev[k] == h
                seen = None  # no duplicate filter (a duplicate line only repeats candidates)
            qo, qn = self.delta_files(jid, i)
            n_old = n_new = 0
            with open(qo, 'w', encoding='utf-8', newline='\n') as fo, open(qn, 'w', encoding='utf-8', newline='\n') as fn:
                for x in iter_part(p):  # streamed
                    if seen is not None:
                        if x in seen:
                            continue
                        seen.add(x)
                    if has(x):
                        fo.write((x or '<empty>') + '\n')
                        n_old += 1
                    else:
                        fn.write((x or '<empty>') + '\n')
                        n_new += 1
            del prev, has, seen
            if n_new and all(old_counts):
                terms.append(old_files[:i] + [qn] + list(parts[i + 1:]))
            old_files.append(qo)
            old_counts.append(n_old)
        return terms

    def delta_files(self, jid, i):
        return (os.path.join(OUT, 'parts', '%s_dold%d.txt' % (jid, i)),
                os.path.join(OUT, 'parts', '%s_dnew%d.txt' % (jid, i)))

    def save_prev(self, jid, parts, tid):
        pdir = os.path.join(PREV, jid)
        os.makedirs(pdir, exist_ok=True)
        for i, p in enumerate(parts):
            shutil.copyfile(p, os.path.join(pdir, 'p%d.txt' % i))
        json.dump({'nparts': len(parts), 'tset': tid, 'when': time.strftime('%Y-%m-%d %H:%M')},
                  open(os.path.join(pdir, 'meta.json'), 'w'))

    # A job whose part files grow every round (a rule that feeds on the known names) gets a new key each time, so a
    # job too big for one run would start over forever and never reach the only-new-candidates path. When a full
    # job stops with slices done, its part files are frozen in prev/<jid>/pending; later runs finish that snapshot
    # first (same key -> the done slices count), record it as the complete run, and then only the lines added since
    # are left as delta terms.
    def pending_parts(self, jid, tset):
        pdir = os.path.join(PREV, jid, 'pending')
        try:
            meta = json.load(open(os.path.join(pdir, 'meta.json')))
        except (OSError, ValueError):
            return None
        parts = [os.path.join(pdir, 'p%d.txt' % i) for i in range(meta.get('nparts', 0))]
        if not parts or not all(os.path.exists(p) for p in parts) or not self.tset_covers(meta.get('tset', ''), tset):
            return None
        return parts

    def save_pending(self, jid, parts, tid):
        pdir = os.path.join(PREV, jid, 'pending')
        os.makedirs(pdir, exist_ok=True)
        for i, p in enumerate(parts):
            shutil.copyfile(p, os.path.join(pdir, 'p%d.txt' % i))
        json.dump({'nparts': len(parts), 'tset': tid, 'when': time.strftime('%Y-%m-%d %H:%M')},
                  open(os.path.join(pdir, 'meta.json'), 'w'))

    def big_round(self, mods, rnd, result, tset, tid):
        jobs, notes = [], []
        for mi, m in enumerate(mods):
            if self.left() < 10:
                log('    budget spent: big jobs of %s not written' % ', '.join(mods[mi:]))
                notes.append('big: budget spent before %s' % ', '.join(mods[mi:]))
                break
            for label, parts in big_jobs(m, notes=notes):
                missing = [p for p in parts if not os.path.exists(p)]
                if missing:
                    log('    %s/%s: missing part %s' % (m, label, missing[0]))
                    notes.append('%s/%s: missing part file' % (m, label))
                    continue
                counts = [count_part(p) for p in parts]
                jobs.append((prod(counts), m, label, parts, counts))
        for why in notes:
            self.note(why)
        jobs.sort(key=lambda j: j[0])  # smallest first: most jobs finish inside the budget
        if self.a.list:
            for n, m, label, parts, counts in jobs:
                log('    %-11s %-40s %.3gG candidates, parts %s' % (m, label, n / 1e9, counts))
            return
        for k, (n, m, label, parts, counts) in enumerate(jobs):
            if self.left() < 15:
                log('    budget spent: %s/%s and later jobs not run' % (m, label))
                self.note('big: budget cut, %d jobs not run (from %s/%s)' % (len(jobs) - k, m, label))
                break
            if n == 0:
                continue
            if self.a.max_cands and n > self.a.max_cands:
                log('    skip %s/%s: %.3gG candidates > --max-cands' % (m, label, n / 1e9))
                self.note('%s/%s: skipped by --max-cands' % (m, label))
                continue
            jid = re.sub(r'[^A-Za-z0-9_.-]+', '_', '%s__%s' % (m, label))[:80]
            pend = self.pending_parts(jid, tset)
            if pend:
                log('    %s/%s: finishing the snapshot of an unfinished run first' % (m, label))
                done, new, hits = self.run_job('%s/%s (snapshot)' % (m, label), pend, tset, tid,
                                               'rule: %s big (%s)' % (m, label))
                self.add(result, 'big', new)
                self.add(result, 'hits', hits)
                if not done:
                    continue
                self.save_prev(jid, pend, tid)
                shutil.rmtree(os.path.join(PREV, jid, 'pending'), ignore_errors=True)
            terms = self.delta_terms(jid, parts, tset)
            dfiles = [f for i in range(len(parts)) for f in self.delta_files(jid, i)]
            if terms is None:
                terms = [parts]
            elif not terms:
                log('    skip %s/%s: no new lines since its last complete run' % (m, label))
                rm(dfiles)
                continue
            else:
                log('    %s/%s: %d delta term(s) instead of the full %.3gG' % (m, label, len(terms), n / 1e9))
            if len(terms) == 1:
                # one product: a small one joins the round's small-job batch, and the bookkeeping waits for it
                tp = terms[0]

                def then(done, new, hits, jid=jid, parts=parts, tp=tp, dfiles=dfiles):
                    self.add(result, 'big', new)
                    self.add(result, 'hits', hits)
                    rm(dfiles)
                    if done:
                        self.save_prev(jid, parts, tid)
                    elif tp is parts and (self.state.get(job_key(parts)) or {}).get('done'):
                        self.save_pending(jid, parts, tid)
                self.run_job('%s/%s' % (m, label) + ('' if tp is parts else ' d0'), tp, tset, tid,
                             'rule: %s big (%s)' % (m, label), then=then)
                continue
            all_done = True
            for ti, tp in enumerate(terms):
                name = '%s/%s' % (m, label) + ('' if tp is parts else ' d%d' % ti)
                done, new, hits = self.run_job(name, tp, tset, tid, 'rule: %s big (%s)' % (m, label))
                self.add(result, 'big', new)
                self.add(result, 'hits', hits)
                all_done = all_done and done
                if not done:
                    break
            rm(dfiles)
            if all_done:
                self.save_prev(jid, parts, tid)
            elif terms[0] is parts and (self.state.get(job_key(parts)) or {}).get('done'):
                self.save_pending(jid, parts, tid)  # a full run that got part of the way: freeze it for next time
        self.flush_small()  # small jobs still waiting (every job was small, or the budget cut the list)

    # --- sibling solve (loop/sibling_step.py): matches are mostly chance, so they only go to a review queue
    def sibling_round(self, rnd, result):
        """Run the pending sibling groups for up to --sibling-min. Queued matches are not new names. Groups left when
        the cap hits (or a broken batch) are a note: the round is then not dry. Nothing pending: quiet."""
        if getattr(self.a, 'no_sibling', False) or getattr(self.a, 'list', False):
            return None
        cap = min(self.a.sibling_min * 60, self.left() - 15)
        if self.left() - 15 < 20:
            log('  sibling: budget spent, step not run')
            self.note('sibling step not run (budget)')
            return None
        import sibling_step
        try:
            st = sibling_step.run_step(minutes=cap / 60, priority=self.a.priority, rest_counter=_REST,
                                       log=lambda *x: log(*x))
        except Exception as e:  # a broken step must not kill the loop, but it is not dry either
            log('  sibling: step FAILED: %r' % e)
            self.note('sibling step failed (%s)' % type(e).__name__)
            return None
        with self.result_lock:
            result['sibling'] = st
        if st['pending']:
            self.note('sibling: %d groups pending%s' % (st['pending'], ' (time cap)' if st.get('capped') else ''))
        if st.get('failed'):
            self.note('sibling: %d batches incomplete' % st['failed'])
        log('  sibling round %d: %d groups run, %d pending, %d queued (%d near-certain) -> %s' % (
            rnd, st['run'], st['pending'], st['queued'], st['certain'], 'review with scripts/review_queue.py'
            if st['queued'] else 'nothing new to review'))
        return st

    def run(self):
        if self.a.list:
            return self.run_rounds()
        self.lock()
        try:
            self.sweep()
            return self.run_rounds()
        finally:
            self.unlock()

    def run_rounds(self):
        a = self.a
        mods = modules(set(a.modules.split(',')) if a.modules else None)
        total, dry, why_not = 0, False, []
        for rnd in range(1, a.max_rounds + 1):
            if self.left() < 15:
                log('budget spent before round %d' % rnd)
                why_not = ['budget spent before round %d' % rnd]
                break
            log('round %d (%.1f min left)' % (rnd, self.left() / 60))
            if not a.no_rebuild and not a.list:
                subprocess.run([sys.executable, os.path.join(paths.LOOP, 'mine_strings.py'), 'targets'], cwd=ROOT,
                               check=True, capture_output=True)
            tset = target_set(self.targets)
            tid = self.tset_id(tset)
            log('  %d 64-bit targets (%s)' % (len(tset), self.targets))
            if rnd == 1 and not a.list:
                self.canary()
            result = {'gen': 0, 'big': 0, 'incr': 0, 'hits': 0, 'capped': [], 'failed': [], 'notdry': []}
            with self.result_lock:
                self.cur = result
            th = None
            if not a.no_gen and not a.list:
                th = threading.Thread(target=self.gen_thread, args=([m for m, _ in mods], rnd, result))
                th.start()
            if not a.no_incr and not a.list:
                self.incr_round(rnd, result, tset, tid)
                self.run_pending_incr(result, tset, tid)
            if not a.no_big:
                self.big_round([m for m, has in mods if has], rnd, result, tset, tid)
            if th:
                th.join()
            if a.list:
                return
            sib = self.sibling_round(rnd, result)  # review queue only: never counted as new names
            self.export_round()
            new = result['gen'] + result['big'] + result['incr']
            total += new
            log('round %d: %d new names (incr %d, gen %d, big %d; %d hits incl. known)%s' % (
                rnd, new, result['incr'], result['gen'], result['big'], result['hits'],
                '; sibling: %d groups run, %d pending, %d queued, %d near-certain' % (
                    sib['run'], sib['pending'], sib['queued'], sib['certain']) if sib else ''))
            if result['capped']:
                log('  WARNING: gen streams cut at --gen-min %g: %s (their tails were not tried; raise --gen-min)'
                    % (a.gen_min, ', '.join(sorted(result['capped']))))
            if result['failed']:
                self.failed = sorted(set(self.failed) | set(result['failed']))
                log('  WARNING: gen streams FAILED: %s (their candidates were not tried; see the lines above)'
                    % ', '.join(sorted(result['failed'])))
            # "dry" = nothing new AND everything of the round was tried: no budget cut, skip, failure or missing file
            why_not = (['gen %s capped' % m for m in sorted(result['capped'])] +
                       ['gen %s failed' % m for m in sorted(result['failed'])] + result['notdry'])
            if why_not:
                log('  round %d NOT dry: %d item(s) not tried: %s' % (rnd, len(why_not), '; '.join(why_not[:12]) +
                                                                       (' ...' if len(why_not) > 12 else '')))
            if new == 0:
                # Work held over by a time cap (sibling groups, incomplete sibling batches) resumes in the next round:
                # keep going while that work is the only reason the round is not dry and the round made progress.
                resumable = [w for w in why_not if w.startswith('sibling:')]
                if why_not and len(resumable) == len(why_not) and sib and sib.get('run', 0) > 0 \
                        and self.left() >= 15 * 60:
                    log('  round %d: no new names, %d held-over item(s) resume in the next round'
                        % (rnd, len(resumable)))
                    continue
                dry = not why_not
                break
        else:
            why_not = ['--max-rounds %d reached with new names in the last round' % a.max_rounds] + why_not
        with self.result_lock:
            self.cur = None
        pend = len(self.state.get('pending_incr', []))
        log('gpuloop %s: %d new names%s%s' % (
            'done (DRY)' if dry else 'STOPPED (not dry)', total,
            '; %d incremental GPU jobs still pending (resume next run)' % pend if pend else '',
            '; FAILED gen streams: %s' % ', '.join(self.failed) if self.failed else ''))
        if not dry:
            log('  not dry because: %s' % ('; '.join(why_not[:20]) + (' ...' if len(why_not) > 20 else '')
                                          if why_not else 'unknown'))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--modules', help='comma-separated rule modules (default: all)')
    ap.add_argument('--budget-min', type=float, default=120, help='wall-clock budget for the whole loop')
    ap.add_argument('--job-min', type=float, default=15, help='GPU-time cap per slice (queue wait excluded)')
    ap.add_argument('--slice-min', type=float, default=9, help='planned GPU time per slice (from the measured rate)')
    ap.add_argument('--gen-min', type=float, default=15, help='cap per gen stream')
    ap.add_argument('--gen-par', type=int, default=4, help='gen streams at once')
    ap.add_argument('--cpu-threads', type=int, default=paths.CPU_THREADS,
                    help='namehash threads (incremental CPU phases, small jobs; default: CPU count minus 2)')
    ap.add_argument('--cpu-max', type=float, default=None,
                    help='small jobs: up to this many candidates (and <= 400 MB of part files) a job is not run on its own '
                         'but joins the round\'s small-job batch (default: 5e9)')
    ap.add_argument('--cpu-batch-max', type=float, default=None,
                    help='a small-job batch or incremental batch file of at most this many candidates in all runs on the '
                         'CPU (namehash batch), a bigger one on the GPU (gpuprod -batch through gpuq); default 1e8, '
                         'where the two take about the same time')
    ap.add_argument('--max-rounds', type=int, default=30)
    ap.add_argument('--max-cands', type=float, default=0, help='skip big jobs with more candidates')
    ap.add_argument('--fold-cap', type=int, default=4_000_000, help='max lines of a fold that is needed (13-part limit)')
    ap.add_argument('--chunk-cap', type=int, default=None,
                    help='max lines of a chunk-fold (short last part folded with its neighbour, written as '
                         'chunk files); default: --fold-cap. A CPU-only box wants this high: cpuprod is ~7x '
                         'slower on a last part of a few dozen lines')
    ap.add_argument('--fold-best', type=int, default=150_000,
                    help='fold trailing parts into a last part of at most this many lines (the fast range for gpuprod)')
    ap.add_argument('--targets', help='fixed targets file (default: work/<game>/targets.tsv, rebuilt per round)')
    ap.add_argument('--no-rebuild', action='store_true', help="don't run mine_strings.py targets")
    ap.add_argument('--no-gen', action='store_true')
    ap.add_argument('--gen-cpu', action='store_true', help='hash the gen product files with namehash on the CPU '
                                                           '(default: gpuprod -batch on the GPU)')
    ap.add_argument('--no-big', action='store_true')
    ap.add_argument('--no-incr', action='store_true', help='skip the incremental strings x known-names step')
    ap.add_argument('--no-sibling', action='store_true', help='skip the sibling solve step (review queue only)')
    ap.add_argument('--sibling-min', type=float, default=10,
                    help='time cap per round for the sibling solve step; groups left over resume next round / run')
    ap.add_argument('--no-merge', action='store_true', help="don't write index.tsv (tests)")
    ap.add_argument('--priority', action='store_true', help='gpuq -priority: ahead of normal waiters (for one main loop only)')
    ap.add_argument('--list', action='store_true', help='only write the part files and list the big jobs')
    ap.add_argument('--gpuprod', help='gpuprod binary (default: gpuprod.exe in CRACKER_BIN, bin/)')
    lp = Loop(ap.parse_args())
    lp.run()
    if lp.failed:  # the final line names them; a script running the loop must not take the run for a clean one
        sys.exit(3)


if __name__ == '__main__':
    main()
