"""Embedded-name rules: names that resources store about themselves or about other resources.

extract   dump the main data of every resource of the install (all types but audio / huge blobs; read-only, resdump)
          into work/hd2/context/embedded/dump/ and build the string table strings.tsv
          (type, hash, offset, string) for every printable run of >= 4 characters. Re-run after a game update: only
          new and changed resources are dumped, dumps of removed resources are deleted (`extract --all`: everything).
analyze   self-name and cross-reference statistics over named resources (writes analysis tables in context/embedded).
gen       completions for unnamed resources from their embedded strings (see the rules below).
gen-batch <file>  the same candidates as products for `namehash batch` (gpuloop uses this).

The docstring of gen() lists the rules; each rule's own docstring has its pattern and yield.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import os
import re
import sys

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from common import CONTEXT, Emit, load_known, murmur64, reslist, resdump, split, type_hash  # noqa: E402

OUT = os.path.join(CONTEXT, 'embedded')
DUMP = os.path.join(OUT, 'dump')
STRINGS = os.environ.get('EMB_STRINGS') or os.path.join(OUT, 'strings.tsv')  # EMB_STRINGS=<old>/strings.tsv: run gen on an old build

TYPES = ('05106b81dcd58a13 46bc82aae9ae0565 57a13425279979d7 6592b918e67f082c ah_bin animation bk2 bones camera_shake '
         'cloth config entity f7a09f8bb35a1d49 font geleta geometry_group hash_lookup level lua material mouse_cursor '
         'network_config otf package particles physics prefab ragdoll_profile render_config renderable shader_library '
         'shader_library_group shading_environment shading_environment_mapping speedtree state_machine strings '
         'texture texture_atlas ttf type unit vector_field wwise_dep wwise_metadata wwise_properties').split()
SKIP = {'wwise_bank', 'wwise_stream'}  # audio
TNAME = {type_hash(t) if not re.fullmatch(r'[0-9a-f]{16}', t) else t: t for t in TYPES + list(SKIP)}

PRINT_RE = re.compile(rb'[\x20-\x7e]{4,}')
MAX_STR = 400


MANIFEST = os.path.join(OUT, 'dump_manifest.tsv')  # <dump file>\t<size>\t<mtime ns>\t<sha1>: sha1 cache of the dump


def _dump_files():
    """Dump file names '<name hex>.<type hex>' (temp files left out)."""
    if not os.path.isdir(DUMP):
        return set()
    return {fn for fn in os.listdir(DUMP) if '.' in fn and '.' not in fn.partition('.')[2]}


def _snapshot_sha1():
    """{'<name>.<type>': sha1 of the main data} of the build snapshot (common.SNAPSHOT_RES); {} without one."""
    import gzip
    from common import SNAPSHOT_RES
    out = {}
    if os.path.exists(SNAPSHOT_RES):
        with gzip.open(SNAPSHOT_RES, 'rt', encoding='utf-8') as f:
            next(f)
            for line in f:
                p = line.split('\t', 4)
                out['%s.%s' % (p[1], p[0])] = p[2]
    return out


def _dump_sums(files):
    """{dump file: sha1} for the given dump files; a file is re-read only when its size or mtime changed since the
    manifest recorded it. Rewrites the manifest (only the given files are kept)."""
    import hashlib
    old = {}
    if os.path.exists(MANIFEST):
        for line in open(MANIFEST, encoding='ascii', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) == 4:
                old[p[0]] = (int(p[1]), int(p[2]), p[3])
    out = {}
    for fn in files:
        st = os.stat(os.path.join(DUMP, fn))
        o = old.get(fn)
        if o and o[0] == st.st_size and o[1] == st.st_mtime_ns:
            out[fn] = o
        else:
            with open(os.path.join(DUMP, fn), 'rb') as fh:
                out[fn] = (st.st_size, st.st_mtime_ns, hashlib.sha1(fh.read()).hexdigest())
    with open(MANIFEST + '.tmp', 'w', newline='\n') as w:
        w.writelines('%s\t%d\t%d\t%s\n' % ((fn,) + out[fn]) for fn in sorted(out))
    os.replace(MANIFEST + '.tmp', MANIFEST)
    return {fn: v[2] for fn, v in out.items()}


def extract():
    """Bring the dump in line with the install, then rebuild strings.tsv when anything changed:
    - dump resources that have no dump yet;
    - re-dump resources whose content changed: dump sha1 != the build snapshot's sha1_main (common.SNAPSHOT_RES; a
      new build means a new snapshot). `extract --all` re-dumps everything (a build without a snapshot yet);
    - delete dumps of resources the install no longer has, so they stop being phantom targets of the rules.
    Unchanged dumps are not read again (sha1s are cached in dump_manifest.tsv)."""
    from common import SNAPSHOT_RES, DATA_DIR, have_install
    force = '--all' in sys.argv[2:]
    items = reslist(TYPES)
    want = {'%s.%s' % it: it for it in items}
    print('resources', len(items), file=sys.stderr)
    os.makedirs(DUMP, exist_ok=True)
    have = _dump_files()
    gone = sorted(have - set(want))
    for fn in gone:
        os.remove(os.path.join(DUMP, fn))
    have -= set(gone)
    snap = _snapshot_sha1()
    sums = _dump_sums(have)
    stale = {fn for fn in have if fn in snap and sums[fn] != snap[fn]}
    unchecked = sum(1 for fn in have if fn not in snap)
    if have_install() and os.path.exists(SNAPSHOT_RES):
        newest = max((os.path.getmtime(os.path.join(DATA_DIR, f)) for f in os.listdir(DATA_DIR)
                      if os.path.isfile(os.path.join(DATA_DIR, f))), default=0)
        if newest > os.path.getmtime(SNAPSHOT_RES) and not force:
            print('WARNING: the install has files newer than the snapshot %s; changed resources are only found against '
                  'the snapshot (make a new snapshot, or run extract --all)' % SNAPSHOT_RES, file=sys.stderr)
    print('dumps %d: removed %d (not in the install), changed %d, not in the snapshot (unchecked) %d'
          % (len(have) + len(gone), len(gone), len(stale), unchecked), file=sys.stderr)
    todo = [want[fn] for fn in sorted(want) if force or fn not in have or fn in stale]
    if todo and not have_install():
        print('no game install: %d resources to dump or refresh are kept as they are' % len(todo), file=sys.stderr)
        todo = []
    for i in range(0, len(todo), 5000):
        resdump(todo[i:i + 5000], DUMP)
        print('dumped', min(i + 5000, len(todo)), '/', len(todo), file=sys.stderr)
    if todo:
        _dump_sums(_dump_files())
    if todo or gone or not os.path.exists(STRINGS):
        build_strings()
    else:
        print('strings.tsv is up to date', file=sys.stderr)


def build_strings():
    n = 0
    with open(STRINGS + '.tmp', 'w', encoding='ascii', errors='replace', newline='\n') as w:
        for fn in sorted(_dump_files()):
            h, _, t = fn.partition('.')
            tn = TNAME.get(t, t)
            data = open(os.path.join(DUMP, fn), 'rb').read()
            for m in PRINT_RE.finditer(data):
                s = m.group().decode('ascii')
                if '\t' in s:
                    s = s.replace('\t', ' ')
                w.write('%s\t%s\t%x\t%s\n' % (tn, h, m.start(), s[:MAX_STR]))
                n += 1
    os.replace(STRINGS + '.tmp', STRINGS)
    print('strings', n, file=sys.stderr)


def extract_old(data_dir=None, tag=None):
    """String table of an old (pre-NxStorage, archive magic 0xF0000011) build, read straight from the archive files
    (filediver can run out of memory on these): 72-byte header, 32-byte type rows, 80-byte file rows
    (name u64, type u64, main offset u64, ..., main size u32 at +56). Main data only, audio skipped, first copy of
    each resource. Writes context/embedded/old/<tag>/strings.tsv in the format of strings.tsv. Read-only.
    Usage: embedded.py extract-old <data dir> <tag>"""
    import struct
    data_dir = data_dir or sys.argv[2]
    tag = tag or sys.argv[3]
    out_dir = os.path.join(OUT, 'old', tag)
    os.makedirs(out_dir, exist_ok=True)
    skip = {type_hash(t) for t in SKIP}
    seen = set()
    n = 0
    with open(os.path.join(out_dir, 'strings.tsv.tmp'), 'w', encoding='ascii', errors='replace', newline='\n') as w:
        for f in sorted(os.listdir(data_dir)):
            p = os.path.join(data_dir, f)
            if '.' in f or os.path.isdir(p):
                continue
            with open(p, 'rb') as fh:
                h = fh.read(72)
                if len(h) < 72:
                    continue
                magic, nt, nf = struct.unpack_from('<III', h)
                if magic != 0xF0000011:
                    continue
                fh.seek(72 + 32 * nt)
                rows = fh.read(80 * nf)
                for i in range(nf):
                    name, typ, off = struct.unpack_from('<QQQ', rows, i * 80)
                    size = struct.unpack_from('<I', rows, i * 80 + 56)[0]
                    th = '%016x' % typ
                    key = (name, typ)
                    if th in skip or key in seen or size == 0:
                        continue
                    seen.add(key)
                    fh.seek(off)
                    data = fh.read(size)
                    tn = TNAME.get(th, th)
                    hh = '%016x' % name
                    for m in PRINT_RE.finditer(data):
                        s = m.group().decode('ascii').replace('\t', ' ')
                        w.write('%s\t%s\t%x\t%s\n' % (tn, hh, m.start(), s[:MAX_STR]))
                        n += 1
    os.replace(os.path.join(out_dir, 'strings.tsv.tmp'), os.path.join(out_dir, 'strings.tsv'))
    print('resources', len(seen), 'strings', n, file=sys.stderr)


def load_strings(types=None, path=None):
    """{(type, hash): [(offset, string)]}"""
    d = collections.defaultdict(list)
    for line in open(path or STRINGS, encoding='ascii', errors='replace'):
        t, h, o, s = line.rstrip('\n').split('\t', 3)
        if types and t not in types:
            continue
        d[(t, h)].append((int(o, 16), s))
    return d


def norm(s):
    return s.strip().lower().replace('\\', '/')


def classify(s, path):
    """How a string relates to a path: path, tail (suffix crossing a '/'), leaf, leafsub (leaf contains it, >= 5),
    leafin (string contains the leaf), dir (a folder part), or None."""
    s = norm(s)
    if len(s) < 4:
        return None
    d, leaf = split(path)
    if s == path:
        return 'path'
    if path in s:
        return 'path+'
    if path.endswith(s) and '/' in s:
        return 'tail'
    if s == leaf:
        return 'leaf'
    if path.endswith(s) and len(s) >= 6:
        return 'leaftail'
    if len(leaf) >= 4 and leaf in s:
        return 'leafin'
    if len(s) >= 5 and s in leaf:
        return 'leafsub'
    if s in d.split('/'):
        return 'dir'
    return None


def all_resources():
    """[(type name, hash)] of the dump."""
    out = []
    for fn in os.listdir(DUMP):
        h, _, t = fn.partition('.')
        if '.' not in t:
            out.append((TNAME.get(t, t), h))
    return out


def analyze():
    n64, _ = load_known()
    res = all_resources()
    strs = load_strings(set(TNAME.values()) - {"strings"})
    by_hash = collections.defaultdict(list)
    for t, h in res:
        by_hash[h].append(t)
    # self-name statistics
    stat = collections.defaultdict(collections.Counter)
    offs = collections.defaultdict(collections.Counter)
    examples = collections.defaultdict(list)
    cnt = collections.Counter()
    for t, h in res:
        p = n64.get(h)
        if not p:
            continue
        cnt[t] += 1
        best = {}
        for o, s in strs.get((t, h), []):
            c = classify(s, p)
            if c and c not in best:
                best[c] = (o, s)
        for c, (o, s) in best.items():
            stat[t][c] += 1
            offs[(t, c)][o] += 1
            if len(examples[(t, c)]) < 3:
                examples[(t, c)].append('%s @%x %r' % (p, o, s))
        if best:
            stat[t]['any'] += 1
    with open(os.path.join(OUT, 'selfname.tsv'), 'w', newline='\n') as w:
        w.write('type\tnamed\tclass\tshare\ttop offsets\texamples\n')
        for t in sorted(cnt, key=lambda x: -cnt[x]):
            for c, k in stat[t].most_common():
                top = ','.join('%x:%d' % oc for oc in offs[(t, c)].most_common(4)) if c != 'any' else ''
                ex = ' | '.join(examples[(t, c)]) if c != 'any' else ''
                w.write('%s\t%d\t%s\t%.3f\t%s\t%s\n' % (t, cnt[t], c, k / cnt[t], top, ex))
    print('selfname.tsv written', file=sys.stderr)
    # cross references: string equals / contains (at '/' boundaries) a known path, or equals a known leaf
    path_type = {}
    for t, h in res:
        if h in n64:
            path_type.setdefault(n64[h], set()).add(t)
    leaf_of = collections.defaultdict(set)
    for p in path_type:
        leaf = p.rpartition('/')[2]
        if len(leaf) >= 6:
            leaf_of[leaf].add(p)
    pair = collections.Counter()
    pair_ex = collections.defaultdict(list)
    xrows = []
    for (t, h), lst in strs.items():
        own = n64.get(h)
        for o, s in lst:
            q = norm(s)
            hits = []
            if '/' in q:
                parts = q.split('/')
                for i in range(len(parts)):
                    for j in range(len(parts), i, -1):
                        cand = '/'.join(parts[i:j])
                        for cand2 in (cand, cand.rsplit('.', 1)[0]):
                            if cand2 in path_type and cand2 != own:
                                hits.append(('path', cand2))
            base = q.rsplit('/', 1)[-1]
            for b in {base, base.rsplit('.', 1)[0], re.sub(r'_mat$', '', base)}:
                if b in leaf_of:
                    for p in leaf_of[b]:
                        if p != own:
                            hits.append(('leaf', p))
            seen = set()
            for kind, p in hits:
                if p in seen:
                    continue
                seen.add(p)
                for tb in path_type[p]:
                    key = (t, tb, kind)
                    pair[key] += 1
                    if len(pair_ex[key]) < 3:
                        pair_ex[key].append('%s %s @%x %r -> %s' % (own or h, t, o, s, p))
                xrows.append('%s\t%s\t%x\t%s\t%s\t%s\t%s\n' % (t, h, o, kind, p, ','.join(sorted(path_type[p])),
                                                             own or ''))
    with open(os.path.join(OUT, 'xrefs.tsv'), 'w', newline='\n') as w:
        w.write('type\thash\toffset\tkind\treferenced path\treferenced types\town name\n')
        w.writelines(xrows)
    with open(os.path.join(OUT, 'xref_pairs.tsv'), 'w', newline='\n') as w:
        w.write('from type\tto type\tkind\tcount\texamples\n')
        for (a, b, k), c in pair.most_common():
            w.write('%s\t%s\t%s\t%d\t%s\n' % (a, b, k, c, ' | '.join(pair_ex[(a, b, k)])))
    print('xrefs', len(xrows), file=sys.stderr)


# ---- gen ------------------------------------------------------------------------------------------------------------
NL = '\n'


class Lines:
    """`W` of the rules: candidates as newline-terminated blocks, sent to the Emit as one-part products of ~100k
    lines. The big rules use E.product directly."""
    def __init__(self, E, blocks=20000):
        self.E, self.max, self.buf = E, blocks, []

    def __call__(self, s):
        if s:
            self.buf.append(s)
            if len(self.buf) >= self.max:
                self.flush()

    def flush(self):
        s = ''.join(self.buf)
        self.buf = []
        if s:
            self.E.product(s[:-1].split('\n'))


_ARCH = {}


def snapshot_archives():
    """({(type hex, hash): {archive}}, {archive: {(type hex, hash)}}) from the build snapshot (common.SNAPSHOT_RES),
    read once per process; empty without a snapshot."""
    if 'x' not in _ARCH:
        import gzip
        from common import SNAPSHOT_RES
        ra, am = collections.defaultdict(set), collections.defaultdict(set)
        if os.path.exists(SNAPSHOT_RES):
            with gzip.open(SNAPSHOT_RES, 'rt', encoding='utf-8') as f:
                next(f)
                for line in f:
                    p = line.rstrip('\n').split('\t')
                    k = (p[0], p[1])
                    for a in p[-1].split(','):
                        ra[k].add(a)
                        am[a].add(k)
        _ARCH['x'] = (ra, am)
    return _ARCH['x']


def arch_named(tname, h, n64, exclude=()):
    """Hashes of the named resources of type `tname` that share an archive with (tname, h) (h and `exclude` left out)."""
    th = type_hash(tname)
    ra, am = snapshot_archives()
    out = set()
    for a in ra.get((th, h), ()):
        for t2, s in am[a]:
            if t2 == th and s != h and s in n64 and s not in exclude:
                out.add(s)
    return out


def _dirs_of(names):
    dirs = set()
    for n in names:
        p = n.split('/')
        for i in range(1, len(p)):
            dirs.add('/'.join(p[:i]))
    return dirs


def rule_objent(strs, n64, W, E):
    """OBJENT: objective marker units store their objective entity path (unit +0x428, also +0x318 / +0x40c) and a
    type word ('objective', 'location') at +0x40c. The entity ids are data library targets. Emit the path, the
    <dir>/<dir leaf> form and <dir>/<run of the leaf's tokens>[_marker|_location_marker|...] for the marker units.
    Found 16 entity ids (cy_factory_world_aa_emplacement ...) and 3 marker units (oilrig_drill_location_marker,
    prevent_invasion_landing_marker, respawn_point_hellpod_marker)."""
    ents = set()
    for (t, h), l in strs.items():
        if t != 'unit':
            continue
        for o, x in l:
            if x.startswith('content/objectives/'):
                ents.add(x.strip().lower())
    ents |= {n for n in n64.values() if n.startswith('content/objectives/') and '/entities/' in n}
    sufs = ['', '_marker', '_objective_marker', '_location_marker', '_location', '_objective', '_point',
            '_spawn_marker', '_interact_marker', '_area_marker', '_zone_marker', '_landing_marker']
    for e in sorted(ents):
        d, leaf = split(e)
        W(e + NL + d + '/' + split(d)[1] + NL)
        t = leaf.split('_')
        runs = {'_'.join(t[i:j]) for i in range(len(t)) for j in range(i + 1, len(t) + 1)}
        W(''.join('%s/%s%s\n' % (d, r, s) for r in sorted(runs) for s in sufs))


def rule_paths(strs, n64, W, E):
    """PATHS: every embedded path string that is not a known name, as is, without extension, and under the UI
    prefixes (xaml localization: localization/generated/<x>.xaml). 3 entity ids on the first run."""
    known = set(n64.values())
    pre = ['', 'content/', 'content/ui/', 'content/ui/shared/', 'content/ui/shared/xaml/']
    for (t, h), l in strs.items():
        for o, s in l:
            for p in re.findall(r'(?:content|core|localization|packages)/[a-z0-9_./\-]+', s.lower().replace('\\', '/')):
                p = p.rstrip('/.')
                q = re.sub(r'\.[a-z0-9]+$', '', p)
                if q in known:
                    continue
                W(''.join(x + y + NL for x in pre for y in sorted({p, q, q.replace('/generated', '')})))


TAIL_RE = re.compile(r'[a-z0-9_]*(/[a-z0-9_]+)+')
TAIL_MAX = 31  # tails are the last 31 characters of the source path, so a cut folder or word can be ~30 long


def _tail_of(t, o, s):
    """The source-path tail a ragdoll profile / cloth string holds, or None. Known offsets (ragdoll +0x50
    '...<tail>.RR', cloth +0x20), or anywhere by the ending: a path-shaped string (lowercase, '/' inside) before
    '.RR' (ragdoll), or of exactly 31 characters / starting with content/ (cloth). On the current build the ending
    test picks exactly the strings at the known offsets (83 of 83, no other string)."""
    q = s.split('.RR')[0].strip()
    if (t == 'ragdoll_profile' and o == 0x50) or (t == 'cloth' and o == 0x20):
        return q.lower()
    if TAIL_RE.fullmatch(q) and len(q) >= 12 and (
            (t == 'ragdoll_profile' and '.RR' in s) or
            (t == 'cloth' and (len(q) == TAIL_MAX or q.startswith('content/')))):
        return q
    return None


def _leaf_runs(names, cuts, maxtok=3):
    """{cut: {runs of 1..maxtok consecutive tokens of known leaves whose last token ends in cut}} (completions of a
    cut first token of a leaf-only tail)."""
    out = collections.defaultdict(set)
    cuts = {c for c in cuts if c}
    if not cuts:
        return out
    for n in names:
        tk = n.rsplit('/', 1)[-1].split('_')
        for j, x in enumerate(tk):
            for c in cuts:
                if x.endswith(c):
                    for i in range(max(0, j + 1 - maxtok), j + 1):
                        out[c].add('_'.join(tk[i:j + 1]))
    return out


def _runs_before(names, nexts, maxtok=3):
    """{token: {runs of 1..maxtok consecutive leaf tokens that stand right before that token in a known leaf}}
    (completions of a leaf-only tail cut exactly at a '_': '_infested_colony_16m_01' -> bug_ from bug_infested_...)."""
    out = collections.defaultdict(set)
    nexts = set(nexts)
    if not nexts:
        return out
    for n in names:
        tk = n.rsplit('/', 1)[-1].split('_')
        for j in range(1, len(tk)):
            if tk[j] in nexts:
                for i in range(max(0, j - maxtok), j):
                    out[tk[j]].add('_'.join(tk[i:j]))
    return out


def _complete_tails(E, tails, names, dirs, words, slash_dirs, leaf_dirs, leaf_double=True):
    """Products for cut tails (the last ~31 characters of a source path):
      '<cut>/<rest>'  every known folder ending in <cut> + '/<rest>'; slash_dirs + a word ending in <cut> (or <cut>
                      itself, or the leaf when it ends in <cut>) + '/<rest>'
      '/<rest>'       (the cut fell on a '/') every known folder + '/<rest>' (no '//' paths)
      '<cut leaf>'    (no '/') leaf_dirs + <run><rest> [+ '/<run><rest>' again as folder], run = <cut> itself, a known
                      word ending in <cut>, or a run of 1-3 known leaf tokens ending in <cut>; a tail cut exactly at
                      a '_' ('_<next>_...'): runs of 1-3 known leaf tokens that stand before <next> in a known leaf
    Endings are matched on the whole folder / word, any length."""
    tails = sorted(tails)
    cuts_slash = {t.split('/', 1)[0] for t in tails if '/' in t}
    cuts_leaf = {t.split('_', 1)[0] for t in tails if '/' not in t}
    by_end = {c: sorted(d for d in dirs if d.endswith(c)) for c in cuts_slash if c}
    wend = {c: {w for w in words if w.endswith(c)} for c in cuts_slash | cuts_leaf if c}
    runs = _leaf_runs(names, cuts_leaf)
    before = _runs_before(names, {t[1:].split('_', 1)[0] for t in tails if '/' not in t and t.startswith('_')})
    alldirs = None
    for t in tails:
        if '/' in t:
            h0, r = t.split('/', 1)
            if not r:
                continue
            if not h0:
                alldirs = alldirs or sorted(d + '/' for d in dirs)
                E.product(alldirs, [r])
                continue
            leaf = r.rsplit('/', 1)[-1]
            E.product(by_end.get(h0, []), ['/' + r])
            ws = set(wend.get(h0, ())) | {h0}
            if leaf.endswith(h0):
                ws.add(leaf)
            E.product(slash_dirs, sorted(w + '/' + r for w in ws))
        else:
            h0 = t.split('_', 1)[0]
            rest = t[len(h0):]
            if h0:
                ws = set(wend.get(h0, ())) | runs.get(h0, set()) | {h0}
            else:
                ws = before.get(t[1:].split('_', 1)[0], set())
            lv = {w + rest for w in ws}
            if leaf_double:
                lv |= {'%s/%s' % (x, x) for x in lv}
            E.product(leaf_dirs, sorted(lv))


def rule_tails(strs, n64, W, E):
    """TAILS: ragdoll profiles store the last 31 characters of their source path at +0x50 ('...<tail>.RR'); cloth
    the same at +0x20 (and the Maya source path). Complete the cut first folder with every known folder that ends in
    it, or with every known folder + a word ending in it (+ the leaf itself as folder); a cut leaf with known words
    and leaf-token runs ending in its cut first token (_complete_tails). Physics tails are done by other.py.
    1 hit (content/fac_super_earth/cha_civilian/modular/dummy/cha_civilian_dummy)."""
    tails = set()
    for (t, h), l in strs.items():
        if h in n64 or t not in ('ragdoll_profile', 'cloth'):
            continue
        for o, s in l:
            q = _tail_of(t, o, s)
            if q:
                tails.add(q)
    if not tails:
        return
    names = [n for n in n64.values() if '/' in n]
    dirs = _dirs_of(names)
    words = {'modular', 'dummy', 'male', 'female'}
    for n in names:
        words.update(n.split('/'))
    fac = [d for d in dirs if d.startswith('content/fac_')]
    fac2 = sorted(d + x for d in fac for x in ('/', '/modular/'))
    _complete_tails(E, tails, names, dirs, words, fac2, sorted(d + '/' for d in fac))


ST_STRIP = re.compile(r'(_scatter|s|_atlas(_no_shadow)?(_\d+)?|_bark(_\d+)?|_billboard|_leaves?(_\d+)?|'
                      r'_tiling_bark(_\d+)?|_no_shadow|_set)$')
ST_VAR = ['', '_green', '_stump', '_leafy', '_destroyed', '_dead', '_dry', '_small', '_medium', '_large', '_tall',
          '_short', '_burnt', '_snow', '_lod', '_set', '_blue', '_red', '_cluster', '_big', '_dense', '_yellow',
          '_brown', '_alien']


def _st_stems(m):
    out = {m}
    x = m
    for _ in range(3):
        y = ST_STRIP.sub('', x)
        if y == x:
            break
        out.add(y)
        x = y
    if m.startswith('m_'):
        out |= {q[2:] for q in list(out)}
    base = set()
    for q in out:
        base |= {q, re.sub(r'_\d+$', '', q), re.sub(r'^scatter_', '', q)}
        if not q.startswith('scatter_'):
            base.add('scatter_' + q)
    return {b for b in base if len(b) >= 4}


ST_NUMS10 = [''] + ['_%02d' % i for i in range(1, 11)]
ST_BVAR = ['', '_green', '_stump', '_dead', '_small', '_large', '_tall', '_destroyed']


def st_strings(lst):
    """(material stems, texture file stems) a speedtree embeds ('<X>_Mat', '<X>_....tga'), lowercase."""
    mats, tgas = set(), set()
    for o, x in lst:
        x = x.strip()
        if x.endswith('_Mat'):
            mats.add(x[:-4].lower())
        elif x.lower().endswith('.tga'):
            tgas.add(x[:-4].lower())
    return mats, tgas


def st_borrow_leaves(mats, sib_leaves):
    """Leaves of a tree that borrows another set's materials: it keeps its own set's leading tokens. Material stem
    (_st_stems, _billboard dropped) minus its first 0-2 tokens, after the first 1-3 tokens of a named archive
    sibling's leaf (or nothing), x _01.._10 x 8 variants."""
    pre = set()
    for lf in sib_leaves:
        t = lf.split('_')
        for k in (1, 2, 3):
            if len(t) > k:
                pre.add('_'.join(t[:k]))
    stems = set()
    for m in mats:
        for b in _st_stems(m):
            t = re.sub(r'_billboard$', '', b).split('_')
            for k in (0, 1, 2):
                if len(t) > k:
                    stems.add('_'.join(t[k:]))
    leaves = set()
    for st in stems:
        st0 = re.sub(r'(_\d+)+$', '', st)
        for p in pre | {''}:
            base = (p + '_' + st0) if p else st0
            leaves.update(base + n + v for n in ST_NUMS10 for v in ST_BVAR)
    return leaves


