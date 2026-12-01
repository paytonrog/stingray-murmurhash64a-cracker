#!/usr/bin/env python3
"""Reading queue for gpusolve review files: find the real names among millions of chance matches by READING them.

gpusolve writes every exact hash match it cannot vouch for to <out>.solve.tsv ("review files"). Almost all of those
lines are chance: a guessed beginning plus a few solved bytes that happen to be printable. A real name reads as
something a developer typed. No word list can make that call (the real ones are the names with a new word), so
cheap LLM readers read every line, a stronger model judges what they flag, and a person checks the
survivors. docs/READING.md has the reader briefs, the measured recall and the cost.

  python scripts/review_queue.py [--game <id>] build   [CHUNK=500] [PLANTS=1]
  python scripts/review_queue.py [--game <id>] collect [reread]
  python scripts/review_queue.py [--game <id>] reread  [CHUNK=500]
  python scripts/review_queue.py [--game <id>] lots    [SIZE=350]
  python scripts/review_queue.py [--game <id>] accept  KEEPFILE

build    every *.solve.tsv under work/<game>/, plus the gpuloop sibling step's work/<game>/gpuloop/sibling_queue.tsv,
         -> work/<game>/review/queue/chunk_NNNN.txt (+ .key.tsv).
         Lines whose target is named or is not a file of the build are dropped. A line is shown as the part of the
         name after its known folders (folders that already hold a named file are known, so nothing unknown can
         sit in them); identical lines are shown once. Each chunk gets PLANTS known real names at fixed positions.
         Chunks that already have a flag file keep their lines out of a rebuilt queue only if you move them to
         review/done/ first; otherwise build starts a fresh queue (it refuses to overwrite flags).
collect  reads review/flags/flag_NNNN.txt (written by the readers: line number, TAB, the line, TAB, a reason),
         checks each chunk's plants and writes review/candidates.tsv (chunk, line, type, hash, full name, area,
         reason). `collect reread` does the same for the re-read queue.
reread   the lines of every chunk whose reader missed a plant, in a new pseudo-random order (different neighbours
         than the first time) -> review/reread_queue/, flags expected in review/reread_flags/.
lots     every candidate (both passes), minus names found meanwhile -> review/pass2/lot_NN.txt and lot_NN_r.txt
         (the same rows in reverse order, for a second independent reader), with lots.key.tsv.
accept   KEEPFILE has the names the judge and the person kept: one full name per line (blank lines and # comments
         ignored). Each name is re-hashed (murmur64) and must be the hash of a candidate row (review/candidates*.tsv
         or the sibling queue), which gives its type; other names are refused (listed; exit status 1). Accepted
         names are appended to review/accepted.tsv as kind<TAB>hash<TAB>name (merge-hits format; names already in
         it are not repeated), and their hashes get status `accepted` in work/<game>/gpuloop/sibling_queue.tsv if
         it exists (the sibling step's queue: SIB_QUEUE if set; written under its lock, see loop/sibling_step.py).
         Then: python loop/mine_strings.py --game <id> merge-hits work/<game>/review/accepted.tsv
"""
import collections
import gzip
import hashlib
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'loop'))
import paths  # noqa: E402
from hashlookup import murmur64  # noqa: E402
from rulelib import load_known  # noqa: E402
import sibling_step  # noqa: E402

R = os.path.join(paths.WORK, 'review')


def known():
    n64, _ = load_known()
    return n64


def shown(name, known_dirs):
    s = name.split('/')
    i = 0
    while i < len(s) - 1 and '/'.join(s[:i + 1]) in known_dirs:
        i += 1
    return '/'.join(s[i:])


def plant_pool(names, taken):
    return sorted({n.rsplit('/', 1)[-1] for n in names
                   if 12 <= len(n.rsplit('/', 1)[-1]) <= 40 and '_' in n.rsplit('/', 1)[-1]} - set(taken))


