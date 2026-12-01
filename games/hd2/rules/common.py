"""Shared helpers for the Helldivers 2 rule modules (keep small; add, don't rewrite).

The game-independent part (known names, Emit, split) is loop/rulelib.py and is re-exported here, so the modules keep
their `from common import ...` lines. This file adds what needs the Helldivers 2 install: reslist and resdump.
"""
import os as _os, sys as _sys  # noqa: E401
_d = _os.path.dirname(_os.path.abspath(__file__))
while not _os.path.isfile(_os.path.join(_d, 'loop', 'paths.py')):
    _d = _os.path.dirname(_d)
_sys.path.insert(0, _os.path.join(_d, 'loop'))
import paths  # noqa: E402
import os  # noqa: E402
import subprocess  # noqa: E402
import sys  # noqa: E402

import collections.abc  # noqa: E402

import rulelib  # noqa: E402
from rulelib import CONTEXT, KNOWN_FILES, WORK, load_known, murmur64, split, type_hash  # noqa: E402,F401


def ordered(p):
    """A set or dict given as a candidate list, sorted: their iteration order changes with the hash seed of each run
    (PYTHONHASHSEED), and the output (gen lines, gen-batch products, big part files) must not. Lists, tuples and
    generators keep their order."""
    return sorted(p) if isinstance(p, (collections.abc.Set, collections.abc.Mapping)) else p


def most_common(counter, n=None):
    """counter.most_common(n) with ties broken by key. Counter.most_common keeps ties in insertion order, and a
    counter filled while iterating a set gets its keys in hash-seed order: the cut-off at n would pick different keys
    from run to run."""
    return sorted(counter.items(), key=lambda kv: (-kv[1], kv[0]))[:n]


class Emit(rulelib.Emit):
    """rulelib.Emit with set / dict parts sorted (ordered()), so the same rules give the same bytes on every run."""
    def product(self, *parts):
        super().product(*[ordered(p) for p in parts])

    def lines(self, it):
        super().lines(ordered(it))


ROOT = paths.ROOT
DATA_DIR = os.environ.get('HD2_DATA', os.path.join(paths.INSTALL, 'data'))
TOOLS = paths.BIN
SNAPSHOT_RES = paths.RESOURCES


def snapshot_build(snapshot=None):
    """The build id of a snapshot: its build.json "build" (written by build_snapshot.py), else game.json's build."""
    import json
    try:
        b = json.load(open(os.path.join(snapshot or paths.SNAPSHOT, 'build.json'), encoding='utf-8')).get('build')
        if b:
            return str(b)
    except (OSError, ValueError):
        pass
    return paths.BUILD


def record_cache(build=None, who='rules'):
    """The newest record cache of a build: work/<game>/datalib-records/cache/<build>.*.json.gz (build: the snapshot's,
    see snapshot_build). Exits with a clear message (not an IndexError) when there is none."""
    import glob
    build = str(build or snapshot_build())
    fs = sorted(glob.glob(os.path.join(paths.RECORD_CACHE, build + '.*.json.gz')), key=os.path.getmtime)
    if not fs:
        sys.exit('%s: no record cache for build %s in %s (run `python games/hd2/extract.py --only records`)'
                 % (who, build, paths.RECORD_CACHE))
    return fs[-1]


def datalib_decode(datalib, out, files, who='rules', quiet=False):
    """Decode data-library tables with games/hd2/datalib_decode.py into out/<file>.json. Exits non-zero with the
    decoder's message when it fails, so a broken decode never leaves the caller reading stale or missing files."""
    if not os.path.isfile(os.path.join(datalib, 'dl_library.dl_typelib')):
        sys.exit('%s: no data library in %s (run `python games/hd2/extract.py --only datalib`)' % (who, datalib))
    cmd = [sys.executable, os.path.join(paths.GAME_DIR, 'datalib_decode.py'), 'decode', '--datalib', datalib,
           '--out', out]
    for f in files:
        cmd += ['--file', f]
    r = subprocess.run(cmd, capture_output=True, text=True)
    if r.returncode != 0:
        sys.stderr.write(r.stdout[-2000:] + r.stderr[-2000:])
        sys.exit('%s: datalib_decode.py failed (exit %d) for %s' % (who, r.returncode, ', '.join(files)))
    if not quiet and r.stdout:
        sys.stdout.write(r.stdout)


def have_install():
    """The game install and the resource tools are here (not so on a box that only holds the snapshot)."""
    return os.path.isdir(DATA_DIR) and os.path.exists(os.path.join(TOOLS, 'reslist.exe'))


def reslist(types):
    """[(name hex, type hex)] of every resource of the given types in the install (bin/reslist.exe). Without an
    install: the same list from the build snapshot's resources.tsv.gz, in the same order (by name)."""
    if not have_install():
        import gzip
        want, out = set(types), []
        with gzip.open(SNAPSHOT_RES, 'rt', encoding='utf-8') as f:
            next(f)
            for line in f:
                t, n = line.split('\t', 2)[:2]
                if t in want:
                    out.append((n, t))
        return sorted(out)
    out = subprocess.run([os.path.join(TOOLS, 'reslist.exe'), DATA_DIR] + list(types), capture_output=True,
                         text=True, check=True).stdout
    return [tuple(l.split()) for l in out.splitlines() if l.strip()]


def resdump(items, out_dir):
    """Dump the main data of [(name hex, type hex)] into out_dir/<name>.<type> (bin/resdump.exe, read-only).
    Without an install nothing can be dumped: callers work from what their cache already holds (said on stderr)."""
    os.makedirs(out_dir, exist_ok=True)
    if not have_install():
        sys.stderr.write('resdump: no game install here, %d resources not read (cache: %s)\n' % (len(items), out_dir))
        return
    inp = ''.join('%s %s\n' % it for it in items)
    subprocess.run([os.path.join(TOOLS, 'resdump.exe'), DATA_DIR, out_dir], input=inp, text=True,
                   capture_output=True, check=True)


def strip_m(b):
    return b[2:] if b.startswith('m_') else b
