"""Game folders, discovered: game.json and sources.json parse and have what the code reads, loop/paths.py resolves for
each game (by --game and by STINGRAY_GAME), and every Python module imports cleanly in a fresh process for each game.
"""
import concurrent.futures
import json
import os
import time
import unittest

from . import support as S

# game.json keys, all optional, and their types: the ones the code reads (loop/paths.py, loop/mine_strings.py,
# games/*/...) and the informational notes (title, engine, steam_app, hashes, extract, resource_lister)
GAME_KEYS = {
    'id': str, 'build': (str, int), 'install_default': str, 'data_subdir': str, 'executables': list,
    'scan_install': bool, 'string_dirs': list, 'path_roots': list, 'mirror_dirs': list,
    'title': str, 'engine': str, 'steam_app': int, 'hashes': dict, 'extract': str, 'resource_lister': str,
}


def load_json(path):
    with open(path, encoding='utf-8') as f:
        return json.load(f)


class GameFolders(unittest.TestCase):
    def test_games_found(self):
        self.assertTrue(S.games(), 'no games/<id>/game.json found')

    def test_game_json(self):
        for g in S.games():
            with self.subTest(game=g):
                info = load_json(os.path.join(S.game_dir(g), 'game.json'))
                self.assertIsInstance(info, dict)
                for k, t in GAME_KEYS.items():
                    if k in info:
                        self.assertIsInstance(info[k], t, 'game.json %s' % k)
                if 'id' in info:
                    self.assertEqual(info['id'], g, 'game.json id must be the folder name')
                self.assertNotIn('public_names', info, 'the public lists are in sources.json, not game.json')
                for k in ('executables', 'string_dirs', 'path_roots'):
                    for x in info.get(k, []):
                        self.assertIsInstance(x, str, 'game.json %s' % k)
                for pair in info.get('mirror_dirs', []):
                    self.assertTrue(isinstance(pair, list) and len(pair) == 2 and all(isinstance(x, str) for x in pair),
                                    'game.json mirror_dirs entries are [from, to]: %r' % (pair,))
                if 'extract' in info:
                    self.assertTrue(os.path.isfile(os.path.join(S.ROOT, *info['extract'].split('/'))),
                                    'game.json extract points to a missing file: %s' % info['extract'])

    def test_sources_json(self):
        # what scripts/fetch_public_names.py reads; sources.json itself is optional (a game with no public lists)
        for g in S.games():
            p = os.path.join(S.game_dir(g), 'sources.json')
            if not os.path.exists(p):
                continue
            with self.subTest(game=g):
                src = load_json(p)
                self.assertIsInstance(src.get('repos'), dict, 'sources.json needs "repos"')
                for repo, info in src['repos'].items():
                    self.assertIn('/', repo)
                    self.assertIsInstance(info.get('branch'), str, '%s needs a "branch"' % repo)
                    self.assertIn(info.get('host', 'github'), ('github', 'gitlab'), repo)
                    if 'pinned' in info:
                        self.assertRegex(info['pinned'], r'^[0-9a-f]{7,40}$', repo)
                for key, width in (('name_files', 2), ('pair_files', 2), ('dl_files', 2), ('tree_files', 3)):
                    for e in src.get(key, []):
                        self.assertTrue(isinstance(e, list) and len(e) == width, '%s entry %r' % (key, e))
                        self.assertIn(e[0], src['repos'], '%s names a repo not in "repos": %s' % (key, e[0]))

    def test_paths_resolves(self):
        code = ('import json, os, sys; sys.path.insert(0, "loop"); import paths; '
                'print(json.dumps({k: getattr(paths, k) for k in ("GAME", "GAME_DIR", "NAMES", "CRACKED", "WORK", '
                '"RULES", "TARGETS", "RESOURCES", "PUBLIC_NAMES")} | {"env": os.environ.get("STINGRAY_GAME"), '
                '"argv": sys.argv[1:], "info": paths.INFO}))')
        for g in S.games():
            for how in ('--game', 'env'):
                with self.subTest(game=g, by=how):
                    if how == '--game':
                        r = S.run_py(['-c', code, '--game', g, 'rest'], game=None)
                    else:
                        r = S.run_py(['-c', code, 'rest'], game=g)
                    self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
                    v = json.loads(r.stdout)
                    self.assertEqual(v['GAME'], g)
                    self.assertEqual(v['env'], g, 'paths sets STINGRAY_GAME for child processes')
                    self.assertEqual(v['argv'], ['rest'], 'paths removes --game <id> from sys.argv')
                    self.assertEqual(os.path.normcase(v['GAME_DIR']), os.path.normcase(S.game_dir(g)))
                    self.assertEqual(os.path.normcase(v['WORK']), os.path.normcase(os.path.join(S.ROOT, 'work', g)))
                    for k in ('NAMES', 'CRACKED', 'RULES'):
                        self.assertTrue(os.path.normcase(v[k]).startswith(os.path.normcase(S.game_dir(g))), k)
                    for k in ('TARGETS', 'RESOURCES', 'PUBLIC_NAMES'):
                        self.assertTrue(os.path.normcase(v[k]).startswith(os.path.normcase(v['WORK'])), k)

    def test_unknown_game_is_refused(self):
        r = S.run_py(['-c', 'import sys; sys.path.insert(0, "loop"); import paths', '--game', '_no_such_game_'])
        self.assertNotEqual(r.returncode, 0)
        self.assertIn('unknown game', r.stderr.decode('utf-8', 'replace'))