def write_chunks(out, lines, rows, pool, chunk, plants, tag):
    os.makedirs(out, exist_ok=True)
    n = (len(lines) + chunk - 1) // chunk
    for c in range(n):
        part = [(x, 'cand') for x in lines[c * chunk:(c + 1) * chunk]]
        for k in range(plants):
            d = int(hashlib.sha1(('%s:%d:%d' % (tag, c, k)).encode()).hexdigest(), 16)
            part.insert((d >> 40) % (len(part) + 1), (pool[d % len(pool)], 'plant'))
        with open(os.path.join(out, 'chunk_%04d.txt' % c), 'w', encoding='utf-8', newline='\n') as f:
            f.write('\n'.join(x for x, _ in part) + '\n')
        with open(os.path.join(out, 'chunk_%04d.key.tsv' % c), 'w', encoding='utf-8', newline='\n') as f:
            for i, (x, kind) in enumerate(part, 1):
                if kind == 'plant':
                    f.write('%d\t%s\tplant\t\t\t\t\n' % (i, x))
                else:
                    for t, h, nm, a in rows[x]:
                        f.write('%d\t%s\tcand\t%s\t%s\t%s\t%s\n' % (i, x, t, h, nm, a))
    return n


def build(chunk=500, plants=1):
    flags = os.path.join(R, 'flags')
    if os.path.isdir(flags) and os.listdir(flags):
        sys.exit('review/flags/ is not empty: collect it, then move review/queue and review/flags aside '
                 '(e.g. to review/done/) before building a new queue')
    n64 = known()
    names = [v for v in n64.values()]
    known_dirs = set()
    for n in names:
        s = n.split('/')
        for i in range(1, len(s)):
            known_dirs.add('/'.join(s[:i]))
    if not os.path.isfile(paths.RESOURCES):
        sys.exit('review_queue.py: %s is missing (run the extract step first: python %s)'
                 % (paths.RESOURCES, paths.INFO.get('extract', 'games/<id>/extract.py')))
    res = set()
    with gzip.open(paths.RESOURCES, 'rt', encoding='utf-8') as f:
        for l in f:
            p = l.split('\t', 2)
            if p[0] != 'type':
                res.add(p[1])
    files = []
    for dp, dn, fn in os.walk(paths.WORK):
        if os.path.normcase(dp).startswith(os.path.normcase(R)):
            dn[:] = []
            continue
        files += [os.path.join(dp, f) for f in fn if f.endswith('.solve.tsv')]
    rows, seen, raw = {}, set(), 0
    for rf in sorted(files):
        area = os.path.relpath(os.path.dirname(rf), paths.WORK).replace('\\', '/')
        for l in open(rf, encoding='utf-8', errors='replace'):
            p = l.rstrip('\n').split('\t')
            if len(p) < 3 or p[1] not in res or p[1] in n64 or (p[1], p[2]) in seen:
                continue
            seen.add((p[1], p[2]))
            raw += 1
            rows.setdefault(shown(p[2], known_dirs), []).append((p[0], p[1], p[2], area))
    # the gpuloop sibling step's matches (hash, type, name, ...), the same kind of chance-heavy lines
    sib = sib_queue()
    for l in open(sib, encoding='utf-8', errors='replace') if os.path.isfile(sib) else []:
        p = l.rstrip('\n').split('\t')
        if l.startswith('#') or len(p) < 3 or p[0] not in res or p[0] in n64 or (p[0], p[2]) in seen:
            continue
        seen.add((p[0], p[2]))
        raw += 1
        rows.setdefault(shown(p[2], known_dirs), []).append((p[1], p[0], p[2], 'gpuloop/sibling'))
    lines = sorted(rows)
    if not lines:
        sys.exit('no review lines for unnamed files under %s' % paths.WORK)
    n = write_chunks(os.path.join(R, 'queue'), lines, rows, plant_pool(names, rows), chunk, plants, 'q')
    print('review files %d%s | candidate lines %d | reading lines %d | targets %d | chunks %d of %d (+%d plants each)' % (
        len(files), ' + sibling queue' if os.path.isfile(sib) else '', raw, len(lines), len({h for v in rows.values() for _, h, _, _ in v}), n, chunk, plants))


