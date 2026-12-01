#!/usr/bin/env python3
"""Darktide: build work/darktide/ from a hash dump of the game's bundles.

  python games/darktide/extract.py [--hash-dump FILE] [steps...]      # default: every step

Darktide's bundles are Oodle-compressed, so this repo does not read them itself. limn
(https://github.com/manshanko/limn, built from source; it loads the game's own Oodle library) lists every file:

  limn -i "<Darktide>\\bundle" --dump-hashes        # run it in a folder without a dictionary.txt; writes hashes.bin

hashes.bin holds one record per file: u64 type hash, u64 name hash, little endian. Point this script at it with
--hash-dump, or put the path in config.local.json:  {"darktide": {"hash_dump": "<folder>/hashes.bin"}}

Steps:
  resources  hashes.bin -> work/darktide/snapshot/resources.tsv.gz  (the engine's resource list format; limn's dump
             has no sizes and no bundle membership, so those columns are '-'. Without bundle membership the
             sibling-solve step, which groups files by shared archive, has nothing to group: see areas/README.md)
  targets    the unnamed hashes -> work/darktide/targets.tsv, plus the known folders and words (loop/mine_strings.py)
  coverage   named / total per type, printed and written to work/darktide/coverage.tsv

Run `python scripts/fetch_public_names.py --game darktide` first: it downloads the community's dictionaries.
"""
import collections
import gzip
import os
import struct
import subprocess
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(HERE)), 'loop'))
os.environ.setdefault('STINGRAY_GAME', os.path.basename(HERE))   # the game is this file's games/<id>/ folder
import paths  # noqa: E402
from rulelib import load_known, murmur64  # noqa: E402

STEPS = ('resources', 'targets', 'coverage')


def hash_dump(arg):
    p = arg or paths.LOCAL.get('hash_dump')
    if not p or not os.path.isfile(p):
        sys.exit('no hash dump: pass --hash-dump FILE or set {"darktide": {"hash_dump": ...}} in config.local.json\n'
                 '(make it with: limn -i "<Darktide>\\bundle" --dump-hashes)')
    return p


def resources(dump):
    data = open(dump, 'rb').read()
    pairs = sorted(set(struct.iter_unpack('<QQ', data[:len(data) // 16 * 16])))
    os.makedirs(paths.SNAPSHOT, exist_ok=True)
    with gzip.open(paths.RESOURCES, 'wt', encoding='utf-8', newline='\n') as f:
        f.write('type\tname\tsha1_main\tsha1_stream\tsha1_gpu\tsize_main\tsize_stream\tsize_gpu\tarchives\n')
        for t, n in pairs:
            f.write('%016x\t%016x\t-\t-\t-\t0\t0\t0\t-\n' % (t, n))
    print('resources: %d files (%d records in the dump) -> %s' % (
        len(pairs), len(data) // 16, os.path.relpath(paths.RESOURCES, paths.ROOT)))
    return True


def targets():
    if not os.path.exists(paths.PUBLIC_NAMES):
        print('targets: no public names yet; run  python scripts/fetch_public_names.py --game darktide', file=sys.stderr)
    r = subprocess.run([sys.executable, os.path.join(paths.LOOP, 'mine_strings.py'), 'targets'], cwd=paths.ROOT)
    return r.returncode == 0


def coverage():
    n64, _ = load_known()
    tname = {'%016x' % murmur64(v): v for v in n64.values() if '/' not in v and len(v) < 40}
    files = collections.defaultdict(set)
    with gzip.open(paths.RESOURCES, 'rt', encoding='utf-8') as f:
        next(f)
        for line in f:
            t, n = line.split('\t', 2)[:2]
            files[t].add(n)
    rows = sorted(((len(ns), tname.get(t, '0x' + t), sum(n in n64 for n in ns)) for t, ns in files.items()), reverse=True)
    tot = sum(r[0] for r in rows)
    named = sum(r[2] for r in rows)
    with open(os.path.join(paths.WORK, 'coverage.tsv'), 'w', encoding='utf-8', newline='\n') as f:
        f.write('type\tfiles\tnamed\tunnamed\n')
        for n, t, k in rows:
            f.write('%s\t%d\t%d\t%d\n' % (t, n, k, n - k))
    print('%-28s %9s %9s %9s %6s' % ('type', 'files', 'named', 'unnamed', '%'))
    for n, t, k in rows[:16]:
        print('%-28s %9d %9d %9d %5.1f%%' % (t, n, k, n - k, 100.0 * k / n))
    print('%-28s %9d %9d %9d %5.1f%%' % ('ALL (%d types)' % len(rows), tot, named, tot - named, 100.0 * named / tot))
    return True


def main():
    args = sys.argv[1:]
    dump = None
    if '--hash-dump' in args:
        i = args.index('--hash-dump')
        dump = args[i + 1]
        del args[i:i + 2]
    steps = args or STEPS
    for s in steps:
        if s not in STEPS:
            sys.exit(__doc__)
    ok = True
    for s in steps:
        ok = (resources(hash_dump(dump)) if s == 'resources' else targets() if s == 'targets' else coverage()) and ok
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
