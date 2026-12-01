"""GPU tools find planted names: gpuprod (single product and -batch, compared with cpuprod), gpumitm, gputhin
(-single and group mode), gpusolve (end solve, middle solve with -ends, -group), gpukey, gpulen, gpupeel, and
argument checks (switch values, gpupeel's required flags).

Runs only with STINGRAY_TEST_GPU=1 and nvidia-smi on PATH. Every run goes through the shared GPU queue
($STINGRAY_GPUQ, default bin/gpuq.exe) as `<gpuq> -max-min 1 <tool> <args>`; each run is small (well under 2 s of GPU
time) and the whole file stays around half a minute including queue start-up.
"""
import collections
import os
import random
import re
import unittest

from . import support as S
from . import toolcases as T

_reason = S.gpu_skip_reason()


def counts(path, col=2):
    c = collections.Counter()
    if os.path.exists(path):
        for line in S.read_bytes(path).splitlines():
            p = line.rstrip(b'\r').split(b'\t')
            if len(p) > col:
                c[p[col].decode('utf-8', 'surrogateescape')] += 1
    return c


@unittest.skipIf(_reason, _reason)
class GpuTools(unittest.TestCase):
    def gpu(self, tool, args):
        r = S.run_gpu(S.tool(tool), args, label=tool)
        self.assertNotEqual(r.returncode, 124, '%s hit the gpuq one-minute limit' % tool)
        self.assertEqual(r.returncode, 0, '%s failed: %s' % (tool, (r.stdout + r.stderr).decode('utf-8', 'replace')[-1500:]))
        return r

    def targets_for(self, d, case):
        return S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in case.plants] + case.decoys)

    # -------------------------------------------------------------------------------------------------- gpuprod
    def test_gpuprod_single_product_vs_cpuprod(self):
        cases = T.product_cases(seed=41, big=True)
        picked = [c for c in cases if c.name in ('one part, lengths 1-40', 'empty strings in every part',
                                                  'names longer than 255 bytes', 'a part line over 255 bytes')]
        for case in picked:
            with self.subTest(case=case.name):
                d = S.tempdir(self)
                tf = self.targets_for(d, case)
                files = case.files(d)
                out = os.path.join(d, 'gpu.tsv')
                self.gpu('gpuprod', [tf, out] + files)
                got = counts(out)
                tset = {S.ref_murmur64(p) for p in case.plants} | set(case.decoys)
                want = [p for p in case.plants if T.reachable_skip_long(case, p)]     # lines over 255 are skipped
                T.check(self, case, got, tset, S.ref_murmur64, want, 'gpuprod')
                cout = os.path.join(d, 'cpu.tsv')
                r = S.run([S.tool('cpuprod'), tf, cout] + files, timeout=120)
                self.assertEqual(r.returncode, 0, r.stderr)
                self.assertEqual(set(got), set(counts(cout)), 'gpuprod and cpuprod disagree on the same input')

    # Guards against single-product mode writing a name once per combination of part lines that spells it (batch mode
    # and cpuprod write it once).
    def test_gpuprod_single_writes_each_name_once(self):
        d = S.tempdir(self)
        a = ['x/a', 'x/ab', 'x/'] + ['x/q%d' % i for i in range(50)]
        b = ['bc', 'c', 'abc'] + ['w%d' % i for i in range(3000)]
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64('x/abc')])
        out = os.path.join(d, 'out.tsv')
        self.gpu('gpuprod', [tf, out, S.write_lines(os.path.join(d, 'a'), a), S.write_lines(os.path.join(d, 'b'), b)])
        self.assertEqual(counts(out), {'x/abc': 1})

    def test_gpuprod_batch(self):
        cases = T.product_cases(seed=42, big=True)
        d = S.tempdir(self)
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
        self.gpu('gpuprod', ['-batch', tf, out, bf])
        got = counts(out)
        self.assertFalse([n for n, k in got.items() if k > 1], 'batch mode writes each name once (documented)')
        for c in cases:
            want = [p for p in c.plants if T.reachable_skip_long(c, p)]
            missing = [p for p in want if p not in got]
            self.assertFalse(missing, 'gpuprod -batch missed plants of %r: %r' % (c, missing[:3]))
        tset = set(S.ref_murmur64(p) for p in plants) | set(decoys)
        for n in got:
            self.assertIn(S.ref_murmur64(n), tset)
            self.assertTrue(any(c.is_member(n) for c in cases), n)

    # -------------------------------------------------------------------------------------------------- gpumitm
    def test_gpumitm(self):
        # no empty string on the suffix side (known mitm bug, see test_hashes); suffixes over 250 bytes are skipped
        for case in T.product_cases(seed=43):
            if case.name not in ('five parts', 'block-aligned entries', 'single-entry parts'):
                continue
            with self.subTest(case=case.name):
                d = S.tempdir(self)
                tf = self.targets_for(d, case)
                out = os.path.join(d, 'out.tsv')
                self.gpu('gpumitm', ['-vram', '1', tf, out] + case.files(d))
                T.check(self, case, counts(out), {S.ref_murmur64(p) for p in case.plants} | set(case.decoys),
                        S.ref_murmur64, case.plants, 'gpumitm')

    # A candidate whose suffix is the empty string and whose length is a multiple of 8 has no tail multiply, so the
    # table needs an entry for it besides the short-suffix one.
    def test_gpumitm_block_aligned_prefix_with_empty_suffix(self):
        rng = random.Random(51)
        pre = T.uniq([T.word(rng, 8, 8) for _ in range(20)] + [T.word(rng, 16, 16) for _ in range(20)])
        suf = ['', '_x', '_lod0']
        plants = [pre[3], pre[25], pre[5] + '_x']
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in plants])
        out = os.path.join(d, 'out.tsv')
        self.gpu('gpumitm', ['-vram', '1', tf, out, S.write_lines(os.path.join(d, 'a'), pre),
                             S.write_lines(os.path.join(d, 'b'), suf)])
        got = set(counts(out))
        self.assertFalse([p for p in plants if p not in got], 'gpumitm missed %r' % [p for p in plants if p not in got])

    # Guards against a -filter outside 10..36 switching the filter off silently (0 is the documented "no filter").
    def test_gpumitm_filter_range(self):
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64('bar_some_long_suffix')])
        a = S.write_lines(os.path.join(d, 'a'), ['foo_', 'bar_'])
        b = S.write_lines(os.path.join(d, 'b'), ['some_long_suffix', 'other_long_suffix'])
        for v in ('5', '37', '-1'):
            r = S.run_gpu(S.tool('gpumitm'), ['-filter', v, tf, os.path.join(d, 'o%s.tsv' % v), a, b], label='gpumitm')
            self.assertEqual(r.returncode, 1, (v, r.stderr.decode('utf-8', 'replace')[-300:]))
            self.assertIn(b'-filter', r.stderr)
        for v in ('0', '10'):
            out = os.path.join(d, 'o%s.tsv' % v)
            self.gpu('gpumitm', ['-filter', v, tf, out, a, b])
            self.assertEqual(set(counts(out)), {'bar_some_long_suffix'})

    # -------------------------------------------------------------------------------------------------- gputhin
    def test_gputhin_single(self):
        case = T.product_cases(seed=44)[1]          # empty strings in every part
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_thin32(p) for p in case.plants], bits=32)
        out = os.path.join(d, 'out.tsv')
        self.gpu('gputhin', ['-single', tf, out] + case.files(d))
        T.check(self, case, set(counts(out)), {S.ref_thin32(p) for p in case.plants}, S.ref_thin32, case.plants,
                'gputhin -single')

    # Guards against -single writing a string once per combination of part lines that spells it (the docs say once per
    # run, as in gpuprod).
    def test_gputhin_single_writes_each_name_once(self):
        d = S.tempdir(self)
        a = ['x/a', 'x/ab', 'x/'] + ['x/q%d' % i for i in range(50)]
        b = ['bc', 'c', 'abc'] + ['w%d' % i for i in range(3000)]
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_thin32('x/abc')], bits=32)
        out = os.path.join(d, 'out.tsv')
        self.gpu('gputhin', ['-single', tf, out, S.write_lines(os.path.join(d, 'a'), a),
                             S.write_lines(os.path.join(d, 'b'), b)])
        got = counts(out)
        self.assertEqual(got.get('x/abc'), 1, got)
        self.assertFalse([n for n, k in got.items() if k > 1], got)

    # Guards against group mode writing an -unconf line once per combination of part lines that spells X.
    def test_gputhin_unconf_writes_each_line_once(self):
        d = S.tempdir(self)
        groups = os.path.join(d, 'groups.tsv')
        with open(groups, 'w') as f:
            f.write('unitA\t%08x\t%08x\n' % (S.ref_thin32('x/abc'), S.ref_thin32('g_x/abc_shadow')))
        tmpl = S.write_lines(os.path.join(d, 'tmpl'), ['never_{}_matches'])
        a = ['x/a', 'x/ab', 'x/'] + ['x/q%d' % i for i in range(50)]
        b = ['bc', 'c', 'abc'] + ['w%d' % i for i in range(3000)]
        out, unc = os.path.join(d, 'out.tsv'), os.path.join(d, 'unconf.tsv')
        self.gpu('gputhin', ['-tmpl', tmpl, '-unconf', unc, groups, out, S.write_lines(os.path.join(d, 'a'), a),
                             S.write_lines(os.path.join(d, 'b'), b)])
        got = counts(unc)
        self.assertEqual(got.get('x/abc'), 1, got)
        self.assertFalse([n for n, k in got.items() if k > 1], got)

    def test_gputhin_group(self):
        rng = random.Random(45)
        parts = [['bone_', 'node_', ''], T.uniq(T.word(rng, 2, 9, 'abcdefghijklmnop') for _ in range(400))]
        x = parts[0][0] + parts[1][17]
        d = S.tempdir(self)
        tmpl = S.write_lines(os.path.join(d, 'tmpl.txt'), ['g_{}_shadow'])
        groups = os.path.join(d, 'groups.tsv')
        with open(groups, 'w') as f:
            f.write('unitA\t%08x\t%08x\n' % (S.ref_thin32(x), S.ref_thin32('g_%s_shadow' % x)))
            f.write('unitB\t%08x\t%08x\n' % (S.ref_thin32('nothing_here'), S.ref_thin32('g_nothing_shadow')))
        out = os.path.join(d, 'out.tsv')
        files = [S.write_lines(os.path.join(d, 'p%d' % i), p) for i, p in enumerate(parts)]
        self.gpu('gputhin', ['-tmpl', tmpl, groups, out] + files)
        got = counts(out)
        self.assertIn(x, got, 'gputhin group mode missed a confirmed plant')
        for n in got:
            self.assertIn(S.ref_thin32(n), {S.ref_thin32(x), S.ref_thin32('g_%s_shadow' % x)}, n)

    # ------------------------------------------------------------------------------------------------- gpusolve
    def solve_case(self, rng, ends):
        parts = [['content/', 'units/abc/', ''], T.uniq(T.word(rng, 0, 13) for _ in range(40))]
        cs = 'abcdefghijklmnopqrstuvwxyz0123456789_'
        plants = []
        for _ in range(10):
            b = rng.choice(parts[0]) + rng.choice(parts[1])
            u = rng.randint(1, 8 - len(b) % 8)
            plants.append(b + ''.join(rng.choice(cs) for _ in range(u)) + (rng.choice(ends) if ends else ''))
        return parts, T.uniq(plants)

    def run_solve(self, parts, plants, ends):
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64(p) for p in plants])
        out = os.path.join(d, 'out.tsv')
        files = [S.write_lines(os.path.join(d, 'p%d' % i), p) for i, p in enumerate(parts)]
        args = ['-ends', S.write_lines(os.path.join(d, 'ends.txt'), ends)] if ends else []
        self.gpu('gpusolve', args + [tf, out] + files)
        got = set(counts(out)) | set(counts(out + '.solve.tsv'))       # without -vocab every hit is for review
        tset = {S.ref_murmur64(p) for p in plants}
        for n in got:
            self.assertIn(S.ref_murmur64(n), tset, 'gpusolve reported a name that does not hash to a target')
        return got

    def test_gpusolve_end(self):
        parts, plants = self.solve_case(random.Random(46), None)
        got = self.run_solve(parts, plants, None)
        missing = [p for p in plants if p not in got]
        self.assertFalse(missing, 'gpusolve missed %r' % missing[:3])

    def test_gpusolve_middle_with_ends(self):
        ends = ['_diffuse', '/lod0', '_n', '_normal_map_long']
        parts, plants = self.solve_case(random.Random(47), ends)
        got = self.run_solve(parts, plants, ends)
        missing = [p for p in plants if p not in got]
        self.assertFalse(missing, 'gpusolve -ends missed %r' % missing[:3])

    # Guards against -batch ignoring -ends, -min, -max and positional arguments silently (each job line has its own).
    def test_gpusolve_batch_refuses_job_flags(self):
        d = S.tempdir(self)
        tf = S.write_targets(os.path.join(d, 't.tsv'), [S.ref_murmur64('content/x/abc')])
        p = S.write_lines(os.path.join(d, 'p'), ['content/x/'])
        out = os.path.join(d, 'out.tsv')
        bf = os.path.join(d, 'jobs.tsv')
        with open(bf, 'w') as f:
            f.write('%s\t%s\t-\t1\t6\t%s\n' % (tf, out, p))
        ends = S.write_lines(os.path.join(d, 'e'), [''])
        for extra in (['-min', '3', '-batch', bf], ['-max', '5', '-batch', bf], ['-ends', ends, '-batch', bf],
                      ['-batch', bf, 'x']):
            r = S.run_gpu(S.tool('gpusolve'), extra, label='gpusolve')
            self.assertEqual(r.returncode, 2, (extra, r.stderr.decode('utf-8', 'replace')[-300:]))
        self.gpu('gpusolve', ['-batch', bf])
        self.assertIn('content/x/abc', set(counts(out)) | set(counts(out + '.solve.tsv')))

    def test_gpusolve_group_file(self):
        # two targets of one group solved from the same beginning: their group lines go to <out>.group.tsv, not out.tsv
        d = S.tempdir(self)
        names = ['content/props/x_abc', 'content/props/x_qrs']          # beginning of 16 bytes, 3 solved bytes each
        hs = [S.ref_murmur64(n) for n in names]
        tf = S.write_targets(os.path.join(d, 't.tsv'), hs)
        grp = os.path.join(d, 'groups.tsv')
        with open(grp, 'w') as f:
            f.write(''.join('%016x\tg1\n' % h for h in hs))
        p = S.write_lines(os.path.join(d, 'p'), ['content/props/x_'])
        out = os.path.join(d, 'out.tsv')
        self.gpu('gpusolve', ['-min', '3', '-max', '3', '-group', grp, tf, out, p])
        self.assertEqual(set(counts(out + '.group.tsv')), set(names))
        with open(out + '.group.tsv') as f:
            self.assertTrue(all(l.startswith('group:g1\t') for l in f if l.strip()))
        self.assertFalse(os.path.exists(out) and 'group:' in open(out).read(), 'group lines went to out.tsv')
        self.assertEqual(set(counts(out + '.solve.tsv')), set(names))      # without -vocab every hit is for review

    # Switches and required flags are checked before the GPU is opened.
    def test_bad_switch_and_missing_flags_refused(self):
        d = S.tempdir(self)
        kits = os.path.join(d, 'kits.tsv')
        with open(kits, 'w') as f:
            f.write('a\t%016x\tx\n' % 1)
        for args, env, code in ((['-last', '_veter', kits], {}, 2), (['-tail', 'an_', kits], {}, 2),
                                (['-tail', 'an_', '-last', '_veter', kits], {'GPUPEEL_STATS': 'maybe'}, 1)):
            with self.subTest(args=args, env=env):
                r = S.run([S.tool('gpupeel')] + args, timeout=60, env=dict(os.environ, **env))
                self.assertEqual(r.returncode, code, r.stderr.decode('utf-8', 'replace')[-300:])

    # --------------------------------------------------------------------------------------------------- gpukey
    def test_gpukey(self):
        rng = random.Random(48)
        cs = 'abcdefghijklmnopqrstuvwxyz0123456789_'
        plants = ['loc_' + ''.join(rng.choice(cs) for _ in range(n)) + suf for n, suf in ((1, '_name'), (3, '_desc'),
                                                                                         (4, '_name'))]
        plants.append('ui_' + 'q7' + '_desc')
        d = S.tempdir(self)
        tf = os.path.join(d, 't.tsv')
        with open(tf, 'w') as f:
            f.write(''.join('%08x\tP%d\n' % (S.ref_thin32(p), i) for i, p in enumerate(plants)))
        r = self.gpu('gpukey', ['-prefix', 'loc_,ui_', '-suffix', '_name,_desc', '-min', '1', '-max', '4', tf])
        got = set()
        for line in r.stdout.decode('utf-8', 'replace').splitlines():
            p = line.split('\t')
            if len(p) >= 2:
                got.add(p[1])
                self.assertEqual(S.ref_thin32(p[1]), int(p[0], 16), line)
        self.assertFalse([p for p in plants if p not in got], 'gpukey missed plants; printed %r' % sorted(got)[:5])

    # --------------------------------------------------------------------------------------------------- gpulen
    def test_gpulen(self):
        rng = random.Random(49)
        P, T_ = 'content/props/', '_variant_long'
        F = ''.join(rng.choice('abcdefghijklmnopqrstuvwxyz') for _ in range(5))
        ends = ['_a', '_bb', '_ccc', '_dddd']
        d = S.tempdir(self)
        obs = os.path.join(d, 'obs.tsv')
        with open(obs, 'w') as f:
            f.write(''.join('%016x\t%s\n' % (S.ref_murmur64(P + F + T_ + e), e) for e in ends))
        out = os.path.join(d, 'out.tsv')
        self.gpu('gpulen', ['-prefix', P, '-suffix', T_, '-a', '4-6', obs, out])
        got = set(counts(out))
        want = {P + F + T_ + e for e in ends}
        self.assertTrue(want <= got, 'gpulen missed %r (got %r)' % (sorted(want - got), sorted(got)[:4]))

    # -------------------------------------------------------------------------------------------------- gpupeel
    def test_gpupeel(self):
        rng = random.Random(50)
        cs = 'abcdefghijklmnopqrstuvwxyz0123456789_/'
        shared, mid, last, tail = 'content/', 'shared_x', '_veter', 'an_'
        words = ['a', 'bb', 'ccc']
        d = S.tempdir(self)
        kits = os.path.join(d, 'kits.tsv')
        lasts = {}
        with open(kits, 'w') as f:
            for k in ('kitA', 'kitB'):
                early = ''.join(rng.choice(cs) for _ in range(8))
                lasts[k] = ''.join(rng.choice(cs) for _ in range(8 - len(last))) + last
                for w in words:
                    name = shared + early + mid + lasts[k] + tail + w
                    f.write('%s\t%016x\t%s\n' % (k, S.ref_murmur64(name), w))
        r = self.gpu('gpupeel', ['-tail', tail, '-last', last, '-m', '1', kits])
        text = r.stdout.decode('utf-8', 'replace')
        m = [l for l in text.splitlines() if l.startswith('PASS') and '"%s"' % mid in l]
        self.assertTrue(m, 'gpupeel did not report the shared block %r:\n%s' % (mid, text[-800:]))
        for k, v in lasts.items():
            self.assertIn('%s="%s"' % (k, v), m[0])


if __name__ == '__main__':
    unittest.main()