def rule_speedtree(strs, n64, W, E, edits=True):
    """SPEEDTREE: a speedtree embeds its SpeedTree material names ('<X>_Mat') and texture files ('<X>_albedo_opacity.tga',
    _normal, _srasm). Folder = folder of the named texture of that file name minus /textures, + folders of the named
    speedtrees in the same archives (a tree that borrows another set's materials sits with its archive siblings, not
    with the texture owner; the union holds the right folder for 520 of 520 named trees, the texture owner alone for
    467); else every known speedtree folder. Leaf = material stem (strip _atlas[_NN], _bark, _scatter, plural s, m_;
    +/- scatter_) x variants (_green, _stump, _blue, ...) x _01.._15. Leave-one-out on 349 named speedtrees: 320 (91.7%).
    Borrowers: archive folders x st_borrow_leaves (stem with its first 0-2 tokens swapped for the first 1-3 tokens of
    the archive siblings' leaves): rebuilds 55 of the 69 named borrowers (the texture-owner folder: 14).
    With edits: one-token insertion / substitution / deletion in the stem from the 250 most common speedtree leaf
    words, x _01.._20 (~50M lines, ~2.5 min). Yield: 10 (variants) + 26 (edits) speedtrees on the first run."""
    leaf_dirs = collections.defaultdict(set)
    voc = collections.Counter()
    st_dirs = set()
    for n in n64.values():
        d, l = split(n)
        leaf_dirs[l].add(d)
        if '/speedtrees' in n and '/textures' not in n and '/materials' not in n:
            st_dirs.add(d)
            voc.update(w for w in l.split('_') if w.isalpha())
    sth = type_hash('speedtree')
    for fn in os.listdir(DUMP):  # folders of named speedtree resources outside .../speedtrees (assets/organic)
        h, _, t = fn.partition('.')
        if t == sth and h in n64:
            st_dirs.add(split(n64[h])[0])
    V = [w for w, c in voc.most_common(250)]
    nums15 = [''] + ['_%02d' % i for i in range(1, 16)]
    nums20 = [''] + ['_%02d' % i for i in range(1, 21)]
    for (t, h), lst in strs.items():
        if t != 'speedtree' or h in n64:
            continue
        mats, tgas = st_strings(lst)
        dirs = set()
        for tg in tgas:
            for d in leaf_dirs.get(tg, ()):
                dirs.add(d[:-9] if d.endswith('/textures') else d)
        sibs = arch_named('speedtree', h, n64)
        adirs = {split(n64[s])[0] for s in sibs}
        if sibs and mats:
            E.product(sorted(d + '/' for d in adirs), sorted(st_borrow_leaves(mats, [split(n64[s])[1] for s in sibs])))
        dirs |= adirs
        if not dirs:
            dirs = st_dirs
        sts = set()
        for m in mats:
            sts |= _st_stems(m)
        leaves = {b + v + n for b in sts for v in ST_VAR for n in nums15}
        leaves |= {b + n + v for b in sts for v in ST_VAR for n in nums15}
        if edits:
            for b in sts:
                tk = re.sub(r'(_\d+)+$', '', b).split('_')
                var = set()
                for i in range(len(tk) + 1):
                    for w in V:
                        var.add('_'.join(tk[:i] + [w] + tk[i:]))
                        if i < len(tk):
                            var.add('_'.join(tk[:i] + [w] + tk[i + 1:]))
                    if i < len(tk):
                        var.add('_'.join(tk[:i] + tk[i + 1:]))
                leaves |= {v + n for v in var for n in nums20}
        if leaves:
            E.product([d + '/' for d in sorted(dirs)], sorted(leaves))


