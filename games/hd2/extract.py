#!/usr/bin/env python3
"""Fill work/hd2/ from your Helldivers 2 install, so the rules and the loop have everything they read.

  python games/hd2/extract.py              # all steps (~20+ minutes, most of it the strings step; close the game)
  python games/hd2/extract.py --only datalib,targets

Steps (each one is skipped with a note if its input is missing):
  snapshot   resource and archive lists + content copies of the readable resource types, read from your install's
             archives (games/hd2/build_snapshot.py; read-only)
                                                                                   -> work/hd2/snapshot/
  wwise      the Wwise ids paired with their Stingray thin32, from the snapshot's hash_lookup resource
             (games/hd2/areas/wwise.md)                                            -> work/hd2/wwise_ids.tsv
  datalib    the data-library tables in games/hd2/data/datalib/<build>/*.gz, unpacked
                                                        -> work/hd2/datalib/
  decode     the data-library tables decoded to named JSON (games/hd2/datalib_decode.py)
                                                                                   -> work/hd2/snapshot/datalib-decoded/
  records    the record cache (entities and settings tables as flat records; games/hd2/datalib_records.py)
                                                                                   -> work/hd2/datalib-records/cache/
  strings    strings mined from the game files (and a game.dll image, only if config.local.json names one)
                                                                                   -> work/hd2/strings.txt
  targets    the unnamed hashes of this build + the known-name inputs (folders, prefixes, archive groups ...)
                                                                                   -> work/hd2/targets.tsv, dirs.txt ...
  resources  every resource of the build, split by whether its name is known
                                                                                   -> work/hd2/patterns/resources_{named,unnamed}.tsv
  rules      every rule module's own `extract` (context tables the rules read; the game.dll one only when
             config.local.json names a game.dll image)                      -> work/hd2/context/

Before this: `python scripts/fetch_public_names.py` (the public name lists) and `./build.sh` (the tools).
The install folder comes from config.local.json ("install"); default: the usual Steam folder.
"""
import argparse
import glob
import gzip
import os
import shutil
import subprocess
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), 'loop'))
import paths  # noqa: E402

STEPS = ['snapshot', 'wwise', 'datalib', 'decode', 'records', 'strings', 'targets', 'resources', 'rules']


def run(args, what):
    t0 = time.time()
    r = subprocess.run([sys.executable] + args, cwd=paths.ROOT)
    print('  %s: %s (%ds)' % (what, 'ok' if r.returncode == 0 else 'FAILED (exit %d)' % r.returncode, time.time() - t0))
    return r.returncode == 0


def step_snapshot():
    if not paths.need(os.path.join(paths.INSTALL, paths.INFO['data_subdir'], 'bundles.nxa'),
                      'snapshot (set "install" in config.local.json)'):
        return False
    return run([os.path.join(HERE, 'build_snapshot.py'), '--out', paths.SNAPSHOT], 'snapshot')


# The game's hash lookup (resource type hash_lookup, name hash below) pairs every Wwise name's id (FNV-1 32 of the
# lowercase name) with the Stingray thin32 of the same name. Layout of its main part: u32 n (65536), then table 0 =
# n x u64 (wwise id << 32 | thin32, 0 = empty slot), then a second table of the same shape (not used here).
HASH_LOOKUP_TYPE = 'e3f2851035957af5'     # murmur64('hash_lookup')
HASH_LOOKUP_WWISE = 'b9ee36888ef19818'
WWISE_IDS = paths.WWISE_IDS


def wwise_pairs(blob):
    """{wwise id: thin32} from the hash_lookup blob's table 0."""
    import struct
    n, = struct.unpack_from('<I', blob, 0)
    if n == 0 or 4 + 8 * n > len(blob):
        raise ValueError('hash_lookup: table size %d does not fit %d bytes' % (n, len(blob)))
    return {v >> 32: v & 0xffffffff for v in struct.unpack_from('<%dQ' % n, blob, 4) if v}


