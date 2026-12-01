#!/usr/bin/env python3
"""Re-hash every name in games/<id>/names/ and fail if any line doesn't match its hash.

  python scripts/verify.py [--game <id>] [names dir]

Checks the master index (index.tsv: kind<TAB>hash<TAB>name<TAB>source; murmur64 and thin32 rows re-hashed) and the
lists exported from it (murmur64.tsv, thin32.tsv, wwise.tsv), and that each exported list holds exactly the index's
names of its kind (a stale export means scripts/export_names.py has to run; the merges in loop/mine_strings.py run it
themselves). Run it before every commit or pull request.

Exit: 0 all good, 1 a bad or stale line, 2 usage error or no names to check (missing or empty folder).
"""
import argparse
import os
import re
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'loop'))
import paths  # noqa: E402
from hashlookup import murmur64, thin32, fnv1_32  # noqa: E402

LISTS = ((murmur64, 'murmur64.tsv', 16), (thin32, 'thin32.tsv', 8), (fnv1_32, 'wwise.tsv', 0))


def check(path, fn, width):
    """-> (names, bad lines, {hash: name} of the good lines) of an exported list (hash<TAB>name ...)."""
    bad = n = 0
    good = {}
    if not os.path.exists(path):
        return 0, 0, None
    for i, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
        if line.startswith('#') or not line.strip():
            continue
        p = line.rstrip('\n').split('\t')
        n += 1
        try:
            if width == 0:
                h = int(p[0], 16) if p[0].lower().startswith('0x') else int(p[0], 10)
            elif re.fullmatch('[0-9a-f]{%d}' % width, p[0]):
                h = int(p[0], 16)
            else:
                raise ValueError(p[0])
            ok = len(p) >= 2 and fn(p[1]) == h
        except ValueError:
            ok = False
        if ok:
            good[h] = p[1]
        else:
            bad += 1
            print('%s:%d: hash mismatch or malformed line: %s' % (os.path.basename(path), i, line.rstrip()))
    return n, bad, good


def check_index(path):
    """-> (names, bad lines, {kind: {hash: name}}) of index.tsv."""
    n = bad = 0
    kinds = {'murmur64': {}, 'thin32': {}}
    for i, line in enumerate(open(path, encoding='utf-8', errors='replace'), 1):
        if line.startswith('#') or not line.strip():
            continue
        p = line.rstrip('\n').split('\t')
        n += 1
        width = {'murmur64': 16, 'thin32': 8}.get(p[0])
        ok, why = False, 'hash mismatch'
        if len(p) < 3:
            why = 'fewer than 3 fields'
        elif width is None:
            why = 'unknown kind %r' % p[0]
        elif not re.fullmatch('[0-9a-f]{%d}' % width, p[1]):
            why = 'hash is not %d lowercase hex digits' % width
        elif int(p[1], 16) in kinds[p[0]]:
            why = 'hash already on an earlier line'
        else:
            h = int(p[1], 16)
            ok = (murmur64(p[2]) if p[0] == 'murmur64' else thin32(p[2])) == h
            if ok:
                kinds[p[0]][h] = p[2]
        if not ok:
            bad += 1
            print('index.tsv:%d: %s: %s' % (i, why, line.rstrip()))
    return n, bad, kinds


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('names_dir', nargs='?', default=paths.NAMES, help='default: games/<game>/names')
    a = ap.parse_args()
    d = a.names_dir
    if not os.path.isdir(d):
        print('verify: no names folder %s' % d, file=sys.stderr)
        sys.exit(2)
    total_bad = total = 0
    exported = {}
    for fn, f, w in LISTS:
        n, bad, good = check(os.path.join(d, f), fn, w)
        if good is None:
            continue
        exported[f] = good
        total_bad += bad
        total += n
        print('%-13s %7d names, %d bad' % (f, n, bad))
    ip = os.path.join(d, 'index.tsv')
    if os.path.exists(ip):
        n, bad, kinds = check_index(ip)
        total_bad += bad
        total += n
        print('%-13s %7d names, %d bad' % ('index.tsv', n, bad))
        # the exported lists against the index
        for f, kind in (('murmur64.tsv', 'murmur64'), ('thin32.tsv', 'thin32')):
            if f not in exported:
                continue
            want, have = set(kinds[kind].items()), set(exported[f].items())
            if want != have:
                total_bad += 1
                print('%s: stale: %d entries not in the index (e.g. %s), %d index entries missing (e.g. %s); run '
                      'python scripts/export_names.py --game %s'
                      % (f, len(have - want), sorted(have - want)[:2], len(want - have), sorted(want - have)[:2],
                         paths.GAME))
        if 'wwise.tsv' in exported:
            thin = set(kinds['thin32'].values())
            stray = sorted(n for n in exported['wwise.tsv'].values() if n not in thin)
            if stray:
                total_bad += 1
                print('wwise.tsv: stale: %d names are not thin32 names of the index (e.g. %s); run '
                      'python scripts/export_names.py --game %s' % (len(stray), stray[:3], paths.GAME))
    if not total:
        print('verify: no names to check in %s (no index.tsv or exported lists, or all empty)' % d, file=sys.stderr)
        sys.exit(2)
    sys.exit(1 if total_bad else 0)


if __name__ == '__main__':
    main()
