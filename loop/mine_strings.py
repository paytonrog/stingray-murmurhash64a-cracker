#!/usr/bin/env python3
"""Recover resource names from the game's own strings: extract every printable string from the game files, list the
hashes nothing names yet, crack them with namehash (Go, MurmurHash64A), and write the verified names to
games/<game>/names/index.tsv (read next to the public list by the game's tools, e.g. hd2's datalib_decode.HashNames).

  python loop/mine_strings.py extract      # strings of the game's executables, install files and snapshot content
  python loop/mine_strings.py extract-more <files/folders>   # extra files or folders -> strings_more.txt
  python loop/mine_strings.py targets      # unresolved hashes (record caches, snapshot resources, ...)
  ./build.sh namehash                      # builds bin/namehash.exe from tools/namehash
  bin/namehash.exe work/<game>/strings.txt work/<game>/targets.tsv work/<game>/dirs.txt work/<game>/hits.tsv <threads>
  python loop/mine_strings.py write        # hits.tsv -> index.tsv
  python loop/mine_strings.py merge-hits <hit files>   # hit files (kind, 16-hex hash, name) -> index.tsv, re-hashed;
                                           # 32-bit (8-hex) lines are refused (exit 1): use merge-thin
  python loop/mine_strings.py merge-thin --tried N [--confirmed] [--source S] <hit files>
                                           # thin32 hits: index.tsv when sure, else a private probable list

write, merge-hits and merge-thin re-run the export (scripts/export_names.py: murmur64.tsv, thin32.tsv, wwise.tsv,
filediver/) whenever they changed the index; --no-export skips it.

loop/gpuloop.py runs targets, the incremental namehash step and the merges round after round.

(Don't name the binary crack.exe: Windows Defender's ML heuristics flag it as Trojan:Win32/Bearfoos and kill it
mid-run.)

A 64-bit hit is a name (chance matches are practically impossible). A 32-bit ("thin") hit can be chance: only
lowercase identifiers are kept, and each line says where the name came from. Optional extra targets: a state machine
as JSON (layers of states with their animations and links, events, var_names) at work/<game>/state-machine.json.

Every command takes --game <id> (default hd2), e.g. `python loop/mine_strings.py --game darktide targets`.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import collections
import gzip
import json
import os
import re
import sys
import time

ROOT = paths.ROOT
WORK = paths.WORK
NAMES = paths.PUBLIC_NAMES
CRACKED = paths.CRACKED
CACHE = paths.RECORD_CACHE
SNAPSHOT = paths.SNAPSHOT
INSTALL = os.path.join(paths.INSTALL, paths.INFO.get('data_subdir', '')) if paths.INSTALL else ''
RUN = re.compile(rb'[A-Za-z0-9_/.\-: ]{4,160}')
RUN16 = re.compile(rb'(?:[A-Za-z0-9_/.\- ]\x00){4,160}')


def sources():
    # strings of a game.dll image only if one is configured (config.local.json); the exe as installed
    if paths.DECRYPTED_DLL:
        yield paths.DECRYPTED_DLL
    # game.json: "executables" (scanned for strings) and "scan_install" (false when the game's archives are
    # compressed, e.g. Darktide's Oodle bundles: a raw byte scan finds nothing there)
    for exe in paths.INFO.get('executables', []):
        if paths.INSTALL:
            yield os.path.join(paths.INSTALL, exe)
    roots = [os.path.join(SNAPSHOT, 'content'), os.path.join(paths.OLD_DATALIBS, 'old-datalib'), paths.OLD_DATALIBS]
    if INSTALL and paths.INFO.get('scan_install', True):
        roots.insert(0, INSTALL)
    roots += [os.path.join(paths.WORK, d) for d in paths.INFO.get('string_dirs', [])]   # e.g. a Lua source checkout
    for root in roots:
        for dp, _, fn in os.walk(root):
            for f in fn:
                yield os.path.join(dp, f)


def extract(extra=None, out_name='strings.txt'):
    """extra: extra files or folders (extract-more) -> strings_more.txt"""
    os.makedirs(WORK, exist_ok=True)
    seen, nbytes, t0 = set(), 0, time.time()
    if extra:
        def walk():
            for q in extra:
                if os.path.isdir(q):
                    for dp, _, fn in os.walk(q):
                        for f in fn:
                            yield os.path.join(dp, f)
                else:
                    yield q
        it = walk()
    else:
        it = sources()
    for p in it:
        if not os.path.isfile(p):
            continue
        opener = gzip.open if p.endswith('.gz') else open
        try:
            with opener(p, 'rb') as fh:
                tail = b''
                while True:
                    blk = fh.read(1 << 24)
                    if not blk:
                        break
                    data = tail + blk
                    for m in RUN.finditer(data):
                        s = m.group(0).strip()
                        if len(s) >= 4 and re.search(rb'[a-z]', s):
                            seen.add(s)
                    for m in RUN16.finditer(data):
                        s = m.group(0).replace(b'\x00', b'').strip()
                        if len(s) >= 4:
                            seen.add(s)
                    tail = data[-200:]
                    nbytes += len(blk)
        except OSError as e:
            print('skip', p, e)
    with open(os.path.join(WORK, out_name), 'wb') as f:
        for s in seen:
            f.write(s + b'\n')
    print('done', round(nbytes / 1e9, 1), 'GB,', len(seen), 'unique strings,', round(time.time() - t0), 's')


def known_names():
    known = set()
    for path in (NAMES, CRACKED):
        if os.path.exists(path):
            for line in open(path, encoding='utf-8'):
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and p[0] in ('murmur64', 'thin32'):
                    known.add((p[0], int(p[1], 16)))
    return known


def snapshot_facts():
    """What targets() needs from the decoded data-library snapshots (800 MB of gzipped JSON, minutes to parse), one
    dict per snapshot file in name order. Cached per file (name, size, mtime) in WORK/snapshot_facts.pkl, so only a
    new or changed snapshot is parsed again."""
    import pickle
    cpath = os.path.join(WORK, 'snapshot_facts.pkl')
    try:
        cache = pickle.load(open(cpath, 'rb'))
    except Exception:
        cache = {}
    out, fresh, changed = [], {}, False
    for c in sorted(os.listdir(CACHE)) if os.path.isdir(CACHE) else []:
        if not re.match(r'(\d+|1\.\d+\.\d+x?)\.\w+\.\w+\.json\.gz$', c):
            continue
        st = os.stat(os.path.join(CACHE, c))
        key = (c, st.st_size, st.st_mtime_ns)
        fa = cache.get(key)
        if fa is None:
            changed = True
            fa = {'t64': {}, 'zones': set(), 'zones_all': set(), 'zone_labels': set(), 'edirs': {}}
            snap = json.load(gzip.open(os.path.join(CACHE, c), 'rt', encoding='utf-8'))
            for iid, f in snap.items():
                ent = int(iid[2:], 16) if re.fullmatch(r'e:0x[0-9a-f]{16}', iid) else None
                if ent is not None:
                    fa['t64'].setdefault(ent, 'entity')
                for k, v in f.items():
                    if ent is not None and isinstance(v, str) and v.startswith('content/') and '/' in v:
                        d = v.rsplit('/', 1)[0]
                        fa['edirs'].setdefault(ent, set()).update((d, d.rsplit('/', 1)[0]))
                    if k.endswith('.zone_name'):
                        if isinstance(v, int):
                            fa['zones_all'].add(v)
                            if v:
                                fa['zones'].add(v)
                        elif isinstance(v, str) and v.startswith('~') and v != '~default':
                            fa['zone_labels'].add(v)
                    if (not (k.endswith('.zone_name') and isinstance(v, int) and v)
                            and isinstance(v, str) and re.fullmatch(r'0x[0-9a-f]{16}', v)):
                        fa['t64'].setdefault(int(v, 16), 'field:' + k.rsplit('.', 1)[-1])
        fresh[key] = fa
        out.append(fa)
    if changed or len(fresh) != len(cache):
        tmp = cpath + '.tmp'
        with open(tmp, 'wb') as f:
            pickle.dump(fresh, f, protocol=4)
        os.replace(tmp, cpath)
    return out


def targets():
    """64-bit: unresolved entity paths and hash-valued fields (record caches), snapshot resource names, state
    machine states/animations. 32-bit: damageable zone names, state machine events/variables, unit bone/node names."""
    os.makedirs(WORK, exist_ok=True)
    known = known_names()
    t64, t32 = {}, {}
    facts = snapshot_facts()
    for fa in facts:
        for h, k in fa['t64'].items():
            t64.setdefault(h, k)
        for v in fa['zones']:
            t32.setdefault(v, 'zone')
    res = os.path.join(SNAPSHOT, 'resources.tsv.gz')
    if os.path.exists(res):
        for line in gzip.open(res, 'rt'):
            p = line.split('\t')
            if p[0] != 'type':
                t64.setdefault(int(p[1], 16), 'resource')
    sm = os.path.join(WORK, 'state-machine.json')
    if os.path.exists(sm):
        d = json.load(open(sm))
        for layer in d['layers']:
            for s in layer:
                t64.setdefault(int(s['name'], 16), 'sm_state')
                for a in s['anims'] or []:
                    t64.setdefault(int(a, 16), 'sm_anim')
                for x in s['links'] or []:
                    t32.setdefault(int(x['to'], 16), 'sm_event')
        for e in d['events']:
            t32.setdefault(int(e, 16), 'sm_event')
        for v in d['var_names']:
            t32.setdefault(int(v, 16), 'sm_var')
    # every state machine's states (rules/animations.py extract), not only those of state-machine.json
    smt = os.path.join(WORK, 'context', 'animations', 'sm_state_targets.tsv')
    if os.path.exists(smt):
        for line in open(smt):
            p = line.rstrip('\n').split('\t')
            if len(p) == 3 and p[1] == '64':
                t64.setdefault(int(p[2], 16), 'sm_state')
    # every unit's bone/node name hashes (hd2: games/hd2/extract.py bones step, bin/unitbones.exe)
    if os.path.exists(paths.UNIT_BONE_HASHES):
        for line in open(paths.UNIT_BONE_HASHES):
            if re.fullmatch(r'[0-9a-f]{8}', line.strip()):
                t32.setdefault(int(line, 16), 'bone')
    t64 = {h: k for h, k in t64.items() if ('murmur64', h) not in known}
    t32 = {h: k for h, k in t32.items() if ('thin32', h) not in known}
    with open(paths.TARGETS, 'w') as f:
        for h, k in t64.items():
            f.write('%s\t64\t%016x\n' % (k, h))
        for h, k in t32.items():
            f.write('%s\t32\t%08x\n' % (k, h))
    # folders of every known name: the public list AND the cracked index (the effects mirror below and the
    # incremental step need the cracked folders too)
    dirs = set()
    for path in (NAMES, CRACKED):
        if not os.path.exists(path):
            continue
        for line in open(path, encoding='utf-8'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and p[0] == 'murmur64' and '/' in p[2]:
                parts = p[2].split('/')
                for i in range(1, len(parts)):
                    dirs.add('/'.join(parts[:i]))
    # inputs of namehash's optional phases
    names = {}
    for path in (NAMES, CRACKED):
        for line in open(path, encoding='utf-8') if os.path.exists(path) else []:
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and p[0] in ('murmur64', 'thin32'):
                names[(p[0], int(p[1], 16))] = p[2]
    prefixes = {n.split('/')[0] for (k, _), n in names.items()
                if k == 'murmur64' and n.count('/') == 1 and re.fullmatch(r'[A-Za-z_][A-Za-z0-9_ ]{1,30}', n.split('/')[0])
                and n.split('/')[0] not in set(paths.INFO.get('path_roots', ['content', 'packages']))}
    focus, zone_words = set(), set()
    for fa in facts:
        for h, ds in fa['edirs'].items():
            if h in t64:  # unresolved entity: the folders of its content paths
                focus.update(ds)
        zns = [names[('thin32', v)].lower() for v in fa['zones_all'] if ('thin32', v) in names]
        zns += [v[1:].lower() for v in fa['zone_labels']]  # decoded with the name already resolved (a label)
        for zn in zns:
            if zn:
                zone_words.add(zn)
                zone_words.update(w for w in re.split(r'[_\d]+', zn) if len(w) >= 2)
    # bone names (HD2SDK) as zone words: zones are often named after the body part they cover
    for line in open(NAMES, encoding='utf-8') if os.path.exists(NAMES) else []:
        p = line.rstrip('\n').split('\t')
        if len(p) >= 4 and p[0] == 'thin32' and 'bonehash' in p[3] and re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{1,30}', p[2]):
            zone_words.add(p[2].lower())
    # archive groups: unnamed resources mostly share an archive with named ones; their folders and base names, with
    # suffixes learned from known texture / material / animation names, give compound candidates (crack phase 7)
    groups, suffixes, anim_words, known_paths = archive_groups(names)
    with open(os.path.join(WORK, 'archive_groups.txt'), 'w', encoding='utf-8') as f:
        for aid, (ds, bs) in sorted(groups.items()):
            f.write(aid + '|' + '\t'.join(sorted(ds)) + '|' + '\t'.join(sorted(bs)) + '\n')
    with open(os.path.join(WORK, 'suffixes.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join([''] + sorted(suffixes)) + '\n')
    # mirrored folders (game.json "mirror_dirs": [[from, to], ...]). Helldivers 2: particle paths repeat the asset
    # path under content/effects/
    for src, dst in paths.INFO.get('mirror_dirs', []):
        for d in list(dirs):
            if d.startswith(src) and not d.startswith(dst):
                dirs.add(dst + d[len(src):])
    with open(os.path.join(WORK, 'dirs.txt'), 'w', encoding='utf-8') as f:
        f.write('\n'.join(sorted(dirs)) + '\n')
    # feedback: every known name is a string for the next round; animation names also in the Title_Case that state
    # names use (land_medium -> Land_Medium)
    with open(os.path.join(WORK, 'extra_strings.txt'), 'w', encoding='utf-8') as f:
        for n in known_paths:
            f.write(n + '\n')
        for w in anim_words:
            f.write(w + '\n' + '_'.join(x.capitalize() for x in w.split('_')) + '\n' + w.capitalize() + '\n')
    print(len(groups), 'archive groups,', len(suffixes), 'suffixes,', len(anim_words), 'animation words,', len(dirs), 'dirs')
    for fn, items in (('prefixes.txt', prefixes), ('focus_dirs.txt', focus), ('zone_words.txt', zone_words)):
        with open(os.path.join(WORK, fn), 'w', encoding='utf-8') as f:
            f.write('\n'.join(sorted(items)) + '\n')
    print(len(prefixes), 'layer prefixes,', len(focus), 'focus dirs,', len(zone_words), 'zone words')
    print('targets', collections.Counter(t64.values()).most_common(6), len(t64), '64-bit;',
          collections.Counter(t32.values()).most_common(), len(t32), '32-bit;', len(dirs), 'dirs')


SUBFOLDERS = ('', 'textures', 'textures_packed', 'texture_packed', 'materials', 'material', 'animation', 'animations')


def archive_groups(names):
    """[(folders, base names)] per archive of the snapshot, learned suffixes, animation words, all known paths."""
    from hashlookup import murmur64
    kinds = {murmur64(t): t for t in ('texture', 'material', 'animation', 'unit', 'particles')}
    m64 = {h: n for (k, h), n in names.items() if k == 'murmur64'}
    arch = collections.defaultdict(lambda: (set(), set()))
    suffix = collections.Counter()
    anim_words = set()
    res = os.path.join(SNAPSHOT, 'resources.tsv.gz')
    for line in gzip.open(res, 'rt') if os.path.exists(res) else []:
        p = line.rstrip('\n').split('\t')
        if p[0] == 'type':
            continue
        n = m64.get(int(p[1], 16))
        if not n or '/' not in n:
            continue
        d, b = n.rsplit('/', 1)
        kind = kinds.get(int(p[0], 16))
        for a in p[8].split(','):
            if a in ('-', ''):      # the game's lister gives no archive membership (see docs/GAMES.md)
                continue
            ds, bs = arch[a]
            ds.add(d)
            if os.path.basename(d) in SUBFOLDERS:
                ds.add(os.path.dirname(d))
            bs.add(b)
            stem = re.sub(r'(_[a-z0-9]+)$', '', b)
            if stem and stem != b:
                bs.add(stem)
            bs.add(re.sub(r'^m_', '', b))
        if kind in ('texture', 'material', 'animation', 'particles'):
            parts = b.split('_')
            for i in (1, 2):
                if len(parts) > i:
                    suffix['_' + '_'.join(parts[-i:])] += 1
        if kind == 'animation':
            anim_words.add(b)
    sufs = {s for s, c in suffix.most_common(400)} | {'_%02d' % i for i in range(1, 10)} | {'_%d' % i for i in range(1, 10)}
    groups = {aid: (ds, bs) for aid, (ds, bs) in arch.items() if ds and bs}
    known_paths = [n for n in m64.values() if '/' in n]
    return groups, sufs, anim_words, known_paths


SOURCE = {'1': 'game-file string', '2': 'folder+word from game-file strings', '3': 'word pair from game-file strings',
          '4': 'state layer + word', '5': 'folder + word pair', '6': 'zone word + side/part affix',
          '7': 'archive folder + neighbour name + suffix'}


class cracked_lock:
    """Exclusive lock around read-modify-write of index.tsv (several loops and merges can run at once)."""
    path = CRACKED + '.lock'

    def __enter__(self):
        t0 = time.time()
        os.makedirs(os.path.dirname(self.path), exist_ok=True)   # a new game has no names folder yet
        while True:
            try:
                self.fd = os.open(self.path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
                return self
            except FileExistsError:
                if time.time() - os.path.getmtime(self.path) > 600:
                    os.remove(self.path)  # stale (a crashed writer)
                time.sleep(0.2)

    def __exit__(self, *a):
        os.close(self.fd)
        os.remove(self.path)


def atomic_write(path, text):
    """Write a whole file so that readers (which take no lock) see the old or the new file, never a half-written one:
    temp file beside it, then os.replace. Windows refuses the replace while a reader has the file open: retry."""
    tmp = '%s.tmp%d' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    for _ in range(100):
        try:
            os.replace(tmp, path)
            return
        except PermissionError:
            time.sleep(0.2)
    # a reader kept it open for 20 s: write in place rather than lose the merge
    sys.stderr.write('atomic_write: %s stayed locked by a reader, written in place\n' % path)
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.remove(tmp)


def export_lists(log=print):
    """Re-run scripts/export_names.py's export (murmur64.tsv, thin32.tsv, wwise.tsv, filediver/ from index.tsv), so
    the exported lists never lag the index. Callers hold cracked_lock, which also keeps two exports apart."""
    import importlib.util
    spec = importlib.util.spec_from_file_location('export_names', os.path.join(ROOT, 'scripts', 'export_names.py'))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod.export(CRACKED, paths.NAMES, log=log)


def write(export=True):
    with cracked_lock():
        before = read_cracked()
        out = _write()
        if export and out != before:
            export_lists()


def _write():
    """hits.tsv (namehash) + existing cracked names -> index.tsv. 32-bit hits only when the name is
    an identifier; a hash with several candidates keeps the earliest phase."""
    out = {}
    if os.path.exists(CRACKED):
        for line in open(CRACKED, encoding='utf-8'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 4 and not line.startswith('#'):
                out[(p[0], int(p[1], 16))] = (p[2], p[3])
    # zone-affix names are only trusted on zone hashes: drop any that sit on state machine events / variables
    sm = os.path.join(WORK, 'state-machine.json')
    if os.path.exists(sm):
        d = json.load(open(sm))
        sm32 = {int(x, 16) for x in d['events'] + d['var_names']}
        for key in [k for k, (n, src) in out.items() if src == SOURCE['6'] and k[0] == 'thin32' and k[1] in sm32]:
            del out[key]
    rows = [l.rstrip('\n').split('\t', 4) for l in open(os.path.join(WORK, 'hits.tsv'), encoding='utf-8', errors='replace')]
    rejected = collections.Counter()
    bone = []
    for kind, bits, h, ph, s in sorted(rows, key=lambda r: r[3]):
        key = ('murmur64' if bits == '64' else 'thin32', int(h, 16))
        if key in out:
            continue
        if ph == '6' and kind != 'zone':
            rejected[kind + ' (zone affix)'] += 1  # zone words matching an event hash are chance
            continue
        if bits == '32' and not re.fullmatch(r'[A-Za-z][A-Za-z0-9_]{2,60}', s):
            rejected[kind] += 1
            continue
        if bits == '32' and kind == 'bone':
            # ~40k unit bone/node targets x every game-file string: a fair share of these hits is chance, so they
            # are only probable (vocabulary), never index names; confirm them another way and use merge-thin
            bone.append((int(h, 16), s))
            continue
        out[key] = (s, SOURCE[ph])
    drop_rejected(out)
    write_index(out)
    if bone:
        tried = max(1, _count_lines(os.path.join(WORK, 'strings.txt')))   # phase 1's size, about
        _add_probable(bone, tried / 2.0 ** 32, tried, 'namehash (bone target)')
    print(len(out), 'names;', 'rejected 32-bit:', dict(rejected), '; bone hits -> probable file:', len(bone))
    return out


def _count_lines(path):
    if not os.path.exists(path):
        return 0
    n = 0
    with open(path, 'rb') as f:
        for blk in iter(lambda: f.read(1 << 24), b''):
            n += blk.count(b'\n')
    return n


STATE = os.path.join(WORK, 'state')
NAMEHASH = paths.NAMEHASH


def read_cracked():
    out = {}
    if os.path.exists(CRACKED):
        for line in open(CRACKED, encoding='utf-8'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 4 and not line.startswith('#'):
                out[(p[0], int(p[1], 16))] = (p[2], p[3])
    return out


REJECTED = paths.REJECTED


def drop_rejected(out):
    """Remove the names listed in games/<game>/names/rejected.tsv (kind, hash, name, reason) from `out`: hash matches
    judged to be chance (a 32-bit hit on a string that is no name). Every writer of the index calls this, so a
    rejected name can't come back from hits.tsv or a later merge; another name for the same hash still goes in."""
    if not os.path.exists(REJECTED):
        return 0
    n = 0
    for line in open(REJECTED, encoding='utf-8'):
        p = line.rstrip('\n').split('\t')
        if len(p) >= 3 and p[0] in ('murmur64', 'thin32'):
            key = (p[0], int(p[1], 16))
            if key in out and out[key][0] == p[2]:
                del out[key]
                n += 1
    return n