def write_wwise_ids(pairs, out):
    """The targets format of tools/fnvmitm and scripts/export_names.py --wwise-ids: `<decimal id><TAB><thin32 hex>`."""
    with open(out, 'w', encoding='utf-8', newline='\n') as f:
        f.write('# wwise id (FNV-1 32, decimal)\tthin32 of the same name (hex); from hash_lookup %s table 0\n'
                % HASH_LOOKUP_WWISE)
        f.write(''.join('%d\t%08x\n' % kv for kv in sorted(pairs.items())))


def step_wwise():
    src = os.path.join(paths.SNAPSHOT, 'resources.tsv.gz')
    if not paths.need(src, 'wwise (run the snapshot step first)'):
        return False
    sha = None
    with gzip.open(src, 'rt', encoding='utf-8') as f:
        for line in f:
            p = line.split('\t')
            if p[0] == HASH_LOOKUP_TYPE and p[1] == HASH_LOOKUP_WWISE:
                sha = p[2]
                break
    if not sha or sha == '-':
        print('  wwise: hash_lookup %s is not in this build\'s resources' % HASH_LOOKUP_WWISE, file=sys.stderr)
        return False
    blob = os.path.join(paths.SNAPSHOT, 'content', sha[:2], sha + '.gz')
    if not paths.need(blob, 'wwise (snapshot content of hash_lookup %s; re-run the snapshot step)' % HASH_LOOKUP_WWISE):
        return False
    with gzip.open(blob, 'rb') as f:
        pairs = wwise_pairs(f.read())
    write_wwise_ids(pairs, WWISE_IDS)
    print('  wwise: %d ids -> %s' % (len(pairs), os.path.relpath(WWISE_IDS, paths.ROOT)))
    return True


def step_datalib():
    src = paths.DATA_DATALIB
    if not paths.need(src, 'datalib'):
        return False
    os.makedirs(paths.DATALIB, exist_ok=True)
    n = 0
    for f in sorted(glob.glob(os.path.join(src, '*.gz'))):
        with gzip.open(f, 'rb') as i, open(os.path.join(paths.DATALIB, os.path.basename(f)[:-3]), 'wb') as o:
            shutil.copyfileobj(i, o)
        n += 1
    print('  datalib: %d tables -> %s' % (n, os.path.relpath(paths.DATALIB, paths.ROOT)))
    # 2024 typelibs still have their member names; the decoder borrows them for today's stripped typelib
    m = 0
    for f in sorted(glob.glob(os.path.join(paths.GAME_DIR, 'data', 'typelibs-2024', '*', 'dl_library.dl_typelib.gz'))):
        d = os.path.join(paths.OLD_DATALIBS, 'old-datalib', os.path.basename(os.path.dirname(f)))
        os.makedirs(d, exist_ok=True)
        with gzip.open(f, 'rb') as i, open(os.path.join(d, 'dl_library.dl_typelib'), 'wb') as o:
            shutil.copyfileobj(i, o)
        m += 1
    print('  datalib: %d named 2024 typelibs -> %s' % (m, os.path.relpath(paths.OLD_DATALIBS, paths.ROOT)))
    return n > 0


def step_decode():
    if not paths.need(paths.DATALIB, 'decode (run the datalib step first)'):
        return False
    out = os.path.join(paths.SNAPSHOT, 'datalib-decoded')
    if not run([os.path.join(HERE, 'datalib_decode.py'), 'decode', '--datalib', paths.DATALIB, '--out', out], 'decode'):
        return False
    # the rules read `<table>.*.json.gz`: gzip each decoded table under that name
    for f in glob.glob(os.path.join(out, '*.json')):
        with open(f, 'rb') as i, gzip.open(f[:-5] + '.decoded.json.gz', 'wb') as o:
            shutil.copyfileobj(i, o)
        os.remove(f)
    return True


def step_records():
    if not paths.need(paths.DATALIB, 'records (run the datalib step first)'):
        return False
    return run([os.path.join(HERE, 'datalib_records.py')], 'records')