def rule_terrain(strs, n64, W, E):
    """TERRAIN: terrain units and levels list their terrain layer names (grass_short, swamp_pond_bed, sand_foliage);
    the layer materials are <planet>/assets/terrain_materials/[m_]<layer>. Every identifier string of units/levels x
    every known terrain_materials folder. 2 hits (swamp_pond_bed, m_sand_foliage)."""
    words = set()
    for (t, h), l in strs.items():
        if t in ('unit', 'level'):
            for o, x in l:
                q = x.strip()
                if re.fullmatch(r'[a-z][a-z0-9_]{3,40}', q):
                    words.add(q)
    tdirs = set()
    for n in n64.values():
        d = split(n)[0]
        if '/terrain_materials' in d:
            tdirs |= {d, d.split('/terrain_materials')[0] + '/terrain_materials'}
    E.product([d + x for d in sorted(tdirs) for x in ('/', '/m_')], sorted(words))


UNIT_FORMS = ('%s', '%s_marker', 'marker_%s', 'marker_task_%s', '%s_spawner')
UNIT_STOP = {'task_done', 'collides_with_nothing'}


def unit_words(lst):
    """Identifier strings of a unit that may be its own leaf: [a-z][a-z0-9_]{5,60} with a '_' (+ the same with a
    leading task_ / spawntask_ removed)."""
    ws = {x.strip().lower() for o, x in lst}
    ws = {w for w in ws if re.fullmatch(r'[a-z][a-z0-9_]{5,60}', w) and '_' in w and w not in UNIT_STOP}
    ws |= {re.sub(r'^(spawn)?task_', '', w) for w in ws}
    return ws


