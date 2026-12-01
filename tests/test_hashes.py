"""Hash implementations: every Python and Go implementation in the repo against fixed vectors and one reference.

The reference (tests/support.py) is written from the published algorithms and pinned here by fixed vectors, some of
them stated elsewhere in the repo or by the FNV reference. Python implementations are discovered (any top-level
`murmur64`, `thin32`, `fnv1_32`, `dlsum` or `*_hex` variant in loop/, scripts/, games/<id>/, games/<id>/rules/); the
Go tools are driven through their command lines.
"""
import ast
import json
import os
import random
import unittest

from . import support as S

# fixed known answers: (input, murmur64, fnv1_32 of the lowercase input, dlsum)
VECTORS = [
    ('', 0x0000000000000000, 0x811c9dc5, 0x00000000),
    ('a', 0x071717d2d36b6b11, 0x050c5d7e, 0x0002a101),
    ('ab', 0x62be85b2fe53d1f8, 0x70772d38, 0x00596223),
    ('abc', 0x9cc9c33498a95efb, 0x439c2f4b, 0x0b884786),
    ('abcdefgh', 0xafdb0257ff41aa98, 0xe2a37115, 0x66a98aa4),
    ('abcdefghi', 0xc9b9d84356146ac2, 0xdc4b0466, 0x3bdd802d),
    ('abcdefghijklmnopq', 0x0f996a806d240427, 0x222d2a2e, 0xfaa9e799),
    ('content/fac_helldivers/armor/torso', 0x1be219cfc246bbb5, 0x9a8e69c8, 0xc940705b),
    ('café', 0x5f7a16b901085d2a, 0x6683d371, 0x0f356176),
    ('日本語', 0x87a529fdb80c51a3, 0xcd76b2f3, 0xb5f36780),
    ('Unit', 0xff5c14f58fa0359c, 0x4dbb220f, 0x7c8d78a0),
    ('foobar', None, 0x31f0b262, None),                                  # FNV reference vector
    ('achievement_entry_definition', 0xa02896b5e8ae1c98, None, None),     # a data-library type name
    ('action/Land_Heavy', 0x5a5d397f6ec8a371, None, None),                # tools/namehash test
]
THIN_VECTORS = [('nospawn', 0x7a8770c8), ('head', 0x8c5570c9)]
BYTE_VECTORS = [(b'\xff', 0x35a929b9e9362122, 0x0002a19f),
                (b'\x80\x81\x82\x83\x84\x85\x86\x87\x88', 0xbf2bf1fd64ff39fd, 0x8fc7bcc4)]

ALPHA = 'abcdefghijklmnopqrstuvwxyz0123456789_/'


def ascii_inputs():
    rng = random.Random(7)
    out = ['', 'Unit', 'content/fac_helldivers/armor/torso']
    out += [''.join(rng.choice(ALPHA) for _ in range(n)) for n in range(1, 18)]           # every tail length, twice
    out += [''.join(rng.choice(ALPHA) for _ in range(n)) for n in (24, 31, 32, 33, 63, 64, 65, 255, 256, 300)]
    out += ['Mixed_Case/Path_%d' % n for n in range(3)] + ['a b c', 'x.y-z:w']
    return out


NON_ASCII = ['café', '日本語', 'naïve_été_01', 'emoji_\U0001f600', 'ÉCOLE_Ж']
RAW_BYTES = [b'\xff', b'\x80\x81\x82\x83\x84\x85\x86\x87\x88', bytes(range(128, 256))[:40], b'abc\xfe\xfd',
             bytes(range(1, 9)) + b'\xff' * 9]
FUNC_NAMES = ('murmur64', 'thin32', 'fnv1_32', 'dlsum')


def ref(fn, s):
    return {'murmur64': S.ref_murmur64, 'thin32': S.ref_thin32, 'fnv1_32': S.ref_fnv1_32, 'dlsum': S.ref_dlsum}[fn](s)


