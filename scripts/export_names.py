#!/usr/bin/env python3
"""Export a recovered-names index (kind<TAB>hash<TAB>name<TAB>source) into the game's names/ lists.

  python scripts/export_names.py [--game <id>] [index.tsv] [--wwise-ids FILE] [--filediver DIR] [--out DIR]

games/<id>/names/index.tsv (the default input; --out defaults to its folder) is the master list every tool reads and
merges into; this regenerates the friendly lists. loop/mine_strings.py runs the same export (export() below) after
every merge that changes the index, so the lists stay in sync without running this by hand.

Writes (every name is re-hashed first; a line whose hash doesn't match is dropped and reported):
  names/murmur64.tsv      hash<TAB>name                64-bit resource names (MurmurHash64A, seed 0)
  names/thin32.tsv        hash<TAB>name<TAB>source     top 32 bits; can be chance matches, see the source column
  names/wwise.tsv         id<TAB>name                  Wwise FNV-1 32 ids whose name is in thin32.tsv. Ids from
                                                         --wwise-ids (one decimal or 0x hex id per line, first tab
                                                         column), default work/<id>/wwise_ids.tsv when it exists;
                                                         with no id list, an existing wwise.tsv only loses the
                                                         names that left the index
  names/filediver/new_hashes.txt, new_thinhashes.txt   names filediver's hashes/ lists don't have yet, one per line,
                                                         sorted, in filediver's format (ready for a PR). From
                                                         --filediver DIR, default work/<id>/public/xypwn__filediver/
                                                         hashes when names/filediver/ already exists; with no
                                                         filediver lists at hand, existing files only lose the names
                                                         that left the index
"""
import argparse
import os
import sys

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.join(os.path.dirname(HERE), 'loop'))
import paths  # noqa: E402
from hashlookup import murmur64, thin32, fnv1_32  # noqa: E402


def read_index(path):
    m64, t32, bad = {}, {}, []
    for line in open(path, encoding='utf-8', errors='replace'):
        if line.startswith('#') or not line.strip():
            continue
        p = line.rstrip('\n').split('\t')
        if len(p) < 3:
            continue
        kind, hx, name = p[0], p[1], p[2]
        src = p[3] if len(p) > 3 else ''
        try:
            h = int(hx, 16)
        except ValueError:
            bad.append(line)
            continue
        if kind == 'murmur64':
            (m64.__setitem__(h, name) if murmur64(name) == h else bad.append(line))
        elif kind == 'thin32':
            (t32.__setitem__(h, (name, src)) if thin32(name) == h else bad.append(line))
    return m64, t32, bad


def read_filediver(d, files):
    names = set()
    for f in files:
        p = os.path.join(d, f)
        if os.path.exists(p):
            for line in open(p, encoding='utf-8', errors='replace'):
                s = line.rstrip('\r\n')
                if s and not s.startswith(('#', '//')):
                    names.add(s)
    return names


def write_file(path, text):
    """Whole file via a temp file and os.replace, so a reader never sees half a list."""
    tmp = '%s.tmp%d' % (path, os.getpid())
    with open(tmp, 'w', encoding='utf-8', newline='\n') as f:
        f.write(text)
    os.replace(tmp, path)


def read_wwise_ids(path):
    ids = set()
    for line in open(path, encoding='utf-8', errors='replace'):
        s = line.strip().split('\t')[0]
        if s and not s.startswith('#'):
            try:
                ids.add(int(s, 16) if s.lower().startswith('0x') else int(s))
            except ValueError:
                pass
    return ids


