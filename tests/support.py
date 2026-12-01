"""Shared helpers of the test suite: discovery, reference hashes, tool building, subprocess runners, temp games.

Standard library only. Everything that changes as names are found (games, rule modules, tools, names files) is
discovered at run time here, so a new game, module or tool is tested without editing a test.

Environment:
  STINGRAY_TEST_QUICK=1    skip the slow parts (names-file re-hash, build/vet/PTX tests)
  STINGRAY_TEST_GPU=1      run the GPU tool tests (also needs nvidia-smi on PATH)
  STINGRAY_GPUQ=<exe>      the GPU queue to run GPU tests through (default: bin/gpuq.exe)
  STINGRAY_TEST_BIN=<dir>  take the tool binaries from this folder instead of bin/ or a temp build
  STINGRAY_TEST_NETWORK=1  allow `go build` to download modules (default: GOPROXY=off, a missing module skips)
"""
import atexit
import ctypes
import glob
import gzip
import itertools
import json
import os
import random
import re
import shutil
import struct
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
EXE = '.exe'
PY = sys.executable


def env_flag(name):
    return os.environ.get(name, '').strip().lower() not in ('', '0', 'false', 'no', 'off')


QUICK = env_flag('STINGRAY_TEST_QUICK')
GPU_WANTED = env_flag('STINGRAY_TEST_GPU')
NETWORK = env_flag('STINGRAY_TEST_NETWORK')


def skip_if_quick(what):
    return unittest.skipIf(QUICK, 'STINGRAY_TEST_QUICK=1 skips ' + what)


# ------------------------------------------------------------------------------------------------- discovery

def games():
    """Every games/<id>/ with a game.json (folders starting with _ or . are test or scratch folders)."""
    gd = os.path.join(ROOT, 'games')
    return [d for d in sorted(os.listdir(gd))
            if not d.startswith(('_', '.')) and os.path.isfile(os.path.join(gd, d, 'game.json'))]


def game_dir(game):
    return os.path.join(ROOT, 'games', game)


def rule_modules(game):
    """The rule modules loop/gpuloop.py runs: every .py in games/<id>/rules/ except common.py and __init__.py."""
    d = os.path.join(game_dir(game), 'rules')
    if not os.path.isdir(d):
        return []
    return [f[:-3] for f in sorted(os.listdir(d)) if f.endswith('.py') and f not in ('common.py', '__init__.py')]


def python_modules(game):
    """(relative path, absolute path) of every module under loop/, scripts/, games/<id>/ and games/<id>/rules/."""
    out = []
    for rel in ('loop', 'scripts', 'games/%s' % game, 'games/%s/rules' % game):
        d = os.path.join(ROOT, *rel.split('/'))
        if os.path.isdir(d):
            for f in sorted(os.listdir(d)):
                if f.endswith('.py'):
                    out.append((rel + '/' + f, os.path.join(d, f)))
    return out


def go_module_dirs():
    """Every tools/<tool>/ and games/<id>/tools/<tool>/ folder with a go.mod, as (name, folder)."""
    out = []
    for pat in ('tools/*/go.mod', 'games/*/tools/*/go.mod'):
        for gm in sorted(glob.glob(os.path.join(ROOT, *pat.split('/')))):
            d = os.path.dirname(gm)
            if os.path.basename(os.path.dirname(os.path.dirname(d))) == 'games' or pat.startswith('tools'):
                out.append((os.path.basename(d), d))
    return out


def tool_source_dir(name):
    for pat in (os.path.join(ROOT, 'tools', name), os.path.join(ROOT, 'games', '*', 'tools', name)):
        for d in sorted(glob.glob(pat)):
            if os.path.isfile(os.path.join(d, 'go.mod')):
                return d
    return None


def is_main_package(d):
    for f in glob.glob(os.path.join(d, '*.go')):
        if f.endswith('_test.go'):
            continue
        with open(f, encoding='utf-8', errors='replace') as fh:
            if re.search(r'^package\s+main\b', fh.read(), re.M):
                return True
    return False


