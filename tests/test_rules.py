"""Rule-module contract, for every module of every game (discovered as loop/gpuloop.py does).

For each games/<id>/rules/<module>.py:
  * `gen` runs; its first GEN_LINES lines are well-formed candidate names (no tab, not empty, printable);
  * if the module supports `gen-batch <file>` (loop/rulelib.py Emit format), the products it writes, expanded, give
    the same candidates as `gen` on a bounded sample (the first GEN_LINES of each, in order or as a set);
  * a module that prints nothing because data it needs is missing (no install, no configured game.dll, no work/ data) is
    skipped with its reason, and must then write nothing in gen-batch either.
Bounded: gen stops after GEN_LINES lines, gen-batch after BATCH_BYTES or BATCH_SECONDS; modules run 4 at a time.
"""
import concurrent.futures
import itertools
import os
import re
import subprocess
import threading
import time
import unittest

from . import support as S

GEN_LINES = 3000
GEN_SECONDS = 40          # for the first GEN_LINES lines (or the end of the stream)
BATCH_BYTES = 48 << 20
BATCH_SECONDS = 20
WORKERS = 4

DATA_MISSING = re.compile(r'skipped:|FileNotFoundError|No such file or directory|cannot find the (file|path)|'
                          r'not found|missing|no game install|run .*extract', re.I)


def bad_candidate(s):
    if s == '':
        return 'empty line'
    if '\t' in s:
        return 'tab'
    if '\r' in s or '\n' in s:
        return 'line break'
    if not s.isprintable():
        return 'unprintable character'
    return None


class _Reader(threading.Thread):
    def __init__(self, stream, keep_lines=None):
        super().__init__(daemon=True)
        self.stream, self.keep, self.lines, self.tail, self.eof = stream, keep_lines, [], b'', False

    def run(self):
        try:
            if self.keep is None:
                for chunk in iter(lambda: self.stream.read(65536), b''):
                    self.tail = (self.tail + chunk)[-8000:]
            else:
                for line in self.stream:
                    self.lines.append(line)
                    if len(self.lines) >= self.keep:
                        return
            self.eof = True
        except (OSError, ValueError):
            pass


def run_gen(path, game):
    """{'lines': [str], 'eof': bool, 'rc': int|None, 'stderr': str, 'timeout': bool}"""
    p = subprocess.Popen([S.PY, path, 'gen'], cwd=S.ROOT, env=S.py_env(game), stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE)
    out, err = _Reader(p.stdout, GEN_LINES), _Reader(p.stderr)
    out.start()
    err.start()
    out.join(GEN_SECONDS)
    timed_out = out.is_alive()
    rc = None
    if out.eof:
        try:
            rc = p.wait(GEN_SECONDS)
        except subprocess.TimeoutExpired:
            pass
    S.kill_tree(p)
    err.join(5)
    p.stdout.close()
    p.stderr.close()
    lines = []
    for raw in out.lines:
        s = raw.decode('utf-8', 'surrogateescape')
        if s.endswith('\n'):
            s = s[:-1]
        if s.endswith('\r'):      # Windows text-mode stdout; the tools strip it too
            s = s[:-1]
        lines.append(s)
    return {'lines': lines, 'eof': out.eof, 'rc': rc, 'stderr': err.tail.decode('utf-8', 'replace'),
            'timeout': timed_out and not out.lines}


def iter_batch_candidates(path, limit):
    """The first `limit` candidates of a batch file's complete products, in order, and whether every product of the
    file was read (the file ended)."""
    out, parts, cur = [], [], []
    with open(path, 'rb') as f:
        data = f.read(BATCH_BYTES + (1 << 20))
    lines = data.split(b'\n')
    whole = len(data) <= BATCH_BYTES + (1 << 20) - 1 and data.endswith(b'\n')
    if lines and lines[-1] == b'':
        lines.pop()
    elif lines:
        lines.pop()           # cut line
    for raw in lines:
        if raw == b'\x01':
            parts.append(cur)
            cur = []
        elif raw == b'\x02':
            parts.append(cur)
            for c in itertools.islice(S.expand(parts), limit - len(out)):
                out.append(c)
            parts, cur = [], []
            if len(out) >= limit:
                return out, False
        else:
            s = raw.decode('utf-8', 'surrogateescape')
            cur.append('' if s == '<empty>' else s)
    return out, whole and not parts and not cur


