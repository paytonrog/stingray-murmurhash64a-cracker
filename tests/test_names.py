"""Names files of every game folder: games/<id>/names/index.tsv and the lists made from it.

Invariants only, never content: every index line re-hashes to its hash (murmur64 or thin32), no (kind, hash) twice,
nothing from rejected.tsv in the index, and every exported list agrees with the index. Slow-ish (tens of thousands of
pure-Python hashes): skipped with STINGRAY_TEST_QUICK=1.
"""
import os
import unittest

from . import support as S


def names_dirs():
    return [(g, os.path.join(S.game_dir(g), 'names')) for g in S.games()
            if os.path.isfile(os.path.join(S.game_dir(g), 'names', 'index.tsv'))]


def data_lines(path):
    with open(path, encoding='utf-8') as f:
        for i, line in enumerate(f, 1):
            if line.startswith('#') or not line.strip():
                continue
            yield i, line.rstrip('\n').split('\t')


@S.skip_if_quick('the names-file re-hash')
class NamesFiles(unittest.TestCase):
    def test_every_game_has_an_index(self):
        for g in S.games():
            with self.subTest(game=g):
                self.assertTrue(os.path.isfile(os.path.join(S.game_dir(g), 'names', 'index.tsv')),
                                'games/%s/names/index.tsv is missing' % g)

    def test_index_rehashes_unique_and_no_rejected(self):
        for g, d in names_dirs():
            with self.subTest(game=g):
                probs = S.check_index(os.path.join(d, 'index.tsv'), os.path.join(d, 'rejected.tsv'))
                self.assertEqual(probs, [], 'games/%s/names/index.tsv:\n  %s' % (g, '\n  '.join(probs)))

    def test_rejected_well_formed(self):
        for g, d in names_dirs():
            p = os.path.join(d, 'rejected.tsv')
            if not os.path.exists(p):
                continue
            with self.subTest(game=g):
                for i, f in data_lines(p):
                    self.assertGreaterEqual(len(f), 3, 'rejected.tsv:%d' % i)
                    self.assertIn(f[0], ('murmur64', 'thin32'), 'rejected.tsv:%d' % i)
                    self.assertEqual(len(f[1]), 16 if f[0] == 'murmur64' else 8, 'rejected.tsv:%d' % i)
                    int(f[1], 16)

    def test_exported_lists_agree_with_index(self):
        # murmur64.tsv / thin32.tsv (scripts/export_names.py): exactly the index's entries of that kind
        for g, d in names_dirs():
            idx = S.read_index(os.path.join(d, 'index.tsv'))
            for fn, kind in (('murmur64.tsv', 'murmur64'), ('thin32.tsv', 'thin32')):
                p = os.path.join(d, fn)
                if not os.path.exists(p):
                    continue
                with self.subTest(game=g, file=fn):
                    ex = {}
                    for i, f in data_lines(p):
                        self.assertGreaterEqual(len(f), 2, '%s:%d' % (fn, i))
                        ex[(kind, f[0])] = f[1]
                    want = {k: v for k, v in idx.items() if k[0] == kind}
                    extra = sorted(set(ex.items()) - set(want.items()))
                    missing = sorted(set(want.items()) - set(ex.items()))
                    if extra or missing:
                        self.fail('games/%s/names/%s: %d entries not in the index (e.g. %s), '
                                  '%d index entries not exported (e.g. %s); rerun scripts/export_names.py'
                                  % (g, fn, len(extra), extra[:3], len(missing), missing[:3]))

    def test_wwise_list(self):
        # wwise.tsv: id = FNV-1 32 of the name, and every name is a thin32 name of the index
        for g, d in names_dirs():
            p = os.path.join(d, 'wwise.tsv')
            if not os.path.exists(p):
                continue
            with self.subTest(game=g):
                thin = {v for (k, _), v in S.read_index(os.path.join(d, 'index.tsv')).items() if k == 'thin32'}
                bad = []
                for i, f in data_lines(p):
                    if len(f) < 2 or S.ref_fnv1_32(f[1]) != int(f[0], 0 if f[0].lower().startswith('0x') else 10):
                        bad.append('wwise.tsv:%d hash mismatch: %s' % (i, '\t'.join(f)))
                    elif f[1] not in thin:
                        bad.append('wwise.tsv:%d %s is not a thin32 name of the index' % (i, f[1]))
                if bad:
                    self.fail('%d bad lines:\n%s' % (len(bad), '\n'.join(bad[:10])))

    def test_filediver_lists_are_index_names(self):
        # names/filediver/*.txt (export_names.py --filediver): names of the index, never a rejected one
        for g, d in names_dirs():
            fd = os.path.join(d, 'filediver')
            if not os.path.isdir(fd):
                continue
            idx = S.read_index(os.path.join(d, 'index.tsv'))
            m64 = {v for (k, _), v in idx.items() if k == 'murmur64'}
            t32 = {v for (k, _), v in idx.items() if k == 'thin32'}
            for fn, allowed in (('new_hashes.txt', m64), ('new_thinhashes.txt', t32)):
                p = os.path.join(fd, fn)
                if not os.path.exists(p):
                    continue
                with self.subTest(game=g, file=fn):
                    with open(p, encoding='utf-8') as f:
                        names = [l.rstrip('\n') for l in f if l.strip()]
                    stray = [n for n in names if n not in allowed]
                    if stray:
                        self.fail('games/%s/names/filediver/%s: %d names not in the index (rejected or renamed?), '
                                  'e.g. %s; rerun scripts/export_names.py --filediver' % (g, fn, len(stray), stray[:5]))

    def test_verify_script_passes(self):
        # the repo's own checker agrees
        for g, _ in names_dirs():
            with self.subTest(game=g):
                r = S.run_py([os.path.join(S.ROOT, 'scripts', 'verify.py'), '--game', g], timeout=120)
                self.assertEqual(r.returncode, 0, r.stdout.decode('utf-8', 'replace')[-2000:])


