#!/usr/bin/env python3
"""Hash-sibling tools for MurmurHash64A names (CPU, exact, no chance hits once re-hashed).

MurmurHash64A XORs a name's final PARTIAL 8-byte block into the state before the finalizer. Two consequences:
  * tail recovery: for a beginning B of 8k bytes and a tail length r (1-7), the state H before the final block is
    fixed, and every name B+tail has preLast(hash) = H ^ tail. So the top (8-r) bytes of preLast(hash) must equal
    those of H: one dict lookup per (beginning, r) finds every unnamed hash that B can complete, across all targets.
  * siblings: same-length names identical except inside the final partial block have preLast values that differ
    only there, by the XOR of the differing characters (digits 0-9 differ by 0x01..0x09).

  python scripts/blocktool.py [--game <id>] sweep [--swaps K] [--out FILE]   every block-aligned beginning of every known
                                     name (+ digit swaps, + K sibling-word swaps per token; default 0 = none, 40 is a
                                     good value) -> readable tails, word-checked
  python scripts/blocktool.py [--game <id>] closure FILE [--out FILE]   variants (gender, numbers, sibling words) of
                                     the names in FILE
  python scripts/blocktool.py [--game <id>] fill HASH "A1|A2" "t1|t2"   solve the 8 characters between beginning A
                                     (length a multiple of 8) and ending t (1-7 characters) for one unnamed HASH
  python scripts/blocktool.py [--game <id>] table [--out DIR]   sibling groups and multi-byte families of unnamed hashes

Output of sweep, closure and fill: merge-hits lines (kind<TAB>hash<TAB>name), every name re-hashed with murmur64
-> `python loop/mine_strings.py merge-hits FILE`.
Re-run `sweep` and `closure` after every big merge: new names are new beginnings (e.g. a new `_female` name gives the
beginnings of its whole family).
"""
import argparse
import collections
import gzip
import itertools
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(HERE)
sys.path.insert(0, os.path.join(ROOT, 'loop'))
import paths  # noqa: E402
from hashlookup import murmur64  # noqa: E402
from rulelib import load_known  # noqa: E402

RESOURCES = os.environ.get('STINGRAY_RESOURCES', paths.RESOURCES)
WORDS = os.environ.get('STINGRAY_WORDS', os.path.join(paths.WORK, 'wordlists', 'D2.txt'))   # scripts/fetch_wordlists.py
M =0xC6A4A7935BD1E995
MI = pow(M, -1, 1 << 64)
MASK = (1 << 64) - 1
OK = set(b'abcdefghijklmnopqrstuvwxyz0123456789_/-.')
TYPES = ('texture unit material animation particles package level entity prefab physics speedtree bones state_machine '
         'shader_library').split()


def ux(x):
    return x ^ (x >> 47)


def prelast(t):
    return (ux((ux(t) * MI) & MASK) * MI) & MASK


def unmix(y):
    y = (y * MI) & MASK
    y ^= y >> 47
    return (y * MI) & MASK


class Ctx:
    def __init__(self):
        self.n64, _ = load_known()
        tn = {'%016x' % murmur64(t): t for t in TYPES}
        self.typ = {}
        for line in gzip.open(RESOURCES, 'rt'):
            p = line.split('\t')
            if p[0] != 'type' and p[1] not in self.n64:
                self.typ[int(p[1], 16)] = tn.get(p[0], 'type_' + p[0][:8])
        self.P = {h: prelast(h) for h in self.typ}
        self.idx = {r: collections.defaultdict(list) for r in range(1, 8)}
        for h, v in self.P.items():
            for r in range(1, 8):
                self.idx[r][v >> (8 * r)].append(h)
        self.words = None
        print('unnamed resources %d, known names %d' % (len(self.typ), len(self.n64)), file=sys.stderr)

    def W(self):
        if self.words is None:
            self.words = {w.strip().lower() for w in open(WORDS, encoding='utf-8', errors='ignore') if w.strip()}
            self.short = set()
            for n in self.n64.values():
                for t in re.split(r'[^a-z]+', n.lower()):
                    if t:
                        self.words.add(t)
                        if len(t) <= 2:
                            self.short.add(t)
        return self.words

    @staticmethod
    def state(prefix_bytes, total_len):
        h = (total_len * M) & MASK
        for i in range(0, len(prefix_bytes), 8):
            k = (int.from_bytes(prefix_bytes[i:i + 8], 'little') * M) & MASK
            k ^= k >> 47
            h = ((h ^ ((k * M) & MASK)) * M) & MASK
        return h

    def probe(self, prefix):
        b = prefix.encode()
        out = []
        for r in range(1, 8):
            H = self.state(b, len(b) + r)
            for h in self.idx[r].get(H >> (8 * r), ()):
                t = (self.P[h] ^ H).to_bytes(8, 'little')[:r]
                if all(c in OK for c in t):
                    out.append((prefix + t.decode('latin1'), h))
        return out

    def plausible(self, name):
        """the basename pieces that reach into the recovered tail must be words or digit runs"""
        plen = len(name) - (len(name) % 8 or 8)
        W = self.W()
        bs = name.rfind('/') + 1
        if bs > plen:
            return False
        pos = bs
        for piece in name[bs:].split('_'):
            end = pos + len(piece)
            if end > plen:
                if piece == '':
                    return False
                m = re.fullmatch(r'([a-z]*)([0-9]*)', piece)
                if not m:
                    return False                      # letters/digits mixed (lam3hm6cwm) or other characters
                w = m.group(1)
                if w and not ((len(w) >= 3 and w in W) or (len(w) <= 2 and w in self.short)):
                    return False
            pos = end + 1
        return True

    def run(self, prefixes):
        found = {}
        for p in prefixes:
            for n, h in self.probe(p):
                if h not in found and self.plausible(n) and murmur64(n) == h:
                    found[h] = n
        return found


