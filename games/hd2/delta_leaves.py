#!/usr/bin/env python3
"""Name entity-delta resources from their generated package names.

Rule (verified on 100+ weapon deltas): every entity delta with texture dependencies gets a package
`packages/generated/deltas/<leaf>`, where <leaf> is the delta's own leaf. Example:
  content/fac_helldivers/equipment/attachment/paint/paint_scheme_desert -> packages/generated/deltas/paint_scheme_desert
So an unnamed delta (a resource_id in generated_entity_deltas) whose package is named has a known leaf and only its
folder is missing. Deltas without packages (e.g. ammo) often share a leaf vocabulary with their named siblings.

This script:
  1. reads the unnamed delta ids from the decoded generated_entity_deltas table,
  2. collects leaves from named `packages/generated/deltas/*` packages and from the leaves of named deltas,
  3. tries <known folder><leaf> and <known folder><folder token>/<leaf> (the second via namehash.exe product if
     present, else skipped), and writes verified hits (kind, hash, name) to an output file.
Merge the output with --merge, or with `python loop/mine_strings.py merge-hits <file>`.

Usage: python games/hd2/delta_leaves.py [--out hits.tsv] [--deep] [--merge]
  --deep   also try one folder token between the known folder and the leaf (~5G candidates, ~30 s with namehash)
"""
import argparse
import glob
import gzip
import json
import os
import subprocess
import sys
import tempfile

import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
from rulelib import WORK, load_known, murmur64  # noqa: E402
ROOT = paths.ROOT

DECODED = os.path.join(paths.SNAPSHOT, 'datalib-decoded')
NAMEHASH = paths.NAMEHASH


def unnamed_deltas(n64):
    f = sorted(glob.glob(os.path.join(DECODED, 'generated_entity_deltas.*.json.gz')))[-1]
    d = json.load(gzip.open(f, 'rt'))[0]['value']
    out = set()
    for e in d['hashmap']:
        r = e['resource_id']
        if isinstance(r, str) and r.startswith('0x') and r[2:] not in n64:
            out.add(r[2:])
    return out, d


def leaves(n64, d):
    lv = set()
    for n in n64.values():
        if n.startswith('packages/generated/deltas/'):
            lv.add(n.rsplit('/', 1)[1])
    for e in d['hashmap']:
        r = e['resource_id']
        n = r if isinstance(r, str) and r.startswith('content/') else n64.get(r[2:]) if isinstance(r, str) else None
        if n:
            lv.add(n.rsplit('/', 1)[1])
    return sorted(lv)


def folders(n64):
    dirs, toks = set(), set()
    for n in n64.values():
        if not n.startswith('content/'):
            continue
        p = n.split('/')
        for i in range(1, len(p)):
            dirs.add('/'.join(p[:i]) + '/')
            toks.add(p[i - 1])
    return sorted(dirs), sorted(t for t in toks if t and len(t) < 40)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument('--out', default=os.path.join(WORK, 'delta_leaves_hits.tsv'))
    ap.add_argument('--deep', action='store_true')
    ap.add_argument('--merge', action='store_true')
    a = ap.parse_args()
    n64, _ = load_known()
    targets, d = unnamed_deltas(n64)
    lv = leaves(n64, d)
    dirs, toks = folders(n64)
    print(f'{len(targets)} unnamed deltas, {len(lv)} leaves, {len(dirs)} folders')
    hits = {}
    for fo in dirs:
        for leaf in lv:
            h = '%016x' % murmur64(fo + leaf)
            if h in targets:
                hits[h] = fo + leaf
    if a.deep and os.path.exists(NAMEHASH):
        with tempfile.TemporaryDirectory() as tmp:
            def w(name, lines):
                path = os.path.join(tmp, name)
                open(path, 'w', newline='\n').write('\n'.join(lines) + '\n')
                return path
            t = w('t.tsv', ['delta\t64\t' + h for h in sorted(targets)])
            o = os.path.join(tmp, 'o.tsv')
            subprocess.run([NAMEHASH, 'product', t, o, '8', w('d.txt', dirs), w('k.txt', [x + '/' for x in toks]),
                            w('l.txt', lv)], check=True)
            if os.path.exists(o):
                for line in open(o):
                    p = line.rstrip('\n').split('\t')
                    if len(p) >= 3:
                        hits[p[1]] = p[2]
    with open(a.out, 'w', encoding='utf-8', newline='\n') as f:
        for h, n in sorted(hits.items(), key=lambda kv: kv[1]):
            f.write(f'delta\t{h}\t{n}\n')
    print(f'{len(hits)} hits -> {a.out}')
    if a.merge and hits:
        import mine_strings
        mine_strings.merge_hits([a.out], 'entity delta: known folder x generated/deltas package leaf')


if __name__ == '__main__':
    main()