class CheckIndexCatchesBreakage(unittest.TestCase):
    """The checker above, fed broken copies (temp files): it must report each kind of damage."""

    def write(self, d, lines, name='index.tsv'):
        p = os.path.join(d, name)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# header\n' + ''.join(l + '\n' for l in lines))
        return p

    def test_detects_each_problem(self):
        d = S.tempdir(self)
        a, b = 'content/x/a_01', 'content/x/b_02'
        good = ['murmur64\t%016x\t%s\tsrc' % (S.ref_murmur64(a), a), 'thin32\t%08x\t%s\tsrc' % (S.ref_thin32(b), b)]
        self.assertEqual(S.check_index(self.write(d, good)), [])
        wrong = good + ['murmur64\t%016x\t%s\tsrc' % (S.ref_murmur64(a) ^ 1, 'content/x/c')]
        self.assertTrue(any('does not hash' in p for p in S.check_index(self.write(d, wrong))))
        dup = good + [good[0]]
        self.assertTrue(any('already on line' in p for p in S.check_index(self.write(d, dup))))
        rej = self.write(d, ['murmur64\t%016x\t%s\tchance' % (S.ref_murmur64(a), a)], 'rejected.tsv')
        self.assertTrue(any('rejected' in p for p in S.check_index(self.write(d, good), rej)))
        self.assertTrue(S.check_index(self.write(d, good + ['murmur64\tXYZ\tname\ts'])))
        self.assertTrue(S.check_index(self.write(d, good + ['wwise\t00000001\tname\ts'])))


