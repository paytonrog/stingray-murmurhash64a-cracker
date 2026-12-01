"""CPU tools find planted names: namehash (product, batch), hashprobe, cpuprod, mitm, fnvmitm, lockey.

Random product shapes with planted candidates (tests/toolcases.py); every tool must report each plant it can reach
under its documented limits, and only product members whose hash is a target, each name once.
"""
import collections
import os
import random
import unittest

from . import support as S
from . import toolcases as T


def count_names(path, col=2):
    c = collections.Counter()
    if os.path.exists(path):
        for line in S.read_bytes(path).splitlines():
            p = line.rstrip(b'\r').split(b'\t')
            if len(p) > col:
                c[p[col].decode('utf-8', 'surrogateescape')] += 1
    return c


class ProductTools(unittest.TestCase):
    def run_tool(self, tool, case, d, extra_first=()):
        exe = S.tool(tool)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in case.plants] + case.decoys)
        out = os.path.join(d, 'out.tsv')
        parts = case.files(d)
        if tool == 'namehash':
            cmd = [exe, 'product', tf, out, '2'] + parts
        elif tool == 'mitm' and len(parts) == 1:
            cmd = [exe, tf, out, S.write_lines(os.path.join(d, 'e.txt'), [''])] + parts
        else:
            cmd = [exe, tf, out] + parts
        r = S.run(cmd, timeout=120)
        self.assertEqual(r.returncode, 0, '%s on %r: %s' % (tool, case, r.stderr.decode('utf-8', 'replace')[-800:]))
        return count_names(out), tf

    def product_tool(self, tool, want_filter=lambda c, p: True, case_filter=lambda c: True):
        for case in T.product_cases(seed=11):
            if not case_filter(case):
                continue
            with self.subTest(tool=tool, case=case.name):
                d = S.tempdir(self)
                counts, _ = self.run_tool(tool, case, d)
                dup = [n for n, k in counts.items() if k > 1]
                self.assertFalse(dup, '%s wrote names more than once: %r' % (tool, dup[:3]))
                T.check(self, case, counts, {S.ref_murmur64(p) for p in case.plants} | set(case.decoys),
                        S.ref_murmur64, [p for p in case.plants if want_filter(case, p)], tool)

    def test_namehash_product(self):
        # part lines are whitespace-trimmed (no spaces in the alphabet) and empty lines skipped (`<empty>` is used)
        self.product_tool('namehash')

    def test_cpuprod(self):
        self.product_tool('cpuprod', lambda c, p: T.reachable_skip_long(c, p))     # lines over 255 bytes skipped

    def test_mitm(self):
        # no empty string on the suffix side: the empty-suffix case of block-aligned names is a known bug, tested in
        # test_hashes.GoToolHashes.test_mitm_block_aligned_prefix_with_empty_suffix
        self.product_tool('mitm', case_filter=lambda c: '' not in c.sets[-1])

    def test_hashprobe_stream(self):
        exe = S.tool('hashprobe')
        for case in T.product_cases(seed=12):
            if case.size > 200000:
                continue
            with self.subTest(case=case.name):
                d = S.tempdir(self)
                tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in case.plants] + case.decoys)
                stream = ''.join(c + '\n' for c in S.expand(case.parts)).encode()
                r = S.run([exe, tf], input=stream, timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                c = collections.Counter(l.split(b'\t')[2].decode() for l in r.stdout.splitlines())
                self.assertFalse([n for n, k in c.items() if k > 1], 'hashprobe printed a name twice')
                T.check(self, case, c, {S.ref_murmur64(p) for p in case.plants} | set(case.decoys), S.ref_murmur64,
                        case.plants, 'hashprobe')

    def test_namehash_batch(self):
        # many products in one file (the format rule modules write with gen-batch)
        exe = S.tool('namehash')
        d = S.tempdir(self)
        cases = T.product_cases(seed=13)
        bf = os.path.join(d, 'batch.txt')
        with open(bf, 'wb') as f:
            for c in cases:
                for i, p in enumerate(c.parts):
                    f.write(b''.join((x.encode() or b'<empty>') + b'\n' for x in p))
                    f.write(b'\x02\n' if i == len(c.parts) - 1 else b'\x01\n')
        plants = [p for c in cases for p in c.plants]
        decoys = [h for c in cases for h in c.decoys]
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in plants] + decoys)
        out = os.path.join(d, 'out.tsv')
        r = S.run([exe, 'batch', tf, out, '2', bf], timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = set(count_names(out))
        missing = [p for p in plants if p not in got]
        self.assertFalse(missing, 'namehash batch missed %d plants, e.g. %r' % (len(missing), missing[:3]))
        targets = {S.ref_murmur64(p) for p in plants} | set(decoys)
        for n in got:
            self.assertIn(S.ref_murmur64(n), targets)
            self.assertTrue(any(c.is_member(n) for c in cases), n)

    # Guards against cpuprod dropping hits past the 16,384 its hit buffer holds per work chunk.
    def test_cpuprod_many_hits(self):
        # more hits than one work chunk holds: every planted name of a 40,000-hit run must come back
        exe = S.tool('cpuprod')
        d = S.tempdir(self)
        rng = random.Random(5)
        a = T.uniq(T.word(rng, 3, 9) for _ in range(40))
        b = T.uniq(T.word(rng, 3, 9) for _ in range(1000))
        plants = [x + y for x in a for y in b]
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in plants])
        out = os.path.join(d, 'out.tsv')
        r = S.run([exe, tf, out, S.write_lines(os.path.join(d, 'a.txt'), a), S.write_lines(os.path.join(d, 'b.txt'), b)],
                  timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = count_names(out)
        self.assertEqual(len(set(plants) - set(got)), 0, 'cpuprod lost %d of %d hits' %
                         (len(set(plants) - set(got)), len(set(plants))))


class TargetFormats(unittest.TestCase):
    """docs/TOOLS.md: targets are `kind<TAB>64<TAB>hash` lines or bare 16-hex lines."""

    def bare_targets(self, d, names):
        tf = os.path.join(d, 't.txt')
        with open(tf, 'w') as f:
            f.write(''.join('%016x\n' % S.ref_murmur64(n) for n in names))
        return tf

    # Guards against hashprobe failing on a bare-hash target line.
    def test_hashprobe_bare_hex_targets(self):
        d = S.tempdir(self)
        names = ['content/a/b_01', 'content/a/c_02']
        r = S.run([S.tool('hashprobe'), self.bare_targets(d, names)], input=b'content/a/b_01\nx\ncontent/a/c_02\n')
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-500:])
        self.assertEqual({l.split(b'\t')[2].decode() for l in r.stdout.splitlines()}, set(names))

    # Guards against namehash failing on a bare-hash target line.
    def test_namehash_product_bare_hex_targets(self):
        d = S.tempdir(self)
        names = ['content/a/b_01', 'content/a/c_02']
        out = os.path.join(d, 'o.tsv')
        r = S.run([S.tool('namehash'), 'product', self.bare_targets(d, names), out, '2',
                   S.write_lines(os.path.join(d, 'p'), ['content/a/']),
                   S.write_lines(os.path.join(d, 'q'), ['b_01', 'c_02', 'd'])])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-500:])
        self.assertEqual(set(count_names(out)), set(names))

    def test_cpuprod_and_mitm_bare_hex_targets(self):
        d = S.tempdir(self)
        names = ['content/a/b_01', 'content/a/c_02']
        tf = self.bare_targets(d, names)
        p = S.write_lines(os.path.join(d, 'p'), ['content/a/'])
        q = S.write_lines(os.path.join(d, 'q'), ['b_01', 'c_02', 'd'])
        for tool in ('cpuprod', 'mitm'):
            with self.subTest(tool=tool):
                out = os.path.join(d, tool + '.tsv')
                r = S.run([S.tool(tool), tf, out, p, q])
                self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-500:])
                self.assertEqual(set(count_names(out)), set(names))