def needs_cgo(d):
    for f in glob.glob(os.path.join(d, '*.go')):
        with open(f, encoding='utf-8', errors='replace') as fh:
            if re.search(r'^import\s+"C"', fh.read(), re.M):
                return True
    return False


def local_replaces(d):
    """Folders of the local `replace x => ../y` directives of d/go.mod."""
    out = []
    try:
        with open(os.path.join(d, 'go.mod'), encoding='utf-8') as f:
            text = f.read()
    except OSError:
        return out
    for m in re.finditer(r'=>\s*(\.{1,2}/\S+)', text):
        p = os.path.normpath(os.path.join(d, m.group(1)))
        if os.path.isdir(p):
            out.append(p)
    return out


def tracked_files():
    r = subprocess.run(['git', 'ls-files', '-z'], cwd=ROOT, capture_output=True)
    if r.returncode != 0:
        raise unittest.SkipTest('git ls-files failed (not a git checkout?)')
    return [f for f in r.stdout.decode('utf-8', 'replace').split('\0') if f]


# -------------------------------------------------------------------------------------------- reference hashes
# Written from the published algorithms (Austin Appleby's MurmurHash64A in MurmurHash2.cpp; FNV-1 32 from the FNV
# reference; djb2), deliberately not copied from the repo, so a shared mistake can't hide.

_M64 = (1 << 64) - 1


def ref_murmur64(data, seed=0):
    """MurmurHash64A of bytes (a str is hashed as UTF-8)."""
    if isinstance(data, str):
        data = data.encode('utf-8')
    m, r = 0xc6a4a7935bd1e995, 47
    h = (seed ^ (len(data) * m)) & _M64
    nblocks = len(data) // 8
    for (k,) in struct.iter_unpack('<Q', data[:nblocks * 8]):
        k = (k * m) & _M64
        k ^= k >> r
        k = (k * m) & _M64
        h ^= k
        h = (h * m) & _M64
    tail = data[nblocks * 8:]
    rem = len(data) & 7
    # the C switch with fall-through, case 7 down to case 1
    for i in range(rem - 1, -1, -1):
        h ^= tail[i] << (8 * i)
    if rem:
        h = (h * m) & _M64
    h ^= h >> r
    h = (h * m) & _M64
    h ^= h >> r
    return h


def ref_thin32(data):
    return ref_murmur64(data) >> 32


def ref_fnv1_32(name):
    """Wwise short id: FNV-1 32 of the lowercased name (Python's str.lower, as the repo documents)."""
    h = 0x811c9dc5
    for c in name.lower().encode('utf-8'):
        h = (h * 0x01000193) & 0xFFFFFFFF
        h ^= c
    return h


def ref_dlsum(data):
    """Data-library type-name hash: djb2 (h = h*33 + c from 5381) over the bytes, minus 5381, 32-bit."""
    if isinstance(data, str):
        data = data.encode('utf-8')
    h = 5381
    for c in data:
        h = (h * 33 + c) & 0xFFFFFFFF
    return (h - 5381) & 0xFFFFFFFF


# ----------------------------------------------------------------------------------------------- subprocesses

def py_env(game=None, **extra):
    env = dict(os.environ)
    env['PYTHONIOENCODING'] = 'utf-8'
    env['PYTHONDONTWRITEBYTECODE'] = '1'
    env['PYTHONHASHSEED'] = '0'       # set iteration order fixed, so two runs of a generator emit the same order
    env.pop('STINGRAY_GAME', None)
    if game:
        env['STINGRAY_GAME'] = game
    env.update({k: str(v) for k, v in extra.items()})
    return env


def run(cmd, timeout=120, **kw):
    kw.setdefault('capture_output', True)
    return subprocess.run(cmd, timeout=timeout, **kw)


def run_py(args, game=None, timeout=120, input=None, cwd=ROOT, env=None):
    return subprocess.run([PY] + list(args), cwd=cwd, input=input, capture_output=True, timeout=timeout,
                          env=env or py_env(game))