def rule_unitself(strs, n64, W, E):
    """UNITSELF: marker / task units name themselves in their strings. <folder>/{s, s_marker, marker_s,
    marker_task_s, s_spawner}, s = identifier string of an unnamed unit (unit_words), folder = every folder of a known
    content/markers/ name + folders of the named units in the same archives. Found (70 units, 33,870
    candidates): content/markers/tutorial_markers/tutorial_stratagem_area_marker."""
    markers = {split(n)[0] for n in n64.values() if n.startswith('content/markers/')}
    for (t, h), l in strs.items():
        if t != 'unit' or h in n64:
            continue
        ws = unit_words(l)
        if not ws:
            continue
        dirs = markers | {split(n64[s])[0] for s in arch_named('unit', h, n64)}
        E.product(sorted(d + '/' for d in dirs), sorted({f % w for w in ws for f in UNIT_FORMS}))


# holdout (leave one out): prefab 13/16, unit 182/312, level 54/312; entity 0/43 (shading environments
# name no texture they embed), so entity is not used
XREF_TYPES = ('prefab', 'unit', 'level')
XREF_NUMS = ['', '_00', '_01', '_02', '_03']
XREF_ALLDIRS = 400  # a type with at most this many known folders gets all of them (prefab); else archive siblings
REF_RE = re.compile(r'content/[a-z0-9_/]+')


