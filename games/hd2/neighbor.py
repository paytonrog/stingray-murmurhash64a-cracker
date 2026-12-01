#!/usr/bin/env python3
"""Adjacent-field edits over the Helldivers 2 data-library tables (CPU, minutes):

  python games/hd2/neighbor.py          # -> work/hd2/neighbor_hits.tsv
  python loop/mine_strings.py --game hd2 merge-thin --tried 400 --source "adjacent-field edit" work/hd2/neighbor_hits.tsv

Reads the data-library tables of work/hd2/datalib (unpacked by games/hd2/extract.py). Always runs for hd2.

Table records store related hashes side by side (laser_rifle_beam_loop_play | _stop, debris_01 | debris_02,
whole | destroyed). For every 32-bit value next to a known thin32 name that is itself unknown, try ~a few hundred
edits of the known name (play/stop, start/end, numbers +-3, left/right, small/large, _end/_loop/_done/_name ...).
With that few candidates per value, a match is near-certain (chance ~1e-7), so merge-thin puts hits in the index.
Run it again after merging: new names unlock their own neighbours, so repeat until a pass finds nothing.
Not worth trying (no hits): game.dll 32-bit neighbours, and 64-bit file-name neighbours of unnamed resources.
"""
import argparse
import collections
import glob
import os
import re
import struct
import sys

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.path.join(ROOT, 'loop'))
if '--game' not in sys.argv and not any(a.startswith('--game=') for a in sys.argv):
    os.environ['STINGRAY_GAME'] = 'hd2'     # an hd2 tool, whatever game is configured
import paths  # noqa: E402
if paths.GAME != 'hd2':
    sys.exit('neighbor.py works on the Helldivers 2 data-library tables only (--game hd2)')
from hashlookup import murmur64  # noqa: E402
from rulelib import load_known  # noqa: E402

SW = [('play', 'stop'), ('start', 'stop'), ('start', 'end'), ('begin', 'end'), ('open', 'close'), ('enter', 'exit'), ('on', 'off'),
      ('in', 'out'), ('left', 'right'), ('l', 'r'), ('lft', 'rgt'), ('small', 'large'), ('small', 'medium'), ('medium', 'large'),
      ('show', 'hide'), ('enable', 'disable'), ('up', 'down'), ('front', 'back'), ('fwd', 'bwd'), ('min', 'max'), ('loop', 'end'),
      ('idle', 'active'), ('light', 'heavy'), ('whole', 'destroyed'), ('intact', 'destroyed'), ('male', 'female'), ('a', 'b'),
      ('pre', 'post'), ('charge', 'fire'), ('deploy', 'undeploy'), ('arm', 'disarm'), ('inner', 'outer'), ('first', 'last')]
SUF = ['_stop', '_end', '_play', '_start', '_loop', '_loop_stop', '_loop_play', '_off', '_on', '_close', '_exit', '_out', '_done',
       '_enter_done', '_fallback', '_lod', '_01', '_02', '_name', '_desc', '_set', '_hmap', '_mat0', '_v2', '_alt']


def edits(n):
    out = set()
    toks = n.split('_')
    for i, t in enumerate(toks):
        for a, b in SW:
            for x, y in ((a, b), (b, a)):
                if t == x:
                    out.add('_'.join(toks[:i] + [y] + toks[i + 1:]))
        m = re.fullmatch(r'(\D*)(\d+)', t)
        if m:
            w, v = len(m.group(2)), int(m.group(2))
            for d in (-3, -2, -1, 1, 2, 3):
                if v + d >= 0:
                    out.add('_'.join(toks[:i] + [m.group(1) + str(v + d).zfill(w)] + toks[i + 1:]))
    for s in SUF:
        out.add(n + s)
        if n.endswith(s):
            out.add(n[:-len(s)])
            for s2 in SUF:
                out.add(n[:-len(s)] + s2)
    out.discard(n)
    return out


def main():
    argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter).parse_args()
    n64, n32 = load_known()
    T = {}
    for h, n in n32.items():
        T[int(h, 16) if isinstance(h, str) else h] = n
    for n in list(n64.values()):
        T.setdefault(murmur64(n) >> 32, n)
        T.setdefault(murmur64(n.rsplit('/', 1)[-1]) >> 32, n.rsplit('/', 1)[-1])
    found = {}
    tables = sorted(glob.glob(os.path.join(paths.DATALIB, '*.dl_bin')))
    if not tables:
        sys.exit('no data-library tables in %s: run python games/hd2/extract.py first'
                 % os.path.relpath(paths.DATALIB, paths.ROOT))
    for f in tables:
        data = open(f, 'rb').read()
        vals = struct.unpack_from('<%dI' % (len(data) // 4), data)
        pairs = collections.defaultdict(set)
        for i in range(len(vals) - 1):
            a, b = vals[i], vals[i + 1]
            for x, y in ((a, b), (b, a)):
                if x in T and y not in T and y > 0xffff and y != 0xffffffff:
                    pairs[y].add(T[x])
        hits = 0
        for u, ns in pairs.items():
            for n in ns:
                if '/' in n:
                    continue
                for c in edits(n):
                    if murmur64(c) >> 32 == u:
                        found['%08x' % u] = c
                        hits += 1
                        break
        if hits:
            print('%-50s unknown neighbours %6d  hits %d' % (os.path.basename(f), len(pairs), hits))
    out = os.path.join(paths.WORK, 'neighbor_hits.tsv')
    with open(out, 'w', encoding='utf-8', newline='\n') as o:
        for h, c in sorted(found.items(), key=lambda kv: kv[1]):
            o.write('thin32\t%s\t%s\n' % (h, c))
    print('total', len(found), '->', out)


if __name__ == '__main__':
    main()