def kill_tree(p):
    """Kill a Popen and its children (Windows: taskkill /T; the PID is ours)."""
    if p.poll() is not None:
        return
    subprocess.run(['taskkill', '/F', '/T', '/PID', str(p.pid)], capture_output=True)
    try:
        p.kill()
    except OSError:
        pass
    try:
        p.wait(10)
    except subprocess.TimeoutExpired:
        pass


def pid_alive(pid):
    k = ctypes.windll.kernel32
    h = k.OpenProcess(0x1000, False, pid)        # PROCESS_QUERY_LIMITED_INFORMATION
    if not h:
        return False
    code = ctypes.c_ulong()
    ok = k.GetExitCodeProcess(h, ctypes.byref(code))
    k.CloseHandle(h)
    return bool(ok) and code.value == 259     # STILL_ACTIVE


def rmtree(path):
    for _ in range(20):
        if not os.path.exists(path):
            return
        shutil.rmtree(path, ignore_errors=True)
        if os.path.exists(path):
            time.sleep(0.25)


def tempdir(tc, prefix='stingray-test-'):
    d = tempfile.mkdtemp(prefix=prefix)
    tc.addCleanup(rmtree, d)
    return d


def read_bytes(path):
    with open(path, 'rb') as f:
        return f.read()


def write_lines(path, lines):
    """One string per line, `<empty>` for the empty string (the tools' part-file format); str or bytes."""
    with open(path, 'wb') as f:
        for x in lines:
            b = x.encode('utf-8') if isinstance(x, str) else x
            f.write((b or b'<empty>') + b'\n')
    return path


