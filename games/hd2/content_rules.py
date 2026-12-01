#!/usr/bin/env python3
"""Content-read name rules: exact names that come from reading the unnamed resources' own bytes, not from search.

    python games/hd2/content_rules.py objmarker   # objective marker units
    python games/hd2/content_rules.py poi         # point-of-interest prefabs
    python games/hd2/content_rules.py phys        # physics files: the path tail stored in the file
    python games/hd2/content_rules.py all
Options: --hide FILE  treat the names in FILE (one per line, or hits/index lines with the name in column 3) as unnamed
                      (known-answer tests); --threads N (namehash, default 16).

Each prints verified `murmur64<TAB>hash<TAB>name` lines on stdout (nothing is merged; pipe into a file and run
`python loop/mine_strings.py merge-hits`). The rules, run against the current unnamed set:

  objmarker  An unnamed unit whose file holds the string `objective` and the path of an entity unit is that entity's
             objective marker: `<entity dir>/obj_marker_<entity leaf>`.
  poi        An unnamed prefab places a unit (its 64-bit name hash is in the file at an 8-aligned offset >= 0x10):
             `<prefab area>/prefabs/poi/<placed unit leaf>_poi`, also `/`, `/narrative/` and the suffixes '', `_prefab`,
             `_narrative`, in every known prefab folder and beside the placed unit.
  phys       A physics file stores the last 23 characters of its own path at offset 0x20 (a unit, its physics and its
             bones share one name). The tail is completed against known folders: a tail with a '/' -> <known dir ending
             with the part before it>/<rest>; a tail without one is the end of the leaf -> <dir of a known unit>/<leaf>,
             with the leaf completed from a known name ending with the tail or a known word ending with its first
             fragment. Exact: every candidate is hashed against the unnamed physics hashes.

The resources are read with bin/reslist.exe + bin/resdump.exe from the install (its data folder; the environment
variable HD2_DATA overrides it); dumps are cached in
work/hd2/context/content_rules/<type>/, so after the first run only new unnamed resources are read. Candidates
that are products (poi, phys) are hashed by namehash batch. A run takes a few seconds.

loop/gpuloop.py runs these every round through the rule module games/hd2/rules/content.py (a gen stream of the verified names).
"""
import argparse
import os
import re
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(HERE, 'rules'))
from common import WORK, Emit, load_known, reslist, resdump, type_hash  # noqa: E402
from hashlookup import murmur64  # noqa: E402
import paths  # noqa: E402

CACHE = os.path.join(WORK, 'context', 'content_rules')
NAMEHASH = paths.NAMEHASH