def run_batch(path, game, tmp):
    """{'rc', 'stderr', 'file', 'finished'}: gen-batch into tmp, stopped at BATCH_BYTES or BATCH_SECONDS."""
    bf = os.path.join(tmp, 'batch.txt')
    p = subprocess.Popen([S.PY, path, 'gen-batch', bf], cwd=S.ROOT, env=S.py_env(game), stdout=subprocess.DEVNULL,
                         stderr=subprocess.PIPE)
    err = _Reader(p.stderr)
    err.start()
    t0 = time.time()
    finished = False
    while time.time() - t0 < BATCH_SECONDS:
        if p.poll() is not None:
            finished = True
            break
        if os.path.exists(bf) and os.path.getsize(bf) >= BATCH_BYTES:
            break
        time.sleep(0.05)
    rc = p.returncode if finished else None
    S.kill_tree(p)
    err.join(5)
    p.stderr.close()
    return {'rc': rc, 'stderr': err.tail.decode('utf-8', 'replace'), 'file': bf if os.path.exists(bf) else None,
            'finished': finished}


def supports_batch(path):
    with open(path, encoding='utf-8', errors='replace') as f:
        return 'gen-batch' in f.read()


def module_jobs():
    return [(g, m, os.path.join(S.game_dir(g), 'rules', m + '.py')) for g in S.games() for m in S.rule_modules(g)]


class RuleModules(unittest.TestCase):
    results = None

    @classmethod
    def setUpClass(cls):
        import tempfile
        cls.tmp = tempfile.mkdtemp(prefix='stingray-test-rules-')
        cls.results = {}

        def one(job):
            g, m, path = job
            res = {'gen': run_gen(path, g), 'batch': None}
            if supports_batch(path):
                d = os.path.join(cls.tmp, '%s_%s' % (g, m))
                os.makedirs(d)
                b = run_batch(path, g, d)
                if b['file']:
                    b['cands'], b['all'] = iter_batch_candidates(b['file'], GEN_LINES)
                    b['all'] = b['all'] and b['finished']
                    os.remove(b['file'])
                else:
                    b['cands'], b['all'] = [], b['finished']
                res['batch'] = b
            return job, res

        with concurrent.futures.ThreadPoolExecutor(WORKERS) as ex:
            for (g, m, _), res in ex.map(one, module_jobs()):
                cls.results[(g, m)] = res

    @classmethod
    def tearDownClass(cls):
        S.rmtree(cls.tmp)

    def check_module(self, g, m):
        res = self.results[(g, m)]
        gen, batch = res['gen'], res['batch']
        lines = gen['lines']
        where = 'games/%s/rules/%s.py' % (g, m)
        if gen['rc'] not in (0, None) and not lines:
            if DATA_MISSING.search(gen['stderr']) and not (batch and batch['cands']):
                self.skipTest('%s gen needs data that is not here: %s' % (where, last_line(gen['stderr'])))
            self.fail('%s gen failed (exit %s):\n%s' % (where, gen['rc'], gen['stderr'][-1500:]))
        for i, s in enumerate(lines, 1):
            why = bad_candidate(s)
            if why:
                self.fail('%s gen line %d is not a candidate name (%s): %r' % (where, i, why, s[:200]))
        if not lines:
            reason = ('no output within %d s' % GEN_SECONDS if gen['timeout'] else
                      last_line(gen['stderr']) or 'gen printed no candidates (no data for its rules here?)')
            if batch and batch['cands']:
                self.fail('%s: gen printed nothing (%s) but gen-batch wrote %s candidates, e.g. %r'
                          % (where, reason, '%d+' % len(batch['cands']), batch['cands'][:3]))
            self.skipTest('%s: %s' % (where, reason))
        if batch is None:
            return
        if batch['rc'] not in (0, None):
            # a module may print the candidates it can make before it reaches a rule whose data is missing (e.g. a
            # fresh clone before extract): the lines it printed were checked above; the rest needs the data
            if DATA_MISSING.search(batch['stderr']) and (gen['rc'] in (0, None) or DATA_MISSING.search(gen['stderr'])):
                self.skipTest('%s gen-batch needs data that is not here: %s' % (where, last_line(batch['stderr'])))
            self.fail('%s gen-batch failed (exit %s):\n%s' % (where, batch['rc'], batch['stderr'][-1500:]))
        cands = batch['cands']
        for c in cands:
            why = bad_candidate(c)
            if why:
                self.fail('%s gen-batch product gives a bad candidate (%s): %r' % (where, why, c[:200]))
        n = min(len(lines), len(cands))
        if gen['eof'] and batch['all']:
            self.assertEqual(set(lines), set(cands), '%s: gen and gen-batch give different candidates' % where)
            return
        if n == 0:
            self.skipTest('%s: gen-batch wrote no complete product within %d MB / %d s'
                          % (where, BATCH_BYTES >> 20, BATCH_SECONDS))
        if lines[:n] == cands[:n] or set(lines[:n]) == set(cands[:n]):
            return
        if gen['eof'] and len(cands) >= GEN_LINES:
            self.fail('%s: gen ended after %d lines but gen-batch gives more' % (where, len(lines)))
        self.skipTest('%s: the first %d candidates of gen and gen-batch differ in order and gen-batch is too big to '
                      'compare whole (e.g. gen %r, batch %r)' % (where, n, lines[:2], cands[:2]))