class ReferenceVectors(unittest.TestCase):
    def test_reference_matches_fixed_vectors(self):
        for s, m, f, d in VECTORS:
            with self.subTest(s=s):
                if m is not None:
                    self.assertEqual(S.ref_murmur64(s), m)
                    self.assertEqual(S.ref_thin32(s), m >> 32)
                if f is not None:
                    self.assertEqual(S.ref_fnv1_32(s), f)
                if d is not None:
                    self.assertEqual(S.ref_dlsum(s), d)
        for s, t in THIN_VECTORS:
            self.assertEqual(S.ref_thin32(s), t)
        for b, m, d in BYTE_VECTORS:
            self.assertEqual(S.ref_murmur64(b), m)
            self.assertEqual(S.ref_dlsum(b), d)

    def test_reference_seed_and_lengths(self):
        # the seed enters the start state; every tail length gives a different value (no length collapses)
        self.assertNotEqual(S.ref_murmur64(b'abc', 1), S.ref_murmur64(b'abc', 0))
        vals = {S.ref_murmur64(b'a' * n) for n in range(0, 40)}
        self.assertEqual(len(vals), 40)


# ------------------------------------------------------------------------------------------ Python implementations

def discover_python_impls():
    """[(relative file, game to import it under, [function names])]."""
    out = []
    gs = S.games()
    default = 'hd2' if 'hd2' in gs else (gs[0] if gs else None)
    seen = set()
    for g in gs or [None]:
        for rel, path in S.python_modules(g or default):
            if rel in seen:
                continue
            seen.add(rel)
            try:
                with open(path, encoding='utf-8') as f:
                    tree = ast.parse(f.read())
            except SyntaxError:
                continue          # the import test reports it
            fns = [n.name for n in tree.body if isinstance(n, ast.FunctionDef)
                   and (n.name in FUNC_NAMES or (n.name.endswith('_hex') and n.name[:-4] in FUNC_NAMES))]
            if fns:
                game = rel.split('/')[1] if rel.startswith('games/') else default
                out.append((rel, game, fns))
    return out


_RUNNER = r'''
import importlib.util, json, os, sys
req = json.loads(sys.stdin.buffer.read().decode('utf-8'))
p = req['path']
sys.argv = [p]
sys.path.insert(0, os.path.dirname(p))
name = os.path.splitext(os.path.basename(p))[0]
spec = importlib.util.spec_from_file_location(name, p)
m = importlib.util.module_from_spec(spec)
sys.modules[name] = m
spec.loader.exec_module(m)
res = {}
for fn in req['funcs']:
    f = getattr(m, fn)
    vals = []
    for s in req['inputs']:
        try:
            v = f(s)
            vals.append(int(v, 16) if isinstance(v, str) else int(v))
        except Exception as e:
            vals.append('error: %s: %s' % (type(e).__name__, e))
    res[fn] = vals
sys.stdout.buffer.write(json.dumps(res).encode('utf-8'))
'''


def call_impl(rel, game, funcs, inputs):
    path = os.path.join(S.ROOT, *rel.split('/'))
    r = S.run_py(['-c', _RUNNER], game=game, timeout=120,
                 input=json.dumps({'path': path, 'funcs': funcs, 'inputs': inputs}).encode('utf-8'))
    if r.returncode != 0:
        raise AssertionError('%s did not run: %s' % (rel, r.stderr.decode('utf-8', 'replace')[-1500:]))
    return json.loads(r.stdout.decode('utf-8'))


