#!/usr/bin/env python3
"""Sibling solve as a step of the rule loop: vocabulary-free names from same-archive siblings.

For each unnamed resource, siblings = named resources of the same type that share an archive with it. Every sibling
name is cut at token boundaries ('/' and '_') into beginnings and endings; gpusolve solves 1..N free characters
(a-z0-9_) between ANY beginning and ANY ending of the group:  name = <beginning> <free piece> <ending>.
One group = (type, archive set). It finds real names (e.g. add_variation_10mps_1, oasis_vista_6km_01,
dunewalker__torso_nac), but the matches are exact hash matches that are MOSTLY CHANCE: far more chance matches than
real names. So nothing here is merged automatically: matches go to a review queue that readers go through
(scripts/review_queue.py builds the reading chunks and accepts the names readers keep).

  python loop/sibling_step.py run [--minutes M]    run the step standalone (same code path as the loop)
  python loop/sibling_step.py status               groups, groups pending, queue rows by status
  python loop/sibling_step.py plan                 groups, targets and planned work on the real data (no GPU)
  python loop/sibling_step.py plant [n]            GPU known-answer test: hide n real names, solve them back
                                                   (temp state and queue; never touches the real files)

Groups. Small group: the union of the same-type named sets of the group's archives that have <= SIB_MAXSIB (300)
names, when that union is <= SIB_MAXSIB: free length up to SIB_MAXN (10), work budget SIB_GROUP (3e12). Big group
(only larger sibling sets): the union of all its archives' sets (<= SIB_MAXSIB_BIG names), free length up to
SIB_MAXN_BIG (9), budget SIB_GROUP_BIG (1e12): the cross product is noisier. Archives with more than SIB_MEGA (4000)
resources say nothing about siblings: their large sets never enter a big group (a small same-type set in one still
counts). Fixed order: smallest beginnings x endings first.

Work plan per group: k = 0..5 guessed characters (one single-character part file per guessed character: joining them
was measured 40x slower with many endings), u = 1..min(8, maxn - k) solved characters; levels are added while the
group's budget allows. Calls are split at SIB_CALL (4e12) work; jobs are packed into `gpusolve -batch` files of about
SIB_BATCH_S (60) seconds at the measured rate (SIB_BATCH, 5e12, before a rate is known), one `gpuq -max-min N` ticket
per batch.

Incremental state (SIB_STATE, default work/<game>/gpuloop/sibling_state.json): per group the targets, the
sibling set (pooled by content; beginnings and endings are recomputed from the sibling names) and the depth reached.
A later run does only the new cells: new targets x everything; old targets x (new beginnings x all endings + old
beginnings x new endings); old cells x the deeper levels when the depth grew (targets named -> smaller group). An
unchanged group runs nothing; a group whose targets are all named is dropped. Jobs finished inside an unfinished group
are kept (partial), so a time cap resumes where it stopped.

Review queue (SIB_QUEUE, default work/<game>/gpuloop/sibling_queue.tsv), append-only except status:
hash, type, name, free piece, piece length, group, expected chance matches of the group at that length
(beginnings x endings x targets x 37^n / 2^64), date, status (`new` when queued; `scripts/review_queue.py accept`
sets `accepted`). Expected < 1e-3: near-certain.

Environment (read when a Cfg is created; defaults in brackets):
  SIB_RESOURCES   resource list [work/<game>/snapshot/resources.tsv.gz]
  SIB_KNOWN       index files the sibling names come from, os.pathsep separated [public list + names/index.tsv]
  SIB_REJECTED    rejected names, never queued [names/rejected.tsv]
  SIB_STATE       incremental state [work/<game>/gpuloop/sibling_state.json]
  SIB_QUEUE       review queue [work/<game>/gpuloop/sibling_queue.tsv]
  SIB_TMP         scratch folder for batch files [sibling_tmp/ next to the state]
  SIB_MAXSIB      most siblings of a small group [300]
  SIB_MAXSIB_BIG  most siblings of a big group [5000]
  SIB_MEGA        archives with more resources say nothing about siblings [4000]
  SIB_MAXN        longest free piece, small group [10]
  SIB_MAXN_BIG    longest free piece, big group [9]
  SIB_GROUP       work budget per small group [3e12]
  SIB_GROUP_BIG   work budget per big group [1e12]
  SIB_CALL        most work per gpusolve call [4e12]
  SIB_BATCH       work per batch before a rate is measured [5e12]
  SIB_BATCH_S     seconds per batch at the measured rate [60]
  SIB_MAXMIN      most minutes of a batch's gpuq ticket (-max-min) [25]
  SIB_SOLVER_CMD  replaces `gpuq ... gpusolve.exe` (JSON list or command words; `-batch <file>` is appended): tests
  GPULOOP_REST    "every,pause": rest the GPU `pause` seconds after every `every` seconds of GPU time, as in the loop
CRACKER_BIN and GPUQ_DIR (loop/paths.py) say where gpuq/gpusolve are and where gpuq keeps its lock.
"""
import collections
import gzip
import hashlib
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import time

import paths
from hashlookup import murmur64