class FnvMitm(unittest.TestCase):
    def test_planted_wwise_names(self):
        exe = S.tool('fnvmitm')
        for case in T.product_cases(seed=21):
            if len(case.parts) < 2 or T.max_line(case.parts) > 255:
                continue
            with self.subTest(case=case.name):
                d = S.tempdir(self)
                tf = os.path.join(d, 't.txt')
                with open(tf, 'w') as f:
                    f.write(''.join('0x%08x\n' % S.ref_fnv1_32(p) for p in case.plants))
                out = os.path.join(d, 'out.tsv')
                r = S.run([exe, '-nopair', tf, out] + case.files(d), timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                got = set(count_names(out))
                # raw 32-bit hits include chance matches: only plants must be there, and every hit must check out
                T.check(self, case, got, {S.ref_fnv1_32(p) for p in case.plants}, S.ref_fnv1_32, case.plants, 'fnvmitm')

    def test_thin32_pair_confirms(self):
        # a targets line "<wwise id> <thin32>": a hit is written only when the thin32 of the name agrees
        exe = S.tool('fnvmitm')
        d = S.tempdir(self)
        rng = random.Random(3)
        pre = T.uniq(T.word(rng, 2, 8, 'abcdefgh_') for _ in range(50))
        suf = T.uniq(T.word(rng, 2, 8, 'ijklmnop_') for _ in range(50))
        plants = [pre[1] + suf[2], pre[7] + suf[9]]
        tf = os.path.join(d, 't.txt')
        with open(tf, 'w') as f:
            for p in plants:
                f.write('%d %08x\n' % (S.ref_fnv1_32(p), S.ref_thin32(p)))
            f.write('%d %08x\n' % (S.ref_fnv1_32(pre[3] + suf[4]), 0x12345678))     # wrong pair: not confirmed
        out = os.path.join(d, 'out.tsv')
        r = S.run([exe, tf, out, S.write_lines(os.path.join(d, 'a'), pre), S.write_lines(os.path.join(d, 'b'), suf)],
                  timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr)
        got = set(count_names(out))
        self.assertEqual(got, set(plants))

    # Guards against -need 0, which would confirm every raw hit with -confirm.
    def test_need_below_one_is_refused(self):
        d = S.tempdir(self)
        tf = os.path.join(d, 't.txt')
        with open(tf, 'w') as f:
            f.write('%d\n' % S.ref_fnv1_32('play_alpha'))
        a, b = S.write_lines(os.path.join(d, 'a'), ['play_', 'stop_']), S.write_lines(os.path.join(d, 'b'), ['alpha'])
        for need in ('0', '-1'):
            out = os.path.join(d, 'out%s.tsv' % need)
            r = S.run([S.tool('fnvmitm'), '-confirm', 'zzz_%s', '-need', need, tf, out, a, b], timeout=60)
            self.assertNotEqual(r.returncode, 0, '-need %s was accepted' % need)
            self.assertEqual(count_names(out), {}, '-need %s wrote hits' % need)

    # Guards against a -need above the number of -confirm forms, which could never confirm anything.
    def test_need_above_form_count_is_refused(self):
        d = S.tempdir(self)
        tf = os.path.join(d, 't.txt')
        with open(tf, 'w') as f:
            f.write('%d\n%d\n' % (S.ref_fnv1_32('play_alpha'), S.ref_fnv1_32('stop_alpha')))
        a, b = S.write_lines(os.path.join(d, 'a'), ['play_']), S.write_lines(os.path.join(d, 'b'), ['alpha', 'beta'])
        out = os.path.join(d, 'out.tsv')
        r = S.run([S.tool('fnvmitm'), '-confirm', 'play_=>stop_', '-need', '2', tf, out, a, b], timeout=60)
        self.assertEqual(r.returncode, 1, r.stderr.decode('utf-8', 'replace')[-300:])
        r = S.run([S.tool('fnvmitm'), '-confirm', 'play_=>stop_', '-need', '1', tf, out, a, b], timeout=60)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-300:])
        self.assertEqual(set(count_names(out)), {'play_alpha'})