def xref_refs(lst):
    """Content paths a resource embeds (at least two folders deep)."""
    out = set()
    for o, s in lst:
        for p in REF_RE.findall(s.lower()):
            p = p.rstrip('/')
            if p.count('/') >= 2:
                out.add(p)
    return out


def xref_affix(own_leaf, ref_leaf):
    """The leaf change from a referenced leaf to the own leaf: own = <head><run><tail>, run = the longest common
    token run (>= 3 characters); number tokens at the edges of the tail are dropped (XREF_NUMS puts them back).
    (head, tail) or None."""
    L, R = own_leaf.split('_'), ref_leaf.split('_')
    best = None
    for i in range(len(L)):
        for j in range(len(R)):
            k = 0
            while i + k < len(L) and j + k < len(R) and L[i + k] == R[j + k]:
                k += 1
            if k and (best is None or k > best[0]):
                best = (k, i)
    if not best:
        return None
    k, i = best
    if len('_'.join(L[i:i + k])) < 3:
        return None
    head = '_'.join(L[:i])
    tail = re.sub(r'^(_\d+)+|(_\d+)+$', '', '_' + '_'.join(L[i + k:])) if i + k < len(L) else ''
    return (head + '_' if head else ''), tail


def xref_learn(strs, n64, tname):
    """{own hash: {(head, tail)}} over the named resources of type `tname` that embed content paths."""
    out = {}
    for (t, h), l in strs.items():
        own = n64.get(h)
        if t != tname or not own:
            continue
        refs = xref_refs(l)
        aff = {xref_affix(split(own)[1], split(r)[1]) for r in refs if r != own}
        aff.discard(None)
        if aff:
            out[h] = aff
    return out