class BlocktoolFill(unittest.TestCase):
    """scripts/blocktool.py fill on a temp game: the 8 middle characters between a block-aligned beginning and a
    1-7 character ending, re-hashed, in merge-hits format."""
    SCRIPT = os.path.join(S.ROOT, 'scripts', 'blocktool.py')
    KNOWN = 'content/fx/known_name_01'
    TARGET = 'content/fx/test_lantern1_01'          # 'content/fx/test_' (16) + 'lantern1' + '_01'

    def setUp(self):
        self.g = S.TempGame([self.KNOWN], unnamed=[self.TARGET])
        self.addCleanup(self.g.close)

    def fill(self, h, begins, tails):
        r = self.g.py([self.SCRIPT, 'fill', h, begins, tails])
        return r.returncode, r.stdout.decode('utf-8'), r.stderr.decode('utf-8', 'replace')

    def test_solves_verified_merge_hits_lines(self):
        h = '%016x' % S.ref_murmur64(self.TARGET)
        code, out, err = self.fill(h, 'content/fx/test_|content/fx/tesx_', '_01|_02|x')
        self.assertEqual(code, 0, err)
        lines = [l for l in out.splitlines() if l.strip()]
        self.assertEqual(lines, ['unit\t%s\t%s' % (h, self.TARGET)])
        for l in lines:
            t, hx, name = l.split('\t')
            self.assertEqual(int(hx, 16), S.ref_murmur64(name))

    def test_misaligned_beginning_rejected(self):
        h = '%016x' % S.ref_murmur64(self.TARGET)
        code, out, err = self.fill(h, 'content/fx/test', '_01')
        self.assertNotEqual(code, 0)
        self.assertIn('multiple of 8', err)
        self.assertEqual(out.strip(), '')

    def test_bad_tail_length_rejected(self):
        h = '%016x' % S.ref_murmur64(self.TARGET)
        for t in ('abcdefgh', ''):
            with self.subTest(tail=t):
                code, _, err = self.fill(h, 'content/fx/test_', '_01|' + t)
                self.assertNotEqual(code, 0)
                self.assertIn('1-7', err)

    def test_unknown_and_named_hash_errors(self):
        code, _, err = self.fill('%016x' % (S.ref_murmur64(self.TARGET) ^ 1), 'content/fx/test_', '_01')
        self.assertNotEqual(code, 0)
        self.assertIn('not an unnamed resource', err)
        self.assertNotIn('Traceback', err)
        code, _, err = self.fill('%016x' % S.ref_murmur64(self.KNOWN), 'content/fx/test_', '_01')
        self.assertNotEqual(code, 0)
        self.assertIn('already named', err)
        self.assertNotIn('Traceback', err)