class Settings(unittest.TestCase):
    """Settings outside what the code supports are refused instead of silently replaced or misused."""

    # Guards against an unchecked CPUPROD_LBITS: under 6 misses hits (the kernel takes the bit from the value's low 6
    # bits), 64 is out of range, and a non-number must not fall back to the default.
    def test_cpuprod_lbits_bounds(self):
        d = S.tempdir(self)
        rng = random.Random(7)
        b = T.uniq(T.word(rng, 1, 12) for _ in range(300))
        plants = ['p/' + x for x in b[:64]]
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in plants])
        a, bf = S.write_lines(os.path.join(d, 'a'), ['p/']), S.write_lines(os.path.join(d, 'b'), b)
        for v, ok in (('3', False), ('5', False), ('33', False), ('64', False), ('x', False), ('6', True),
                      ('32', True)):
            with self.subTest(lbits=v):
                out = os.path.join(d, 'out%s.tsv' % v)
                r = S.run([S.tool('cpuprod'), tf, out, a, bf], timeout=120, env=dict(os.environ, CPUPROD_LBITS=v))
                if ok:
                    self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-300:])
                    self.assertEqual(set(count_names(out)), set(plants))
                else:
                    self.assertEqual(r.returncode, 1, (v, r.stderr.decode('utf-8', 'replace')[-300:]))
                    self.assertIn(b'CPUPROD_LBITS', r.stderr)

    # Guards against namehash -incr ignoring errors writing its state files and exiting 0.
    def test_namehash_incr_reports_unsaved_state(self):
        d = S.tempdir(self)
        p = lambda n: os.path.join(d, n)  # noqa: E731
        S.write_targets(p('targets.tsv'), [S.ref_murmur64('content/x/baz')])
        for n, lines in {'strings.txt': ['qqq'], 'dirs.txt': ['content/x'], 'extra_strings.txt': ['baz'],
                         'prefixes.txt': ['content/p']}.items():
            S.write_lines(p(n), lines)
        cmd = [S.tool('namehash'), p('strings.txt'), p('targets.tsv'), p('dirs.txt'), p('hits.tsv'), '2', '-incr']
        r = S.run(cmd + [p('state_ok')], timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-300:])
        self.assertEqual(set(count_names(p('hits.tsv'), col=4)), {'content/x/baz'})
        self.assertTrue(os.path.isfile(os.path.join(p('state_ok'), 'dirs_all.txt')))
        for broken in ('dirs_all.txt', 'prefixes.txt'):
            with self.subTest(state_file=broken):
                st = p('state_' + broken)
                r = S.run(cmd + [st], timeout=120)                # a first round fills the state
                self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-300:])
                f = os.path.join(st, broken)
                os.chmod(f, 0o444)                                # readable, but cannot be written
                self.addCleanup(os.chmod, f, 0o644)
                r = S.run(cmd + [st], timeout=120)
                self.assertEqual(r.returncode, 1, r.stderr.decode('utf-8', 'replace')[-300:])
                self.assertIn(b'cannot save the state', r.stderr)

    def test_namehash_incr_gpu_parts(self):
        # -gpu-parts: the product phases (2 folders x names, 4 layer prefixes x tokens, 7 archive groups) are written
        # as jobs (part files, batch files) instead of being hashed; their hits come from running the jobs. The state
        # goes to <parts>/state; the next round, from that state, writes only combinations with a new item.
        d = S.tempdir(self)
        p = lambda n: os.path.join(d, n)  # noqa: E731
        rounds = [
            ({'strings.txt': ['qqq'], 'dirs.txt': ['content/x'], 'extra_strings.txt': ['baz'],
              'prefixes.txt': ['Action'], 'suffixes.txt': ['_01'], 'archive_groups.txt': ['g1|content/a|rock']},
             {'content/x/baz', 'Action/baz', 'content/a/textures/m_rock_01', 'content/a/rock'}, set()),
            ({'suffixes.txt': ['_01', '_02'], 'archive_groups.txt': ['g1|content/a\tcontent/b|rock\tpebble']},
             {'content/a/m_rock_02', 'content/a/pebble', 'content/b/materials/rock_01'},
             {'content/a/rock_01', 'content/x/baz', 'Action/baz'}),     # tried in round 1: not again
        ]
        state = p('state')
        for rnd, (files, plants, tried) in enumerate(rounds):
            with self.subTest(round=rnd):
                for n, lines in files.items():
                    S.write_lines(p(n), lines)
                S.write_targets(p('targets.tsv'), [S.ref_murmur64(x) for x in plants | tried])
                parts = p('parts%d' % rnd)
                r = S.run([S.tool('namehash'), p('strings.txt'), p('targets.tsv'), p('dirs.txt'), p('hits.tsv'), '2',
                           '-incr', state, '-gpu-parts', parts], timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-300:])
                phases = {l.split(b'\t')[3] for l in S.read_bytes(p('hits.tsv')).splitlines() if l}
                self.assertFalse(phases & {b'2', b'4', b'7'}, 'product phases hashed on the CPU')
                if rnd == 0:
                    self.assertFalse(os.path.exists(os.path.join(state, 'suffixes.txt')), 'state saved by namehash')
                got = set()
                for i, line in enumerate(S.read_bytes(os.path.join(parts, 'jobs.txt')).decode().splitlines()):
                    f = line.split('\t')
                    out = p('j%d_%d.tsv' % (rnd, i))
                    cmd = ['batch', p('targets.tsv'), out, '2', f[1]] if f[0] == 'batch' else ['product', p('targets.tsv'), out, '2'] + f
                    r = S.run([S.tool('namehash')] + cmd, timeout=120)
                    self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace')[-300:])
                    got |= set(count_names(out))
                self.assertEqual(got, plants)
                # the caller (gpuloop) moves the staged state into place once the jobs are recorded
                for fn in os.listdir(os.path.join(parts, 'state')):
                    os.makedirs(state, exist_ok=True)
                    os.replace(os.path.join(parts, 'state', fn), os.path.join(state, fn))

    # Guards against a line limit that silently ends namehash's part files and optional inputs at a long line.
    def test_namehash_long_lines(self):
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64('baz')])
        for n, long_line, code, want in (('70k', 'y' * 70000, 0, {'baz'}), ('2m', 'z' * (2 << 20), 1, {})):
            with self.subTest(line=n):
                out = os.path.join(d, 'o%s.tsv' % n)
                p = S.write_lines(os.path.join(d, 'p%s' % n), ['a', long_line, 'baz'])
                r = S.run([S.tool('namehash'), 'product', tf, out, '2', p], timeout=120)
                self.assertEqual(r.returncode, code, r.stderr.decode('utf-8', 'replace')[-300:])
                self.assertEqual(dict(count_names(out)), {k: 1 for k in want})

    # Guards against a CPUPROD_THREADS that is not an integer falling back to the default silently.
    def test_cpuprod_threads_checked(self):
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64('p/abc')])
        a, b = S.write_lines(os.path.join(d, 'a'), ['p/']), S.write_lines(os.path.join(d, 'b'), ['abc', 'xyz'])
        for v, code in (('two', 1), ('2', 0)):
            with self.subTest(threads=v):
                out = os.path.join(d, 'out_%s.tsv' % v)
                r = S.run([S.tool('cpuprod'), tf, out, a, b], timeout=60, env=dict(os.environ, CPUPROD_THREADS=v))
                self.assertEqual(r.returncode, code, r.stderr.decode('utf-8', 'replace')[-300:])
                if code:
                    self.assertIn(b'CPUPROD_THREADS', r.stderr)
                else:
                    self.assertEqual(set(count_names(out)), {'p/abc'})

    # Guards against a GPUQ_FOREIGN_STALE that does not parse falling back to 20m silently.
    def test_gpuq_foreign_stale_checked(self):
        q = S.tempdir(self)                                   # its own queue folder, never the shared one
        for v, code in (('abc', 2), ('20', 2), ('0', 2), ('-1m', 2), ('5m', 0)):
            with self.subTest(value=v):
                r = S.run([S.tool('gpuq'), 'cmd', '/c', 'echo hi'], timeout=60,
                          env=dict(os.environ, GPUQ_DIR=q, GPUQ_FOREIGN_STALE=v))
                self.assertEqual(r.returncode, code, r.stderr.decode('utf-8', 'replace')[-300:])
                self.assertEqual(r.stdout.strip(), b'hi' if code == 0 else b'')