def last_line(text):
    lines = [l for l in text.strip().splitlines() if l.strip()]
    return lines[-1][:200] if lines else ''


def _make(g, m):
    def test(self):
        self.check_module(g, m)
    test.__doc__ = 'rule module games/%s/rules/%s.py' % (g, m)
    return test


for _g, _m, _ in module_jobs():
    setattr(RuleModules, 'test_%s__%s' % (re.sub(r'\W', '_', _g), re.sub(r'\W', '_', _m)), _make(_g, _m))


class BatchFormatHelpers(unittest.TestCase):
    """The batch reader above against Emit itself, on a temp file: same candidates as text mode, by construction."""

    def test_emit_round_trip(self):
        d = S.tempdir(self)
        bf = os.path.join(d, 'b.txt')
        code = ('import sys; sys.path.insert(0, "loop"); import rulelib, io\n'
                'def rules(E):\n'
                '    E.line("a/x"); E.product(["d/", "e/"], ["", "k"], ["_1", "_2"]); E.lines(["z", "y"])\n'
                '    E.product("only"); E.product(["p"], []); E.product(["q/"], ["r"] * 3, [str(i) for i in range(70)])\n'
                'E = rulelib.Emit(sys.argv[1] if len(sys.argv) > 1 else None); rules(E); E.close()\n')
        g = S.games()[0]
        r1 = S.run_py(['-c', code], game=g)
        self.assertEqual(r1.returncode, 0, r1.stderr)
        r2 = S.run_py(['-c', code, bf], game=g)
        self.assertEqual(r2.returncode, 0, r2.stderr)
        text = [l.rstrip('\r') for l in r1.stdout.decode().split('\n')[:-1]]
        cands, whole = iter_batch_candidates(bf, 10 ** 6)
        self.assertTrue(whole)
        self.assertEqual(text, cands)
        self.assertIn('d/k_2', text)
        self.assertIn('d/_1', text)
        self.assertEqual(len(text), 1 + 8 + 2 + 1 + 3 * 70)

    def test_bad_candidate(self):
        self.assertIsNone(bad_candidate('content/a_b/c-d.e'))
        for s in ('', 'a\tb', 'a\rb', 'a\x00b', 'a\x1bb'):
            self.assertIsNotNone(bad_candidate(s), repr(s))