def aligned(s):
    return [s[:k] for k in range(8, len(s) + 1, 8)]


def sibling_words(names):
    tmpl = collections.defaultdict(set)
    for n in names:
        parts = re.split(r'([/_:])', n)
        for i in range(0, len(parts), 2):
            if parts[i] and not parts[i].isdigit():
                tmpl[tuple(parts[:i]) + ('*',) + tuple(parts[i + 1:])].add(parts[i])
    sib = collections.defaultdict(collections.Counter)
    for v in tmpl.values():
        if 2 <= len(v) <= 30:
            for a in v:
                for b in v:
                    if a != b:
                        sib[a][b] += 1
    return sib


def variants(n, sib, k):
    parts = re.split(r'([/_:])', n)
    out = {n}
    for i in range(0, len(parts), 2):
        t = parts[i]
        alts = [str(x).zfill(len(t)) for x in range(0, 30)] if t.isdigit() else [b for b, _ in sib[t].most_common(k)]
        for b in alts:
            out.add(''.join(parts[:i]) + b + ''.join(parts[i + 1:]))
    for s in ('_female', '_male', '_01', '_02', '_lod1', '_fallback'):
        out.add(n + s)
    return out


def write(found, ctx, path):
    with open(path, 'w', encoding='utf-8', newline='\n') as o:
        for h, n in sorted(found.items(), key=lambda kv: kv[1]):
            o.write('%s\t%016x\t%s\n' % (ctx.typ.get(h, 'resource'), h, n))
    print('%d names -> %s' % (len(found), path), file=sys.stderr)


def cmd_sweep(a):
    ctx = Ctx()
    names = [n for n in set(ctx.n64.values()) if '/' in n or ':' in n]
    sib = sibling_words(names) if a.swaps else {}
    pre = set()
    for n in names:
        for v in (variants(n, sib, a.swaps) if a.swaps else [n]):
            pre.update(aligned(v))
    print('beginnings %d' % len(pre), file=sys.stderr)
    write(ctx.run(pre), ctx, a.out)


def cmd_closure(a):
    ctx = Ctx()
    seeds = [l.rstrip('\n').split('\t')[2] for l in open(a.file, encoding='utf-8') if l.count('\t') >= 2]
    names = [n for n in set(ctx.n64.values()) if '/' in n or ':' in n]
    sib = sibling_words(names)
    pre = set()
    for n in seeds:
        for v in variants(n, sib, 40):
            pre.update(aligned(v))
    write(ctx.run(pre), ctx, a.out)


