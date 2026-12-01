#!/usr/bin/env python3
"""namegen: a learned candidate generator for a game's resource names (PCFG / Markov style, like password crackers).

Trained on every known name of a resource present in the build (games/<game>/names/index.tsv + the public
dictionary via rulelib.load_known(), filtered by work/<game>/snapshot/resources.tsv.gz),
lowercased, per resource type (texture, material, unit, ...; wwise_stream numbers are skipped).

Model
  path   = folder components + leaf;  leaf = '_'-separated tokens ('' tokens kept, so '__array' round-trips)
  leaf tokens equal to a folder component (or the component minus a short prefix: cha_stalker -> stalker) become
  placeholders <D0> <D1> <D2> / <D0s> ... (D0 = nearest non-generic folder component), so 'warbond_18_2_forearms
  __array' in .../warbond_18_2/textures is learned as '<D0>_forearms__array' and transfers to every other set folder.
  P(token | folder, type, t-2, t-1) = fixed-weight mixture, renormalised over the parts that exist:
      trigram(type) .25  bigram(type) .15  folder-bigram(type) .15  folder-bigram(any type) .05
      area-bigram(type; area = first two folder components) .12  folder-position-unigram(type) .10
      position-unigram(type) .12  position-unigram(all) .06       (position = first token / later)
  P(folder | type) = mixture of component trigram / bigram / unigram (type and all-type), used by full-path mode.
  A string's score is the best of its derivations (literal tokens or with placeholders).

Enumeration is exact best-first in score order (heap of prefixes; each prefix keeps only its best child and next
sibling), so the stream comes out in probability order. Successor lists per context are truncated to the best
SUCC_K (250) tokens, which only drops very unlikely tails. Speed ~6-8k candidates/s per process (Python): use the
stream for <= a few 10^6 per folder; for bigger budgets write part files (parts) for gpuprod.

Evaluation (eval): 10% of the known names of every area held out, model trained on the rest, folder (and type)
given; the rank of each held-out leaf among the model's candidates for its folder is estimated by Monte Carlo
(Dell'Amico & Filippone 2015, unbiased; checked against exact enumeration with --check). Baselines: 'wordlist' =
product of training tokens in global frequency order (with a length prior); 'leafdict' = every training leaf in
frequency order, put into the held-out name's folder. full-path = folder not given (folder grammar x leaf).

Usage
  python loop/namegen.py eval [--items N] [--samples S]       hold-out recall table (10% per area, MC rank estimate)
  python loop/namegen.py gen -f <folder> [-f ...] [-t texture] [-n 1000000] [--exclude-known]   | hashprobe <targets>
  python loop/namegen.py parts -f <folder> [-t texture] -o <dir> [--tops 300,1000,200] [--slots 4]   part files for gpuprod
  python loop/namegen.py texfolders [-k 3] [-o targets.tsv]   folders with unnamed textures (via named materials; needs
                                                         work/<game>/context/textures/, written by hd2's rules/textures.py extract)

The model is cached in work/<game>/tool-namegen/model.pkl (rebuilt when the known-name files change).
STINGRAY_SNAPSHOT=<dir> reads resources.tsv.gz from another snapshot folder (default work/<game>/snapshot).
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import argparse
import bisect
import collections
import gzip
import heapq
import math
import os
import pickle
import random
import sys

from rulelib import KNOWN_FILES, load_known, murmur64  # noqa: E402
ROOT = paths.ROOT

SNAPSHOT = os.environ.get('STINGRAY_SNAPSHOT', paths.SNAPSHOT)
WORKDIR = os.path.join(paths.WORK, 'tool-namegen')
TYPE_NAMES = ('texture material unit animation state_machine particles bones wwise_bank wwise_stream wwise_dep '
              'entity shader physics geometry_group level package lua font strings speedtree prefab render_config '
              'ragdoll_profile shading_environment shading_environment_mapping cloth wwise_metadata').split()
TYPE_OF_HASH = {'%016x' % murmur64(t): t for t in TYPE_NAMES}
SKIP_TYPES = {'wwise_stream'}
GENERIC = {'content', 'textures', 'texture', 'textures_packed', 'texture_packed', 'materials', 'material', 'units',
           'unit', 'animations', 'animation', 'assets', 'props', 'packages', 'generated', 'shared', 'common', 'lods',
           'meshes', 'mesh', 'models', 'particles', 'effects'}
BOS, EOS = '<s>', '</s>'
MAXTOK = 8
MODEL_VERSION = 3
SUCC_K = 250   # successors kept per context when enumerating
NPH = 3
PLACEHOLDERS = ['<D%d>' % k for k in range(NPH)] + ['<D%ds>' % k for k in range(NPH)]
LEAF_W = {'tri': .25, 'bi': .15, 'fbi': .15, 'fbia': .05, 'abi': .12, 'fpos': .10, 'upos': .12, 'gpos': .06}
FOLD_W = {'tri': .45, 'bi': .25, 'uni': .10, 'tri_a': .10, 'bi_a': .06, 'uni_a': .04}


# ------------------------------------------------------------------------------------------------ data
def load_items():
    """[(name, type)] of known names of resources present in the build (lowercase, hash-verified)."""
    n64, _ = load_known()
    types = collections.defaultdict(set)
    with gzip.open(os.path.join(SNAPSHOT, 'resources.tsv.gz'), 'rt', encoding='utf-8') as f:
        next(f)
        for line in f:
            p = line.split('\t', 2)
            types[p[1]].add(TYPE_OF_HASH.get(p[0], 'other'))
    items = []
    for h, n in n64.items():
        if h not in types:
            continue
        n = n.lower()
        if '%016x' % murmur64(n) != h:
            continue
        for t in types[h]:
            if t not in SKIP_TYPES:
                items.append((n, t))
    items.sort()
    return items


def split_path(name):
    d, _, leaf = name.rpartition('/')
    return d, leaf


def join(folder, leaf):
    return folder + '/' + leaf if folder else leaf


def area_of(folder):
    return '/'.join(folder.split('/')[:2])


def comp_list(folder):
    """Non-generic folder components, nearest first: [(placeholder, tokens)]."""
    comps = [c for c in folder.split('/') if c and c not in GENERIC][::-1][:NPH]
    out = []
    for k, c in enumerate(comps):
        ct = c.split('_')
        out.append(('<D%d>' % k, ct))
        if len(ct) > 1 and len(ct[0]) <= 4:
            out.append(('<D%ds>' % k, ct[1:]))
    return out


def ph_values(folder):
    return {p: '_'.join(t) for p, t in comp_list(folder)}


def abstract(tokens, folder):
    """Replace runs of leaf tokens equal to a folder component with its placeholder (longest first)."""
    comps = sorted(comp_list(folder), key=lambda x: -len(x[1]))
    out, i = [], 0
    while i < len(tokens):
        for p, ct in comps:
            n = len(ct)
            if tokens[i:i + n] == ct:
                out.append(p)
                i += n
                break
        else:
            out.append(tokens[i])
            i += 1
    return out


def expand(tokens, phv):
    return '_'.join(phv.get(t, t) for t in tokens)


# ------------------------------------------------------------------------------------------------ model
class Dist:
    """Counts -> probabilities and sampling (lazy cumulative table)."""
    __slots__ = ('c', 'n', '_keys', '_cum', '_top')

    def __init__(self):
        self.c = collections.Counter()
        self.n = 0
        self._keys = self._cum = self._top = None

    def add(self, t, k=1):
        self.c[t] += k
        self.n += k

    def p(self, t):
        return self.c.get(t, 0) / self.n

    def sample(self, rnd):
        if self._keys is None:
            self._keys = list(self.c)
            acc, cum = 0, []
            for k in self._keys:
                acc += self.c[k]
                cum.append(acc)
            self._cum = cum
        return self._keys[bisect.bisect_right(self._cum, rnd.random() * self.n)]

    def top(self, k):
        if self._top is None or len(self._top) < min(k, len(self.c)):
            self._top = [t for t, _ in self.c.most_common(k)]
        return self._top[:k]


def dd():
    return collections.defaultdict(Dist)


class Model:
    def __init__(self, items):
        self.tab = {}   # (part, context...) -> Dist over the next leaf token
        self.glob = Dist()
        self.ftri, self.fbi, self.funi = collections.defaultdict(dd), collections.defaultdict(dd), dd()
        self.ftri_a, self.fbi_a, self.funi_a = dd(), dd(), Dist()
        self.leafcount = collections.Counter()   # baseline: leaf dictionary
        self.lenc = collections.Counter()        # baseline: token count distribution
        self.folders = set()
        for name, t in items:
            self.add(name, t)
        self.leafrank = {lf: i for i, (lf, _) in enumerate(self.leafcount.most_common())}

    def add(self, name, t):
        folder, leaf = split_path(name)
        self.folders.add(folder)
        lit = leaf.split('_')
        self.leafcount[leaf] += 1
        self.lenc[len(lit)] += 1
        for x in lit + [EOS]:
            self.glob.add(x)
        toks = abstract(lit, folder)
        seq = [BOS, BOS] + toks + [EOS]
        ar = area_of(folder)
        tab = self.tab
        for i in range(2, len(seq)):
            x, h2, h1 = seq[i], seq[i - 2], seq[i - 1]
            pos = h1 != BOS
            for k in (('tri', t, h2, h1), ('bi', t, h1), ('fbi', folder, t, h1), ('fbia', folder, h1),
                      ('abi', ar, t, h1), ('fpos', folder, t, pos), ('upos', t, pos), ('gpos', pos)):
                d = tab.get(k)
                if d is None:
                    d = tab[k] = Dist()
                d.add(x)
        comps = folder.split('/') if folder else []
        fs = [BOS, BOS] + comps + [EOS]
        for i in range(2, len(fs)):
            x = fs[i]
            self.ftri[t][(fs[i - 2], fs[i - 1])].add(x)
            self.fbi[t][fs[i - 1]].add(x)
            self.funi[t].add(x)
            self.ftri_a[(fs[i - 2], fs[i - 1])].add(x)
            self.fbi_a[fs[i - 1]].add(x)
            self.funi_a.add(x)

    # ---- leaf
    def parts(self, folder, t, h2, h1):
        """[(weight, Dist)] of the mixture parts that exist for this context."""
        out, tab, pos = [], self.tab, h1 != BOS
        for k in (('tri', t, h2, h1), ('bi', t, h1), ('fbi', folder, t, h1), ('fbia', folder, h1),
                  ('abi', area_of(folder), t, h1), ('fpos', folder, t, pos), ('upos', t, pos), ('gpos', pos)):
            d = tab.get(k)
            if d is not None:
                out.append((LEAF_W[k[0]], d))
        s = sum(w for w, _ in out)
        return [(w / s, d) for w, d in out]

    def tokp(self, parts, x):
        return sum(w * d.c.get(x, 0) / d.n for w, d in parts)

    def invalid_mass(self, parts, phv):
        return sum(self.tokp(parts, p) for p in PLACEHOLDERS if p not in phv)

    def leaf_logp_tokens(self, toks, folder, t, phv):
        lp, h2, h1 = 0.0, BOS, BOS
        for x in toks + [EOS]:
            if x in PLACEHOLDERS and x not in phv:
                return -math.inf
            parts = self.parts(folder, t, h2, h1)
            p = self.tokp(parts, x)
            if p <= 0:
                return -math.inf
            lp += math.log(p / (1 - self.invalid_mass(parts, phv)))
            h2, h1 = h1, x
        return lp

    def leaf_score(self, leaf, folder, t):
        lit = leaf.split('_')
        if len(lit) > MAXTOK:
            return -math.inf
        phv = ph_values(folder)
        a = abstract(lit, folder)
        s = self.leaf_logp_tokens(lit, folder, t, phv)
        if a != lit:
            s = max(s, self.leaf_logp_tokens(a, folder, t, phv))
        return s

    def leaf_sample(self, folder, t, rnd):
        phv = ph_values(folder)
        toks, h2, h1 = [], BOS, BOS
        while True:
            parts = self.parts(folder, t, h2, h1)
            while True:
                r, acc = rnd.random(), 0.0
                for w, d in parts:
                    acc += w
                    if r < acc:
                        break
                x = d.sample(rnd)
                if x not in PLACEHOLDERS or x in phv:
                    break
            if x == EOS or len(toks) >= MAXTOK:
                return expand(toks, phv)
            toks.append(x)
            h2, h1 = h1, x

    # ---- folder
    def fparts(self, t, c2, c1):
        out = []
        for key, tab in (('tri', self.ftri[t].get((c2, c1))), ('bi', self.fbi[t].get(c1)), ('uni', self.funi.get(t)),
                         ('tri_a', self.ftri_a.get((c2, c1))), ('bi_a', self.fbi_a.get(c1)),
                         ('uni_a', self.funi_a)):
            if tab is not None and tab.n:
                out.append((FOLD_W[key], tab))
        s = sum(w for w, _ in out)
        return [(w / s, d) for w, d in out]

    def folder_score(self, folder, t):
        comps = folder.split('/') if folder else []
        lp, c2, c1 = 0.0, BOS, BOS
        for x in comps + [EOS]:
            p = self.tokp(self.fparts(t, c2, c1), x)
            if p <= 0:
                return -math.inf
            lp += math.log(p)
            c2, c1 = c1, x
        return lp

    def folder_sample(self, t, rnd):
        comps, c2, c1 = [], BOS, BOS
        while True:
            parts = self.fparts(t, c2, c1)
            r, acc = rnd.random(), 0.0
            for w, d in parts:
                acc += w
                if r < acc:
                    break
            x = d.sample(rnd)
            if x == EOS or len(comps) >= 12:
                return '/'.join(comps)
            comps.append(x)
            c2, c1 = c1, x

    # ---- best-first enumeration
    def succ(self, folder, t, h2, h1, phv, cache):
        key = (folder, t, h2, h1)
        s = cache.get(key)
        if s is None:
            parts = self.parts(folder, t, h2, h1)
            acc = collections.defaultdict(float)
            big = []
            for w, d in parts:
                if len(d.c) > 600:
                    big.append((w, d))
                    for x in d.top(300):
                        acc[x] += 0.0
                else:
                    f = w / d.n
                    for x, c in d.c.items():
                        acc[x] += f * c
            for w, d in big:
                f, dc = w / d.n, d.c
                for x in acc:
                    acc[x] += f * dc.get(x, 0)
            z = 1 - self.invalid_mass(parts, phv)
            best = heapq.nlargest(SUCC_K, ((p, x) for x, p in acc.items()
                                           if p > 0 and (x not in PLACEHOLDERS or x in phv)))
            s = [(math.log(p / z), x) for p, x in best]
            if len(cache) > 400000:
                cache.clear()
            cache[key] = s
        return s

    def enumerate(self, groups, limit, exclude=()):
        """Yield (logp, path) in descending probability over [(folder, type, group_logp)], deduplicated."""
        cache, seen, n = {}, set(exclude), 0
        heap = []   # (-score, gid, prefix tokens, index into succ list of prefix)
        info = []
        for gid, (folder, t, glp) in enumerate(groups):
            phv = ph_values(folder)
            info.append((folder, t, phv))
            s = self.succ(folder, t, BOS, BOS, phv, cache)
            if s:
                heapq.heappush(heap, (-(glp + s[0][0]), gid, glp, (), 0))
        while heap and n < limit:
            negsc, gid, plp, pre, i = heapq.heappop(heap)
            folder, t, phv = info[gid]
            h2 = pre[-2] if len(pre) > 1 else BOS
            h1 = pre[-1] if pre else BOS
            s = self.succ(folder, t, h2, h1, phv, cache)
            lp, x = s[i]
            if i + 1 < len(s):   # next sibling
                heapq.heappush(heap, (-(plp + s[i + 1][0]), gid, plp, pre, i + 1))
            if x == EOS or len(pre) >= MAXTOK:
                if x != EOS:
                    continue
                path = (folder + '/' if folder else '') + expand(list(pre), phv)
                if path not in seen:
                    seen.add(path)
                    n += 1
                    yield -negsc, path
                continue
            npre = pre + (x,)
            ns = self.succ(folder, t, npre[-2] if len(npre) > 1 else BOS, x, phv, cache)
            if ns:
                heapq.heappush(heap, (-(plp + lp + ns[0][0]), gid, plp + lp, npre, 0))


def get_model():
    os.makedirs(WORKDIR, exist_ok=True)
    pk = os.path.join(WORKDIR, 'model.pkl')
    stamp = [MODEL_VERSION] + [os.path.getmtime(f) for f in KNOWN_FILES if os.path.exists(f)]
    if os.path.exists(pk):
        with open(pk, 'rb') as f:
            st, m = pickle.load(f)
        if st == stamp:
            return m
    m = Model(load_items())
    with open(pk, 'wb') as f:
        pickle.dump((stamp, m), f, protocol=pickle.HIGHEST_PROTOCOL)
    return m


# ------------------------------------------------------------------------------------------------ eval
def mc_rank(score, sample_scores):
    """Monte Carlo rank estimate (Dell'Amico & Filippone 2015): sum of 1/(S p_s) over samples scoring higher."""
    S = len(sample_scores)
    return sum(math.exp(-s) for s in sample_scores if s > score) / S


def _sample_scores(m, folder, t, S, seed):
    rnd = random.Random(seed)
    out = []
    for _ in range(S):
        out.append(m.leaf_score(m.leaf_sample(folder, t, rnd), folder, t))
    return out


_M = None


def _init(pk):
    global _M
    with open(pk, 'rb') as f:
        _M = pickle.load(f)


def _eval_group(args):
    folder, t, leaves, S, seed = args
    ss = [s for s in _sample_scores(_M, folder, t, S, seed) if s > -math.inf]
    out = []
    for leaf in leaves:
        sc = _M.leaf_score(leaf, folder, t)
        out.append(math.inf if sc == -math.inf else mc_rank(sc, ss))
    return folder, t, out


def _eval_full(args):
    t, items, S, seed = args
    rnd = random.Random(seed)
    ss = []
    for _ in range(S):
        f = _M.folder_sample(t, rnd)
        ss.append(_M.folder_score(f, t) + _M.leaf_score(_M.leaf_sample(f, t, rnd), f, t))
    ss = [s for s in ss if s > -math.inf]
    out = []
    for name in items:
        f, lf = split_path(name)
        sc = _M.folder_score(f, t) + _M.leaf_score(lf, f, t)
        out.append(math.inf if sc == -math.inf else mc_rank(sc, ss))
    return t, out


def cmd_eval(a):
    import multiprocessing as mp
    import time
    t0 = time.time()
    items = load_items()
    rnd = random.Random(a.seed)
    by_area = collections.defaultdict(list)
    for it in items:
        by_area[area_of(split_path(it[0])[0])].append(it)
    train, test = [], []
    for ar, its in sorted(by_area.items()):
        rnd.shuffle(its)
        k = int(len(its) * 0.1) if len(its) >= 10 else 0
        test += its[:k]
        train += its[k:]
    m = Model(train)
    print('items %d  train %d  test %d  areas %d  (%.1fs)' % (len(items), len(train), len(test), len(by_area),
                                                               time.time() - t0), file=sys.stderr)
    trainnames = {n for n, _ in train}
    test = [it for it in test if it[0] not in trainnames]   # same name with another type: not a real hold-out
    sub = rnd.sample(test, min(a.items, len(test)))
    pk = os.path.join(WORKDIR, 'eval-model.pkl')
    os.makedirs(WORKDIR, exist_ok=True)
    with open(pk, 'wb') as f:
        pickle.dump(m, f, protocol=pickle.HIGHEST_PROTOCOL)
    groups = collections.defaultdict(list)
    for n, t in sub:
        f, lf = split_path(n)
        groups[(f, t)].append(lf)
    jobs = [(f, t, lfs, a.samples, rnd.randrange(1 << 30)) for (f, t), lfs in groups.items()]
    bytype = collections.defaultdict(list)
    for n, t in sub:
        bytype[t].append(n)
    fjobs = [(t, ns, a.samples * 10, rnd.randrange(1 << 30)) for t, ns in bytype.items()]
    with mp.Pool(a.procs, initializer=_init, initargs=(pk,)) as pool:
        rank = {}
        for f, t, rs in pool.imap_unordered(_eval_group, jobs, chunksize=4):
            for lf, r in zip(groups[(f, t)], rs):
                rank[(join(f, lf), t)] = r
        frank = {}
        for t, rs in pool.imap_unordered(_eval_full, fjobs):
            for n, r in zip(bytype[t], rs):
                frank[(n, t)] = r
    print('ranks done (%.1fs)' % (time.time() - t0), file=sys.stderr)

    # baseline 1: word-list product (global token frequency, length prior), folder given, MC on its own samples
    lp_len = {k: math.log(v / sum(m.lenc.values())) for k, v in m.lenc.items()}
    glob = m.glob

    def b1score(leaf):
        toks = leaf.split('_')
        if len(toks) not in lp_len:
            return -math.inf
        s = lp_len[len(toks)]
        for x in toks:
            c = glob.c.get(x, 0)
            if not c:
                return -math.inf
            s += math.log(c / glob.n)
        return s

    lens, lw = zip(*m.lenc.items())
    brnd = random.Random(1)
    bss = []
    for _ in range(a.samples * 20):
        k = brnd.choices(lens, lw)[0]
        toks = []
        while len(toks) < k:
            x = glob.sample(brnd)
            if x != EOS:
                toks.append(x)
        bss.append(b1score('_'.join(toks)))
    bss.sort()
    # suffix sums of 1/p for fast rank lookup
    inv = [math.exp(-s) for s in bss]
    suf = [0.0] * (len(inv) + 1)
    for i in range(len(inv) - 1, -1, -1):
        suf[i] = suf[i + 1] + inv[i]

    def b1rank(leaf):
        sc = b1score(leaf)
        if sc == -math.inf:
            return math.inf
        return suf[bisect.bisect_right(bss, sc)] / len(bss)

    TH = (1e3, 1e6, 1e9, 1e12)
    rows = collections.defaultdict(lambda: collections.defaultdict(list))
    for n, t in sub:
        f, lf = split_path(n)
        ar = area_of(f)
        r = {'ng': rank[(n, t)], 'full': frank[(n, t)], 'b1': b1rank(lf),
             'b2': m.leafrank.get(lf, math.inf)}
        for key in ('ALL', ar if len(by_area[ar]) >= 2000 else '(small areas)', 'type:' + t):
            for k, v in r.items():
                rows[key][k].append(v)

    def rec(v, th):
        return 100.0 * sum(1 for x in v if x <= th) / len(v)

    hdr = '| slice | n | ' + ' | '.join('namegen@%s' % fmt(th) for th in TH) + ' | wordlist@1e6 | wordlist@1e9 | ' \
          'leafdict@1e6 | full-path@1e9 | full-path@1e12 |'
    print(hdr)
    print('|' + '---|' * (hdr.count('|') - 1))
    order = ['ALL'] + sorted(k for k in rows if k != 'ALL' and not k.startswith('type:')) + \
        sorted((k for k in rows if k.startswith('type:')), key=lambda k: -len(rows[k]['ng']))
    for key in order:
        r = rows[key]
        if len(r['ng']) < 20:
            continue
        print('| %s | %d | %s | %.1f | %.1f | %.1f | %.1f | %.1f |' % (
            key, len(r['ng']), ' | '.join('%.1f' % rec(r['ng'], th) for th in TH), rec(r['b1'], 1e6),
            rec(r['b1'], 1e9), rec(r['b2'], 1e6), rec(r['full'], 1e9), rec(r['full'], 1e12)))
    oov = sum(1 for v in rows['ALL']['ng'] if v == math.inf)
    print('\nheld-out names scored: %d (from %d held out); impossible under the model (unseen token): %d (%.1f%%); '
          '%.0fs' % (len(sub), len(test), oov, 100.0 * oov / len(sub), time.time() - t0))

    if a.check:
        # exact enumeration check of the MC estimate on a few groups (top 2e4)
        crnd = random.Random(5)
        gs = crnd.sample(sorted(groups), min(a.check, len(groups)))
        agree = tot = found_enum = found_mc = 0
        for f, t in gs:
            got = {p for _, p in m.enumerate([(f, t, 0.0)], 20000)}
            for lf in groups[(f, t)]:
                n = join(f, lf)
                e, c = n in got, rank[(n, t)] <= 2e4
                found_enum += e
                found_mc += c
                agree += e == c
                tot += 1
        print('enumeration check (%d groups, %d names, top 2e4): found by enumeration %d, MC rank<=2e4 %d, '
              'agree %d/%d' % (len(gs), tot, found_enum, found_mc, agree, tot))


def fmt(x):
    return '1e%d' % round(math.log10(x))


# ------------------------------------------------------------------------------------------------ gen / parts
def known_paths():
    n64, _ = load_known()
    return {n.lower() for n in n64.values()}


def cmd_gen(a):
    m = get_model()
    folders = list(a.folder or [])
    if a.folders_file:
        folders += [l.strip() for l in open(a.folders_file) if l.strip()]
    groups = [(f.strip('/').lower(), a.type, 0.0) for f in folders]
    exclude = known_paths() if a.exclude_known else ()
    out = sys.stdout
    for lp, p in m.enumerate(groups, a.n, exclude):
        out.write(('%.3f\t%s\n' % (lp, p)) if a.scores else p + '\n')


def cmd_parts(a):
    """Ranked part files: <folder>/ x first token x ('_'tok | empty)^(slots-2) x last ('_'tok), from model samples."""
    m = get_model()
    f = a.folder[0].strip('/').lower()
    phv = ph_values(f)
    rnd = random.Random(1)
    first, mid, last, nt = collections.Counter(), collections.Counter(), collections.Counter(), collections.Counter()
    for _ in range(a.samples):
        toks = m.leaf_sample(f, a.type, rnd).split('_')
        nt[len(toks)] += 1
        if len(toks) == 1:
            first[toks[0]] += 1
            last[''] += 1
            continue
        first[toks[0]] += 1
        last['_' + toks[-1]] += 1
        for x in toks[1:-1]:
            mid['_' + x] += 1
    os.makedirs(a.out, exist_ok=True)

    def w(name, lines):
        with open(os.path.join(a.out, name), 'w', encoding='utf-8', newline='\n') as o:
            for x in lines:
                o.write((x if x else '<empty>') + '\n')
    w('p0_folder.txt', [f + '/'])
    tf, tm, tl = (int(x) for x in a.tops.split(','))
    w('p1_first.txt', [x for x, _ in first.most_common(tf)])
    nmid = max(0, a.slots - 2)
    for i in range(nmid):
        w('p%d_mid.txt' % (i + 2), [''] + [x for x, _ in mid.most_common(tm)])
    w('p%d_last.txt' % (nmid + 2), [x for x, _ in last.most_common(tl)])
    files = sorted(os.listdir(a.out))
    tot = 1
    for fn in files:
        tot *= sum(1 for _ in open(os.path.join(a.out, fn)))
    print('wrote %s (%s); product %.3g candidates; placeholders %s; token counts %s' % (
        a.out, ' '.join(files), tot, phv, dict(sorted(nt.items()))))
    print('note: gpuprod wants the longest list last; reorder if needed')


def cmd_texfolders(a):
    """Folders whose named materials reference unnamed textures, ranked by the count of those textures."""
    ctx = os.path.join(paths.CONTEXT, 'textures')
    n64, _ = load_known()
    texs = [l.split('\t')[1] for l in open(os.path.join(ctx, 'resources.tsv')) if l.startswith('texture\t')]
    unnamed = {h for h in texs if h not in n64}
    mat_tex = collections.defaultdict(list)
    for l in open(os.path.join(ctx, 'mat_tex.tsv')):
        mh, _, th = l.split()
        mat_tex[mh].append(th)
    fold = collections.defaultdict(set)
    refs = collections.Counter(h for ths in mat_tex.values() for h in set(ths))
    for mh, ths in mat_tex.items():
        named = [n64[h].lower() for h in ths if h in n64 and refs[h] <= 10]   # skip shared library textures
        un = [h for h in ths if h in unnamed]
        if not un:
            continue
        fs = {split_path(n)[0] for n in named}
        if not fs and mh in n64:
            d = split_path(n64[mh].lower())[0]
            fs = {d.rsplit('/', 1)[0] + '/textures' if d.endswith('/materials') else d}
        for fo in fs:
            fold[fo].update(un)
    ranked = sorted(fold.items(), key=lambda x: -len(x[1]))
    for fo, hs in ranked[:a.k]:
        print('%d\t%s' % (len(hs), fo))
    if a.out:
        with open(a.out, 'w') as o:
            for h in sorted(unnamed):
                o.write('texture\t64\t%s\n' % h)
        print('wrote %d unnamed texture targets to %s' % (len(unnamed), a.out), file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    e = sp.add_parser('eval')
    e.add_argument('--items', type=int, default=3000)
    e.add_argument('--samples', type=int, default=2000)
    e.add_argument('--procs', type=int, default=paths.CPU_THREADS, help='worker processes (default: CPU count minus 2)')
    e.add_argument('--seed', type=int, default=7)
    e.add_argument('--check', type=int, default=0, help='exact-enumeration check on N groups')
    g = sp.add_parser('gen')
    g.add_argument('-f', '--folder', action='append')
    g.add_argument('--folders-file')
    g.add_argument('-t', '--type', default='texture')
    g.add_argument('-n', type=int, default=1000000)
    g.add_argument('--exclude-known', action='store_true')
    g.add_argument('--scores', action='store_true')
    p = sp.add_parser('parts')
    p.add_argument('-f', '--folder', action='append', required=True)
    p.add_argument('-t', '--type', default='texture')
    p.add_argument('-o', '--out', required=True)
    p.add_argument('--tops', default='300,1000,200', help='list sizes: first,middle,last token')
    p.add_argument('--slots', type=int, default=4)
    p.add_argument('--samples', type=int, default=200000)
    x = sp.add_parser('texfolders')
    x.add_argument('-k', type=int, default=10)
    x.add_argument('-o', '--out')
    a = ap.parse_args()
    {'eval': cmd_eval, 'gen': cmd_gen, 'parts': cmd_parts, 'texfolders': cmd_texfolders}[a.cmd](a)


for _o in (Dist, Model, dd):   # pickles refer to 'namegen.X', whether run as a script or imported
    _o.__module__ = 'namegen'
sys.modules.setdefault('namegen', sys.modules[__name__])

if __name__ == '__main__':
    main()