def xref_affixes(learned, exclude=None, min_count=2):
    """Affixes seen on at least min_count named resources (exclude: one hash left out, for holdout tests), + ('', '')."""
    c = collections.Counter(a for h, s in learned.items() if h != exclude for a in s)
    return sorted({a for a, k in c.items() if k >= min_count} | {('', '')})


def xref_leaves(refs, affixes):
    """<head><core><num><tail>, core = every token run of a referenced leaf (prefix poi_/poi_text_/... included as a
    run boundary like any other token)."""
    cores = set()
    for r in refs:
        tk = split(r)[1].split('_')
        cores |= {'_'.join(tk[i:j]) for i in range(len(tk)) for j in range(i + 1, len(tk) + 1)}
    cores = {re.sub(r'(_\d+)+$', '', c) for c in cores} | cores
    cores = {c for c in cores if len(c) >= 3}
    return {hd + c + n + tl for hd, tl in affixes for c in cores for n in XREF_NUMS}


def xref_type_dirs(tname, n64):
    """Folders of the named resources of a type (from the snapshot's resource list)."""
    th = type_hash(tname)
    ra, _ = snapshot_archives()
    return {split(n64[h])[0] for (t, h) in ra if t == th and h in n64}


def rule_xref(strs, n64, W, E):
    """XREF: a resource that embeds another resource's path is often named after it (POI prefabs: poi_text_tablet_
    overseer_01 -> prefabs/poi/tablet_overseer_poi; objective marker units: <entity> -> obj_marker_<entity>). Learned
    per type (XREF_TYPES) from the named resources that embed paths: the change from referenced leaf to own leaf as
    (head, tail) around the longest common token run (xref_affix), kept when seen twice. For an unnamed resource:
    folders = folders of its referenced paths + folders of the named same-type resources in its archives (+ every
    folder of the type when the type has <= XREF_ALLDIRS of them: prefab) x head + token run of a referenced leaf +
    _NN + tail. Found on POI prefabs: tablet_overseer_poi, tablet_seaf_retreat_poi."""
    for tname in XREF_TYPES:
        learned = xref_learn(strs, n64, tname)
        if not learned:
            continue
        aff = xref_affixes(learned)
        tdirs = xref_type_dirs(tname, n64)
        tdirs = tdirs if len(tdirs) <= XREF_ALLDIRS else set()
        for (t, h), l in strs.items():
            if t != tname or h in n64:
                continue
            refs = xref_refs(l)
            if not refs:
                continue
            dirs = tdirs | {split(r)[0] for r in refs} | {split(n64[s])[0] for s in arch_named(tname, h, n64)}
            E.product(sorted(d + '/' for d in dirs), sorted(xref_leaves(refs, aff)))


