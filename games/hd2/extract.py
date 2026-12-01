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
  bones      the node names that the snapshot's bones resources store next to their thin32, merged into the index
             as confirmed thin32 names; and every unit's bone/node hashes (bin/unitbones.exe on the install), which
             the targets step lists as kind `bone` (games/hd2/areas/bones.md)
                                                    -> games/hd2/names/index.tsv, work/hd2/unit_bone_hashes.txt,
                                                       work/hd2/unit_bones.tsv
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

STEPS = ['snapshot', 'wwise', 'bones', 'datalib', 'decode', 'records', 'strings', 'targets', 'resources', 'rules']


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


# A bones resource (one per skinned unit, same name hash) lists the scene's node names next to their thin32. Layout
# (HD2SDK; checked on every bones file of build 26568081): u32 count nn, u32 nl; 4*nl bytes; nn x u32 thin32;
# 4*nl bytes; then nn NUL-terminated names in the order of the hashes. Every name hashes to its own slot.
BONES_TYPE = '18dead01056b72e9'           # murmur64('bones')
BONES_SOURCE = 'bones file (name stored next to its hash)'
BONES_HITS = os.path.join(paths.CONTEXT, 'bones_names.tsv')


def bones_names(blob):
    """-> (good, bad) for one bones blob: good = [(thin32, name)] of the names that hash to their own slot, bad =
    [(thin32, raw name bytes)] of those that don't (or aren't UTF-8). ValueError if the blob doesn't have the layout."""
    import struct
    from hashlookup import murmur64
    if len(blob) < 8:
        raise ValueError('bones: %d bytes, no header' % len(blob))
    nn, nl = struct.unpack_from('<II', blob, 0)
    o = 8 + 4 * nl
    if o + 4 * nn + 4 * nl > len(blob):
        raise ValueError('bones: %d hashes / %d entries do not fit %d bytes' % (nn, nl, len(blob)))
    hashes = struct.unpack_from('<%dI' % nn, blob, o)
    parts = blob[o + 4 * nn + 4 * nl:].split(b'\0')
    if len(parts) < nn + 1 or any(parts[nn + 1:]) or parts[nn]:
        raise ValueError('bones: %d hashes but %d NUL-terminated names' % (nn, len(parts) - 1))
    good, bad = [], []
    for h, raw in zip(hashes, parts):
        try:
            name = raw.decode('utf-8')
        except UnicodeDecodeError:
            bad.append((h, raw))
            continue
        if murmur64(name) >> 32 == h:
            good.append((h, name))
        else:
            bad.append((h, raw))
    return good, bad


def _bones_blobs():
    """(resource name hex, blob or None) for every bones resource of the snapshot: the snapshot's content copy, else
    the embedded rule's dump (work/hd2/context/embedded/dump)."""
    dump = os.path.join(paths.CONTEXT, 'embedded', 'dump')
    with gzip.open(paths.RESOURCES, 'rt', encoding='utf-8') as f:
        next(f)
        for line in f:
            p = line.split('\t')
            if p[0] != BONES_TYPE:
                continue
            for q in (os.path.join(paths.SNAPSHOT, 'content', p[2][:2], p[2] + '.gz'),
                      os.path.join(dump, '%s.%s' % (p[1], BONES_TYPE))):
                if len(p[2]) == 40 and os.path.exists(q):
                    with (gzip.open if q.endswith('.gz') else open)(q, 'rb') as fh:
                        yield p[1], fh.read()
                    break
            else:
                yield p[1], None


def _thin_names(path):
    """{thin32 int: name} of a names file (kind, hash, name, ...)."""
    out = {}
    for line in open(path, encoding='utf-8', errors='replace') if os.path.exists(path) else []:
        p = line.rstrip('\n').split('\t')
        if len(p) >= 3 and p[0] == 'thin32':
            out.setdefault(int(p[1], 16), p[2])
    return out