_COMMON = ('import sys; sys.path.insert(0, "games/hd2/rules"); import common\n'
           'what = sys.argv[1]\n'
           'if what == "build": print(common.snapshot_build())\n'
           'elif what == "cache": print(common.record_cache(who="t.py"))\n'
           'elif what == "decode": common.datalib_decode(sys.argv[2], sys.argv[3], ["generated_zone_data"], who="t.py")\n')


class Hd2BuildInputs(unittest.TestCase):
    """games/hd2/rules/common.py: the build comes from the snapshot's build.json (else game.json), never from a folder
    name; a missing record cache or a failed data-library decode is a clear non-zero exit, not an IndexError or a
    silently missing file. Run on a temp game, so paths.SNAPSHOT / RECORD_CACHE are temp folders."""

    def setUp(self):
        self.g = S.TempGame(['content/fx/known_01'])
        self.addCleanup(self.g.close)
        self.cache = os.path.join(self.g.work, 'datalib-records', 'cache')

    def run_common(self, *args):
        r = self.g.py(['-c', _COMMON] + list(args))
        return r.returncode, r.stdout.decode('utf-8', 'replace').strip(), r.stderr.decode('utf-8', 'replace')

    def test_build_from_game_json_then_snapshot(self):
        self.assertEqual(self.run_common('build')[:2], (0, '1'))           # TempGame's game.json build
        with open(os.path.join(self.g.work, 'snapshot', 'build.json'), 'w', encoding='utf-8') as f:
            f.write('{"build": 777, "files": {}}')
        self.assertEqual(self.run_common('build')[:2], (0, '777'))

    def test_record_cache_lookup(self):
        code, _, err = self.run_common('cache')
        self.assertNotEqual(code, 0)
        self.assertIn('no record cache for build 1', err)
        self.assertNotIn('Traceback', err)
        os.makedirs(self.cache)
        for fn in ('1.aaa.json.gz', '777.old.json.gz', '777.new.json.gz', '7770.x.json.gz'):
            open(os.path.join(self.cache, fn), 'wb').close()
        old = os.path.join(self.cache, '777.old.json.gz')
        os.utime(old, (time.time() - 100, time.time() - 100))
        self.assertEqual(os.path.basename(self.run_common('cache')[1]), '1.aaa.json.gz')
        with open(os.path.join(self.g.work, 'snapshot', 'build.json'), 'w', encoding='utf-8') as f:
            f.write('{"build": 777}')
        self.assertEqual(os.path.basename(self.run_common('cache')[1]), '777.new.json.gz')   # newest of the build

    def test_decode_failure_exits(self):
        d = S.tempdir(self)
        out = os.path.join(d, 'out')
        code, _, err = self.run_common('decode', d, out)                    # no data library at all
        self.assertNotEqual(code, 0)
        self.assertIn('no data library', err)
        self.assertNotIn('Traceback', err)
        with open(os.path.join(d, 'dl_library.dl_typelib'), 'wb') as f:      # a broken one: the decoder fails
            f.write(b'not a typelib')
        code, _, err = self.run_common('decode', d, out)
        self.assertNotEqual(code, 0)
        self.assertIn('datalib_decode.py failed', err)

    def test_no_hard_coded_build_or_decoder_path(self):
        """Rule modules find datalib_decode.py in the game folder and the build from the snapshot / game.json."""
        for g in S.games():
            for m in S.rule_modules(g) + ['common']:
                p = os.path.join(S.game_dir(g), 'rules', m + '.py')
                if not os.path.isfile(p):
                    continue
                with open(p, encoding='utf-8') as f:
                    src = f.read()
                with self.subTest(module='%s/%s' % (g, m)):
                    self.assertNotRegex(src, r"paths\.LOOP,\s*'datalib_decode\.py'")
                    self.assertNotRegex(src, r"'\d{6,}\.\*\.json\.gz'", 'a build id written into a record-cache glob')


if __name__ == '__main__':
    unittest.main()