INDEX_HEAD = ('# kind\thash\tname\tsource  (generated by loop/mine_strings.py: names recovered from strings in '
              'the game files, verified by hash; a thin32 name can be a chance match, see its source)')


def write_index(out):
    """{(kind, hash int): (name, source)} -> index.tsv: the header, then sorted by kind and name (callers hold
    cracked_lock)."""
    lines = [INDEX_HEAD]
    for (k, h), (n, s) in sorted(out.items(), key=lambda kv: (kv[0][0], kv[1][0])):
        lines.append('%s\t%0*x\t%s\t%s' % (k, 16 if k == 'murmur64' else 8, h, n, s))
    atomic_write(CRACKED, '\n'.join(lines) + '\n')


MERGE_REFUSED = []   # per merge_hits call: the number of 32-bit lines it refused (the CLI exits 1 if any)


def merge_hits(files, source='pattern rule', export=True):
    """-> names added. export: re-run the export when the index changed (export_lists)."""
    with cracked_lock():
        before = read_cracked()
        added, out = _merge_hits(files, source)
        if export and out != before:
            export_lists()
        return added


def _merge_hits(files, source='pattern rule'):
    """Hit files in hashprobe format (kind, 16-hex hash, name): add the names whose murmur64 checks out. 32-bit
    (8-hex) lines are refused: a 32-bit match can be chance, so it goes through merge-thin, which weighs the search
    size or takes --confirmed."""
    from hashlookup import murmur64
    out, added, thin = read_cracked(), 0, 0
    for path in files:
        for line in open(path, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) < 3:
                continue
            if re.fullmatch(r'[0-9a-f]{8}', p[1]):
                thin += 1
                continue
            if not re.fullmatch(r'[0-9a-f]{16}', p[1]):
                continue
            h = int(p[1], 16)
            key = ('murmur64', h)
            if murmur64(p[2]) == h and key not in out:
                out[key] = (p[2], source)
                added += 1
    if thin:
        sys.stderr.write('merge-hits: refused %d 32-bit (8-hex) lines: a thin32 hit can be chance; merge them with '
                         '`python loop/mine_strings.py merge-thin --tried N [--confirmed] <files>` (--confirmed when a '
                         'second, independent hash agrees)\n' % thin)
    MERGE_REFUSED.append(thin)
    added -= drop_rejected(out)
    write_index(out)
    print('merged', added, 'names;', len(out), 'in total')
    return added, out