ROOT = paths.ROOT
BIN = paths.BIN
CH = 'abcdefghijklmnopqrstuvwxyz0123456789_'
NL, TAB = '\n', '\t'
CERTAIN = 1e-3          # expected chance matches below this: near-certain real
QUEUE_HEAD = '# hash\ttype\tname\tpiece\tpiece_len\tgroup\texpected\tdate\tstatus'
_REST = [0.0]           # GPU seconds since the last rest (standalone; the loop passes its own counter)


def env_f(k, d):
    return float(os.environ.get(k, d))


class Cfg:
    """Paths and knobs, read from the environment when created (tests set env first)."""

    def __init__(self, **over):
        e = os.environ.get
        out = os.path.join(paths.WORK, 'gpuloop')
        self.resources = e('SIB_RESOURCES', paths.RESOURCES)
        self.known = (e('SIB_KNOWN').split(os.pathsep) if e('SIB_KNOWN') else
                      [paths.PUBLIC_NAMES,
                       paths.CRACKED])
        self.rejected = e('SIB_REJECTED', paths.REJECTED)
        self.state = e('SIB_STATE', os.path.join(out, 'sibling_state.json'))
        self.queue = e('SIB_QUEUE', os.path.join(out, 'sibling_queue.tsv'))
        self.tmp = e('SIB_TMP', os.path.join(os.path.dirname(self.state), 'sibling_tmp'))
        self.maxsib = int(e('SIB_MAXSIB', '300'))
        self.maxsib_big = int(e('SIB_MAXSIB_BIG', '5000'))
        self.mega = int(e('SIB_MEGA', '4000'))
        self.maxn = int(e('SIB_MAXN', '10'))
        self.maxn_big = int(e('SIB_MAXN_BIG', '9'))
        self.group = env_f('SIB_GROUP', '3e12')
        self.group_big = env_f('SIB_GROUP_BIG', '1e12')
        self.call = env_f('SIB_CALL', '4e12')
        self.batch = env_f('SIB_BATCH', '5e12')
        self.batch_s = env_f('SIB_BATCH_S', '60')
        self.maxmin = env_f('SIB_MAXMIN', '25')
        self.solver = e('SIB_SOLVER_CMD')
        self.__dict__.update(over)


# ------------------------------------------------------------------------------------------------ groups
def cuts(s, lo):
    """token-boundary cut positions of s at or after lo"""
    c = {len(s)}
    for i in range(lo, len(s)):
        if s[i] in '/_':
            c.add(i)
            c.add(i + 1)
    return sorted(c)


def cutsets(sib):
    """beginnings (end in '/' or '_') and endings (start with '/' or '_', <= 48 chars, <= one '/') of the siblings;
    the first three folders of a path are never cut (in hd2: content/<faction>/<area>/)"""
    B, E = set(), set()
    for s in sib:
        comps = s.split('/')
        lo = len('/'.join(comps[:min(3, len(comps) - 1)])) + 1
        for c in cuts(s, lo):
            if c < len(s) and s[c - 1] in '/_':
                B.add(s[:c])
            if c < len(s) and s[c] in '/_' and len(s) - c <= 48 and s[c:].count('/') <= 1:
                E.add(s[c:])
    return sorted(B), sorted(E)


def load_known(cfg):
    """{hash64 int: name} from the index files"""
    out = {}
    for f in cfg.known:
        if not os.path.exists(f):
            continue
        for line in open(f, encoding='utf-8', errors='replace'):
            if line.startswith('#'):
                continue
            p = line.rstrip(NL).split(TAB)
            if len(p) >= 3 and p[0] == 'murmur64':
                try:
                    out.setdefault(int(p[1], 16), p[2])
                except ValueError:
                    pass
    return out


def load_rejected(cfg):
    out = set()
    if os.path.exists(cfg.rejected):
        for line in open(cfg.rejected, encoding='utf-8', errors='replace'):
            p = line.rstrip(NL).split(TAB)
            if len(p) >= 3 and not line.startswith('#'):
                out.add(p[2])
    return out


class Group:
    __slots__ = ('gid', 'ty', 'ars', 'ts', 'sib', 'B', 'E', 'big', 'maxn', 'budget')


def gid_of(ty, ars):
    return hashlib.sha1((ty + '|' + ','.join(ars)).encode()).hexdigest()[:12]


def load_info(cfg):
    """{resource hash: (type, sorted archive tuple)} of the build snapshot"""
    info = {}
    with gzip.open(cfg.resources, 'rt', encoding='utf-8') as f:
        next(f)
        for l in f:
            p = l.rstrip(NL).split(TAB)
            info[int(p[1], 16)] = (p[0], tuple(sorted(p[8].split(','))))
    return info