class PythonImplementations(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.impls = discover_python_impls()
        cls.results = {}
        inputs = ascii_inputs() + NON_ASCII + [v[0] for v in VECTORS]
        cls.inputs = inputs
        for rel, game, fns in cls.impls:
            try:
                cls.results[rel] = call_impl(rel, game, fns, inputs)
            except AssertionError as e:
                cls.results[rel] = e

    def test_known_implementations_are_discovered(self):
        # a sanity check of the discovery itself: the documented homes of the hashes must be found
        rels = {r: fns for r, _, fns in self.impls}
        self.assertIn('loop/hashlookup.py', rels)
        for fn in FUNC_NAMES:
            self.assertIn(fn, rels['loop/hashlookup.py'], 'loop/hashlookup.py is the one home of every hash function')

    def check(self, fns, inputs, base=None):
        for rel, game, have in self.impls:
            res = self.results[rel]
            for fn in have:
                kind = fn[:-4] if fn.endswith('_hex') else fn
                if kind not in fns:
                    continue
                with self.subTest(impl=rel, func=fn):
                    if isinstance(res, Exception):
                        raise res
                    vals = dict(zip(self.inputs, res[fn]))
                    bad = [(s, vals[s], ref(kind, s)) for s in inputs if vals[s] != ref(kind, s)]
                    self.assertFalse(bad, '%s.%s differs from the reference on %d inputs, e.g. %r' %
                                     (rel, fn, len(bad), bad[:3]))

    def test_ascii(self):
        self.check(FUNC_NAMES, [s for s in self.inputs if s.isascii()])

    def test_non_ascii_murmur_thin_fnv(self):
        self.check(('murmur64', 'thin32', 'fnv1_32'), [s for s in self.inputs if not s.isascii()])

    def test_non_ascii_dlsum(self):
        self.check(('dlsum',), [s for s in self.inputs if not s.isascii()])

    def test_hashlookup_cli_hash_and_dlsum(self):
        # `hashlookup.py hash` prints murmur64, its LE bytes, thin32 and dlsum; `dlsum` prints dlsum
        names = ['achievement_entry_definition', 'content/fac_helldivers/armor/torso', 'café']
        script = os.path.join(S.ROOT, 'loop', 'hashlookup.py')
        r = S.run_py([script, 'hash'] + names)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        out = r.stdout.decode('utf-8')
        for n in names:
            m = S.ref_murmur64(n)
            self.assertIn('murmur64 0x%016x' % m, out, n)
            self.assertIn('LE bytes %s' % m.to_bytes(8, 'little').hex(), out, n)
            self.assertIn('thin32   0x%08x' % S.ref_thin32(n), out, n)
            self.assertIn('dlsum    0x%08x' % S.ref_dlsum(n), out, n)
        r = S.run_py([script, 'dlsum'] + names)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        for n in names:
            self.assertIn('0x%08x  %s' % (S.ref_dlsum(n), n), r.stdout.decode('utf-8'))


class HashlookupSearch(unittest.TestCase):
    """`hashlookup.py find` / `grep` on a temp game: the repo's index and the public lists are both searched, and
    each hit says which file it came from."""
    SCRIPT = os.path.join(S.ROOT, 'loop', 'hashlookup.py')
    MINE = 'content/fx/lookup_mine_01'
    PUB = 'content/fx/lookup_public_02'

    def setUp(self):
        self.g = S.TempGame([self.MINE])
        self.addCleanup(self.g.close)

    def run_cli(self, *args):
        r = self.g.py([self.SCRIPT] + list(args))
        return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')

    def test_index_only(self):
        code, out, err = self.run_cli('find', '0x%016x' % S.ref_murmur64(self.MINE))
        self.assertEqual(code, 0, err)
        self.assertIn(self.MINE, out)
        self.assertIn('names/index.tsv', out)
        self.assertIn('public lists', err)          # says the public lists are missing, doesn't stop
        code, out, err = self.run_cli('grep', 'lookup_mine')
        self.assertEqual(code, 0, err)
        self.assertIn(self.MINE, out)
        le = S.ref_murmur64(self.MINE).to_bytes(8, 'little').hex()
        code, out, _ = self.run_cli('find', le, '--le')
        self.assertIn(self.MINE, out)

    def test_index_and_public(self):
        pub = os.path.join(self.g.work, 'public')
        os.makedirs(pub)
        with open(os.path.join(pub, 'name-hashes.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('# kind\thash\tname\tsource\n')
            f.write('murmur64\t%016x\t%s\tsomeone/list\n' % (S.ref_murmur64(self.PUB), self.PUB))
            f.write('murmur64\t%016x\t%s\tsomeone/list\n' % (S.ref_murmur64(self.MINE), self.MINE))
        code, out, err = self.run_cli('find', '%016x' % S.ref_murmur64(self.PUB), '%016x' % S.ref_murmur64(self.MINE))
        self.assertEqual(code, 0, err)
        lines = out.splitlines()
        pub_line = [l for l in lines if self.PUB in l]
        mine_line = [l for l in lines if self.MINE in l]
        self.assertEqual(len(pub_line), 1, out)
        self.assertEqual(len(mine_line), 1, out)          # one line per name, every file that has it
        self.assertIn('public lists: someone/list', pub_line[0])
        self.assertNotIn('index.tsv', pub_line[0])
        self.assertIn('index.tsv', mine_line[0])
        self.assertIn('public lists', mine_line[0])
        code, out, _ = self.run_cli('grep', 'lookup_')
        self.assertIn(self.PUB, out)
        self.assertIn(self.MINE, out)
        code, out, _ = self.run_cli('find', '%016x' % (S.ref_murmur64(self.PUB) ^ 1))
        self.assertIn('no match', out)


# ---------------------------------------------------------------------------------------------- Go tools (CLI)

def go_inputs(max_len=None, allow_empty=True, allow_edge_space=True):
    """Byte strings for the line-based tools: no newline or CR; optionally no empty or space-edged strings."""
    out = [s.encode('utf-8') for s in ascii_inputs() + NON_ASCII] + RAW_BYTES
    out += [b'x' * n for n in (1000, 4000)]
    if max_len is not None:
        out = [b for b in out if len(b) <= max_len]
    if not allow_empty:
        out = [b for b in out if b]
    if not allow_edge_space:
        out = [b for b in out if b == b.strip()]
    out = list(dict.fromkeys(out))
    return out


def short(b, n=40):
    r = repr(b)
    return r if len(r) <= n else '%s...(%d bytes)' % (r[:n], len(b))


def read_bytes_lines(path):
    with open(path, 'rb') as f:
        return f.read().splitlines()


class GoToolHashes(unittest.TestCase):
    def found(self, out_lines, col_name, col_hash=None):
        res = {}
        for line in out_lines:
            p = line.rstrip(b'\r\n').split(b'\t')
            if len(p) > col_name:
                res[p[col_name]] = p[col_hash] if col_hash is not None else True
        return res

    def assert_all(self, inputs, got, want_hash, width):
        missing = [b for b in inputs if b not in got]
        if missing:
            self.fail('%d of %d not reported, e.g. %s' % (len(missing), len(inputs), ', '.join(short(b) for b in missing[:6])))
        for b in inputs:
            if got[b] is not True:
                self.assertEqual(int(got[b], 16), want_hash(b), b)
                self.assertEqual(len(got[b]), width, b)

    def test_hashprobe_murmur64(self):
        exe = S.tool('hashprobe')
        d = S.tempdir(self)
        inputs = go_inputs()
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(b) for b in inputs])
        r = S.run([exe, tf], input=b''.join(b + b'\n' for b in inputs), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_all(inputs, self.found(r.stdout.splitlines(), 2, 1), S.ref_murmur64, 16)

    def test_hashprobe_thin32(self):
        exe = S.tool('hashprobe')
        d = S.tempdir(self)
        inputs = go_inputs()
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_thin32(b) for b in inputs], bits=32)
        r = S.run([exe, tf, '-thin'], input=b''.join(b + b'\n' for b in inputs), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_all(inputs, self.found(r.stdout.splitlines(), 2, 1), S.ref_thin32, 8)

    def test_namehash_product(self):
        exe = S.tool('namehash')
        d = S.tempdir(self)
        inputs = go_inputs(allow_edge_space=False)      # part lines are whitespace-trimmed
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(b) for b in inputs])
        part = S.write_lines(os.path.join(d, 'p.txt'), inputs)
        out = os.path.join(d, 'hits.tsv')
        r = S.run([exe, 'product', tf, out, '2', part], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_all(inputs, self.found(read_bytes_lines(out), 2, 1), S.ref_murmur64, 16)

    def test_cpuprod(self):
        exe = S.tool('cpuprod')
        d = S.tempdir(self)
        inputs = go_inputs(max_len=255, allow_empty=False)  # hash 0 (the empty name) is never a target; lines <= 255
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(b) for b in inputs])
        part = S.write_lines(os.path.join(d, 'p.txt'), inputs)
        out = os.path.join(d, 'hits.tsv')
        r = S.run([exe, tf, out, part], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_all(inputs, self.found(read_bytes_lines(out), 2, 1), S.ref_murmur64, 16)

    def mitm(self, inputs, side):
        exe = S.tool('mitm')
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(b) for b in inputs])
        p = S.write_lines(os.path.join(d, 'p.txt'), inputs)
        e = S.write_lines(os.path.join(d, 'e.txt'), [''])
        out = os.path.join(d, 'hits.tsv')
        r = S.run([exe, tf, out] + ([p, e] if side == 'prefix' else [e, p]), timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assert_all(inputs, self.found(read_bytes_lines(out), 2, 1), S.ref_murmur64, 16)

    def test_mitm_inputs_as_suffixes(self):
        self.mitm(go_inputs(allow_empty=False), 'suffix')

    def test_mitm_inputs_as_prefixes(self):
        self.mitm([b for b in go_inputs(allow_empty=False) if len(b) % 8], 'prefix')

    # Guards against mitm missing a candidate whose suffix is the empty string and whose length is a multiple of 8
    # (a short-suffix table entry that undoes a tail multiply such a name never had).
    def test_mitm_block_aligned_prefix_with_empty_suffix(self):
        self.mitm([b for b in go_inputs(allow_empty=False) if len(b) % 8 == 0], 'prefix')

    def test_lockey_thin32(self):
        exe = S.tool('lockey')
        d = S.tempdir(self)
        inputs = go_inputs(allow_empty=False)
        with open(os.path.join(d, 'pairs.tsv'), 'wb') as f:
            for i, b in enumerate(inputs):
                f.write(b'%08x\t%08x\tL%d\n' % (S.ref_thin32(b), S.ref_thin32(b + b'_desc'), i))
        part = S.write_lines(os.path.join(d, 'p.txt'), inputs)
        r = S.run([exe, os.path.join(d, 'pairs.tsv'), '', '', '_desc', '2', part], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {}
        for line in r.stdout.splitlines():
            lab, _, core = line.rstrip(b'\r').partition(b'\t')
            got[core] = lab
        for i, b in enumerate(inputs):
            self.assertEqual(got.get(b), b'L%d' % i, b)

    def test_fnvmitm_fnv1_32(self):
        exe = S.tool('fnvmitm')
        d = S.tempdir(self)
        strs = [s for s in ascii_inputs() + NON_ASCII if s and s == s.strip()]
        tf = os.path.join(d, 't.txt')
        with open(tf, 'w') as f:
            f.write(''.join('0x%08x\n' % S.ref_fnv1_32(s) for s in strs))
        e = S.write_lines(os.path.join(d, 'e.txt'), [''])
        p = S.write_lines(os.path.join(d, 'p.txt'), strs)
        out = os.path.join(d, 'hits.tsv')
        r = S.run([exe, '-nopair', tf, out, e, p], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = {}
        for line in read_bytes_lines(out):
            q = line.split(b'\t')
            got[q[2].decode('utf-8')] = int(q[1], 16)
        for s in strs:
            self.assertEqual(got.get(s.lower()), S.ref_fnv1_32(s), s)

    def test_namehash_go_test(self):
        # tools/namehash's own known-answer test, when go is here (the build tests run every package's go test)
        if not S.shutil.which('go'):
            self.skipTest('go is not on PATH')
        r = S.run(['go', 'test', '-run', 'TestKnown', '.'], cwd=S.tool_source_dir('namehash'), timeout=300,
                  env=S.go_env(False, os.path.join(S.session_dir(), 'gotmp')))
        self.assertEqual(r.returncode, 0, (r.stdout + r.stderr).decode('utf-8', 'replace'))