def export(index=None, out=None, wwise_ids=None, filediver=None, log=print):
    """index.tsv -> murmur64.tsv, thin32.tsv, and wwise.tsv / filediver/*.txt (see the module doc for the defaults).
    Returns (murmur64 count, thin32 count, dropped lines)."""
    index = index or paths.CRACKED
    out = out or os.path.dirname(os.path.abspath(index))
    m64, t32, bad = read_index(index)
    os.makedirs(out, exist_ok=True)
    write_file(os.path.join(out, 'murmur64.tsv'),
               '# hash\tname    (MurmurHash64A seed 0 of the name; verify with scripts/verify.py)\n'
               + ''.join('%016x\t%s\n' % (h, n) for h, n in sorted(m64.items(), key=lambda kv: kv[1])))
    write_file(os.path.join(out, 'thin32.tsv'),
               '# hash\tname\tsource    (top 32 bits of MurmurHash64A; a 32-bit match can be chance, '
               'judge by the source)\n'
               + ''.join('%08x\t%s\t%s\n' % (h, n, s) for h, (n, s) in sorted(t32.items(), key=lambda kv: kv[1][0])))
    log('murmur64: %d, thin32: %d, dropped (hash mismatch): %d' % (len(m64), len(t32), len(bad)))
    for line in bad[:10]:
        log('  dropped: ' + line.rstrip())

    thin_names = {n for n, _ in t32.values()}
    wpath = os.path.join(out, 'wwise.tsv')
    if wwise_ids is None and os.path.isfile(paths.WWISE_IDS):
        wwise_ids = paths.WWISE_IDS
    ww = None
    if wwise_ids:
        ids = read_wwise_ids(wwise_ids)
        ww = {}
        for n in thin_names:
            v = fnv1_32(n)
            if v in ids:
                ww[v] = n
        log('wwise: %d of %d ids named' % (len(ww), len(ids)))
    elif os.path.isfile(wpath):
        # no id list here: keep the existing rows whose name is still a thin32 name of the index
        ww = {}
        for line in open(wpath, encoding='utf-8', errors='replace'):
            p = line.rstrip('\n').split('\t')
            if line.startswith('#') or len(p) < 2:
                continue
            try:
                v = int(p[0], 16) if p[0].lower().startswith('0x') else int(p[0])
            except ValueError:
                continue
            if p[1] in thin_names and fnv1_32(p[1]) == v:
                ww[v] = p[1]
    if ww is not None:
        write_file(wpath, '# id\tname    (Wwise FNV-1 32 of the lowercase name; each also matches its thin32 hash)\n'
                   + ''.join('%d\t%s\n' % (v, n) for v, n in sorted(ww.items(), key=lambda kv: kv[1])))

    fd = os.path.join(out, 'filediver')
    if filediver is None and os.path.isdir(fd) and os.path.isdir(paths.FILEDIVER_HASHES):
        filediver = paths.FILEDIVER_HASHES
    if filediver:
        have64 = read_filediver(filediver, ['hashes.txt', 'cracked.txt', 'material_textures.txt', 'wwise_streams.txt'])
        have32 = read_filediver(filediver, ['thinhashes.txt'])
        os.makedirs(fd, exist_ok=True)
        new64 = sorted(set(m64.values()) - have64)
        new32 = sorted(thin_names - have32 - have64)
        for fn, items in (('new_hashes.txt', new64), ('new_thinhashes.txt', new32)):
            write_file(os.path.join(fd, fn), ''.join(x + '\n' for x in items))
        log('new to filediver: %d 64-bit, %d thin32' % (len(new64), len(new32)))
    elif os.path.isdir(fd):
        # no filediver lists here: only drop the names that left the index
        for fn, allowed in (('new_hashes.txt', set(m64.values())), ('new_thinhashes.txt', thin_names)):
            p = os.path.join(fd, fn)
            if os.path.isfile(p):
                with open(p, encoding='utf-8', errors='replace') as f:
                    names = [l.rstrip('\r\n') for l in f if l.strip()]
                keep = [n for n in names if n in allowed]
                if len(keep) != len(names):
                    write_file(p, ''.join(x + '\n' for x in keep))
    return len(m64), len(t32), len(bad)


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument('index', nargs='?', default=paths.CRACKED)
    ap.add_argument('--wwise-ids', help='file of Wwise ids (decimal or 0x hex), one per line '
                                        '(default: work/<game>/wwise_ids.tsv if it exists)')
    ap.add_argument('--filediver', help="a filediver checkout's hashes/ folder")
    ap.add_argument('--out', default=paths.NAMES)
    a = ap.parse_args()
    if not os.path.isfile(a.index):
        sys.exit('export_names: no index %s' % a.index)
    export(a.index, a.out, a.wwise_ids, a.filediver)


if __name__ == '__main__':
    main()