def build_groups(cfg, known, info=None):
    """-> (groups in fixed order, stats). known: {hash: name} (the names the siblings come from)."""
    arch = collections.defaultdict(list)     # archive -> [(type, hash)]
    if info is None:
        info = load_info(cfg)
    for h, (ty, ars) in info.items():
        for a in ars:
            arch[a].append((ty, h))
    mega = {a for a, v in arch.items() if len(v) > cfg.mega}
    pera = {}                                # (archive, type) -> frozenset of sibling hashes (named, with a folder)

    def sibs(a, ty):
        k = (a, ty)
        if k not in pera:
            pera[k] = frozenset(h for ty2, h in arch[a] if ty2 == ty and h in known and '/' in known[h])
        return pera[k]

    tg = collections.defaultdict(list)
    for h, (ty, ars) in info.items():
        if h not in known:
            tg[(ty, ars)].append(h)
    st = collections.Counter()
    cut_cache, out = {}, []
    for (ty, ars), ts in tg.items():
        # a small same-type set counts from any archive; a mega archive's big sets never do
        sets = [(a, sibs(a, ty)) for a in ars]
        small = frozenset().union(*[s for _, s in sets if len(s) <= cfg.maxsib]) if sets else frozenset()
        if small and len(small) <= cfg.maxsib:
            sib, big = small, False
        else:
            bigs = [s for a, s in sets if a not in mega]
            sib, big = (frozenset().union(*bigs) if bigs else frozenset()), True
            if len(sib) > cfg.maxsib_big:
                st['skip_toobig'] += len(ts)
                continue
        if not sib:
            st['skip_nosib'] += len(ts)
            continue
        key = tuple(sorted(sib))
        if key not in cut_cache:
            cut_cache[key] = cutsets(known[h] for h in key)
        B, E = cut_cache[key]
        if not B or not E:
            st['skip_nocut'] += len(ts)
            continue
        g = Group()
        g.gid, g.ty, g.ars, g.ts, g.sib, g.B, g.E, g.big = gid_of(ty, ars), ty, ars, sorted(ts), key, B, E, big
        g.maxn, g.budget = (cfg.maxn_big, cfg.group_big) if big else (cfg.maxn, cfg.group)
        out.append(g)
    out.sort(key=lambda g: (len(g.B) * len(g.E), g.gid))
    st['unnamed'] = sum(len(v) for v in tg.values())
    return out, st


def plan(nt, nb, ne, maxn, budget):
    """-> (work, deepest guessed-character level k reached; -1 = not even k=0 fits the budget)"""
    spent, reached = 0.0, -1
    for k in range(0, 6):
        umax = min(8, maxn - k)
        if umax < 1:
            break
        w = 37.0 ** k * ne * umax * nt * nb
        if spent + w > budget:
            break
        spent += w
        reached = k
    return spent, reached


def expected(nb, ne, nt, n):
    return nb * ne * nt * 37.0 ** n / 2.0 ** 64


# ------------------------------------------------------------------------------------------------ jobs
def digest(xs):
    return hashlib.sha1(NL.join(xs).encode('utf-8')).hexdigest()[:16]


class Job:
    __slots__ = ('gid', 'ts', 'B', 'E', 'k', 'umax', 'work', 'sig', 'tdig', 'edig')


def spec_jobs(gid, ts, B, E, k0, k1, maxn, call):
    """the calls for (targets ts) x (beginnings B) x (endings E) at guessed levels k0..k1"""
    out = []
    if not ts or not B or not E:
        return out
    th = ['%016x' % t for t in ts]
    tdig, edig = digest(th), digest(E)
    for k in range(max(0, k0), k1 + 1):
        umax = min(8, maxn - k)
        if umax < 1:
            break
        per = 37.0 ** k * len(E) * umax * len(ts)
        step = max(1, int(call / per))
        for j in range(0, len(B), step):
            jb = Job()
            jb.gid, jb.ts, jb.B, jb.E, jb.k, jb.umax = gid, ts, B[j:j + step], E, k, umax
            jb.work = per * len(jb.B)
            jb.tdig, jb.edig = tdig, edig
            jb.sig = hashlib.sha1(('%s|%s|%s|%d|%d' % (tdig, digest(jb.B), edig, k, umax)).encode()).hexdigest()[:16]
            out.append(jb)
    return out


def names_of(sibhashes, known):
    return [known[h] for h in sibhashes if h in known]


def group_jobs(g, entry, sibpool, known, cfg):
    """-> (jobs, new state entry). Only the cells not covered by the stored entry."""
    _, kn = plan(len(g.ts), len(g.B), len(g.E), g.maxn, g.budget)
    new_entry = {'t': ['%016x' % t for t in g.ts], 'k': kn, 'maxn': g.maxn}
    if entry is None or entry.get('maxn') != g.maxn:
        if kn < 0:
            return [], new_entry
        return spec_jobs(g.gid, g.ts, g.B, g.E, 0, kn, g.maxn, cfg.call), new_entry
    old_t = {int(x, 16) for x in entry['t']}
    oldT = [t for t in g.ts if t in old_t]
    newT = [t for t in g.ts if t not in old_t]
    oB, oE = cutsets(names_of([int(x, 16) for x in sibpool.get(entry['s'], [])], known))
    oB, oE = set(oB), set(oE)
    oldB = [b for b in g.B if b in oB]
    newB = [b for b in g.B if b not in oB]
    oldE = [e for e in g.E if e in oE]
    newE = [e for e in g.E if e not in oE]
    ko = entry.get('k', -1)
    if not newT and not newB and not newE:
        new_entry['k'] = max(ko, kn)
    jobs = []
    if kn >= 0:
        jobs += spec_jobs(g.gid, newT, g.B, g.E, 0, kn, g.maxn, cfg.call)
        jobs += spec_jobs(g.gid, oldT, newB, g.E, 0, kn, g.maxn, cfg.call)
        jobs += spec_jobs(g.gid, oldT, oldB, newE, 0, kn, g.maxn, cfg.call)
        if kn > ko:
            jobs += spec_jobs(g.gid, oldT, oldB, oldE, ko + 1, kn, g.maxn, cfg.call)
    return jobs, new_entry