def write_targets(path, hashes, kind='resource', bits=64):
    with open(path, 'w', encoding='utf-8', newline='\n') as f:
        for h in hashes:
            f.write('%s\t%d\t%0*x\n' % (kind, bits, bits // 4, h))
    return path


def read_hits(path, col=2):
    """The name column of a tool's output (kind<TAB>hash<TAB>name ...), as bytes, or set() if no file."""
    if not os.path.exists(path):
        return set()
    out = set()
    with open(path, 'rb') as f:
        for line in f:
            p = line.rstrip(b'\r\n').split(b'\t')
            if len(p) > col:
                out.add(p[col])
    return out


# ---------------------------------------------------------------------------------------------- tool binaries

_lock = threading.Lock()
_tools = {}
_session = []


def session_dir():
    """A temp folder for this test process (tool builds), removed at exit."""
    with _lock:
        if not _session:
            d = tempfile.mkdtemp(prefix='stingray-tests-bin-')
            _session.append(d)
            atexit.register(rmtree, d)
        return _session[0]


def gcc_path():
    g = shutil.which('gcc')
    if g:
        return os.path.dirname(g)
    for d in (os.path.expanduser('~/scoop/apps/gcc/current/bin'),):   # where build.sh also looks
        if os.path.isfile(os.path.join(d, 'gcc' + EXE)):
            return d
    return None


def go_env(cgo=False, tmp=None):
    env = dict(os.environ)
    env['CGO_ENABLED'] = '1' if cgo else '0'
    g = gcc_path()
    if g:
        env['PATH'] = g + os.pathsep + env.get('PATH', '')
    if not NETWORK:
        env['GOPROXY'] = 'off'
        env.setdefault('GOFLAGS', '-mod=mod')
    if tmp:
        os.makedirs(tmp, exist_ok=True)
        env['GOTMPDIR'] = tmp        # like build.sh: link in a folder we own
    return env


def newest_mtime(d):
    t = 0
    for base in [d] + local_replaces(d):
        for dp, _, fn in os.walk(base):
            for f in fn:
                t = max(t, os.path.getmtime(os.path.join(dp, f)))
    return t


def go_build(src, out, timeout=600):
    """`go build -o out .` in src (cgo when the package needs it). Returns (ok, message); raises SkipTest when the
    toolchain is missing (go, or gcc for a cgo tool) or a module would have to be downloaded."""
    if not shutil.which('go'):
        raise unittest.SkipTest('go is not on PATH')
    cgo = needs_cgo(src)
    if cgo and not gcc_path():
        raise unittest.SkipTest('%s needs cgo and gcc is not on PATH' % os.path.basename(src))
    r = run(['go', 'build', '-o', out, '.'], cwd=src, timeout=timeout,
            env=go_env(cgo, os.path.join(session_dir(), 'gotmp')))
    msg = (r.stdout + r.stderr).decode('utf-8', 'replace')
    if r.returncode != 0 and not NETWORK and re.search(r'GOPROXY=off|module lookup disabled|cannot find module', msg):
        raise unittest.SkipTest('%s needs a module download (set STINGRAY_TEST_NETWORK=1): %s'
                                % (os.path.basename(src), msg.strip().splitlines()[-1][:160]))
    return r.returncode == 0, msg


def tool(name):
    """Absolute path of a built tool. Order: $STINGRAY_TEST_BIN/<name>; bin/<name> if it is newer than every file of
    its sources; otherwise a fresh build into this process's temp folder (never into bin/). SkipTest if impossible."""
    with _lock:
        hit = _tools.get(name)
    if isinstance(hit, str):
        return hit
    if isinstance(hit, unittest.SkipTest):
        raise hit
    try:
        path = _locate(name)
    except unittest.SkipTest as e:
        with _lock:
            _tools[name] = e
        raise
    with _lock:
        _tools[name] = path
    return path


def _locate(name):
    pre = os.environ.get('STINGRAY_TEST_BIN')
    if pre:
        p = os.path.abspath(os.path.join(pre, name + EXE))
        if os.path.isfile(p):
            return p
        raise unittest.SkipTest('%s%s is not in STINGRAY_TEST_BIN=%s' % (name, EXE, pre))
    src = tool_source_dir(name)
    if not src:
        raise unittest.SkipTest('no source folder for tool %s' % name)
    b = os.path.join(ROOT, 'bin', name + EXE)
    if os.path.isfile(b) and os.path.getmtime(b) >= newest_mtime(src):
        return b
    out = os.path.join(session_dir(), name + EXE)
    ok, msg = go_build(src, out)
    if not ok:
        raise AssertionError('building %s failed:\n%s' % (name, msg[-2000:]))
    return out


# ------------------------------------------------------------------------------------------------------- GPU

def gpuq_path():
    return os.path.abspath(os.environ.get('STINGRAY_GPUQ') or os.path.join(ROOT, 'bin', 'gpuq' + EXE))


def gpu_skip_reason():
    if not GPU_WANTED:
        return 'GPU tests run only with STINGRAY_TEST_GPU=1'
    if not shutil.which('nvidia-smi'):
        return 'nvidia-smi is not on PATH'
    if not os.path.isfile(gpuq_path()):
        return 'no GPU queue at %s (set STINGRAY_GPUQ)' % gpuq_path()
    return None


GPU_STATS = []      # (tool, seconds) of every GPU run, for the summary


def run_gpu(exe, args, timeout=300, label=None):
    """<gpuq> -max-min 1 <exe> <args>: through the shared queue, one-minute limit (the timeout covers queue wait)."""
    t0 = time.time()
    r = subprocess.run([gpuq_path(), '-max-min', '1', os.path.abspath(exe)] + list(args), capture_output=True,
                       timeout=timeout)
    GPU_STATS.append((label or os.path.basename(exe), time.time() - t0))
    return r


# ----------------------------------------------------------------------------------------- products and batches

def expand(parts):
    for t in itertools.product(*parts):
        yield ''.join(t)


def product_size(parts):
    n = 1
    for p in parts:
        n *= len(p)
    return n


def parse_batch(path, max_bytes=None):
    """Complete products of a `namehash batch` file (loop/rulelib.py Emit): a line \\x01 ends a part, \\x02 a product,
    `<empty>` is the empty string. Returns (products, complete) where complete says the whole file was read."""
    products, parts, cur = [], [], []
    size = os.path.getsize(path)
    limit = size if max_bytes is None else min(size, max_bytes)
    with open(path, 'rb') as f:
        data = f.read(limit)
    complete = limit == size
    lines = data.split(b'\n')
    if not complete or (lines and lines[-1] != b''):
        lines = lines[:-1]            # a cut last line
    else:
        lines = lines[:-1]
    for raw in lines:
        if raw == b'\x01':
            parts.append(cur)
            cur = []
        elif raw == b'\x02':
            parts.append(cur)
            products.append(parts)
            parts, cur = [], []
        else:
            s = raw.decode('utf-8', 'surrogateescape')
            cur.append('' if s == '<empty>' else s)
    return products, complete and not parts and not cur


def in_product(s, parts, i=0):
    """True if s is a concatenation of one string from each of parts[i:] (parts as sets)."""
    if i == len(parts) - 1:
        return s in parts[i]
    p = parts[i]
    if '' in p and in_product(s, parts, i + 1):
        return True
    for k in range(1, len(s) + 1):
        if s[:k] in p and in_product(s[k:], parts, i + 1):
            return True
    return False


# --------------------------------------------------------------------------------------------- names checking

def check_index(path, rejected_path=None, limit=20):
    """Problems of a names index (kind<TAB>hash<TAB>name<TAB>source): malformed lines, a hash that doesn't match its
    name (murmur64 or thin32), a (kind, hash) twice, a rejected name present. Returns a list of strings."""
    probs, seen, entries = [], {}, set()
    with open(path, encoding='utf-8', newline='') as f:
        for i, line in enumerate(f, 1):
            if len(probs) >= limit:
                break
            if line.startswith('#') or not line.strip():
                continue
            p = line.rstrip('\n').split('\t')
            if line.endswith('\r\n') or '\r' in line:
                probs.append('line %d: carriage return' % i)
                continue
            if len(p) < 3:
                probs.append('line %d: fewer than 3 fields: %r' % (i, line[:120]))
                continue
            kind, hx, name = p[0], p[1], p[2]
            width = {'murmur64': 16, 'thin32': 8}.get(kind)
            if width is None:
                probs.append('line %d: unknown kind %r' % (i, kind))
                continue
            if not re.fullmatch('[0-9a-f]{%d}' % width, hx):
                probs.append('line %d: hash %r is not %d lowercase hex digits' % (i, hx, width))
                continue
            h = int(hx, 16)
            got = ref_murmur64(name)
            if kind == 'thin32':
                got >>= 32
            if got != h:
                probs.append('line %d: %s %s does not hash to %s (it hashes to %0*x)' % (i, kind, name, hx, width, got))
            key = (kind, h)
            if key in seen:
                probs.append('line %d: %s %s already on line %d' % (i, kind, hx, seen[key]))
            seen[key] = i
            entries.add((kind, hx, name))
    if rejected_path and os.path.exists(rejected_path):
        with open(rejected_path, encoding='utf-8') as f:
            for i, line in enumerate(f, 1):
                if line.startswith('#') or not line.strip():
                    continue
                p = line.rstrip('\n').split('\t')
                if len(p) >= 3 and (p[0], p[1], p[2]) in entries:
                    probs.append('rejected.tsv line %d: %s %s %s is in the index' % (i, p[0], p[1], p[2]))
    return probs


def read_index(path):
    """{(kind, hash hex): name} of an index file."""
    out = {}
    with open(path, encoding='utf-8') as f:
        for line in f:
            if line.startswith('#') or not line.strip():
                continue
            p = line.rstrip('\n').split('\t')
            if len(p) >= 3:
                out[(p[0], p[1])] = p[2]
    return out


# ----------------------------------------------------------------------------------------------- a temp game

_GAME_COUNTER = itertools.count()
_RULE_WRAPPER = '''import os, sys
_d = os.path.dirname(os.path.abspath(__file__))
while not os.path.isfile(os.path.join(_d, 'loop', 'paths.py')):
    _d = os.path.dirname(_d)
sys.path.insert(0, os.path.join(_d, 'loop'))
import paths  # noqa: E402,F401
import generic_rules  # noqa: E402

if __name__ == '__main__':
    generic_rules.main()
'''
TYPE_UNIT = ref_murmur64('unit')


def cleanup_stale_test_games():
    """Remove games/_testgame_<pid>_* and work/_testgame_<pid>_* left by a test process that is gone."""
    for base in (os.path.join(ROOT, 'games'), os.path.join(ROOT, 'work')):
        for d in glob.glob(os.path.join(base, '_testgame_*')):
            m = re.match(r'_testgame_(\d+)_', os.path.basename(d))
            if m and int(m.group(1)) != os.getpid() and not pid_alive(int(m.group(1))):
                rmtree(d)


class TempGame:
    """A throwaway game: games/_testgame_<pid>_<n>/ and work/_testgame_<pid>_<n>/ (loop/paths.py only knows
    games/<id>/ under the repo, so the game has to live there). Both folders are removed by close(), which callers
    register with addCleanup right after creating it, so they go even when the test fails.

    known:     names in names/index.tsv (murmur64)
    unnamed:   names whose hashes are in the resource list but not in the index (plants)
    decoys:    number of random unnamed hashes added to the resource list
    rejected:  names written to names/rejected.tsv"""

    def __init__(self, known, unnamed=(), decoys=20, rejected=(), seed=1):
        cleanup_stale_test_games()
        self.id = '_testgame_%d_%d' % (os.getpid(), next(_GAME_COUNTER))
        self.dir = os.path.join(ROOT, 'games', self.id)
        self.work = os.path.join(ROOT, 'work', self.id)
        try:
            os.makedirs(os.path.join(self.dir, 'names'))
            os.makedirs(os.path.join(self.dir, 'rules'))
            os.makedirs(os.path.join(self.work, 'snapshot'))
            with open(os.path.join(self.dir, 'game.json'), 'w', encoding='utf-8') as f:
                json.dump({'id': self.id, 'title': 'test game', 'engine': 'Stingray', 'build': '1',
                           'install_default': '', 'data_subdir': 'data', 'executables': [], 'scan_install': False,
                           'string_dirs': [], 'path_roots': ['content'], 'mirror_dirs': []}, f, indent=1)
            with open(os.path.join(self.dir, 'rules', 'generic.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(_RULE_WRAPPER)
            self.index = os.path.join(self.dir, 'names', 'index.tsv')
            self.rejected = os.path.join(self.dir, 'names', 'rejected.tsv')
            with open(self.index, 'w', encoding='utf-8', newline='\n') as f:
                f.write('# kind\thash\tname\tsource\n')
                for n in sorted(known):
                    f.write('murmur64\t%016x\t%s\ttest\n' % (ref_murmur64(n), n))
            with open(self.rejected, 'w', encoding='utf-8', newline='\n') as f:
                f.write('# kind\thash\tname\treason\n')
                for n in rejected:
                    f.write('murmur64\t%016x\t%s\ttest: rejected\n' % (ref_murmur64(n), n))
            rng = random.Random(seed)
            names = [ref_murmur64(n) for n in list(known) + list(unnamed)]
            names += [rng.getrandbits(64) for _ in range(decoys)]
            with gzip.open(os.path.join(self.work, 'snapshot', 'resources.tsv.gz'), 'wt', encoding='utf-8',
                           newline='\n') as f:
                f.write('type\tname\tsha1_main\tsha1_stream\tsha1_gpu\tsize_main\tsize_stream\tsize_gpu\tarchives\n')
                for h in names:
                    f.write('%016x\t%016x\t-\t-\t-\t0\t0\t0\t-\n' % (TYPE_UNIT, h))
        except BaseException:
            self.close()
            raise

    def close(self):
        rmtree(self.dir)
        rmtree(self.work)

    def py(self, args, timeout=120, input=None):
        return run_py(args, game=self.id, timeout=timeout, input=input)