class Known:
    """Known names ({hex: name}) minus the hidden ones, and per type the unnamed resources of the install."""

    def __init__(self, hide=None):
        self.n64, _ = load_known()
        self.hidden = set()
        if hide:
            for line in open(hide, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                name = p[2] if len(p) >= 3 else p[0]
                if name:
                    h = '%016x' % murmur64(name)
                    self.hidden.add(h)
                    self.n64.pop(h, None)
        self._res = {}

    def resources(self, typ):
        if typ not in self._res:
            self._res[typ] = [h for h, _ in reslist([type_hash(typ)])]
        return self._res[typ]

    def unnamed(self, typ):
        return [h for h in self.resources(typ) if h not in self.n64]

    def dirs(self, only=None):
        """Every ancestor folder of the known lowercase content paths (only: restrict to these hashes' names)."""
        out = set()
        src = self.n64.values() if only is None else (self.n64[h] for h in only if h in self.n64)
        for n in src:
            if n.startswith('content/') and n == n.lower():
                p = n.split('/')
                for i in range(2, len(p)):
                    out.add('/'.join(p[:i]))
        return out


def dumped(typ, hashes):
    """{hash: bytes} of the resources' main data, dumped once into the cache."""
    d = os.path.join(CACHE, typ)
    os.makedirs(d, exist_ok=True)
    th = type_hash(typ)
    need = [(h, th) for h in hashes if not os.path.exists(os.path.join(d, '%s.%s' % (h, th)))]
    if need:
        resdump(need, d)
    out = {}
    for h in hashes:
        p = os.path.join(d, '%s.%s' % (h, th))
        if os.path.exists(p):
            with open(p, 'rb') as f:
                out[h] = f.read()
    return out


def solve(products, targets, threads, tag):
    """Hash products ([part lists]) against the target hashes with namehash batch -> {hash: name} (verified)."""
    if not products or not targets:
        return {}
    os.makedirs(CACHE, exist_ok=True)
    bf, tf, hf = (os.path.join(CACHE, '%s_%d.%s' % (tag, os.getpid(), x)) for x in ('batch', 'targets', 'hits'))
    e = Emit(bf)
    for parts in products:
        e.product(*parts)
    e.close()
    with open(tf, 'w', newline='\n') as f:
        for h in targets:
            f.write('%s\t64\t%s\n' % (tag, h))
    try:
        subprocess.run([NAMEHASH, 'batch', tf, hf, str(threads), bf], capture_output=True, check=True)
        out = {}
        if os.path.exists(hf):
            for line in open(hf, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and '%016x' % murmur64(p[2]) == p[1].lower() and p[1].lower() in targets:
                    out[p[1].lower()] = p[2]
        return out
    finally:
        for p in (bf, tf, hf):
            try:
                os.remove(p)
            except OSError:
                pass


# ------------------------------------------------------------------------------------------------ objective markers
def objmarker(k, threads=16):
    units = k.unnamed('unit')
    data = dumped('unit', units)
    out = {}
    for h, b in data.items():
        s = [x.decode() for x in re.findall(rb'[A-Za-z0-9_/.\-]{5,}', b)]
        if 'objective' not in s:
            continue
        for ep in s:
            if ep.startswith('content/') and '/' in ep[8:]:
                dr, leaf = ep.rsplit('/', 1)
                c = dr + '/obj_marker_' + leaf
                if '%016x' % murmur64(c) == h:
                    out[h] = c
    return out


# ------------------------------------------------------------------------------------------------ poi prefabs
POI_SUBS = ['/poi/', '/', '/narrative/']
POI_SUF = ['_poi', '', '_prefab', '_narrative']


def poi(k, threads=16):
    pre = k.unnamed('prefab')
    data = dumped('prefab', pre)
    known_int = {int(h, 16): n for h, n in k.n64.items() if '/' in n}
    pdirs = {n.rsplit('/', 1)[0] for n in known_int.values() if '/prefab' in n}
    pdirs = sorted(pdirs | {x.rsplit('/poi', 1)[0] for x in pdirs})
    products = []
    for h, b in data.items():
        refs = set()
        for o in range(0x10, len(b) - 7, 8):
            v = struct.unpack_from('<Q', b, o)[0]
            if v in known_int:
                refs.add(known_int[v])
        for r in sorted(refs):
            rd, leaf = r.rsplit('/', 1)
            products.append([pdirs + [rd, rd + '/prefabs', rd + '/prefab'], POI_SUBS, [leaf + s for s in POI_SUF]])
    return solve(products, set(pre), threads, 'poi')


# ------------------------------------------------------------------------------------------------ physics tails
def phys_tail(b):
    return b[0x20:0x38].split(b'\0')[0].decode('latin1')


def phys(k, threads=16):
    tg = k.unnamed('physics')
    data = dumped('physics', tg)
    tails = {h: phys_tail(b) for h, b in data.items()}
    tails = {h: t for h, t in tails.items() if t and re.fullmatch(r'[a-z0-9_/.\-]+', t)}
    alld = k.dirs()
    unitd = sorted(k.dirs([h for h in k.resources('unit') if h in k.n64]) | {d for d in alld if d.count('/') <= 2})
    bysuf = {}
    for d in alld:
        x = d + '/'
        for j in range(1, min(len(x), 24) + 1):
            bysuf.setdefault(x[-j:], []).append(d)
    names = [n for n in k.n64.values() if n == n.lower() and n.startswith('content/')]
    vocab, prev = set(), {}
    for n in names:
        for x in n.split('/'):
            t = x.split('_')
            vocab |= {y for y in t if y.isalpha() and 2 <= len(y) <= 20}
            for a, z in zip(t, t[1:]):
                prev.setdefault(z, set()).add(a)
    products, out = [], {}
    for h, t in tails.items():
        if len(t) < 23:  # the whole path fits
            if '%016x' % murmur64(t) == h:
                out[h] = t
            continue
        if '/' in t:
            frag, leaf = t.rsplit('/', 1)
            ds = bysuf.get(frag + '/', []) if frag else sorted(alld)
            if ds:
                products.append([sorted(ds), ['/' + leaf]])
            continue
        leaves = {t}
        for n in names:
            if n.endswith(t):
                leaves.add(n.rsplit('/', 1)[1])
        first = re.match(r'[a-z0-9]*', t).group(0)
        if len(first) >= 2:
            leaves |= {w[:-len(first)] + t for w in vocab if w.endswith(first) and len(w) > len(first)}
        for x in list(leaves):  # one more word in front: a word seen before the leaf's first word in known names
            f0 = x.split('_')[0]
            leaves |= {a + '_' + x for a in prev.get(f0, ()) if a}
        products.append([unitd, sorted('/' + x for x in leaves if x.endswith(t))])
    out.update(solve(products, set(tg), threads, 'phys'))
    return out


RULES = {'objmarker': objmarker, 'poi': poi, 'phys': phys}


def run(which, hide=None, threads=16):
    k = Known(hide)
    out = {}
    for r in (RULES if which == 'all' else [which]):
        out.update(RULES[r](k, threads))
    return out


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('rule', choices=sorted(RULES) + ['all'])
    ap.add_argument('--hide', help='names to treat as unnamed (known-answer test)')
    ap.add_argument('--threads', type=int, default=16)
    a = ap.parse_args()
    for h, n in sorted(run(a.rule, a.hide, a.threads).items()):
        print('murmur64\t%s\t%s' % (h, n))


if __name__ == '__main__':
    main()