def read_flags(qdir, fdir):
    """-> (candidate rows, chunks that missed a plant, plants found, plants total, unmatched flags)"""
    out, missed, hit, tot, unmatched = [], [], 0, 0, 0
    if not os.path.isdir(qdir):
        sys.exit('review_queue.py: no queue in %s: run `review_queue.py build` first' % qdir)
    for f in sorted(os.listdir(fdir)) if os.path.isdir(fdir) else []:
        m = re.match(r'flag_(\d{4})\.txt$', f)
        if not m:
            continue
        c = m.group(1)
        bynum, bytext, plants = collections.defaultdict(list), collections.defaultdict(list), set()
        kf = os.path.join(qdir, 'chunk_%s.key.tsv' % c)
        if not os.path.isfile(kf):
            sys.exit('review_queue.py: %s has no key file %s (flags from another queue? rebuild with `build`)'
                     % (f, kf))
        for l in open(kf, encoding='utf-8'):
            p = l.rstrip('\n').split('\t')
            bynum[int(p[0])].append(p)
            bytext[p[1]].append(p)
            if p[2] == 'plant':
                plants.add(p[1])
        got = set()
        for l in open(os.path.join(fdir, f), encoding='utf-8', errors='replace'):
            if not l.strip():
                continue
            p = l.rstrip('\n').split('\t')
            mm = re.match(r'\s*(\d+)[\s:.\-)]*(.*)', p[0])
            num = int(mm.group(1)) if mm else -1
            text = p[1].strip() if len(p) > 1 else (mm.group(2).split()[0] if mm and mm.group(2).split() else '')
            rows = bytext.get(text) or bynum.get(num)
            if not rows:
                unmatched += 1
                continue
            for r in rows:
                if r[2] == 'plant':
                    got.add(r[1])
                else:
                    out.append((c, r[0], r[3], r[4], r[5], r[6], p[2] if len(p) > 2 else ''))
        tot += len(plants)
        hit += len(plants & got)
        if plants - got:
            missed.append(c)
    return sorted(set(out)), missed, hit, tot, unmatched


def collect(which='queue'):
    q, fl, name = ((os.path.join(R, 'queue'), os.path.join(R, 'flags'), 'candidates.tsv') if which == 'queue' else
                   (os.path.join(R, 'reread_queue'), os.path.join(R, 'reread_flags'), 'candidates_reread.tsv'))
    out, missed, hit, tot, unmatched = read_flags(q, fl)
    if not os.path.isdir(fl):
        print('note: no flags yet in %s (the readers write flag_NNNN.txt there)' % fl)
    with open(os.path.join(R, name), 'w', encoding='utf-8', newline='\n') as f:
        f.write(''.join('\t'.join(r) + '\n' for r in out))
    nchunks = len([x for x in os.listdir(q) if x.endswith('.txt')]) if os.path.isdir(q) else 0
    done = len([x for x in os.listdir(fl) if x.startswith('flag_')]) if os.path.isdir(fl) else 0
    print('chunks read %d of %d | plants found %d of %d (%.1f%%) | chunks that missed a plant %d | flags not matched %d' % (
        done, nchunks, hit, tot, 100.0 * hit / max(1, tot), len(missed), unmatched))
    print('candidates %d -> %s' % (len(out), os.path.relpath(os.path.join(R, name), paths.ROOT)))
    return missed


def reread(chunk=500):
    q = os.path.join(R, 'queue')
    _, missed, _, _, _ = read_flags(q, os.path.join(R, 'flags'))
    rows = {}
    for c in missed:
        for l in open(os.path.join(q, 'chunk_%s.key.tsv' % c), encoding='utf-8'):
            p = l.rstrip('\n').split('\t')
            if p[2] == 'cand':
                rows.setdefault(p[1], []).append((p[3], p[4], p[5], p[6]))
    if not rows:
        print('no chunk missed a plant: nothing to read again')
        return
    lines = sorted(rows, key=lambda x: hashlib.sha1(x.encode()).hexdigest())
    n = write_chunks(os.path.join(R, 'reread_queue'), lines, rows, plant_pool(known().values(), rows), chunk, 1, 'reread')
    print('chunks that missed a plant %d | lines to read again %d | reread chunks %d' % (len(missed), len(lines), n))


def lots(size=350):
    n64 = known()
    rows = {}
    for name in ('candidates.tsv', 'candidates_reread.tsv'):
        p = os.path.join(R, name)
        for l in open(p, encoding='utf-8') if os.path.isfile(p) else []:
            q = l.rstrip('\n').split('\t')
            if len(q) >= 6 and q[3] not in n64:
                rows.setdefault((q[3], q[4]), (q[2], q[3], q[4], q[5], q[6] if len(q) > 6 else ''))
    items = sorted(rows.values(), key=lambda r: r[2])
    out = os.path.join(R, 'pass2')
    os.makedirs(out, exist_ok=True)
    key = []
    n = (len(items) + size - 1) // size
    for i in range(n):
        part = items[i * size:(i + 1) * size]
        ls = ['%d\t%s' % (j, r[2]) for j, r in enumerate(part, 1)]
        open(os.path.join(out, 'lot_%02d.txt' % i), 'w', encoding='utf-8', newline='\n').write('\n'.join(ls) + '\n')
        open(os.path.join(out, 'lot_%02d_r.txt' % i), 'w', encoding='utf-8', newline='\n').write('\n'.join(reversed(ls)) + '\n')
        key += ['%02d\t%d\t%s\t%s\t%s\t%s\t%s' % ((i, j) + r) for j, r in enumerate(part, 1)]
    open(os.path.join(out, 'lots.key.tsv'), 'w', encoding='utf-8', newline='\n').write('\n'.join(key) + '\n')
    print('candidates %d -> %d lots of %d in %s' % (len(items), n, size, os.path.relpath(out, paths.ROOT)))