class LocKey(unittest.TestCase):
    def test_planted_key_pairs(self):
        exe = S.tool('lockey')
        for case in T.product_cases(seed=31):
            if case.size > 500000:
                continue
            with self.subTest(case=case.name):
                d = S.tempdir(self)
                pairs = os.path.join(d, 'pairs.tsv')
                with open(pairs, 'wb') as f:
                    for i, p in enumerate(case.plants):
                        f.write(b'%08x\t%08x\tL%d\n' % (S.ref_thin32('set_' + p + '_name'),
                                                       S.ref_thin32('set_' + p + '_desc'), i))
                r = S.run([exe, pairs, 'set_', '_name', '_desc', '2'] + case.files(d), timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                got = {}
                for line in r.stdout.splitlines():
                    lab, _, core = line.rstrip(b'\r').partition(b'\t')
                    got.setdefault(core.decode(), set()).add(lab.decode())
                for i, p in enumerate(case.plants):
                    self.assertIn('L%d' % i, got.get(p, ()), 'lockey missed plant %r in %r' % (p, case))
                for core in got:
                    self.assertTrue(case.is_member(core), core)

    # Guards against lockey failing on an empty part file.
    def test_empty_part_is_not_a_crash(self):
        d = S.tempdir(self)
        pairs = os.path.join(d, 'pairs.tsv')
        with open(pairs, 'w') as f:
            f.write('%08x\t%08x\tL\n' % (S.ref_thin32('a_x_name'), S.ref_thin32('a_x_desc')))
        empty = os.path.join(d, 'empty.txt')
        open(empty, 'w').close()
        r = S.run([S.tool('lockey'), pairs, 'a_', '_name', '_desc', '2', S.write_lines(os.path.join(d, 'p'), ['x']),
                   empty], timeout=30)
        self.assertNotIn(b'panic', r.stderr)
        self.assertEqual(r.stdout.strip(), b'')

    # Guards against a workers argument of 0 or not a number starting no worker (a hang, or nothing checked): lockey
    # must refuse the value or do the work.
    def test_bad_workers_value_does_not_hang(self):
        d = S.tempdir(self)
        pairs = os.path.join(d, 'pairs.tsv')
        with open(pairs, 'w') as f:
            f.write('%08x\t%08x\tL\n' % (S.ref_thin32('a_x_name'), S.ref_thin32('a_x_desc')))
        part = S.write_lines(os.path.join(d, 'p'), ['x', 'y'])
        for w in ('0', 'abc'):
            try:
                r = S.run([S.tool('lockey'), pairs, 'a_', '_name', '_desc', w, part], timeout=15)
            except S.subprocess.TimeoutExpired:
                self.fail('lockey hung with workers=%r' % w)
            self.assertTrue(r.returncode != 0 or r.stdout.strip() == b'L' + bytes([9]) + b'x', (w, r.stdout, r.stderr[-300:]))


if __name__ == '__main__':
    unittest.main()