# The module is registered under its own file name (as a real import would), so modules that look themselves up in
# sys.modules (dataclasses, pickling) work. sys.argv holds only the path, as when a script is imported.
_IMPORT = r'''
import importlib.util, os, sys
p = sys.argv[1]
sys.argv = [p]
sys.path.insert(0, os.path.dirname(os.path.abspath(p)))
name = os.path.splitext(os.path.basename(p))[0]
spec = importlib.util.spec_from_file_location(name, p)
m = importlib.util.module_from_spec(spec)
sys.modules[name] = m
try:
    spec.loader.exec_module(m)
except SystemExit as e:
    print('IMPORT EXITED: %s' % e)
    sys.exit(3)
print('IMPORTED-OK')
'''


def import_one(game, path):
    r = S.run_py(['-c', _IMPORT, path], game=game, timeout=120)
    out = r.stdout.decode('utf-8', 'replace')
    return r.returncode == 0 and 'IMPORTED-OK' in out, (out + r.stderr.decode('utf-8', 'replace'))[-1500:]


class ModulesImport(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        jobs = [(g, rel, path) for g in S.games() for rel, path in S.python_modules(g)]
        with concurrent.futures.ThreadPoolExecutor(max_workers=min(8, os.cpu_count() or 2)) as ex:
            futs = {ex.submit(import_one, g, path): (g, rel) for g, rel, path in jobs}
            for f in concurrent.futures.as_completed(futs):
                cls.results[futs[f]] = f.result()

    def test_every_module_imports(self):
        self.assertTrue(self.results)
        for (g, rel), (ok, msg) in sorted(self.results.items()):
            with self.subTest(game=g, module=rel):
                self.assertTrue(ok, msg)


class Hd2WwiseIds(unittest.TestCase):
    """games/hd2/extract.py --only wwise: the hash_lookup resource in the snapshot's content/ -> work/<game>/
    wwise_ids.tsv (`<decimal id><TAB><thin32 hex>`), on a temp game with a planted blob."""

    def test_extract_wwise(self):
        import gzip
        import hashlib
        import struct
        g = S.TempGame(['content/fx/known_01'])
        self.addCleanup(g.close)
        names = ['play_test_event', 'stop_test_event', 'set_state__test_value']
        slots = [0] * 64
        for i, n in enumerate(names):
            slots[7 * i + 3] = (S.ref_fnv1_32(n) << 32) | S.ref_thin32(n.encode())
        blob = struct.pack('<I%dQ' % len(slots), len(slots), *slots) + struct.pack('<I', 0)
        sha = hashlib.sha1(blob).hexdigest()
        snap = os.path.join(g.work, 'snapshot')
        os.makedirs(os.path.join(snap, 'content', sha[:2]))
        with gzip.open(os.path.join(snap, 'content', sha[:2], sha + '.gz'), 'wb') as f:
            f.write(blob)
        with gzip.open(os.path.join(snap, 'resources.tsv.gz'), 'wt', encoding='utf-8', newline='\n') as f:
            f.write('type\tname\tsha1_main\tsha1_stream\tsha1_gpu\tsize_main\tsize_stream\tsize_gpu\tarchives\n')
            f.write('e3f2851035957af5\tb9ee36888ef19818\t%s\t-\t-\t%d\t0\t0\t-\n' % (sha, len(blob)))
        r = g.py([os.path.join(S.ROOT, 'games', 'hd2', 'extract.py'), '--only', 'wwise'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        rows = {}
        with open(os.path.join(g.work, 'wwise_ids.tsv'), encoding='utf-8') as f:
            for line in f:
                if not line.startswith('#'):
                    a, b = line.rstrip('\n').split('\t')
                    rows[int(a)] = int(b, 16)
        self.assertEqual(rows, {S.ref_fnv1_32(n): S.ref_thin32(n.encode()) for n in names})

    def test_hash_lookup_type(self):
        self.assertEqual('%016x' % S.ref_murmur64(b'hash_lookup'), 'e3f2851035957af5')


def bones_blob(names, hashes=None, nl=3):
    """A synthetic bones resource: u32 nn, u32 nl, 4*nl bytes, nn thin32, 4*nl bytes, nn NUL-terminated names."""
    import struct
    hashes = [S.ref_thin32(n) for n in names] if hashes is None else hashes
    return (struct.pack('<II', len(hashes), nl) + b'\xab' * 4 * nl + struct.pack('<%dI' % len(hashes), *hashes)
            + b'\xcd' * 4 * nl + b''.join(n.encode() + b'\0' for n in names))


def load_hd2_extract():
    import importlib.util
    spec = importlib.util.spec_from_file_location('hd2_extract_under_test',
                                                  os.path.join(S.ROOT, 'games', 'hd2', 'extract.py'))
    m = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(m)
    return m


class Hd2Bones(unittest.TestCase):
    """games/hd2/extract.py bones step: the bones parser on synthetic blobs, the merge into the index (confirmed
    thin32, idempotent), and the unit bone/node hashes as `bone` targets in loop/mine_strings.py targets."""
    NAMES = ['antenna_extend_1', 'arm_1_end_damage_broad_1', 'aim_pilot_head']

    def test_parser_good_file(self):
        good, bad = load_hd2_extract().bones_names(bones_blob(self.NAMES))
        self.assertEqual(good, [(S.ref_thin32(n), n) for n in self.NAMES])
        self.assertEqual(bad, [])

    def test_parser_slot_mismatch(self):
        hs = [S.ref_thin32(n) for n in self.NAMES]
        hs[1] ^= 1
        good, bad = load_hd2_extract().bones_names(bones_blob(self.NAMES, hs))
        self.assertEqual([n for _, n in good], [self.NAMES[0], self.NAMES[2]])
        self.assertEqual(bad, [(hs[1], self.NAMES[1].encode())])

    def test_parser_malformed(self):
        ex = load_hd2_extract()
        blob = bones_blob(self.NAMES)
        for bad in (blob[:5],                                   # no header
                    blob[:8 + 12 + 6],                          # hashes cut off
                    bones_blob(self.NAMES[:2], [S.ref_thin32(n) for n in self.NAMES]),   # 3 hashes, 2 names
                    blob[:-1]):                                 # last name not NUL-terminated
            with self.assertRaises(ValueError):
                ex.bones_names(bad)

    def test_bones_type(self):
        self.assertEqual('%016x' % S.ref_murmur64(b'bones'), load_hd2_extract().BONES_TYPE)

    def test_extract_bones_merges_once(self):
        import gzip
        import hashlib
        g = S.TempGame(['content/fx/known_01'])
        self.addCleanup(g.close)
        hs = [S.ref_thin32(n) for n in self.NAMES] + [S.ref_thin32('wrong_name') ^ 1]
        snap = os.path.join(g.work, 'snapshot')
        rows = []
        for i, blob in enumerate((bones_blob(self.NAMES + ['wrong_name'], hs), b'\x01\x00')):   # good + malformed
            sha = hashlib.sha1(blob).hexdigest()
            os.makedirs(os.path.join(snap, 'content', sha[:2]), exist_ok=True)
            with gzip.open(os.path.join(snap, 'content', sha[:2], sha + '.gz'), 'wb') as f:
                f.write(blob)
            rows.append('18dead01056b72e9\t%016x\t%s\t-\t-\t%d\t0\t0\t-\n' % (i + 1, sha, len(blob)))
        with gzip.open(os.path.join(snap, 'resources.tsv.gz'), 'wt', encoding='utf-8', newline='\n') as f:
            f.write('type\tname\tsha1_main\tsha1_stream\tsha1_gpu\tsize_main\tsize_stream\tsize_gpu\tarchives\n')
            f.writelines(rows)
        ex = os.path.join(S.ROOT, 'games', 'hd2', 'extract.py')
        r = g.py([ex, '--only', 'bones'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        out = r.stdout.decode('utf-8', 'replace') if isinstance(r.stdout, bytes) else r.stdout
        self.assertIn('1 malformed', out)
        self.assertIn('1 names that do not hash', out)
        with open(g.index, encoding='utf-8') as f:
            thin = {p[1]: (p[2], p[3]) for p in (l.rstrip('\n').split('\t') for l in f) if p[0] == 'thin32'}
        self.assertEqual({h: n for h, (n, _) in thin.items()}, {'%08x' % S.ref_thin32(n): n for n in self.NAMES})
        self.assertTrue(all('bones file' in s and 'confirmed' in s for _, s in thin.values()), thin)
        with open(g.index, 'rb') as f:
            before = f.read()
        r = g.py([ex, '--only', 'bones'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(g.index, 'rb') as f:
            self.assertEqual(f.read(), before)

    def test_targets_include_unnamed_unit_bones(self):
        g = S.TempGame(['content/fx/known_01'])
        self.addCleanup(g.close)
        named, unnamed = self.NAMES[0], self.NAMES[1]
        with open(g.index, 'a', encoding='utf-8', newline='\n') as f:
            f.write('thin32\t%08x\t%s\ttest\n' % (S.ref_thin32(named), named))
        with open(os.path.join(g.work, 'unit_bone_hashes.txt'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('%08x\n%08x\n' % (S.ref_thin32(named), S.ref_thin32(unnamed)))
        r = g.py([os.path.join(S.ROOT, 'loop', 'mine_strings.py'), 'targets'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        with open(os.path.join(g.work, 'targets.tsv'), encoding='utf-8') as f:
            bone = [l.rstrip('\n') for l in f if l.startswith('bone\t')]
        self.assertEqual(bone, ['bone\t32\t%08x' % S.ref_thin32(unnamed)])

    def test_namehash_bone_hits_stay_probable(self):
        g = S.TempGame(['content/fx/known_01'])
        self.addCleanup(g.close)
        n = self.NAMES[2]
        with open(os.path.join(g.work, 'hits.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('bone\t32\t%08x\t1\t%s\n' % (S.ref_thin32(n), n))
        r = g.py([os.path.join(S.ROOT, 'loop', 'mine_strings.py'), 'write'])
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertNotIn(('thin32', '%08x' % S.ref_thin32(n)), S.read_index(g.index))
        with open(os.path.join(g.work, 'context', 'thin32-probable.tsv'), encoding='utf-8') as f:
            self.assertIn('%08x\t%s\t' % (S.ref_thin32(n), n), f.read())


_QUEUE_WRITER = r'''
import sys
sys.path.insert(0, "loop")
import sibling_step
q, tag, n = sys.argv[1], sys.argv[2], int(sys.argv[3])
for i in range(n):
    sibling_step.queue_append(q, [['%s%04d' % (tag, i), 'unit', 'name', 'p', '1', 'g', '1e-9', '-', 'new']])
    if i % 10 == 0:
        sibling_step.queue_set_status(q, ['%s%04d' % (tag, i)], 'seen')
'''


class SiblingQueueWrites(unittest.TestCase):
    """loop/sibling_step.py queue helper: appends and rewrites take <queue>.lock, rewrites go through a temp file +
    os.replace; several writers at once lose no row."""

    def setUp(self):
        import sys
        sys.path.insert(0, os.path.join(S.ROOT, 'loop'))
        import sibling_step
        self.ss = sibling_step
        self.q = os.path.join(S.tempdir(self), 'sub', 'queue.tsv')

    def rows(self):
        with open(self.q, encoding='utf-8') as f:
            return [l.rstrip('\n').split('\t') for l in f if not l.startswith('#')]

    def test_append_and_status(self):
        self.ss.queue_append(self.q, [['aa', 'unit', 'n1', 'p', '1', 'g', '1', '-', 'new'],
                                      ['bb', 'unit', 'n2', 'p', '1', 'g', '1', '-', 'new']])
        self.ss.queue_append(self.q, [['cc', 'unit', 'n3', 'p', '1', 'g', '1', '-', 'new']])
        with open(self.q, encoding='utf-8') as f:
            self.assertEqual(f.readline().rstrip('\n'), self.ss.QUEUE_HEAD)
        self.assertEqual(self.ss.queue_set_status(self.q, ['BB', 'zz'], 'accepted'), 1)
        self.assertEqual([r[8] for r in self.rows()], ['new', 'accepted', 'new'])
        d = os.path.dirname(self.q)
        self.assertEqual(sorted(os.listdir(d)), ['queue.tsv'], 'no lock or temp file left behind')
        self.assertEqual(self.ss.queue_set_status(os.path.join(d, 'none.tsv'), ['aa'], 'x'), 0)

    def test_lock_waits_and_times_out(self):
        import threading
        lock = self.q + '.lock'
        with self.ss.queue_lock(self.q):
            self.assertTrue(os.path.exists(lock))
            with self.assertRaises(OSError):
                with self.ss.queue_lock(self.q, wait=0.3):
                    pass
            t = threading.Thread(target=self.ss.queue_append,
                                 args=(self.q, [['dd', 'unit', 'n', 'p', '1', 'g', '1', '-', 'new']]))
            t.start()
            time.sleep(0.3)
            self.assertFalse(os.path.exists(self.q), 'the append waited for the lock')
        t.join(10)
        self.assertEqual([r[0] for r in self.rows()], ['dd'])
        self.assertFalse(os.path.exists(lock))

    def test_stale_lock_taken_over(self):
        lock = self.q + '.lock'
        os.makedirs(os.path.dirname(lock), exist_ok=True)
        open(lock, 'w').close()
        old = time.time() - self.ss.LOCK_STALE_S - 10
        os.utime(lock, (old, old))
        self.ss.queue_append(self.q, [['ee', 'unit', 'n', 'p', '1', 'g', '1', '-', 'new']])
        self.assertEqual(len(self.rows()), 1)

    def test_concurrent_writers(self):
        import subprocess
        os.makedirs(os.path.dirname(self.q), exist_ok=True)
        ps = [subprocess.Popen([S.PY, '-c', _QUEUE_WRITER, self.q, 'w%d_' % i, '40'], cwd=S.ROOT, env=S.py_env('hd2'),
                               stdout=subprocess.PIPE, stderr=subprocess.PIPE) for i in range(4)]
        for p in ps:
            _, err = p.communicate(timeout=120)
            self.assertEqual(p.returncode, 0, err.decode('utf-8', 'replace'))
        rows = self.rows()
        self.assertEqual(len(rows), 160)
        self.assertEqual(len({r[0] for r in rows}), 160)
        self.assertEqual(sum(r[8] == 'seen' for r in rows), 16)


class ScriptErrorsAndHelp(unittest.TestCase):
    """scripts/review_queue.py says what is missing instead of a traceback, honours SIB_QUEUE in accept; --help of
    scripts/fetch_wordlists.py and games/hd2/neighbor.py prints usage and does no work."""
    RQ = os.path.join(S.ROOT, 'scripts', 'review_queue.py')

    def setUp(self):
        self.g = S.TempGame(['content/fx/known_01'], unnamed=['content/fx/cand_01'])
        self.addCleanup(self.g.close)

    def check_clean_error(self, r, text):
        err = r.stderr.decode('utf-8', 'replace')
        self.assertNotEqual(r.returncode, 0)
        self.assertIn(text, err)
        self.assertNotIn('Traceback', err)

    def test_review_queue_errors(self):
        self.check_clean_error(self.g.py([self.RQ, 'accept', os.path.join(self.g.work, 'no_keep.txt')]),
                               'keep file not found')
        self.check_clean_error(self.g.py([self.RQ, 'collect']), 'run `review_queue.py build` first')
        os.makedirs(os.path.join(self.g.work, 'review'))
        self.check_clean_error(self.g.py([self.RQ, 'collect']), 'run `review_queue.py build` first')
        self.check_clean_error(self.g.py([self.RQ, 'reread']), 'run `review_queue.py build` first')
        os.remove(os.path.join(self.g.work, 'snapshot', 'resources.tsv.gz'))
        self.check_clean_error(self.g.py([self.RQ, 'build']), 'resources.tsv.gz is missing')

    def test_accept_uses_sib_queue(self):
        name = 'content/fx/cand_01'
        h = '%016x' % S.ref_murmur64(name)
        q = os.path.join(self.g.work, 'elsewhere', 'q.tsv')
        os.makedirs(os.path.dirname(q))
        with open(q, 'w', encoding='utf-8', newline='\n') as f:
            f.write('%s\tunit\t%s\tx\t1\tg\t1e-9\t-\tnew\n' % (h, name))
        keep = os.path.join(self.g.work, 'keep.txt')
        with open(keep, 'w', encoding='utf-8') as f:
            f.write(name + '\n')
        r = S.run_py([self.RQ, 'accept', keep], env=S.py_env(self.g.id, SIB_QUEUE=q))
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(q, encoding='utf-8') as f:
            self.assertEqual(f.read().rstrip('\n').split('\t')[8], 'accepted')

    def test_help_does_no_work(self):
        r = self.g.py([os.path.join(S.ROOT, 'scripts', 'fetch_wordlists.py'), '--help'])
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b'usage:', r.stdout)
        self.assertFalse(os.path.exists(os.path.join(self.g.work, 'wordlists')))
        r = S.run_py([os.path.join(S.ROOT, 'games', 'hd2', 'neighbor.py'), '--help'], game='hd2')
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertIn(b'usage:', r.stdout)
        r = S.run_py([os.path.join(S.ROOT, 'games', 'hd2', 'neighbor.py'), '--bogus'], game='hd2')
        self.assertEqual(r.returncode, 2)


if __name__ == '__main__':
    unittest.main()