def fill(ctx, hx, begins, tails):
    """-> [(type, hash, name)] for every beginning A and ending t whose 8 solved middle characters are printable and
    whose full name A + middle + t re-hashes to hx. Raises ValueError on bad input."""
    try:
        h = int(hx.lower().removeprefix('0x'), 16)
    except ValueError:
        raise ValueError('not a hex hash: %r' % hx)
    if h not in ctx.P:
        named = ctx.n64.get('%016x' % h)
        if named:
            raise ValueError('%016x is already named: %s' % (h, named))
        raise ValueError('%016x is not an unnamed resource of %s' % (h, os.path.relpath(RESOURCES, ROOT)))
    for A in begins:
        if len(A.encode()) % 8:
            raise ValueError('beginning %r is %d bytes: it must be a multiple of 8 (the solved 8 characters fill one '
                             'whole block)' % (A, len(A.encode())))
    for t in tails:
        if not 0 < len(t.encode()) < 8:
            raise ValueError('ending %r is %d bytes: it must be 1-7 (the partial final block)' % (t, len(t.encode())))
    p = ctx.P[h]
    okb = set(b'abcdefghijklmnopqrstuvwxyz0123456789_/')
    out = []
    for A in begins:
        ab = A.encode()
        for t in tails:
            tb = t.encode()
            L = len(ab) + 8 + len(tb)
            B = unmix(ctx.state(ab, L) ^ (((p ^ int.from_bytes(tb, 'little')) * MI) & MASK)).to_bytes(8, 'little')
            if all(c in okb for c in B):
                name = A + B.decode() + t
                if murmur64(name) == h:
                    out.append((ctx.typ[h], '%016x' % h, name))
    return out


def cmd_fill(a):
    ctx = Ctx()
    try:
        rows = fill(ctx, a.hash, a.begins.split('|'), a.tails.split('|'))
    except ValueError as e:
        sys.exit('blocktool fill: %s' % e)
    for r in rows:
        print('\t'.join(r))
    print('%d names' % len(rows), file=sys.stderr)


def cmd_table(a):
    ctx = Ctx()
    os.makedirs(a.out, exist_ok=True)
    rows = ['family\tmask_bytes\ttype\thash\tvaried_bytes']
    md = ['# Unnamed hash-sibling families', '',
          'Members share name length and everything but the listed final-block byte positions (`varied`), whose values',
          'differ like the real characters. One byte varying = numbered/lettered series; several = a grid of variants.', '']
    seen = set()
    fam = 0
    for nb in (1, 2, 3):
        for pos in itertools.combinations(range(8), nb):
            keep = MASK
            for i in pos:
                keep &= ~(0xff << (8 * i))
            g = collections.defaultdict(list)
            for h, v in ctx.P.items():
                g[v & keep].append(h)
            for m in g.values():
                key = frozenset(m)
                if len(m) < 2 or key in seen or any(key <= s for s in seen if len(s) >= len(key) and nb > 1):
                    continue
                seen.add(key)
                t = collections.Counter(ctx.typ[h] for h in m).most_common(1)[0][0]
                md.append('## F%04d %s x%d varied bytes %s' % (fam, t, len(m), list(pos)))
                for h in sorted(m, key=lambda h: [(ctx.P[h] >> (8 * i)) & 0xff for i in pos]):
                    vals = '.'.join('%02x' % ((ctx.P[h] >> (8 * i)) & 0xff) for i in pos)
                    md.append('- `%016x` %s' % (h, vals))
                    rows.append('F%04d\t%d\t%s\t%016x\t%s' % (fam, nb, t, h, vals))
                md.append('')
                fam += 1
    open(os.path.join(a.out, 'families.md'), 'w', encoding='utf-8', newline='\n').write('\n'.join(md) + '\n')
    open(os.path.join(a.out, 'families.tsv'), 'w', encoding='utf-8', newline='\n').write('\n'.join(rows) + '\n')
    print('%d families -> %s' % (fam, a.out), file=sys.stderr)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sp = ap.add_subparsers(dest='cmd', required=True)
    s = sp.add_parser('sweep')
    s.add_argument('--swaps', type=int, default=0, metavar='K',
                   help='also try each token swapped for its K most common siblings (default 0: none; 40 is a good value)')
    s.add_argument('--out', default='sib_sweep.tsv')
    s = sp.add_parser('closure')
    s.add_argument('file')
    s.add_argument('--out', default='sib_closure.tsv')
    s = sp.add_parser('fill')
    s.add_argument('hash', help='an unnamed resource hash (16 hex digits)')
    s.add_argument('begins', help='beginnings separated by |, each a multiple of 8 bytes long')
    s.add_argument('tails', help='endings separated by |, each 1-7 bytes long')
    s = sp.add_parser('table')
    s.add_argument('--out', default='siblings')
    a = ap.parse_args()
    {'sweep': cmd_sweep, 'closure': cmd_closure, 'fill': cmd_fill, 'table': cmd_table}[a.cmd](a)


if __name__ == '__main__':
    main()