def step_bones():
    if not paths.need(paths.RESOURCES, 'bones (run the snapshot step first)'):
        return False
    import mine_strings
    names, conflicts, files, missing, malformed, bad, unusable = {}, [], 0, 0, [], [], 0
    for res, blob in _bones_blobs():
        if blob is None:
            missing += 1
            continue
        files += 1
        try:
            good, b = bones_names(blob)
        except ValueError as e:
            malformed.append('%s: %s' % (res, e))
            continue
        bad += [(res, h, raw) for h, raw in b]
        for h, n in good:
            if any(c in n for c in '\t\r\n'):
                unusable += 1               # can't be a line of index.tsv
            elif names.setdefault(h, n) != n:
                conflicts.append((h, names[h], n))
    print('  bones: %d files (%d not in the snapshot content or the dump), %d malformed, %d names that do not hash to '
          'their slot, %d with tabs/newlines left out' % (files, missing, len(malformed), len(bad), unusable))
    for m in malformed[:5]:
        print('    malformed %s' % m)
    for res, h, raw in bad[:5]:
        print('    mismatch in %s: %08x %r' % (res, h, raw))
    for h, a, b in conflicts[:5]:
        print('    two names for %08x: %s / %s' % (h, a, b))
    idx, pub = _thin_names(paths.CRACKED), _thin_names(paths.PUBLIC_NAMES)
    other = sorted((h, idx[h], n) for h, n in names.items() if h in idx and idx[h] != n)
    longn = sum(1 for n in names.values() if len(n.encode('utf-8')) > 63)
    print('  bones: %d distinct names (%d longer than 63 bytes); already in the index %d (%d of them under another name), '
          'new to the index %d (in no public list: %d)'
          % (len(names), longn, sum(1 for h in names if h in idx), len(other), sum(1 for h in names if h not in idx),
             sum(1 for h in names if h not in idx and h not in pub)))
    for h, a, b in other[:10]:
        print('    index has %08x = %s, the bones file says %s (check the index name: a chance match?)' % (h, a, b))
    # the index holds the names this repo recovered: a name the public lists already have is not merged (the loop
    # already treats it as known), so only the bones-file names missing from the public lists go in
    os.makedirs(os.path.dirname(BONES_HITS), exist_ok=True)
    with open(BONES_HITS, 'w', encoding='utf-8', newline='\n') as f:
        f.write(''.join('bone\t%08x\t%s\n' % hn for hn in sorted(names.items()) if hn[0] not in pub))
    mine_strings.merge_thin(['--tried', '1', '--confirmed', '--source', BONES_SOURCE, BONES_HITS])
    return step_unit_bones() and files > 0


UNITBONES = os.path.join(paths.BIN, 'unitbones.exe')


def step_unit_bones():
    """work/hd2/unit_bone_hashes.txt: the distinct bone/node thin32 of every unit (bin/unitbones.exe, filediver's
    unit.LoadInfo), one 8-hex hash per line; the targets step lists the unnamed ones as kind `bone`. And
    work/hd2/unit_bones.tsv: the pairs themselves (<unit hex> TAB <joint hex>, in joint order) for rules/bones.py,
    which checks its candidates against each unit's own joints."""
    data = os.path.join(paths.INSTALL, paths.INFO['data_subdir'])
    if not (paths.need(UNITBONES, 'unit bone hashes (./build.sh unitbones)')
            and paths.need(data, 'unit bone hashes (set "install" in config.local.json)')):
        return True     # optional: the targets step keeps the hash list it has, if any
    r = subprocess.run([UNITBONES, data], capture_output=True, text=True)
    if r.returncode != 0:
        print('  unit bones: unitbones failed (exit %d): %s' % (r.returncode, r.stderr.strip()[-300:]))
        return False
    import mine_strings
    pairs = [line.split('\t') for line in r.stdout.splitlines() if '\t' in line]
    hs = {int(p[1], 16) for p in pairs}
    mine_strings.atomic_write(paths.UNIT_BONE_HASHES, ''.join('%08x\n' % h for h in sorted(hs)))
    mine_strings.atomic_write(paths.UNIT_BONES, ''.join('%s\t%s\n' % (u, j) for u, j in pairs))
    known = set(_thin_names(paths.CRACKED)) | set(_thin_names(paths.PUBLIC_NAMES))
    print('  unit bones: %s; %d distinct hashes, %d named, %d unnamed -> %s'
          % (r.stderr.strip(), len(hs), len(hs & known), len(hs - known), os.path.relpath(paths.UNIT_BONE_HASHES, paths.ROOT)))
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