def sib_queue():
    """The gpuloop sibling step's review queue (its config: SIB_QUEUE, default work/<game>/gpuloop/sibling_queue.tsv)."""
    return sibling_step.Cfg().queue


ACCEPTED = os.path.join(R, 'accepted.tsv')


def candidate_types():
    """{hash hex: type} of every candidate row: review/candidates*.tsv and the gpuloop sibling queue."""
    types = {}
    for f in sorted(os.listdir(R)) if os.path.isdir(R) else []:
        if re.fullmatch(r'candidates.*\.tsv', f):
            for l in open(os.path.join(R, f), encoding='utf-8', errors='replace'):
                q = l.rstrip('\n').split('\t')
                if len(q) >= 5 and not l.startswith('#'):
                    types.setdefault(q[3].lower(), q[2])
    sq = sib_queue()
    for l in open(sq, encoding='utf-8', errors='replace') if os.path.isfile(sq) else []:
        q = l.rstrip('\n').split('\t')
        if len(q) >= 3 and not l.startswith('#'):
            types.setdefault(q[0].lower(), q[1])
    return types


def accept(keepfile):
    """Names a reader kept (one full name per line) -> review/accepted.tsv (merge-hits format), status `accepted` in
    the sibling queue. -> (accepted rows, refused names)."""
    names = []
    if not os.path.isfile(keepfile):
        sys.exit('review_queue.py accept: keep file not found: %s' % keepfile)
    for l in open(keepfile, encoding='utf-8', errors='replace'):
        s = l.strip()
        if s and not s.startswith('#'):
            names.append(s)
    types = candidate_types()
    have = set()
    for l in open(ACCEPTED, encoding='utf-8') if os.path.isfile(ACCEPTED) else []:
        q = l.rstrip('\n').split('\t')
        if len(q) >= 3:
            have.add((q[1], q[2]))
    rows, refused = [], []
    for n in dict.fromkeys(names):
        h = '%016x' % murmur64(n)
        if h not in types:
            refused.append(n)
        elif (h, n) not in have:
            rows.append((types[h], h, n))
            have.add((h, n))
    if rows:
        os.makedirs(R, exist_ok=True)
        with open(ACCEPTED, 'a', encoding='utf-8', newline='\n') as f:
            f.write(''.join('%s\t%s\t%s\n' % r for r in rows))
    marked = sibling_step.queue_set_status(sib_queue(), {h for _, h, _ in rows}, 'accepted') if rows else 0
    for n in refused:
        print('  refused (hash %016x is not a candidate): %s' % (murmur64(n), n))
    rel = os.path.relpath(ACCEPTED, paths.ROOT).replace('\\', '/')
    print('accepted %d new | refused %d | sibling queue rows marked %d -> %s' % (len(rows), len(refused), marked, rel))
    if rows:
        print('next: python loop/mine_strings.py --game %s merge-hits %s' % (paths.GAME, rel))
    return rows, refused


def main():
    a = sys.argv[1:]
    cmd = a[0] if a else ''
    if cmd == 'accept' and len(a) == 2:
        _, refused = accept(a[1])
        sys.exit(1 if refused else 0)
    elif cmd == 'build':
        build(int(a[1]) if len(a) > 1 else 500, int(a[2]) if len(a) > 2 else 1)
    elif cmd in ('collect', 'reread', 'lots') and not os.path.isdir(R):
        sys.exit('review_queue.py %s: no review folder %s: run `review_queue.py build` first' % (cmd, R))
    elif cmd == 'collect':
        collect('reread' if len(a) > 1 and a[1] == 'reread' else 'queue')
    elif cmd == 'reread':
        reread(int(a[1]) if len(a) > 1 else 500)
    elif cmd == 'lots':
        lots(int(a[1]) if len(a) > 1 else 350)
    else:
        sys.exit(__doc__)


if __name__ == '__main__':
    main()