# ------------------------------------------------------------------------------------------------ state
def load_state(cfg):
    try:
        st = json.load(open(cfg.state))
    except (OSError, ValueError):
        st = {}
    st.setdefault('version', 1)
    st.setdefault('sibsets', {})
    st.setdefault('groups', {})
    st.setdefault('partial', {})
    return st


def atomic_json(path, obj):
    os.makedirs(os.path.dirname(os.path.abspath(path)), exist_ok=True)
    tmp = '%s.tmp%d' % (path, os.getpid())
    with open(tmp, 'w') as f:
        json.dump(obj, f, separators=(',', ':'))
    for _ in range(50):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.2)
    raise OSError('could not replace %s (kept %s)' % (path, tmp))


def save_state(cfg, st):
    used = {e['s'] for e in st['groups'].values() if 's' in e}
    st['sibsets'] = {k: v for k, v in st['sibsets'].items() if k in used}
    atomic_json(cfg.state, st)


def sib_id(st, sib):
    hx = ['%016x' % h for h in sib]
    sid = digest(hx)
    st['sibsets'].setdefault(sid, hx)
    return sid


# ------------------------------------------------------------------------------------------------ queue
def read_queue(cfg):
    rows = []
    if os.path.exists(cfg.queue):
        for line in open(cfg.queue, encoding='utf-8', errors='replace'):
            if line.startswith('#') or not line.strip():
                continue
            p = line.rstrip(NL).split(TAB)
            if len(p) >= 9:
                rows.append(p)
    return rows


LOCK_WAIT_S = 30.0      # how long a queue writer waits for another one's lock
LOCK_STALE_S = 120.0    # a lock file older than this is left over from a killed writer (writes take milliseconds)


