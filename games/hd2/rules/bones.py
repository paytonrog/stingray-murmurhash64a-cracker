"""Unit bone / node names (thin32), checked PER UNIT (games/hd2/areas/bones.md).

A candidate made for unit U counts only if it hashes to one of U's OWN unnamed joint hashes, not to any of the ~15k
unnamed bone hashes of the game. That keeps chance matches rare and measurable: the expected number of false hits in
U is candidates_for_U * unnamed_in_U / 2^32, and every hit carries that number.

Data: work/hd2/unit_bones.tsv (<unit hex> TAB <joint thin32 hex>, written by `python games/hd2/extract.py --only
bones`), the known names (index + public lists, loop/rulelib.load_known) and the 64-bit unit names.

Candidate sources, per unit (each bounded; `count` prints the totals):
  1 sibling    the unit's known joint names, varied: numbered series completed (x_1..x_4 -> x_0, x_5..x_15, also
               01-style padding and back), side swaps in any position (left/right, l/r, L/R, front/back/rear,
               top/bottom, upper/lower, inner/outer, corner pairs fl/fr/bl/br...), the name's stems (one or two trailing
               tokens or the leading token cut off) and the stems with the endings / prefixes that real joint names use
               most (learned from all known joint names: _LOD1.._LOD4, _shadow, _shadow_LOD1, _jnt, _tip, _end, g_, c_...).
  2 unitname   the unit's own 64-bit name (index or public list): its leaf, the leaf without its number, without its
               first token, its folder's leaf, and the leaf's tokens, inside the wrappers that known joint names show
               around their unit's leaf (learned: g_{L}, g_{L}_LOD1, grp_{L}, c_{L}, {L}_culling, g_{L}_debris_01...).
  3 neighbour  units like U: the units of U's folder (named U) or the units sharing most known joint names with U
               (Jaccard, unnamed U or a folder of its own), top 10. A neighbour's known names cannot hit as they are
               (a known name's hash is known everywhere), so source 3 is source 1's series / side / stem variants of the
               neighbours' joint names, and the neighbours' leaves (and their numbered variants) in the top wrappers.
After a round, the hits' names feed source 1 again (up to ROUNDS rounds); a unit's candidate count adds up over the
rounds, so the chance of a late hit includes everything tried for its unit before.

Commands:
  python games/hd2/rules/bones.py run [--no-merge]   generate + check per unit + merge. Hits whose unit's expected
        false count is < 1e-3 go to the index (mine_strings merge_thin with --tried = the largest
        candidates*unnamed of those units, so merge_thin's own chance threshold applies); the rest go to the probable
        file (work/hd2/context/thin32-probable.tsv) with their own chance. Two different names on one hash: neither
        is merged (reported as a conflict). Report and all hits: work/hd2/context/bones/run-hits.tsv.
        loop/gpuloop.py calls this command for this module (it defines per_unit_run) instead of `gen`, because the
        check is per unit and not against the global target list; it reads the "new names: N" line.
  python games/hd2/rules/bones.py rediscover [--units N] [--seed S] [--frac F]   the rediscovery check: N fully
        named units, their joints that are in fewer than 10 units (or a random fraction F of those) hidden everywhere
        (unnamed globally, out of the learned vocabulary), the rule run, recall and false hits per source against
        the expected count. Hiding globally matters: a name known in any unit has a known hash, so copying a
        neighbour's known names unchanged can never name an unnamed hash, and a per-unit hide would credit it.
  python games/hd2/rules/bones.py count     candidates per source and in total, expected false hits.
  python games/hd2/rules/bones.py gen       every unit's candidates as text lines (read-only; the rule-module contract
        and vocabulary; hashing them against the global targets is what this module avoids, so gpuloop doesn't).
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import os
import random
import re
import sys

from hashlookup import thin32  # noqa: E402

OUT = os.path.join(paths.CONTEXT, 'bones')
SOURCES = ('sibling', 'unitname', 'neighbour')
ROUNDS = 6
SURE = 1e-3                  # expected false hits in the unit below this -> index; else probable
SOURCE_TAG = 'bones rule: per-unit sibling/unit-name/neighbour'
NAME_RE = re.compile(r'[A-Za-z0-9_]{1,96}')
DIGITS = re.compile(r'\d+')
SERIES_MAX = 15              # series values 0..max(SERIES_MAX, seen + 4)
N_SUFFIX, N_PREFIX = 120, 30  # learned endings / prefixes kept (most frequent first)
MIN_SUFFIX, MIN_PREFIX = 10, 20
N_WRAP, N_WRAP_SMALL, MIN_WRAP = 60, 12, 3
NEIGHBOURS = 10
COMMON_JOINT = 200           # joints in more units than this are left out of the Jaccard neighbour search

SIDE_PAIRS = [('left', 'right'), ('Left', 'Right'), ('LEFT', 'RIGHT'), ('l', 'r'), ('L', 'R'), ('lt', 'rt'),
              ('front', 'back'), ('front', 'rear'), ('Front', 'Back'), ('top', 'bottom'), ('upper', 'lower'),
              ('inner', 'outer'), ('up', 'down'), ('in', 'out'), ('fwd', 'bwd'), ('lft', 'rgt')]
CORNERS = ['fl', 'fr', 'bl', 'br', 'rl', 'rr', 'FL', 'FR', 'BL', 'BR', 'RL', 'RR']


def _side_map():
    m = collections.defaultdict(set)
    for a, b in SIDE_PAIRS:
        m[a].add(b)
        m[b].add(a)
    for grp in (CORNERS[:6], CORNERS[6:]):
        for a in grp:
            m[a].update(x for x in grp if x != a)
    return m


SIDE = _side_map()


# ------------------------------------------------------------------------------------------------------- data

def load_units(path=None):
    """{unit hex: [joint int, ...]} in joint order (duplicates kept once)."""
    units = {}
    for line in open(path or paths.UNIT_BONES, encoding='ascii'):
        p = line.split()
        if len(p) == 2:
            js = units.setdefault(p[0], [])
            j = int(p[1], 16)
            if j not in js:
                js.append(j)
    return units


def load_world():
    """(units, known {thin32 int: name} for the unit joints, unit names {unit hex: 64-bit name})."""
    from rulelib import load_known
    if not os.path.exists(paths.UNIT_BONES):
        return None
    n64, n32 = load_known()
    units = load_units()
    known = {}
    for js in units.values():
        for j in js:
            n = n32.get('%08x' % j)
            if n is not None:   # every name counts as known; variants that are no identifier are dropped later
                known[j] = n
    unames = {u: n64[u] for u in units if u in n64}
    return units, known, unames


# ------------------------------------------------------------------------------------------------- vocabulary

def most_common(counter, n, least):
    return [k for k, c in sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n] if c >= least]


def learn(units, known, unames):
    """What real joint names look like, from the known ones only: (suffixes, prefixes, wrappers, small wrappers).
    suffixes: the most frequent one- and two-token endings ('LOD1', 'shadow_LOD1', 'jnt', ...; number-only ones are
    the series' job); prefixes: leading tokens ('g', 'c', 'l', 'grp'...); wrappers: templates around a unit's leaf
    ('g_{L}_LOD1', counted once per unit)."""
    suf, pre = collections.Counter(), collections.Counter()
    for n in set(known.values()):
        t = n.split('_')
        if len(t) >= 2:
            if not t[-1].isdigit():
                suf[t[-1]] += 1
            if not t[0].isdigit():
                pre[t[0]] += 1
        if len(t) >= 3 and not (t[-1].isdigit() and t[-2].isdigit()):
            suf['_'.join(t[-2:])] += 1
    wrap = collections.Counter()
    for u, name in unames.items():
        leaf = name.rsplit('/', 1)[-1]
        if len(leaf) < 3:
            continue
        seen = set()
        for j in units.get(u, ()):
            n = known.get(j)
            if n and leaf in n:
                seen.add(n.replace(leaf, '{L}', 1))
        wrap.update(seen)
    w = most_common(wrap, N_WRAP, MIN_WRAP)
    return most_common(suf, N_SUFFIX, MIN_SUFFIX), most_common(pre, N_PREFIX, MIN_PREFIX), w, w[:N_WRAP_SMALL]


# ----------------------------------------------------------------------------------------------- the variants

def series(n):
    """Numbered siblings: every digit run of n through 0..max(SERIES_MAX, value + 4), in its own width, unpadded and
    2-wide (x_3 -> x_0..x_15 and x_00..x_15; x_03 -> x_3...)."""
    out = set()
    for m in DIGITS.finditer(n):
        s = m.group()
        if len(s) > 3:
            continue
        v = int(s)
        a, b = n[:m.start()], n[m.end():]
        for x in range(0, max(SERIES_MAX, v + 4) + 1):
            for w in {len(s), 1, 2}:
                out.add('%s%0*d%s' % (a, w, x, b))
    out.discard(n)
    return out


def swaps(n):
    """Side swaps: each '_' token in SIDE swapped alone, and all of them at once; left/right inside longer tokens
    too (leftarm -> rightarm)."""
    t = n.split('_')
    out = set()
    hits = [i for i, x in enumerate(t) if x in SIDE]
    for i in hits:
        for y in SIDE[t[i]]:
            out.add('_'.join(t[:i] + [y] + t[i + 1:]))
    if len(hits) > 1:
        alts = [sorted(SIDE[t[i]]) for i in hits]
        cur = [list(t)]
        for i, al in zip(hits, alts):
            cur = [c[:i] + [y] + c[i + 1:] for c in cur for y in al][:64]
        out.update('_'.join(c) for c in cur)
    for a, b in (('left', 'right'), ('right', 'left'), ('Left', 'Right'), ('Right', 'Left')):
        if a in n:
            out.add(n.replace(a, b))
    out.discard(n)
    return out


def stems(n):
    """n with one or two trailing tokens, or the leading token, cut off."""
    t = n.split('_')
    out = set()
    if len(t) >= 2:
        out.add('_'.join(t[:-1]))
        out.add('_'.join(t[1:]))
    if len(t) >= 3:
        out.add('_'.join(t[:-2]))
    return {s for s in out if s}


def sibling_light(n):
    """Series, swaps and stems of one name (no learned affixes): source 3's variants."""
    return series(n) | swaps(n) | stems(n)


def sibling_full(n, suffixes, prefixes):
    """Source 1 for one known name: series, swaps, stems, and (n and its stems) x the learned endings, the learned
    prefixes x (n and n without its first token)."""
    out = sibling_light(n)
    base = {n} | stems(n)
    for s in base:
        out.update(s + '_' + x for x in suffixes)
    t = n.split('_')
    for s in {n, '_'.join(t[1:])} if len(t) >= 2 else {n}:
        if s:
            out.update(p + '_' + s for p in prefixes)
    out.discard(n)
    return out


def leaf_stems(name):
    """The pieces of a unit name that its node names wrap: leaf, leaf without its trailing number, without its first
    token (faction prefix), both, and the folder's leaf."""
    parts = name.split('/')
    leaf = parts[-1]
    out = {leaf}
    t = leaf.split('_')
    if len(t) >= 2 and t[-1].isdigit():
        out.add('_'.join(t[:-1]))
    if len(t) >= 2:
        out.add('_'.join(t[1:]))
    if len(t) >= 3 and t[-1].isdigit():
        out.add('_'.join(t[1:-1]))
    if len(parts) >= 2:
        out.add(parts[-2])
    return {s for s in out if len(s) >= 2}


def wrapped(stems_, wrappers):
    return {w.replace('{L}', s) for s in stems_ for w in wrappers}


def unitname_cands(name, wrappers, small):
    """Source 2: the unit's leaf stems in every learned wrapper, the leaf's tokens in the top wrappers."""
    st = leaf_stems(name)
    out = wrapped(st, wrappers) | st
    toks = {x for x in name.rsplit('/', 1)[-1].split('_') if len(x) >= 3 and not x.isdigit()}
    out |= wrapped(toks, small) | toks
    return out


# ------------------------------------------------------------------------------------------------- neighbours

def neighbours(units, known, unames, only=None):
    """{unit: [neighbour units]}: for a named unit with folder-mates, its folder-mates ranked by Jaccard of known
    joint sets (top NEIGHBOURS); otherwise the NEIGHBOURS units with the highest Jaccard over all units (joints in
    more than COMMON_JOINT units left out). only: the units to compute it for."""
    kset = {u: frozenset(j for j in js if j in known) for u, js in units.items()}
    inv = collections.defaultdict(list)
    for u, ks in kset.items():
        for j in ks:
            inv[j].append(u)
    folder = collections.defaultdict(list)
    for u, n in unames.items():
        if '/' in n:
            folder[n.rsplit('/', 1)[0]].append(u)

    def jac(a, b):
        i = len(kset[a] & kset[b])
        return i / float(len(kset[a] | kset[b]) or 1)

    out = {}
    for u in (only if only is not None else units):
        mates = []
        if u in unames and '/' in unames[u]:
            mates = [v for v in folder[unames[u].rsplit('/', 1)[0]] if v != u]
        if mates:
            out[u] = sorted(mates, key=lambda v: (-jac(u, v), v))[:NEIGHBOURS]
            continue
        c = collections.Counter()
        for j in kset[u]:
            if len(inv[j]) <= COMMON_JOINT:
                c.update(v for v in inv[j] if v != u)
        sc = sorted(((i / float(len(kset[u]) + len(kset[v]) - i), v) for v, i in c.items()), key=lambda x: (-x[0], x[1]))
        out[u] = [v for _, v in sc[:NEIGHBOURS]]
    return out


def neighbour_cands(u, units, known, unames, nb):
    """Source 3: series/swap/stem variants of the neighbours' known joint names that U doesn't have, and the
    neighbours' leaf stems (with numbered variants) in the top wrappers (wrappers passed in nb['small'])."""
    mine = {known[j] for j in units[u] if j in known}
    out = set()
    for v in nb['of'].get(u, ()):
        for j in units[v]:
            n = known.get(j)
            if n and n not in mine:
                out |= sibling_light(n)
        if v in unames:
            st = leaf_stems(unames[v])
            for s in list(st):
                st |= series(s)
            out |= wrapped(st, nb['small']) | st
    return out


# ------------------------------------------------------------------------------------------------------ engine

class Ctx:
    """Everything the generators need for one run: units, the known names (as the run sees them), unit names, and the
    vocabulary learned from those known names."""

    def __init__(self, units, known, unames, only=None):
        self.units, self.known, self.unames = units, known, unames
        self.suffixes, self.prefixes, self.wrappers, self.small = learn(units, known, unames)
        todo = [u for u in units if any(j not in known for j in units[u])] if only is None else list(only)
        self.todo = sorted(todo)
        self.nb = {'of': neighbours(units, known, unames, self.todo), 'small': self.small}

    def unnamed(self, u):
        return {j for j in self.units[u] if j not in self.known}

    def cands(self, u, source, names=None):
        """Candidate set of one source for unit u. names: source 1 from these names only (later rounds)."""
        if source == 'sibling':
            ns = names if names is not None else {self.known[j] for j in self.units[u] if j in self.known}
            out = set()
            for n in ns:
                out |= sibling_full(n, self.suffixes, self.prefixes)
        elif source == 'unitname':
            out = unitname_cands(self.unames[u], self.wrappers, self.small) if u in self.unames else set()
        else:
            out = neighbour_cands(u, self.units, self.known, self.unames, self.nb)
        return {c for c in out if NAME_RE.fullmatch(c)}


def run_rule(ctx, sources=SOURCES, rounds=ROUNDS, log=None):
    """-> (hits, tried, stats). hits: [(unit, hash, name, source, round)] (one line per unit, hash, name; a source
    list joined by '+' when several made it). tried: {unit: candidates tried in that unit, summed over rounds}.
    stats: {source: candidates} of round 1. Hits of a round are known to the next one (source 1 from them)."""
    hits, tried, stats = [], collections.Counter(), collections.Counter()
    unn0 = {u: ctx.unnamed(u) for u in ctx.todo}
    found = {}                     # hash -> {name}
    new_names = None
    for rnd in range(1, rounds + 1):
        rnd_hits = collections.defaultdict(set)   # unit -> {names}
        for i, u in enumerate(ctx.todo):
            un = {j for j in unn0[u] if j not in found}
            if not un:
                continue
            if rnd == 1:
                per = {s: ctx.cands(u, s) for s in sources}
            else:
                ns = new_names.get(u)
                if not ns or 'sibling' not in sources:
                    continue
                per = {'sibling': ctx.cands(u, 'sibling', names=ns)}
            allc = set().union(*per.values())
            tried[u] += len(allc)
            if rnd == 1:
                for s, c in per.items():
                    stats[s] += len(c)
            for c in allc:
                h = thin32(c)
                if h in un:
                    src = '+'.join(s for s in sources if s in per and c in per[s])
                    hits.append((u, h, c, src, rnd))
                    rnd_hits[u].add(c)
            if log and i % 500 == 0:
                log('  round %d: %d/%d units, %d hits' % (rnd, i, len(ctx.todo), len(hits)))
        new_names = collections.defaultdict(set)
        for u, h, c, src, r in hits:
            if r == rnd:
                found.setdefault(h, set()).add(c)
        # a new name is known in every unit that has its hash
        newh = {h for u, h, c, s, r in hits if r == rnd}
        for u in ctx.todo:
            for j in ctx.units[u]:
                if j in newh:
                    new_names[u].update(found[j])
        if not newh:
            break
    return hits, tried, stats


def expected(ctx, tried, u):
    """Expected false hits in unit u: candidates tried there x its unnamed joints / 2^32."""
    return tried[u] * len(ctx.unnamed(u)) / 2.0 ** 32


# -------------------------------------------------------------------------------------------------- commands

def _world_or_skip():
    w = load_world()
    if w is None:
        sys.stderr.write('skipped: missing %s (run python games/hd2/extract.py --only bones)\n'
                         % os.path.relpath(paths.UNIT_BONES, paths.ROOT))
        sys.exit(0)
    return w


def gen():
    units, known, unames = _world_or_skip()
    ctx = Ctx(units, known, unames)
    w = sys.stdout.write
    for u in ctx.todo:
        allc = set()
        for s in SOURCES:
            allc |= ctx.cands(u, s)
        w(''.join(c + '\n' for c in sorted(allc)))


def count():
    units, known, unames = _world_or_skip()
    ctx = Ctx(units, known, unames)
    tot, per, e = 0, collections.Counter(), 0.0
    for u in ctx.todo:
        allc = set()
        for s in SOURCES:
            c = ctx.cands(u, s)
            per[s] += len(c)
            allc |= c
        tot += len(allc)
        e += len(allc) * len(ctx.unnamed(u)) / 2.0 ** 32
    print('units %d; candidates per source %s; total %d (per-unit sets); expected false hits %.3g'
          % (len(ctx.todo), dict(per), tot, e))


def classify(ctx, hits, tried):
    """-> (sure, probable, conflicts): sure/probable [(hash, name, chance, unit, source)], conflicts {hash: {names}}.
    One line per hash: the unit with the smallest expected false count that hit it."""
    by_hash = collections.defaultdict(list)
    for u, h, c, src, r in hits:
        by_hash[h].append((expected(ctx, tried, u), u, c, src))
    sure, prob, conflicts = [], [], {}
    for h, lst in sorted(by_hash.items()):
        names = {c for _, _, c, _ in lst}
        if len(names) > 1:
            conflicts[h] = names
            continue
        e, u, c, src = min(lst)
        (sure if e < SURE else prob).append((h, c, e, u, src))
    return sure, prob, conflicts


def per_unit_run(argv=()):
    """The `run` command (gpuloop calls it for this module)."""
    import mine_strings
    no_merge = '--no-merge' in argv
    units, known, unames = _world_or_skip()
    ctx = Ctx(units, known, unames)
    unnamed_all = {j for u in ctx.todo for j in ctx.unnamed(u)}
    print('bones: %d units with unnamed joints, %d unnamed hashes; vocabulary %d endings, %d prefixes, %d wrappers'
          % (len(ctx.todo), len(unnamed_all), len(ctx.suffixes), len(ctx.prefixes), len(ctx.wrappers)), flush=True)
    hits, tried, stats = run_rule(ctx, log=lambda s: print(s, flush=True))
    sure, prob, conflicts = classify(ctx, hits, tried)
    os.makedirs(OUT, exist_ok=True)
    multi = collections.Counter(j for js in units.values() for j in js)
    with open(os.path.join(OUT, 'run-hits.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('# unit\thash\tname\tsource\tround\texpected false hits in the unit\tunits with the hash\tunit name\n')
        for u, h, c, src, r in sorted(hits, key=lambda x: (x[0], x[2])):
            f.write('%s\t%08x\t%s\t%s\t%d\t%.3g\t%d\t%s\n' % (u, h, c, src, r, expected(ctx, tried, u), multi[h],
                                                              unames.get(u, '')))
    per_src = collections.Counter()
    for h, c, e, u, src in sure + prob:
        per_src[(src, 'sure' if e < SURE else 'probable')] += 1
    print('bones: candidates (round 1) %s, total tried %d, expected false hits over all units %.3g'
          % (dict(stats), sum(tried.values()), sum(expected(ctx, tried, u) for u in tried)))
    print('bones: %d hits on %d hashes: %d sure (< %g expected false in the unit), %d probable, %d conflicts'
          % (len(hits), len(sure) + len(prob) + len(conflicts), len(sure), SURE, len(prob), len(conflicts)))
    for k, v in sorted(per_src.items()):
        print('  %-28s %-8s %d' % (k[0], k[1], v))
    for h, ns in sorted(conflicts.items()):
        print('  conflict %08x: %s' % (h, ', '.join(sorted(ns))))
    added = 0
    if not no_merge and sure:
        sf = os.path.join(OUT, 'sure.tsv')
        with open(sf, 'w', encoding='utf-8', newline='\n') as f:
            f.writelines('bone\t%08x\t%s\n' % (h, c) for h, c, e, u, src in sure)
        before = sum(1 for k in mine_strings.read_cracked() if k[0] == 'thin32')
        worst = max(e for h, c, e, u, src in sure) * 2.0 ** 32
        mine_strings.merge_thin(['--tried', '%.6g' % max(worst, 1), '--source', SOURCE_TAG, sf] +
                                (['--no-export'] if '--no-export' in argv else []))
        added = sum(1 for k in mine_strings.read_cracked() if k[0] == 'thin32') - before
    if not no_merge and prob:
        with mine_strings.cracked_lock():
            for h, c, e, u, src in prob:
                mine_strings._add_probable([(h, c)], e, tried[u], '%s (%s, unit %s)' % (SOURCE_TAG, src, u))
    print('new names: %d' % added)
    return added


def rediscover(argv=()):
    """The rediscovery check (see the module docstring)."""
    n_units = int(argv[argv.index('--units') + 1]) if '--units' in argv else 300
    seed = int(argv[argv.index('--seed') + 1]) if '--seed' in argv else 1
    units, known, unames = _world_or_skip()
    multi = collections.Counter(j for js in units.values() for j in js)
    full = sorted(u for u, js in units.items() if len(js) >= 3 and all(j in known for j in js))
    rng = random.Random(seed)
    held = sorted(rng.sample(full, min(n_units, len(full))))
    frac = float(argv[argv.index('--frac') + 1]) if '--frac' in argv else 1.0
    hidden = {j for u in held for j in units[u] if multi[j] < 10 and (frac >= 1 or rng.random() < frac)}
    truth = {j: known[j] for j in hidden}
    k2 = {j: n for j, n in known.items() if j not in hidden}
    held = [u for u in held if any(j in hidden for j in units[u])]
    ctx = Ctx(units, k2, unames, only=held)
    print('rediscover: %d fully named units held out (seed %d), %d hidden hashes (%d in one unit only; fraction %g '
          'of their joints in < 10 units)' % (len(held), seed, len(hidden), sum(1 for j in hidden if multi[j] == 1),
                                              frac), flush=True)
    rows = []
    for srcs in [(s,) for s in SOURCES] + [SOURCES]:
        hits, tried, stats = run_rule(ctx, sources=srcs)
        good = {(h, c) for u, h, c, s, r in hits if truth.get(h) == c}
        bad = {(h, c) for u, h, c, s, r in hits if truth.get(h) != c}
        exp = sum(expected(ctx, tried, u) for u in held)
        rec = len({h for h, c in good})
        rows.append((('+'.join(srcs) if len(srcs) > 1 else srcs[0]), sum(tried.values()), rec, len(hidden), len(bad),
                     exp, sorted(bad)[:10]))
        print('  %-26s tried %9d  recall %5d / %d (%.1f%%)  false hits %d (expected %.3g)%s'
              % (rows[-1][0], rows[-1][1], rec, len(hidden), 100.0 * rec / max(1, len(hidden)), len(bad), exp,
                 ('  e.g. %s' % ', '.join('%08x=%s (true %s)' % (h, c, truth.get(h)) for h, c in sorted(bad)[:5]))
                 if bad else ''), flush=True)
        if len(srcs) > 1:
            sure, prob, conflicts = classify(ctx, hits, tried)
            sg = sum(1 for h, c, e, u, s in sure if truth.get(h) == c)
            pg = sum(1 for h, c, e, u, s in prob if truth.get(h) == c)
            print('  all sources: %d sure (%d right), %d probable (%d right), %d conflicts'
                  % (len(sure), sg, len(prob), pg, len(conflicts)))
            src_rec = collections.Counter()
            for u, h, c, s, r in hits:
                if truth.get(h) == c:
                    src_rec[s + (' (round %d)' % r if r > 1 else '')] += 1
            print('  right hits by source (all sources run):', dict(src_rec))
    return rows


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    {'gen': lambda a: gen(), 'count': lambda a: count(), 'run': per_unit_run, 'rediscover': rediscover}[cmd](sys.argv[2:])