def step_strings():
    if not paths.need(os.path.join(paths.INSTALL, paths.INFO['data_subdir']),
                      'strings (set "install" in config.local.json)'):
        return False
    return run([os.path.join(paths.LOOP, 'mine_strings.py'), 'extract'], 'strings')


def step_targets():
    if not paths.need(os.path.join(paths.SNAPSHOT, 'resources.tsv.gz'), 'targets (run the snapshot step first)'):
        return False
    return run([os.path.join(paths.LOOP, 'mine_strings.py'), 'targets'], 'targets')


TYPE_NAMES = ('animation apex_cloth baked_lighting bik bones config data entity flow font geometry_group ivf level '
              'lua material mouse_cursor network_config package particles physics prefab render_config renderable '
              'scene shader shader_library shading_environment sound_environment speedtree state_machine strings '
              'surface_properties texture texture_atlas timpani_bank unit vector_field wwise_bank wwise_dep '
              'wwise_metadata wwise_properties wwise_stream').split()


def step_resources():
    """work/hd2/patterns/resources_{named,unnamed}.tsv: every resource of the build (type name where known), split by
    whether its name is known (public lists + names/index.tsv)."""
    src = os.path.join(paths.SNAPSHOT, 'resources.tsv.gz')
    if not paths.need(src, 'resources (run the snapshot step first)'):
        return False
    from hashlookup import murmur64
    tname = {'%016x' % murmur64(t): t for t in TYPE_NAMES}
    known = {}
    for f in (paths.PUBLIC_NAMES, paths.CRACKED):
        if os.path.exists(f):
            for line in open(f, encoding='utf-8', errors='replace'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and p[0] == 'murmur64':
                    known.setdefault(p[1], p[2])
    os.makedirs(paths.PATTERNS, exist_ok=True)
    nn = nu = 0
    with gzip.open(src, 'rt', encoding='utf-8') as fi, \
            open(os.path.join(paths.PATTERNS, 'resources_named.tsv'), 'w', encoding='utf-8', newline='\n') as fn, \
            open(os.path.join(paths.PATTERNS, 'resources_unnamed.tsv'), 'w', encoding='utf-8', newline='\n') as fu:
        next(fi)
        fn.write('type\tname\tsize_main\tarchives\n')
        fu.write('type\thash\tsize_main\tarchives\n')
        for line in fi:
            p = line.rstrip('\n').split('\t')
            t, h, size, arcs = tname.get(p[0], p[0]), p[1], p[5], p[8]
            if h in known:
                fn.write('%s\t%s\t%s\t%s\n' % (t, known[h], size, arcs))
                nn += 1
            else:
                fu.write('%s\t%s\t%s\t%s\n' % (t, h, size, arcs))
                nu += 1
    print('  resources: %d named, %d unnamed' % (nn, nu))
    return True


RULE_EXTRACTS = [('materials', 'extract'), ('textures', 'extract'), ('animations', 'extract'), ('armor', 'extract'),
                 ('ui', 'extract'), ('particles', 'extract'), ('other', 'extract'), ('embedded', 'extract'),
                 ('embedded', 'strings'), ('binary', 'extract')]   # particles reads materials' tables: keep the order


def step_rules():
    ok = True
    for mod, cmd in RULE_EXTRACTS:
        ok = run([os.path.join(paths.RULES, mod + '.py'), cmd], 'rules %s %s' % (mod, cmd)) and ok
    return ok


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('--only', help='comma-separated steps: ' + ','.join(STEPS))
    a = ap.parse_args()
    steps = a.only.split(',') if a.only else STEPS
    if not os.path.exists(paths.PUBLIC_NAMES):
        print('note: %s is missing; run `python scripts/fetch_public_names.py` first'
              % os.path.relpath(paths.PUBLIC_NAMES, paths.ROOT))
    os.makedirs(paths.WORK, exist_ok=True)
    ok = True
    for s in steps:
        print('== %s' % s)
        ok = globals()['step_' + s]() and ok
    sys.exit(0 if ok else 1)


if __name__ == '__main__':
    main()