class queue_lock:
    """Exclusive lock for a queue file: `<queue>.lock`, created with O_EXCL (holds the writer's pid), removed on
    exit. Waits in a short retry loop; a lock older than LOCK_STALE_S is taken over; after LOCK_WAIT_S: OSError."""

    def __init__(self, path, wait=None):
        self.lock = path + '.lock'
        self.wait = LOCK_WAIT_S if wait is None else wait

    def __enter__(self):
        os.makedirs(os.path.dirname(os.path.abspath(self.lock)), exist_ok=True)
        t0 = time.time()
        while True:
            try:
                fd = os.open(self.lock, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                os.write(fd, ('pid=%d\n' % os.getpid()).encode())
                os.close(fd)
                return self
            except (FileExistsError, PermissionError):
                try:
                    if time.time() - os.path.getmtime(self.lock) > LOCK_STALE_S:
                        os.remove(self.lock)
                        continue
                except OSError:
                    pass
                if time.time() - t0 > self.wait:
                    raise OSError('queue is locked by another writer: %s (delete it if no sibling step or '
                                  'review_queue.py is running)' % self.lock)
                time.sleep(0.05)

    def __exit__(self, *exc):
        try:
            os.remove(self.lock)
        except OSError:
            pass
        return False


def queue_append(path, rows):
    """Append queue rows (lists of fields) under the queue lock; writes the header into a new or empty file."""
    with queue_lock(path):
        head = not os.path.exists(path) or os.path.getsize(path) == 0
        with open(path, 'a', encoding='utf-8', newline=NL) as f:
            if head:
                f.write(QUEUE_HEAD + NL)
            for r in rows:
                f.write(TAB.join(r) + NL)


def queue_rewrite(path, edit):
    """Rewrite the queue under its lock: edit(lines) -> new lines (each ending in a newline), written to a temp file
    next to it and moved over it with os.replace (readers never see a half-written queue). -> what edit returned."""
    with queue_lock(path):
        lines = open(path, encoding='utf-8', errors='replace').readlines() if os.path.exists(path) else []
        out = edit(lines)
        tmp = '%s.tmp%d' % (path, os.getpid())
        with open(tmp, 'w', encoding='utf-8', newline=NL) as f:
            f.write(''.join(out))
        for _ in range(50):
            try:
                os.replace(tmp, path)
                return out
            except PermissionError:      # a reader holds it open (Windows): retry briefly
                time.sleep(0.1)
        raise OSError('could not replace %s (kept %s)' % (path, tmp))


def queue_set_status(path, hashes, status):
    """Set the status column of every queue row whose hash is in hashes (lower-case hex). -> rows changed."""
    hs = {h.lower() for h in hashes}
    n = [0]

    def edit(lines):
        out = []
        for line in lines:
            q = line.rstrip('\r\n').split(TAB)
            if not line.startswith('#') and len(q) >= 9 and q[0].lower() in hs:
                q[8] = status
                n[0] += 1
                line = TAB.join(q) + NL
            out.append(line)
        return out

    if os.path.exists(path):
        queue_rewrite(path, edit)
    return n[0]


def append_queue(cfg, rows):
    queue_append(cfg.queue, rows)


def free_piece(name, B, E):
    """the shortest middle between a beginning of the group that prefixes the name and an ending that suffixes it"""
    pb = [len(b) for b in B if name.startswith(b)]
    pe = [len(e) for e in E if name.endswith(e)]
    best = None
    for lb in pb:
        for le in pe:
            if lb + le < len(name) and (best is None or lb + le > best[0] + best[1]):
                best = (lb, le)
    if best is None:
        return None
    return name[best[0]:len(name) - best[1]]


# ------------------------------------------------------------------------------------------------ solver
def parse_dur(s):
    """Go duration (1.5s, 850ms, 2m3.5s, 1h2m) -> seconds"""
    tot = 0.0
    for v, u in re.findall(r'([0-9.]+)(h|ms|us|µs|ns|m|s)', s):
        tot += float(v) * {'h': 3600, 'm': 60, 's': 1, 'ms': 1e-3, 'us': 1e-6, 'µs': 1e-6, 'ns': 1e-9}[u]
    return tot


def solver_prefix(cfg, solver_cmd, priority, maxmin):
    if solver_cmd:
        return list(solver_cmd)
    if cfg.solver:
        s = cfg.solver.strip()
        return json.loads(s) if s.startswith('[') else shlex.split(s, posix=False)
    return ([paths.GPUQ] + (['-priority'] if priority else []) +
            ['-max-min', '%g' % maxmin, paths.GPUSOLVE])


def kill_tree(p):
    """our own solver process by PID, with its children (/T)"""
    subprocess.run(['taskkill', '/PID', str(p.pid), '/T', '/F'], capture_output=True)


class Runner:
    """Packs jobs into gpusolve -batch files, runs them, verifies and queues the matches, keeps the state."""

    def __init__(self, cfg, st, groups, known, rejected, solver_cmd=None, priority=False, rest_counter=None,
                 log=print, deadline=None, exclude=()):
        self.cfg, self.st, self.known, self.rejected = cfg, st, known, rejected
        self.exclude = set(exclude)
        self.known_mt = tuple(os.path.getmtime(f) if os.path.exists(f) else 0 for f in cfg.known)
        self.known_set = set(known)
        self.G = {g.gid: g for g in groups}
        self.solver_cmd, self.priority, self.log = solver_cmd, priority, log
        self.rest = rest_counter if rest_counter is not None else _REST
        self.deadline = deadline
        self.rate = float(st.get('rate') or 0)       # measured checks/s (0 = not measured yet)
        self.qnames = {r[2] for r in read_queue(cfg)}
        os.makedirs(cfg.tmp, exist_ok=True)
        self.cf = os.path.join(cfg.tmp, 'c.txt')
        with open(self.cf, 'w', newline=NL) as f:
            f.write(NL.join(CH) + NL)
        self.nb = 0
        self.s = {'work': 0.0, 'gpu_s': 0.0, 'wall_s': 0.0, 'queued': 0, 'certain': 0, 'batches': 0,
                  'failed': 0, 'matches': 0}
        self.files = set()

    def batch_work(self):
        w = self.rate * self.cfg.batch_s if self.rate else self.cfg.batch
        if self.deadline is not None:
            left = self.deadline - time.time()
            w = min(w, max(left, 5) * (self.rate or self.cfg.batch / 50.0))
        return max(w, 1.0)

    def _file(self, name, lines):
        p = os.path.join(self.cfg.tmp, name)
        if p not in self.files:
            with open(p, 'w', encoding='utf-8', newline=NL) as f:
                f.write(NL.join(lines) + NL)
            self.files.add(p)
        return p

    def run_batch(self, jobs):
        """-> number of jobs that finished (in order)"""
        self.nb += 1
        bdir = os.path.join(self.cfg.tmp, 'b%d_%d' % (os.getpid(), self.nb))
        os.makedirs(bdir, exist_ok=True)
        lines, outs = [], []
        for i, jb in enumerate(jobs):
            tf = self._file('t_%s.tsv' % jb.tdig, ['resource\t64\t%016x' % t for t in jb.ts])
            ef = self._file('e_%s.txt' % jb.edig, jb.E)
            bf = os.path.join(bdir, 'j%d.b.txt' % i)
            with open(bf, 'w', encoding='utf-8', newline=NL) as f:
                f.write(NL.join(jb.B) + NL)
            of = os.path.join(bdir, 'j%d.out.tsv' % i)
            outs.append(of)
            lines.append(TAB.join([tf, of, ef, '1', str(jb.umax), bf] + [self.cf] * jb.k))
        batf = os.path.join(bdir, 'batch.txt')
        with open(batf, 'w', encoding='utf-8', newline=NL) as f:
            f.write(NL.join(lines) + NL)
        work = sum(j.work for j in jobs)
        est_min = work / (self.rate or 1e11) / 60
        maxmin = min(self.cfg.maxmin, max(3.0, 3 * est_min + 1))
        custom = bool(self.solver_cmd or self.cfg.solver)
        cmd = solver_prefix(self.cfg, self.solver_cmd, self.priority, maxmin) + ['-batch', batf]
        t0 = time.time()
        hard = t0 + maxmin * 60 + 1800 + (max(0, self.deadline - t0) if self.deadline else 0)
        so, se = os.path.join(bdir, 'stdout.txt'), os.path.join(bdir, 'stderr.txt')
        owner = os.path.join(paths.gpu_lock_dir(), 'owner')
        with open(so, 'w') as fo, open(se, 'w') as fe:
            p = subprocess.Popen(cmd, cwd=BIN if os.path.isdir(BIN) else None, stdout=fo, stderr=fe)
            held = custom   # gpuq names its pid in gpu.lock/owner once it holds the GPU; -max-min caps the run
            while p.poll() is None:
                if not held:
                    try:
                        held = ('pid=%d\n' % p.pid) in open(owner).read()
                    except OSError:
                        pass
                now = time.time()
                if (not held and self.deadline is not None and now > self.deadline) or now > hard:
                    self.log('  sibling batch %d: %s, stopped' % (
                        self.nb, 'still queued at the time cap' if not held else 'over its hard limit'))
                    kill_tree(p)
                    break
                time.sleep(0.2)
            p.wait()
        out = open(so, encoding='utf-8', errors='replace').read()
        err = open(se, encoding='utf-8', errors='replace').read()
        wall = time.time() - t0
        ndone = len(re.findall(r'gpusolve: batch job \d+ done', err or ''))
        if p.returncode == 0 and ndone == 0 and jobs:
            ndone = len(jobs)   # a solver build that does not print per-job lines
        gpu_s = sum(parse_dur(m) for m in re.findall(r'gpusolve: done (\S+),', err or '')) or wall
        # matches: every out file (a capped batch still wrote real matches for the jobs it got through)
        found = []
        for jb, of in zip(jobs, outs):
            g = self.G[jb.gid]
            tset = set(jb.ts)
            for f in (of, of + '.solve.tsv'):
                if os.path.exists(f):
                    for l in open(f, encoding='utf-8', errors='replace'):
                        n = l.rstrip(NL).split(TAB)[-1]
                        if n and murmur64(n) in tset:
                            found.append((g, n))
        self.queue_matches(found)
        dw = sum(j.work for j in jobs[:ndone])
        if ndone and gpu_s > 5:
            r = dw / gpu_s
            self.rate = r if not self.rate else 0.5 * self.rate + 0.5 * r
        self.s['work'] += dw
        self.s['gpu_s'] += gpu_s
        self.s['wall_s'] += wall
        self.s['batches'] += 1
        bad = ndone < len(jobs)
        if bad:
            self.s['failed'] += 1
        gs = sorted({j.gid for j in jobs})
        self.log('  sibling batch %d: %d jobs (%d groups), work %.3g, %.0fs (GPU %.0fs)%s%s' % (
            self.nb, len(jobs), len(gs), work, wall, gpu_s, ', matches %d' % len(found) if found else '',
            '' if not bad else '  INCOMPLETE %d/%d (exit %s: %s)' % (
                ndone, len(jobs), p.returncode, (err or out or '').strip()[-200:].replace(NL, ' '))))
        shutil.rmtree(bdir, ignore_errors=True)
        rest = os.environ.get('GPULOOP_REST')
        if rest:
            every, pause = (float(x) for x in rest.split(','))
            self.rest[0] += gpu_s
            if self.rest[0] >= every:
                self.log('    rest %.0fs after %.0fs of GPU time' % (pause, self.rest[0]))
                time.sleep(pause)
                self.rest[0] = 0.0
        return ndone

    def known_now(self):
        """the index hashes as of now: other writers (the loop's gen thread, other merges) merge while the step runs"""
        mt = tuple(os.path.getmtime(f) if os.path.exists(f) else 0 for f in self.cfg.known)
        if mt != self.known_mt:
            self.known_mt = mt
            self.known_set = set(load_known(self.cfg)) - self.exclude
        return self.known_set

    def queue_matches(self, found):
        rows, when = [], time.strftime('%Y-%m-%d %H:%M')
        known = self.known_now() if found else set()
        for g, n in found:
            h = murmur64(n)
            self.s['matches'] += 1
            if h in known or h in self.known or n in self.qnames or n in self.rejected or h not in set(g.ts):
                continue
            piece = free_piece(n, g.B, g.E)
            if piece is None:
                piece = n[n.rfind('/') + 1:]
            ex = expected(len(g.B), len(g.E), len(g.ts), len(piece))
            rows.append(['%016x' % h, g.ty, n, piece, str(len(piece)), g.gid, '%.3g' % ex, when, 'new'])
            self.qnames.add(n)
            self.s['queued'] += 1
            if ex < CERTAIN:
                self.s['certain'] += 1
                self.log('    near-certain: %016x %s (expected chance %.2g)' % (h, n, ex))
        if rows:
            append_queue(self.cfg, rows)


def run_step(minutes=None, solver_cmd=None, priority=False, rest_counter=None, log=print, cfg=None,
             only_gids=None, exclude_known=(), info=None, plan_only=False):
    """One call of the step: the pending groups in the fixed order until `minutes` (None = no cap). -> stats dict."""
    cfg = cfg or Cfg()
    t0 = time.time()
    deadline = t0 + minutes * 60 if minutes else None
    known = load_known(cfg)
    for h in exclude_known:
        known.pop(h, None)
    groups, gst = build_groups(cfg, known, info)
    if only_gids is not None:
        groups = [g for g in groups if g.gid in only_gids]
    st = load_state(cfg)
    cur = {g.gid for g in groups}
    if only_gids is None:   # targets all named (or the group changed shape): drop it
        for gid in [k for k in st['groups'] if k not in cur]:
            del st['groups'][gid]
        for gid in [k for k in st['partial'] if k not in cur]:
            del st['partial'][gid]
    plans = []
    for g in groups:
        jobs, ne = group_jobs(g, st['groups'].get(g.gid), st['sibsets'], known, cfg)
        plans.append((g, jobs, ne))
    pend = [(g, j, ne) for g, j, ne in plans if j]
    stats = {'groups': len(groups), 'targets': sum(len(g.ts) for g in groups),
             'targets_small': sum(len(g.ts) for g in groups if not g.big),
             'targets_big': sum(len(g.ts) for g in groups if g.big),
             'groups_big': sum(1 for g in groups if g.big),
             'over_budget': sum(1 for _, _, ne in plans if ne['k'] < 0),
             'pending_before': len(pend), 'pending_work': sum(jb.work for _, j, _ in pend for jb in j),
             'pending_work_small': sum(jb.work for g, j, _ in pend if not g.big for jb in j),
             'pending_work_big': sum(jb.work for g, j, _ in pend if g.big for jb in j),
             'skipped': dict(gst), 'run': 0, 'pending': len(pend), 'queued': 0, 'certain': 0, 'work': 0.0,
             'gpu_s': 0.0, 'rate': 0.0, 'failed': 0}
    # unchanged-shape groups (no jobs) whose entry differs: commit silently (targets shrank, depth kept)
    changed = False
    for g, j, ne in plans:
        if j:
            continue
        old = st['groups'].get(g.gid)
        ne['s'] = sib_id(st, g.sib)
        if old is None or any(old.get(x) != ne[x] for x in ('t', 'k', 'maxn', 's')):
            ne['when'] = time.strftime('%Y-%m-%d %H:%M')
            st['groups'][g.gid] = ne
            st['partial'].pop(g.gid, None)
            changed = True
    if plan_only:
        return stats
    if changed:
        save_state(cfg, st)
    rejected = load_rejected(cfg)
    R = Runner(cfg, st, groups, known, rejected, solver_cmd, priority, rest_counter, log, deadline, exclude_known)
    done_groups, stopped, broken = 0, False, False
    todo = []   # (group, job) not done yet, in order
    for g, jobs, ne in pend:
        done = set(st['partial'].get(g.gid, {}).get('done', []))
        rest = [jb for jb in jobs if jb.sig not in done]
        for jb in rest:
            todo.append((g, jb))
        if not rest:   # every job finished in an earlier call
            commit(st, g, ne)
            done_groups += 1
    left_by_group = collections.Counter(g.gid for g, _ in todo)
    ne_by = {g.gid: ne for g, _, ne in pend}
    i = 0
    while i < len(todo):
        if deadline is not None and time.time() > deadline - 5:
            stopped = True
            break
        bw, batch = R.batch_work(), []
        w = 0.0
        while i < len(todo) and (not batch or w + todo[i][1].work <= bw):
            batch.append(todo[i])
            w += todo[i][1].work
            i += 1
        nd = R.run_batch([jb for _, jb in batch])
        for g, jb in batch[:nd]:
            pd = st['partial'].setdefault(g.gid, {'done': []})
            pd['done'].append(jb.sig)
            left_by_group[g.gid] -= 1
            if left_by_group[g.gid] == 0:
                commit(st, g, ne_by[g.gid])
                done_groups += 1
        st['rate'] = R.rate
        save_state(cfg, st)
        # a capped or failed batch: its unfinished jobs stay pending (their groups are not committed) and run in the
        # next call. If not one job finished, the solver is broken or the GPU queue cut us: stop this call.
        if nd == 0:
            broken = True
            break
    st['rate'] = R.rate
    save_state(cfg, st)
    pending = sum(1 for g, _, _ in pend if left_by_group[g.gid] > 0)
    stats.update({'run': done_groups, 'pending': pending, 'queued': R.s['queued'], 'certain': R.s['certain'],
                  'work': R.s['work'], 'gpu_s': R.s['gpu_s'], 'rate': R.s['work'] / R.s['gpu_s'] if R.s['gpu_s'] else 0,
                  'failed': R.s['failed'], 'matches': R.s['matches'], 'capped': stopped, 'broken': broken,
                  'secs': time.time() - t0})
    log('sibling: %d groups (%d big), %d run, %d pending%s; work %.3g in %.0fs GPU (%.3g/s); %d matches, %d queued, '
        '%d near-certain%s' % (stats['groups'], stats['groups_big'], done_groups, pending,
                               ' (time cap)' if stopped else ' (STOPPED: a batch finished no job)' if broken else '',
                               R.s['work'], R.s['gpu_s'], stats['rate'],
                               R.s['matches'], R.s['queued'], R.s['certain'],
                               ', %d batches incomplete' % R.s['failed'] if R.s['failed'] else ''))
    return stats


def commit(st, g, ne):
    ne = dict(ne)
    ne['s'] = sib_id(st, g.sib)
    ne['when'] = time.strftime('%Y-%m-%d %H:%M')
    st['groups'][g.gid] = ne
    st['partial'].pop(g.gid, None)


# ------------------------------------------------------------------------------------------------ CLI
def cmd_status(cfg):
    st = run_step(cfg=cfg, plan_only=True, log=lambda *a: None)
    s = load_state(cfg)
    q = collections.Counter(r[8] for r in read_queue(cfg))
    print('sibling: %d groups (%d big), %d in state, %d pending (%.3g work), %d partial; rate %.3g/s' % (
        st['groups'], st['groups_big'], len(s['groups']), st['pending_before'], st['pending_work'],
        len(s['partial']), float(s.get('rate') or 0)))
    print('queue %s: %s' % (cfg.queue, ', '.join('%s %d' % kv for kv in sorted(q.items())) or 'empty'))
    return st, q


def cmd_plan(cfg):
    st = run_step(cfg=cfg, plan_only=True, log=lambda *a: None)
    print('groups %d (small %d, big %d); targets %d (small groups %d, big groups %d); over budget (nothing fits) %d'
          % (st['groups'], st['groups'] - st['groups_big'], st['groups_big'], st['targets'], st['targets_small'],
             st['targets_big'], st['over_budget']))
    print('skipped targets: %s' % st['skipped'])
    print('pending groups %d; planned work small %.3g (%.0f min at 1e11/s), big %.3g (%.0f min at 6e10/s); total %.0f min'
          % (st['pending_before'], st['pending_work_small'], st['pending_work_small'] / 1e11 / 60,
             st['pending_work_big'], st['pending_work_big'] / 6e10 / 60,
             st['pending_work_small'] / 1e11 / 60 + st['pending_work_big'] / 6e10 / 60))
    return st


def cmd_plant(n=5):
    """GPU known-answer test through the real run path: hide n named siblings (groups with 8..40 siblings and few
    targets), solve, and check each comes back in a temp queue. Real state/queue are never touched."""
    tmp = tempfile.mkdtemp(prefix='sibplant_')
    cfg = Cfg(state=os.path.join(tmp, 'state.json'), queue=os.path.join(tmp, 'queue.tsv'), tmp=os.path.join(tmp, 't'))
    picks, cands, info = plant_picks(cfg, n)
    want = {g.gid for g, _, _ in picks}
    print('plant: %d names hidden in %d groups: %s' % (len(picks), len(want), ', '.join(s for _, _, s in picks)))
    st = run_step(cfg=cfg, only_gids=want, exclude_known=set(cands), info=info)
    q = {r[2] for r in read_queue(cfg)}
    ok = 0
    for _, h, s in picks:
        print('PLANT %s %s' % ('FOUND' if s in q else 'MISSING', s))
        ok += s in q
    print('PLANT OK' if picks and ok == len(picks) else 'PLANT FAILED', ok, len(picks), '(temp files in %s)' % tmp)
    return ok, len(picks), st


def plant_picks(cfg, n):
    """-> ([(group after hiding, hash, name)], every hidden hash, info). Deterministic."""
    known = load_known(cfg)
    info = load_info(cfg)
    groups, _ = build_groups(cfg, known, info)
    # candidates: one named sibling of each small group (8..40 siblings, few targets), distinct archive sets
    cands, used = [], set()
    for g in groups:
        if g.big or not 8 <= len(g.sib) <= 40 or len(g.ts) > 4:
            continue
        for h in g.sib:
            if info[h][1] not in used:
                cands.append(h)
                used.add(info[h][1])
                break
        if len(cands) >= 4 * n:
            break
    # hidden, each name becomes a target of ITS OWN group (type, archive set), whose siblings no longer include it
    k2 = {h: v for h, v in known.items() if h not in set(cands)}
    g2, _ = build_groups(cfg, k2, info)
    where = {t: g for g in g2 for t in g.ts}
    picks = []
    for h in cands:
        g = where.get(h)
        if g is None or g.big or len(g.ts) > 8 or any(g is pg for pg, _, _ in picks):
            continue
        _, kn = plan(len(g.ts), len(g.B), len(g.E), g.maxn, g.budget)
        if kn >= 0 and any(reach(known[h], b, e, kn, g.maxn) for b in g.B for e in g.E):
            picks.append((g, h, known[h]))
        if len(picks) >= n:
            break
    return picks, cands, info


def reach(s, b, e, kmax, maxn):
    """s = b + mid + e with the mid solvable at some k <= kmax (u solved chars inside one block after k guessed)"""
    if not (s.startswith(b) and s.endswith(e) and len(b) + len(e) < len(s)):
        return False
    mid = s[len(b):len(s) - len(e)]
    if not re.fullmatch('[a-z0-9_]{1,%d}' % maxn, mid):
        return False
    for k in range(0, kmax + 1):
        u = len(mid) - k
        if u < 1:
            break
        if u <= min(8, maxn - k) and u <= 8 - (len(b) + k) % 8:
            return True
    return False


def main(argv):
    if not argv:
        sys.exit(__doc__)
    cfg, cmd = Cfg(), argv[0]
    if cmd == 'run':
        m = float(argv[argv.index('--minutes') + 1]) if '--minutes' in argv else None
        run_step(minutes=m, cfg=cfg)
    elif cmd == 'status':
        cmd_status(cfg)
    elif cmd == 'plan':
        cmd_plan(cfg)
    elif cmd == 'plant':
        ok, n, _ = cmd_plant(int(argv[1]) if len(argv) > 1 else 5)
        sys.exit(0 if n and ok == n else 1)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    try:
        # line-buffer stdout so a run redirected to a log file can be followed while it runs
        sys.stdout.reconfigure(line_buffering=True)
    except (AttributeError, ValueError):
        pass
    main(sys.argv[1:])