# generic scene roots that are no unit leaf (one list for BONES and BIGBONES; checked after g_/grp_ is stripped)
BONES_SKIP = {'skeleton', 'root_node', 'root', 'group', 'game_mesh', 'muzzle', 'barrel', 'vfx_attach', 'attach_optic',
              'fwd_align', 'l_eye', 'muscle'}


def _bones_root(l):
    """(root, node names after the scene root marker), root with g_/grp_ stripped; (None, []) if there is none."""
    nodes = [s.strip() for o, s in sorted(l)]
    if 'FbxAxisSystem_ConvertNode' not in nodes:
        return None, []
    rest = [x.lower() for x in nodes[nodes.index('FbxAxisSystem_ConvertNode') + 1:]
            if re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{2,60}', x)]
    if not rest:
        return None, []
    return re.sub(r'^(g_|grp_)', '', rest[0]), rest


def rule_bones(strs, n64, W, E):
    """BONES: a bones resource (hash = its unit's hash) lists the scene's node names; the first one after
    'FbxAxisSystem_ConvertNode' is the scene root, usually the unit's leaf (25% of named bones exactly, 31% inside
    g_/grp_ node names). Armor bones' root is '<set>' or '<set>_kits' (13%). Root and stripped node names x every
    known folder (+ <dir>/<root>/<root>); armor: content/fac_helldivers/armor/<set>[/kits]/<node stem>.
    The root has g_/grp_ stripped and generic roots (BONES_SKIP, shared with BIGBONES) give no root candidates."""
    dirs = _dirs_of(n for n in n64.values() if n.startswith('content/'))
    dirs = [d + '/' for d in sorted(dirs) if d.count('/') >= 2]
    for (t, h), l in strs.items():
        if t != 'bones' or h in n64:
            continue
        root, rest = _bones_root(l)
        if not root:
            continue
        stems = set()
        for x in rest[:12]:
            y = re.sub(r'^(g_|grp_)', '', x)
            y = re.sub(r'(_lod\d+|_shadow)$', '', y)
            stems.add(y)
        if root in BONES_SKIP:
            roots = set()
        else:
            roots = {root, re.sub(r'_kits?$', '', root)}
        for r in sorted(roots):
            E.product(dirs, [r, r + '/' + r, r + '_01'])
        if root.startswith('warbond') or root.endswith('_kits') or root.endswith(('_light', '_medium', '_heavy')):
            s = re.sub(r'_kits?$', '', root)
            for st in sorted(stems):
                W('content/fac_helldivers/armor/%s/kits/%s\ncontent/fac_helldivers/armor/%s/%s\n' % (s, st, s, st))


def big():
    """BIGBONES: unnamed bones roots (exact leaf, folder unknown) x two folder levels, for namehash product mode.
    Parts in work/hd2/patterns/emb_big/: b_alldirs (every known content folder) x b_words (every folder
    word of a known name + runs of the leaf's tokens, + empty) x b_leaves (<leaf>, <leaf>/<leaf>, <leaf>_01): 0.3G;
    b_top x b_words x b_words x b_leaves: 6.3G. First run: 4 units (optics_small/optics_small_reddot_01,
    faf_missile_launcher_helghast/missile/faf_missile_helghast, cha_seaf/equipment/radio_backpack/seaf_radio_backpack,
    content/cutscenes/camera_unit/camera_unit)."""
    from common import WORK
    n64, _ = load_known()
    strs = load_strings({'bones'})
    d = os.path.join(WORK, 'patterns', 'emb_big')
    os.makedirs(d, exist_ok=True)
    leaves = set()
    for (t, h), l in strs.items():
        if h in n64:
            continue
        root, _ = _bones_root(l)
        if root and root not in BONES_SKIP:
            leaves.add(root)
    fw = collections.Counter()
    dirs = set()
    for n in n64.values():
        if n.startswith('content/'):
            p = n.split('/')
            dirs |= {'/'.join(p[:i]) for i in range(2, len(p))}
            fw.update(p[1:-1])
    words = set(fw)
    for lf in leaves:
        t = lf.split('_')
        words |= {'_'.join(t[i:j]) for i in range(len(t)) for j in range(i + 1, len(t) + 1)}
    wr = lambda f, xs: open(os.path.join(d, f), 'w').write('\n'.join(xs) + '\n')
    wr('b_alldirs.txt', sorted(x + '/' for x in dirs))
    wr('b_top.txt', sorted({'/'.join(x.split('/')[:2]) + '/' for x in dirs}))
    wr('b_words.txt', sorted(w + '/' for w in words) + ['<empty>'])
    wr('b_leaves.txt', sorted({x for lf in leaves for x in (lf, lf + '/' + lf, lf + '_01')}))
    nh = paths.NAMEHASH
    tg = paths.TARGETS
    p = lambda f: os.path.join(d, f)
    print('"%s" product "%s" "%s" 8 "%s" "%s" "%s"' % (nh, tg, p('out_bA.tsv'), p('b_alldirs.txt'), p('b_words.txt'),
                                                      p('b_leaves.txt')))
    print('"%s" product "%s" "%s" 8 "%s" "%s" "%s" "%s"' % (nh, tg, p('out_bB.tsv'), p('b_top.txt'), p('b_words.txt'),
                                                           p('b_words.txt'), p('b_leaves.txt')))


def rule_oldtails(strs, n64, W, E):
    """OLDTAILS: physics tails (+0x20) and ragdoll tails (+0x50) of unnamed hashes in old builds' string tables
    (context/embedded/old/*/strings.tsv, made by extract-old), for hashes whose current build has no such tail
    (physics removed or changed since 2024). Completion: every known folder ending in the cut first folder; every
    known folder + a word ending in it (+ the leaf itself as folder); for leaf-only tails <dir>/<w><rest> with w a
    known word or a run of 1-3 known leaf tokens ending in the cut first token, in fac_ / markers / illuminate
    folders (_complete_tails). Ragdoll tails are also taken by their ending ('<path>.RR' anywhere).
    Found from builds 1.000.305 / 1.000.104, with folder searches on top:
    fac_illuminate/equipment/weapons/{outcast_blade/outcast_blade, adept_wand/magus_adept_wand},
    fac_illuminate/equipment/illuminate_illusionist_{small,death}ball/<same>. Weapon spawner markers are a rule of
    their own: WSMARKER."""
    base = os.path.join(OUT, 'old')
    if not os.path.isdir(base):
        return
    cur_tail = set()
    for (t, h), l in strs.items():
        if t in ('ragdoll_profile', 'cloth'):
            cur_tail.add(h)
    pt = os.path.join(CONTEXT, 'physics_tails.tsv')
    if os.path.exists(pt):
        cur_tail |= {l.split('\t')[0] for l in open(pt)}
    tf = os.path.join(CONTEXT, '..', 'targets.tsv')
    targets = {l.split('\t')[2].strip() for l in open(tf) if l.count('\t') >= 2} if os.path.exists(tf) else None
    tails = set()
    for tag in os.listdir(base):
        p = os.path.join(base, tag, 'strings.tsv')
        if not os.path.exists(p):
            continue
        for line in open(p, encoding='ascii', errors='replace'):
            t, h, o, s = line.rstrip('\n').split('\t', 3)
            if t not in ('physics', 'ragdoll_profile') or h in n64 or h in cur_tail or \
                    (targets is not None and h not in targets):
                continue
            if t == 'physics' and o == '20':
                tails.add(s.split('.RR')[0].strip().lower())
            elif t == 'ragdoll_profile':
                q = _tail_of(t, int(o, 16), s)
                if q:
                    tails.add(q)
    if not tails:
        return
    names = [n for n in n64.values() if '/' in n]
    dirs = _dirs_of(names)
    words = set()
    for n in names:
        for x in n.split('/'):
            words.add(x)
            words.update(x.split('_'))
    some = [d for d in dirs if d.startswith(('content/fac_', 'content/markers', 'content/env_illuminate',
                                             'content/objectives'))]
    some = sorted(d + '/' for d in some)
    _complete_tails(E, tails, names, dirs, words, some, some)


def rule_wsmarker(strs, n64, W, E):
    """WSMARKER: weapon spawner markers, content/markers/weapon_spawner_markers/<category>/<leaf>_marker, leaf = every
    known fac_helldivers leaf and weapon spawner marker leaf (minus _marker). Found
    weapon_spawner_markers/primary_weapons/{laser,plasma}_rifle_marker, assault_shotgun_incendiary_marker."""
    names = [n for n in n64.values() if '/' in n]
    leaves = set()
    for n in names:
        if n.startswith(('content/fac_helldivers/', 'content/markers/weapon_spawner_markers/')):
            lf = n.rsplit('/', 1)[1]
            leaves |= {lf, lf.replace('_marker', '')}
    E.product(['content/markers/weapon_spawner_markers/' + s for s in (
        '', 'primary_weapons/', 'support_weapons/', 'sidearm_weapons/', 'throwables/', 'backpacks/', 'melee_weapons/',
        'stratagems/')], [lf + '_marker' for lf in sorted(leaves)])


RULES = (('objent', rule_objent), ('paths', rule_paths), ('tails', rule_tails), ('speedtree', rule_speedtree),
         ('terrain', rule_terrain), ('bones', rule_bones), ('oldtails', rule_oldtails), ('wsmarker', rule_wsmarker),
         ('unitself', rule_unitself), ('xref', rule_xref))
# PATHS is used up (its 110 unknown embedded paths are audio banks, xaml URIs or units the build does not have):
# not in the per-round stream; `embedded.py gen paths` still runs it (after a new extract, say)
NOT_PER_ROUND = {'paths'}


def gen(E=None, only=None):
    """Rules kept (each one's docstring has its pattern and yield): OBJENT, PATHS (named only), TAILS, SPEEDTREE,
    TERRAIN, BONES, OLDTAILS, WSMARKER, UNITSELF, XREF. Candidates go to E (default: text lines on stdout);
    `only` = rule names (default: argv after gen; none = every rule but NOT_PER_ROUND)."""
    own = E is None
    E = E or Emit()
    n64, _ = load_known()
    strs = load_strings({'unit', 'level', 'speedtree', 'ragdoll_profile', 'cloth', 'prefab', 'bones', 'entity',
                         '46bc82aae9ae0565', 'wwise_dep', 'lua', 'config', 'render_config'})
    W = Lines(E)
    only = set(sys.argv[2:]) if only is None else set(only)
    for name, fn in RULES:
        if (only and name not in only) or (not only and name in NOT_PER_ROUND):
            continue
        fn(strs, n64, W, E)
    W.flush()
    if own:
        E.close()


def gen_batch(path=None):
    """The same candidates as `gen`, written as products for `namehash batch` (common.Emit):
    embedded.py gen-batch <file> [rule..]"""
    E = Emit(path or sys.argv[2])
    gen(E, sys.argv[3:] if path is None else ())
    E.close()


if __name__ == '__main__':
    cmd = sys.argv[1] if len(sys.argv) > 1 else 'gen'
    {'extract': extract, 'strings': build_strings, 'analyze': analyze, 'gen': gen, 'gen-batch': gen_batch, 'big': big,
     'extract-old': extract_old}[cmd]()