class ReviewQueueAccept(unittest.TestCase):
    """scripts/review_queue.py accept on a temp game: kept names -> review/accepted.tsv (merge-hits format) and status
    `accepted` in the sibling queue; names that are not candidates are refused."""
    SCRIPT = os.path.join(S.ROOT, 'scripts', 'review_queue.py')

    def test_accept(self):
        cand, sib, other = 'content/fx/cand_name_01', 'content/fx/sib_name_02', 'content/fx/other_03'
        g = S.TempGame(['content/fx/known_01'], unnamed=[cand, sib, other])
        self.addCleanup(g.close)
        rev = os.path.join(g.work, 'review')
        os.makedirs(rev)
        os.makedirs(os.path.join(g.work, 'gpuloop'))
        hc, hs, ho = ('%016x' % S.ref_murmur64(n) for n in (cand, sib, other))
        with open(os.path.join(rev, 'candidates.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('0000\t3\tunit\t%s\t%s\tsolve\treads like a name\n' % (hc, cand))
        q = os.path.join(g.work, 'gpuloop', 'sibling_queue.tsv')
        with open(q, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# hash\ttype\tname\tpiece\tpiece_len\tgroup\texpected\tdate\tstatus\n')
            f.write('%s\tmaterial\t%s\tname\t4\tg1\t1e-9\t-\tnew\n' % (hs, sib))
            f.write('%s\tunit\t%s\tx\t1\tg2\t1e-9\t-\tnew\n' % (ho, other))
        keep = os.path.join(g.work, 'keep.txt')
        with open(keep, 'w', encoding='utf-8', newline='\n') as f:
            f.write('# kept\n\n%s\n%s\ncontent/fx/not_a_candidate\n' % (cand, sib))
        r = g.py([self.SCRIPT, 'accept', keep])
        self.assertEqual(r.returncode, 1, r.stderr)          # one refused name
        self.assertIn('content/fx/not_a_candidate', r.stdout.decode('utf-8'))
        acc = os.path.join(rev, 'accepted.tsv')
        with open(acc, encoding='utf-8') as f:
            rows = sorted(l.rstrip('\n') for l in f if l.strip())
        self.assertEqual(rows, sorted(['unit\t%s\t%s' % (hc, cand), 'material\t%s\t%s' % (hs, sib)]))
        with open(q, encoding='utf-8') as f:
            status = {l.split('\t')[0]: l.rstrip('\n').split('\t')[8] for l in f if not l.startswith('#')}
        self.assertEqual(status, {hs: 'accepted', ho: 'new'})
        # again: nothing repeated
        with open(keep, 'w', encoding='utf-8', newline='\n') as f:
            f.write('%s\n' % cand)
        r = g.py([self.SCRIPT, 'accept', keep])
        self.assertEqual(r.returncode, 0, r.stderr)
        with open(acc, encoding='utf-8') as f:
            self.assertEqual(len([l for l in f if l.strip()]), 2)


def read_list(path):
    """{hash hex: name} of an exported list (hash<TAB>name ...), or None when the file is missing."""
    if not os.path.exists(path):
        return None
    return {f[0]: f[1] for _, f in data_lines(path)}


class MergeExports(unittest.TestCase):
    """loop/mine_strings.py merge-hits / merge-thin on a temp game: the export (murmur64.tsv, thin32.tsv, wwise.tsv,
    filediver/) is re-run after the index changes, --no-export skips it, and merge-hits refuses 32-bit lines."""
    MS = os.path.join(S.ROOT, 'loop', 'mine_strings.py')
    VERIFY = os.path.join(S.ROOT, 'scripts', 'verify.py')
    KNOWN = 'content/fx/known_01'
    NEW = 'content/fx/new_name_02'
    THIN = 'nospawn'

    def setUp(self):
        self.g = S.TempGame([self.KNOWN], unnamed=[self.NEW])
        self.addCleanup(self.g.close)
        self.names = os.path.dirname(self.g.index)

    def hits(self, lines, name='hits.tsv'):
        p = os.path.join(self.g.work, name)
        with open(p, 'w', encoding='utf-8', newline='\n') as f:
            f.write(''.join(l + '\n' for l in lines))
        return p

    def m64(self, n):
        return '%016x' % S.ref_murmur64(n)

    def t32(self, n):
        return '%08x' % S.ref_thin32(n)

    def verify(self):
        return self.g.py([self.VERIFY])

    def test_merge_hits_exports(self):
        r = self.g.py([self.MS, 'merge-hits', self.hits(['unit\t%s\t%s' % (self.m64(self.NEW), self.NEW)])])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        self.assertEqual(read_list(os.path.join(self.names, 'murmur64.tsv')),
                         {self.m64(self.KNOWN): self.KNOWN, self.m64(self.NEW): self.NEW})
        self.assertEqual(read_list(os.path.join(self.names, 'thin32.tsv')), {})
        r = self.verify()
        self.assertEqual(r.returncode, 0, r.stdout.decode('utf-8', 'replace'))

    def test_no_export_leaves_lists_and_verify_sees_stale(self):
        r = self.g.py([self.MS, 'merge-hits', '--no-export', self.hits(['unit\t%s\t%s' % (self.m64(self.NEW), self.NEW)])])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        self.assertIn(self.NEW, S.read_index(self.g.index).values())
        self.assertIsNone(read_list(os.path.join(self.names, 'murmur64.tsv')))
        # an export from before the merge is now stale: verify fails until the export runs again
        r = self.g.py([os.path.join(S.ROOT, 'scripts', 'export_names.py')])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        other = 'content/fx/other_03'
        r = self.g.py([self.MS, 'merge-hits', '--no-export', self.hits(['unit\t%s\t%s' % (self.m64(other), other)])])
        self.assertEqual(r.returncode, 0)
        r = self.verify()
        self.assertEqual(r.returncode, 1, r.stdout.decode('utf-8', 'replace'))
        self.assertIn('stale', r.stdout.decode('utf-8', 'replace'))

    def test_merge_hits_refuses_32_bit_lines(self):
        r = self.g.py([self.MS, 'merge-hits', self.hits(['zone\t%s\t%s' % (self.t32(self.THIN), self.THIN),
                                                         'unit\t%s\t%s' % (self.m64(self.NEW), self.NEW)])])
        self.assertEqual(r.returncode, 1)
        err = r.stderr.decode('utf-8', 'replace')
        self.assertIn('merge-thin', err)
        self.assertIn('--confirmed', err)
        self.assertNotIn('Traceback', err)
        idx = S.read_index(self.g.index)
        self.assertNotIn(('thin32', self.t32(self.THIN)), idx)
        self.assertIn(('murmur64', self.m64(self.NEW)), idx)     # the 64-bit line still goes in

    def test_merge_thin_confirmed_exports(self):
        r = self.g.py([self.MS, 'merge-thin', '--tried', '1e6', '--confirmed',
                       self.hits(['zone\t%s\t%s' % (self.t32(self.THIN), self.THIN)])])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        self.assertEqual(read_list(os.path.join(self.names, 'thin32.tsv')), {self.t32(self.THIN): self.THIN})
        self.assertEqual(self.verify().returncode, 0)

    def test_rejected_name_leaves_index_and_every_list(self):
        # index: KNOWN + thin32 THIN; wwise.tsv and filediver/ name both; then both are rejected by hand
        with open(self.g.index, 'a', encoding='utf-8', newline='\n') as f:
            f.write('thin32\t%s\t%s\ttest\n' % (self.t32(self.THIN), self.THIN))
        r = self.g.py([os.path.join(S.ROOT, 'scripts', 'export_names.py')])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        with open(os.path.join(self.names, 'wwise.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('# id\tname\n%d\t%s\n' % (S.ref_fnv1_32(self.THIN), self.THIN))
        fd = os.path.join(self.names, 'filediver')
        os.makedirs(fd)
        for fn, n in (('new_hashes.txt', self.KNOWN), ('new_thinhashes.txt', self.THIN)):
            with open(os.path.join(fd, fn), 'w', encoding='utf-8', newline='\n') as f:
                f.write(n + '\n')
        self.assertEqual(self.verify().returncode, 0)
        with open(self.g.rejected, 'a', encoding='utf-8', newline='\n') as f:
            f.write('murmur64\t%s\t%s\ttest\n' % (self.m64(self.KNOWN), self.KNOWN))
            f.write('thin32\t%s\t%s\ttest\n' % (self.t32(self.THIN), self.THIN))
        r = self.g.py([self.MS, 'merge-hits', self.hits(['unit\t%s\t%s' % (self.m64(self.NEW), self.NEW)])])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        self.assertEqual(S.read_index(self.g.index), {('murmur64', self.m64(self.NEW)): self.NEW})
        self.assertEqual(read_list(os.path.join(self.names, 'murmur64.tsv')), {self.m64(self.NEW): self.NEW})
        self.assertEqual(read_list(os.path.join(self.names, 'thin32.tsv')), {})
        self.assertEqual(read_list(os.path.join(self.names, 'wwise.tsv')), {})
        for fn in ('new_hashes.txt', 'new_thinhashes.txt'):
            with open(os.path.join(fd, fn), encoding='utf-8') as f:
                self.assertEqual(f.read().strip(), '', fn)
        self.assertEqual(self.verify().returncode, 0)

    def test_wwise_ids_file_used_by_default(self):
        with open(self.g.index, 'a', encoding='utf-8', newline='\n') as f:
            f.write('thin32\t%s\t%s\ttest\n' % (self.t32(self.THIN), self.THIN))
        with open(os.path.join(self.g.work, 'wwise_ids.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('%d\n0x%08x\n' % (S.ref_fnv1_32(self.THIN), S.ref_fnv1_32('not_in_index')))
        r = self.g.py([os.path.join(S.ROOT, 'scripts', 'export_names.py')])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        self.assertEqual(read_list(os.path.join(self.names, 'wwise.tsv')), {str(S.ref_fnv1_32(self.THIN)): self.THIN})
        self.assertIn('1 of 2 ids', r.stdout.decode('utf-8'))


class VerifyScript(unittest.TestCase):
    """scripts/verify.py's own errors: usage, a missing or empty folder, bad index rows."""
    SCRIPT = os.path.join(S.ROOT, 'scripts', 'verify.py')

    def run_verify(self, *args):
        r = S.run_py([self.SCRIPT] + list(args))
        return r.returncode, r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')

    def test_usage(self):
        code, out, _ = self.run_verify('--help')
        self.assertEqual(code, 0)
        self.assertIn('usage', out)
        code, _, err = self.run_verify('--no-such-option')
        self.assertEqual(code, 2)
        self.assertIn('usage', err)

    def test_missing_or_empty_folder(self):
        d = S.tempdir(self)
        code, _, err = self.run_verify(os.path.join(d, 'nope'))
        self.assertEqual(code, 2)
        self.assertIn('no names folder', err)
        code, _, err = self.run_verify(d)
        self.assertEqual(code, 2)
        self.assertIn('no names to check', err)
        with open(os.path.join(d, 'index.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('# header only\n')
        self.assertEqual(self.run_verify(d)[0], 2)

    def test_bad_index_rows(self):
        a = 'content/x/a_01'
        good = 'murmur64\t%016x\t%s\tsrc\n' % (S.ref_murmur64(a), a)
        for bad in ('murmur64\t%016x\tcontent/x/b\tsrc\n' % S.ref_murmur64(a),     # wrong hash
                    'murmur64\tXYZ\tname\tsrc\n',                                   # not hex
                    'wwise\t00000001\tname\tsrc\n',                                 # unknown kind
                    good):                                                          # same hash twice
            with self.subTest(bad=bad):
                d = S.tempdir(self)
                with open(os.path.join(d, 'index.tsv'), 'w', encoding='utf-8', newline='\n') as f:
                    f.write('# h\n' + good + bad)
                code, out, err = self.run_verify(d)
                self.assertEqual(code, 1, out + err)
                self.assertIn('index.tsv:3', out)
                self.assertNotIn('Traceback', err)
        d = S.tempdir(self)
        with open(os.path.join(d, 'index.tsv'), 'w', encoding='utf-8', newline='\n') as f:
            f.write('# h\n' + good)
        self.assertEqual(self.run_verify(d)[0], 0)


class LoopHelpers(unittest.TestCase):
    """loop/paths.py's warning on an old config layout; loop/rulelib.module_has on `from X import main`."""

    def test_old_top_level_config_keys_warn_once(self):
        d = S.tempdir(self)
        cfg = os.path.join(d, 'config.json')
        with open(cfg, 'w', encoding='utf-8') as f:
            f.write('{"install": "nowhere", "decrypted_dll": "nowhere/game.dll"}')
        code = ('import os, subprocess, sys\n'
                'sys.path.insert(0, os.path.join(%r, "loop"))\n'
                'import paths\n'
                'assert paths.LOCAL.get("install") is None\n'
                'subprocess.run([sys.executable, "-c", "import sys; sys.path.insert(0, %r); import paths"])\n'
                % (S.ROOT.replace(os.sep, '/'), S.ROOT.replace(os.sep, '/') + '/loop'))
        env = S.py_env('hd2', STINGRAY_CONFIG=cfg)
        env.pop('STINGRAY_CONFIG_WARNED', None)
        r = S.run_py(['-c', code], env=env)
        err = r.stderr.decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, err)
        self.assertEqual(err.count('warning'), 1, err)
        self.assertIn("'install'", err)
        self.assertIn("'decrypted_dll'", err)
        self.assertIn('"hd2"', err)
        with open(cfg, 'w', encoding='utf-8') as f:
            f.write('{"hd2": {"install": "nowhere"}}')
        r = S.run_py(['-c', code.replace('is None', '== "nowhere"')], env=env)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        self.assertNotIn('warning', r.stderr.decode('utf-8', 'replace'))

    def test_module_has_from_import_main(self):
        g = S.TempGame(['content/fx/known_01'])
        self.addCleanup(g.close)
        rules = os.path.join(g.dir, 'rules')
        mods = {
            'base_mod': 'def gen_batch(path):\n    pass\n\ndef main():\n    pass\n',
            'w_bare': 'from base_mod import main\n\nif __name__ == "__main__":\n    main()\n',
            'w_alias': 'from base_mod import main as run\nrun()\n',
            'w_nocall': 'from base_mod import main\n',
            'w_other': 'from base_mod import main\ndef main2():\n    pass\nmain2()\n',
        }
        for m, src in mods.items():
            with open(os.path.join(rules, m + '.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(src)
        code = ('import os, sys\n'
                'sys.path.insert(0, os.path.join(%r, "loop"))\n'
                'import paths, rulelib\n'
                'for m in sys.argv[1:]:\n'
                '    print(m, int(rulelib.module_has(os.path.join(paths.RULES, m + ".py"), "gen_batch")),'
                ' int(rulelib.module_has(os.path.join(paths.RULES, m + ".py"), "big")))\n' % S.ROOT.replace(os.sep, '/'))
        r = g.py(['-c', code] + sorted(mods))
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        got = dict((l.split(' ', 1)[0], l.split(' ', 1)[1]) for l in r.stdout.decode('utf-8').splitlines())
        self.assertEqual(got, {'base_mod': '1 0', 'w_bare': '1 0', 'w_alias': '1 0', 'w_nocall': '0 0',
                               'w_other': '0 0'})


if __name__ == '__main__':
    unittest.main()