PROBABLE = os.path.join(WORK, 'context', 'thin32-probable.tsv')   # work/ is gitignored: probable names stay private


def merge_thin(argv):
    """merge-thin --tried N [--confirmed] [--source S] <hit files>: thin32 hits (kind, 8-hex hash, name) from a search
    that tried N candidates per target. The chance of a random match is about N / 2^32:
      --confirmed (a second, independent hash agrees) or chance < 0.001  -> the index (index.tsv);
      otherwise -> work/<game>/context/thin32-probable.tsv (not committed, not public), with the chance and N.
    Use the probable file only as vocabulary for 64-bit searches (where a hit confirms itself)."""
    import argparse
    from hashlookup import murmur64
    ap = argparse.ArgumentParser(prog='merge-thin')
    ap.add_argument('--tried', type=float, required=True, help='candidates tried per target (the search size)')
    ap.add_argument('--confirmed', action='store_true', help='every hit is confirmed by a second, independent hash')
    ap.add_argument('--source', default='thin32 rule')
    ap.add_argument('--no-export', action='store_true', help="don't re-run the export after the index changed")
    ap.add_argument('files', nargs='+')
    a = ap.parse_args(argv)
    chance = a.tried / 2.0 ** 32   # expected random matches per target
    sure = a.confirmed or chance < 0.001
    hits = []
    for path in a.files:
        for line in open(path, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3 and re.fullmatch(r'[0-9a-f]{8}', p[1]) and murmur64(p[2]) >> 32 == int(p[1], 16):
                hits.append((int(p[1], 16), p[2]))
    if sure:
        src = a.source + (' (confirmed)' if a.confirmed else ' (p<%.0e, %.3g tried)' % (max(chance, 1e-9), a.tried))
        with cracked_lock():
            out, added = read_cracked(), 0
            before = dict(out)
            for h, n in hits:
                if ('thin32', h) not in out:
                    out[('thin32', h)] = (n, src)
                    added += 1
            added -= drop_rejected(out)
            write_index(out)
            if not a.no_export and out != before:
                export_lists()
        print('merge-thin: %d hits, chance %.3g per target -> index: %d added' % (len(hits), chance, added))
        return
    with cracked_lock():
        total = _add_probable(hits, chance, a.tried, a.source)
    print('merge-thin: %d hits, chance %.3g per target -> probable file (%d entries)' % (len(hits), chance, total))


def _add_probable(hits, chance, tried, source):
    """[(thin32, name)] -> the probable file (callers hold cracked_lock); -> its number of entries."""
    os.makedirs(os.path.dirname(PROBABLE), exist_ok=True)
    cur = {}
    if os.path.exists(PROBABLE):
        for line in open(PROBABLE, encoding='utf-8'):
            p = line.rstrip('\n').split('\t')
            if len(p) >= 5 and not line.startswith('#'):
                cur[(int(p[0], 16), p[1])] = (float(p[2]), p[3], p[4])
    for h, n in hits:
        if (h, n) not in cur or cur[(h, n)][0] > chance:
            cur[(h, n)] = (chance, '%.3g' % tried, source)
    rows = ['# hash\tname\tchance (expected random matches for that target)\ttried\tsource  -- PROBABLE thin32 '
            'names: vocabulary only, never merge into the index without a confirming hash (merge-thin)']
    rows += ['%08x\t%s\t%.3g\t%s\t%s' % (h, n, c, t, s) for (h, n), (c, t, s) in sorted(cur.items(), key=lambda kv: kv[1][0])]
    atomic_write(PROBABLE, '\n'.join(rows) + '\n')
    return len(cur)


def _merge_hits_cli(args):
    export = '--no-export' not in args
    files = [a for a in args if a != '--no-export']
    if not files or any(a in ('-h', '--help') for a in files):
        sys.stderr.write(__doc__)
        sys.exit(0 if files else 2)
    missing = [a for a in files if not os.path.isfile(a)]
    if missing:
        sys.stderr.write('merge-hits: no such file: %s\n' % ', '.join(missing))
        sys.exit(2)
    del MERGE_REFUSED[:]
    merge_hits(files, export=export)
    if any(MERGE_REFUSED):
        sys.exit(1)


COMMANDS = {
    'extract': lambda args: extract(),
    'extract-more': lambda args: extract(args, 'strings_more.txt'),
    'targets': lambda args: targets(),
    'write': lambda args: write(export='--no-export' not in args),
    'merge-hits': _merge_hits_cli,
    'merge-thin': merge_thin,
}


def main(argv):
    if not argv or argv[0] not in COMMANDS or (argv[0] == 'extract-more' and len(argv) < 2):
        sys.stderr.write(__doc__)
        sys.exit(2)
    COMMANDS[argv[0]](argv[1:])


if __name__ == '__main__':
    main(sys.argv[1:])
