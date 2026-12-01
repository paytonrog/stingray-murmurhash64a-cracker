"""The engine end to end on a tiny fake game, and the generic rules' three modes against each other.

loop/paths.py finds games only under games/<id>/, so the fake game is games/_testgame_<pid>_<n>/ with its work folder
work/_testgame_<pid>_<n>/; both are removed by a cleanup registered as soon as they exist (and stale ones of dead
test processes are removed on the next run). Real games' names and work data are never touched.

The fake game has a few known names and a resource list with their hashes, random unnamed hashes, and "plants":
unnamed names the generic rules (loop/generic_rules.py) can derive from the known ones. The real pipeline runs:
mine_strings.py targets -> the game's rule module gen | hashprobe -> mine_strings.py merge-hits.
"""
import os
import re
import unittest

from . import support as S

KNOWN = ['content/props/crate/crate_01', 'content/props/crate/crate_02',
         'content/props/barrel/barrel_a_diffuse', 'content/props/barrel/barrel_b_normal',
         'content/armor/set_a/set_a_torso', 'content/armor/set_a/set_a_legs', 'content/armor/set_b/set_b_torso']
PLANTS = {
    'content/props/crate/crate_03': 'NUMBER (a number counts on)',
    'content/props/barrel/barrel_a_normal': 'SUFFIX (stem x ending of the same folder)',
    'content/armor/set_b/set_b_legs': 'MOVE (leaf under a sibling folder, renamed)',
    'content/props/crate/crate': 'SELF (<folder>/<folder name>)',
}
REJECTED = 'content/props/crate/crate'          # one plant is listed in rejected.tsv: the merge must keep it out


def read_targets(path):
    out = set()
    with open(path, encoding='utf-8') as f:
        for line in f:
            p = line.rstrip('\n').split('\t')
            if len(p) == 3 and p[1] == '64':
                out.add(int(p[2], 16))
    return out


class EngineEndToEnd(unittest.TestCase):
    def setUp(self):
        self.hashprobe = S.tool('hashprobe')
        self.game = S.TempGame(KNOWN, unnamed=list(PLANTS), decoys=25, rejected=[REJECTED])
        self.addCleanup(self.game.close)
        self.rules = os.path.join(self.game.dir, 'rules', 'generic.py')
        self.ms = os.path.join(S.ROOT, 'loop', 'mine_strings.py')

    def round(self, tag):
        """targets -> gen | hashprobe -> merge-hits; returns (targets, hit names, merge stdout)."""
        g = self.game
        r = g.py([self.ms, 'targets'])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        tpath = os.path.join(g.work, 'targets.tsv')
        targets = read_targets(tpath)
        r = g.py([self.rules, 'gen'])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        p = S.run([self.hashprobe, tpath], input=r.stdout, timeout=60)
        self.assertEqual(p.returncode, 0, p.stderr)
        hits = os.path.join(g.work, 'hits-%s.tsv' % tag)
        with open(hits, 'wb') as f:
            f.write(p.stdout)
            # a line whose hash does not match its name: merge-hits re-hashes and must drop it
            f.write(b'resource\t%016x\tcontent/props/not_this_name\n' % S.ref_murmur64(KNOWN[0]))
        names = {l.split(b'\t')[2].decode() for l in p.stdout.splitlines() if l.count(b'\t') >= 2}
        r = g.py([self.ms, 'merge-hits', hits])
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        return targets, names, r.stdout.decode('utf-8', 'replace')

    def test_pipeline(self):
        g = self.game
        known_h = {S.ref_murmur64(n) for n in KNOWN}
        plant_h = {S.ref_murmur64(n) for n in PLANTS}

        targets, names, out = self.round('1')
        self.assertTrue(plant_h <= targets, 'targets.tsv lacks unnamed resources')
        self.assertFalse(known_h & targets, 'targets.tsv lists names the index already has')
        for n, rule in PLANTS.items():
            self.assertIn(n, names, 'the generic rules did not derive %s (%s)' % (n, rule))
        idx = S.read_index(g.index)
        for n in PLANTS:
            key = ('murmur64', '%016x' % S.ref_murmur64(n))
            if n == REJECTED:
                self.assertNotIn(key, idx, 'merge-hits merged a name listed in rejected.tsv')
            else:
                self.assertEqual(idx.get(key), n, 'plant %s was found but not merged' % n)
        for n in KNOWN:
            self.assertEqual(idx.get(('murmur64', '%016x' % S.ref_murmur64(n))), n, 'a known name was lost')
        self.assertNotIn('content/props/not_this_name', idx.values(), 'merge-hits took a line with a wrong hash')
        self.assertEqual(S.check_index(g.index, g.rejected), [])
        r = g.py([os.path.join(S.ROOT, 'scripts', 'verify.py')])
        self.assertEqual(r.returncode, 0, r.stdout.decode('utf-8', 'replace'))
        m = re.search(r'merged (\d+) names', out)
        self.assertTrue(m, out)
        self.assertEqual(int(m.group(1)), len(PLANTS) - 1)

        before = S.read_bytes(g.index)
        targets2, names2, out2 = self.round('2')
        self.assertFalse((plant_h - {S.ref_murmur64(REJECTED)}) & targets2, 'merged names are still targets')
        self.assertIn(S.ref_murmur64(REJECTED), targets2, 'a rejected name stays unnamed, so it stays a target')
        self.assertRegex(out2, r'merged 0 names', 'a second round merged something new')
        self.assertEqual(S.read_bytes(g.index), before, 'a round with nothing new changed index.tsv')
        self.assertFalse(os.path.exists(g.index + '.lock'), 'merge left its lock file')


class GenericRulesModesAgree(unittest.TestCase):
    """loop/generic_rules.py: `count`, `gen` and `gen-batch` describe the same candidates."""

    def modes(self, game_id, rules, tmp, batch_cap=None):
        r = S.run_py([rules, 'count'], game=game_id)
        self.assertEqual(r.returncode, 0, r.stderr)
        counts = {}
        for line in r.stdout.decode().splitlines():
            p = line.split()
            if len(p) == 2:
                counts[p[0]] = int(p[1])
        bf = os.path.join(tmp, 'batch.txt')
        r = S.run_py([rules, 'gen-batch', bf], game=game_id, timeout=300)
        self.assertEqual(r.returncode, 0, r.stderr)
        if batch_cap and os.path.getsize(bf) > batch_cap:
            os.remove(bf)
            return counts, None, None
        products, whole = S.parse_batch(bf)
        os.remove(bf)
        self.assertTrue(whole, 'gen-batch file does not end with a complete product')
        return counts, products, sum(S.product_size(p) for p in products)

    def test_fake_game_all_modes(self):
        game = S.TempGame(KNOWN, unnamed=list(PLANTS))
        self.addCleanup(game.close)
        d = S.tempdir(self)
        rules = os.path.join(S.ROOT, 'loop', 'generic_rules.py')
        counts, products, total = self.modes(game.id, rules, d)
        r = S.run_py([rules, 'gen'], game=game.id)
        self.assertEqual(r.returncode, 0, r.stderr)
        gen = [l.rstrip('\r') for l in r.stdout.decode().split('\n')[:-1]]
        self.assertEqual(sum(counts.values()), len(gen), 'count total != number of gen lines')
        self.assertEqual(total, len(gen), 'gen-batch product sizes != number of gen lines')
        batch = [c for p in products for c in S.expand(p)]
        self.assertEqual(gen, batch, 'gen and the expanded gen-batch differ')
        for name in counts:      # every rule can be run alone, and the parts add up
            r = S.run_py([rules, 'gen', name], game=game.id)
            self.assertEqual(r.returncode, 0, r.stderr)
            self.assertEqual(len(r.stdout.decode().split('\n')[:-1]), counts[name], 'rule %s alone' % name)

    def test_real_games_count_matches_batch(self):
        # every real game whose names are present: count == the sizes of the gen-batch products (bounded)
        tried = 0
        for g in S.games():
            with self.subTest(game=g):
                d = S.tempdir(self)
                counts, products, total = self.modes(g, os.path.join(S.ROOT, 'loop', 'generic_rules.py'), d,
                                                     batch_cap=400 << 20)
                if products is None:
                    continue
                tried += 1
                self.assertEqual(sum(counts.values()), total, '%s: count total != gen-batch product sizes' % g)
        if not tried:
            self.skipTest('every game\'s gen-batch was over the size bound')


class GenBatchDetection(unittest.TestCase):
    """gpuloop runs `gen-batch` for the modules rulelib.module_has finds it in. Guards against a source-text check
    that misses a thin wrapper handing its command line to generic_rules.main() (the wrapper then fell back to the
    slow text stream every round)."""

    CODE = ('import sys, rulelib\n'
            'for f in sys.argv[1:]:\n'
            '    print(int(rulelib.module_has(f, "gen_batch")), int(rulelib.module_has(f, "big")))\n')

    def test_wrapper_and_plain_modules(self):
        game = S.TempGame(KNOWN)
        self.addCleanup(game.close)
        rules = os.path.join(game.dir, 'rules')
        plain = os.path.join(rules, 'plain.py')         # gen only
        own = os.path.join(rules, 'own.py')             # its own gen_batch and big
        alias = os.path.join(rules, 'alias.py')         # imports generic_rules under another name, delegates
        helper = os.path.join(rules, 'helper.py')       # uses generic_rules for a helper only: no gen-batch
        files = {plain: 'import sys\n\ndef gen():\n    print("a/b")\n\nif __name__ == "__main__":\n    gen()\n',
                 own: 'def gen_batch(path):\n    pass\n\n\ndef big():\n    pass\n',
                 alias: 'import generic_rules as g\n\nif __name__ == "__main__":\n    g.main()\n',
                 helper: 'import generic_rules\n\nprint(generic_rules.cut("a_b", 1))\n'}
        for f, text in files.items():
            with open(f, 'w', encoding='utf-8', newline='\n') as fh:
                fh.write(text)
        wrapper = os.path.join(rules, 'generic.py')     # TempGame's wrapper: generic_rules.main()
        order = [wrapper, plain, own, alias, helper]
        r = S.run_py(['-c', self.CODE] + order, game=game.id, cwd=os.path.join(S.ROOT, 'loop'))
        self.assertEqual(r.returncode, 0, r.stderr)
        got = [tuple(int(x) for x in l.split()) for l in r.stdout.decode().splitlines()]
        self.assertEqual(got, [(1, 0), (0, 0), (1, 1), (1, 0), (0, 0)])
        for g in S.games():      # the real games' wrappers that delegate to generic_rules must be detected too
            for m in S.rule_modules(g):
                path = os.path.join(S.game_dir(g), 'rules', m + '.py')
                with open(path, encoding='utf-8', errors='replace') as fh:
                    src = fh.read()
                if 'generic_rules.main(' in src:
                    r = S.run_py(['-c', self.CODE, path], game=g, cwd=os.path.join(S.ROOT, 'loop'))
                    self.assertEqual(r.returncode, 0, r.stderr)
                    self.assertTrue(r.stdout.decode().startswith('1 '), '%s: gen-batch not detected' % path)


class GpuLockDir(unittest.TestCase):
    """The loop and the sibling step wait for gpuq's lock owner file where gpuq keeps it: GPUQ_DIR when set, else the
    folder of the tools (CRACKER_BIN). Guards against the sibling step reading <bin>/gpu.lock while gpuq (GPUQ_DIR)
    writes elsewhere: it then took a held GPU for 'still queued' and killed the batch at the time cap. No GPU is used:
    Popen is replaced by a fake process whose pid the owner file names."""

    CODE = r'''
import os, sys, time, subprocess, tempfile
import paths, gpuloop, sibling_step
out = []
assert paths.BIN == os.environ['CRACKER_BIN'], paths.BIN
assert paths.NAMEHASH == os.path.join(os.environ['CRACKER_BIN'], 'namehash.exe')
assert paths.gpu_lock_dir() == os.path.join(os.environ['GPUQ_DIR'], 'gpu.lock'), paths.gpu_lock_dir()
os.makedirs(paths.gpu_lock_dir(), exist_ok=True)
with open(os.path.join(paths.gpu_lock_dir(), 'owner'), 'w') as f:
    f.write('pid=424242\n')
open(paths.GPUQ, 'w').close()        # GpuRun only checks that gpuq.exe exists

class Fake:
    pid, returncode = 424242, None
    def __init__(self, *a, **k):
        self.n = 0
        self.stdout = iter(())
    def poll(self):
        self.n += 1
        if self.n > 3:
            self.returncode = 0
        return self.returncode
    def wait(self, *a):
        self.returncode = 0
        return 0

killed = []
subprocess.Popen = Fake
sibling_step.kill_tree = lambda p: killed.append('sibling')
gpuloop.subprocess.run = lambda *a, **k: killed.append('gpuloop')
tmp = tempfile.mkdtemp(dir=os.environ['T'])
# gpuloop: the deadline is already past, so a lock it cannot see would leave the queue (kill, not run)
code, capped, secs, waited = gpuloop.GpuRun(['x'], 60, time.time() - 1, os.path.join(tmp, 'g.log'), False).run()
print('gpuloop', capped, killed)
cfg = sibling_step.Cfg(state=os.path.join(tmp, 's.json'), queue=os.path.join(tmp, 'q.tsv'), tmp=os.path.join(tmp, 't'),
                       solver=None)
R = sibling_step.Runner(cfg, sibling_step.load_state(cfg), [], {}, set(), deadline=time.time() - 1, log=out.append)
R.run_batch([])
print('sibling', killed, out)
'''

    def test_lock_follows_gpuq_dir(self):
        d = S.tempdir(self)
        q, b = os.path.join(d, 'queue'), os.path.join(d, 'bin')
        os.makedirs(q)
        os.makedirs(b)
        env = S.py_env(S.games()[0], GPUQ_DIR=q, CRACKER_BIN=b, T=d)
        env.pop('GPULOOP_REST', None)
        env.pop('SIB_SOLVER_CMD', None)
        r = S.run([S.PY, '-c', self.CODE], cwd=os.path.join(S.ROOT, 'loop'), env=env, timeout=120)
        self.assertEqual(r.returncode, 0, r.stderr.decode('utf-8', 'replace'))
        lines = r.stdout.decode('utf-8', 'replace').splitlines()
        self.assertEqual(lines[0], 'gpuloop False []', 'gpuloop did not see the lock in GPUQ_DIR: %s' % lines)
        self.assertTrue(lines[1].startswith('sibling []'), 'the sibling step did not see the lock in GPUQ_DIR: %s'
                        % lines)
        self.assertNotIn('still queued', lines[1])


def tool_bin(tc, names, **extra_env):
    """A temp CRACKER_BIN holding copies of the built tools `names` -> its path."""
    import shutil
    b = os.path.join(S.tempdir(tc), 'bin')
    os.makedirs(b)
    for n in names:
        shutil.copy2(S.tool(n), os.path.join(b, n + '.exe'))
    return b


class GpuLoopGenStreams(unittest.TestCase):
    """loop/gpuloop.py's gen step on the CPU (canary off, --gen-cpu, no GPU): a failed stream makes the loop exit 3;
    a gen-batch that exits 0 with an old batch file is a broken generator (the old file is never hashed, the text
    stream runs instead) and its stdout goes to a log file; hashprobe's stderr is logged with a timestamp."""

    STALE = 'content/props/barrel/barrel_a_normal'   # only in the old batch file: must not be found
    TEXT = 'content/props/crate/crate_03'           # what the text stream prints
    BAD = ('import sys\n\ndef gen():\n    print("content/props/crate/crate_03")\n    sys.exit("bad: broken on purpose")\n'
           '\nif __name__ == "__main__":\n    gen()\n')
    NOFILE = r'''import os, sys, time

def gen_batch(path):
    print("GENBATCH-STDOUT-MARKER")
    with open(path, "w", encoding="utf-8", newline="\n") as fh:
        fh.write("content/props/barrel/\n\x01\nbarrel_a_normal\n\x01\n\x02\n")
    old = time.time() - 3600
    os.utime(path, (old, old))   # as if left by an earlier run

def gen():
    print("content/props/crate/crate_03")

if __name__ == "__main__":
    gen_batch(sys.argv[2]) if sys.argv[1] == "gen-batch" else gen()
'''
    CODE = ('import sys, gpuloop\n'
            'gpuloop.Loop.canary = lambda self: None\n'
            'sys.argv = ["gpuloop.py", "--no-incr", "--no-big", "--no-sibling", "--no-merge", "--gen-cpu",\n'
            '            "--max-rounds", "1", "--budget-min", "3", "--modules", sys.argv[1]]\n'
            'gpuloop.main()\n')

    def test_failed_stream_stale_batch_and_probe_stderr(self):
        game = S.TempGame(KNOWN, unnamed=list(PLANTS))
        self.addCleanup(game.close)
        for name, text in (('bad', self.BAD), ('nofile', self.NOFILE)):
            with open(os.path.join(game.dir, 'rules', name + '.py'), 'w', encoding='utf-8', newline='\n') as f:
                f.write(text)
        b = tool_bin(self, ['hashprobe', 'namehash'])
        env = S.py_env(game.id, CRACKER_BIN=b, GPUQ_DIR=b)
        r = S.run([S.PY, '-c', self.CODE, 'bad,nofile'], cwd=os.path.join(S.ROOT, 'loop'), env=env, timeout=300)
        out, err = r.stdout.decode('utf-8', 'replace'), r.stderr.decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 3, 'a FAILED gen stream must give exit 3\n%s\n%s' % (out, err))
        self.assertIn('FAILED gen streams: bad', out)
        self.assertIn('wrote no batch file', out)
        hits = os.path.join(game.work, 'gpuloop', 'hits', 'r1-gen-nofile.tsv')
        names = {x.decode() for x in S.read_hits(hits)}
        self.assertIn(self.TEXT, names, 'the text stream did not run after the broken gen-batch')
        self.assertNotIn(self.STALE, names, 'an old gen-batch file was hashed')
        with open(hits + '.genout', encoding='utf-8') as f:
            self.assertIn('GENBATCH-STDOUT-MARKER', f.read(), 'gen-batch stdout was not sent to its log file')
        self.assertNotIn('candidates', err, 'hashprobe stderr leaked past the log: %s' % err)
        probe = [l for l in out.splitlines() if 'hashprobe:' in l]
        self.assertTrue(probe, out)
        for l in probe:
            self.assertRegex(l, r'^\d\d:\d\d:\d\d   gen (bad|nofile): hashprobe: ')


    BIG = r'''import os, sys
D = os.path.dirname(os.path.abspath(__file__))

def big():
    for name, lines in (('d1', ['content/props/crate/', 'content/props/barrel/']), ('n1', ['crate_03', 'zz']),
                        ('d2', ['content/armor/set_b/']), ('n2', ['set_b_legs', 'qq'])):
        with open(os.path.join(D, name + '.txt'), 'w', encoding='utf-8', newline='\n') as fh:
            fh.write(''.join(l + '\n' for l in lines))
    print('# one: first job')
    print('namehash.exe product t.tsv one.tsv 4 %s %s' % (os.path.join(D, 'd1.txt'), os.path.join(D, 'n1.txt')))
    print('# two: second job')
    print('namehash.exe product t.tsv two.tsv 4 %s %s' % (os.path.join(D, 'd2.txt'), os.path.join(D, 'n2.txt')))

if __name__ == "__main__":
    big() if sys.argv[1] == "big" else None
'''

    def test_big_jobs_small_batch(self):
        # two small big-jobs run as one CPU batch; each keeps its source; the second run finds nothing new to run
        game = S.TempGame(KNOWN, unnamed=list(PLANTS))
        self.addCleanup(game.close)
        with open(os.path.join(game.dir, 'rules', 'bigmod.py'), 'w', encoding='utf-8', newline='\n') as f:
            f.write(self.BIG)
        b = tool_bin(self, ['hashprobe', 'namehash'])
        env = S.py_env(game.id, CRACKER_BIN=b, GPUQ_DIR=b)
        code = self.CODE.replace('"--no-big", "--no-sibling", "--no-merge", "--gen-cpu"', '"--no-gen", "--no-sibling"')
        r = S.run([S.PY, '-c', code, 'bigmod'], cwd=os.path.join(S.ROOT, 'loop'), env=env, timeout=300)
        out = r.stdout.decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, out + r.stderr.decode('utf-8', 'replace'))
        self.assertIn('small-job batch: 2 jobs', out)
        self.assertIn('on the CPU: 2 hits, 2 new', out)
        idx = S.read_index(game.index)
        self.assertEqual(idx.get(('murmur64', '%016x' % S.ref_murmur64('content/props/crate/crate_03'))),
                         'content/props/crate/crate_03')
        with open(game.index, encoding='utf-8') as f:
            src = {l.split('\t')[2]: l.rstrip('\n').split('\t')[3] for l in f if l.count('\t') >= 3}
        self.assertEqual(src.get('content/props/crate/crate_03'), 'rule: bigmod big (one)')
        self.assertEqual(src.get('content/armor/set_b/set_b_legs'), 'rule: bigmod big (two)')
        self.assertNotIn('export FAILED', out)
        with open(os.path.join(game.dir, 'names', 'murmur64.tsv'), encoding='utf-8') as f:
            self.assertIn('content/props/crate/crate_03', f.read(), 'the round did not re-export the names files')
        self.assertTrue(os.path.isfile(os.path.join(game.work, 'gpuloop', 'prev', 'bigmod__one', 'meta.json')),
                        'the job was not recorded in prev/ after the batch')
        r = S.run([S.PY, '-c', code, 'bigmod'], cwd=os.path.join(S.ROOT, 'loop'), env=env, timeout=300)
        out = r.stdout.decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, out)
        self.assertEqual(out.count('no new lines since its last complete run'), 2, out)


class GpuLoopSmallBatch(unittest.TestCase):
    """Small product jobs run as one batch (Loop.run_job(then=...) + flush_small): every hit goes back to the job
    whose product holds it, each job is recorded as done. CPU path (namehash batch) always; the GPU path (gpuq +
    gpuprod -batch, products forced onto the GPU) with STINGRAY_TEST_GPU=1, and both must give the same hits."""

    CODE = r'''
import json, os, sys, types
import gpuloop
T = os.environ['T']
def part(name, lines):
    p = os.path.join(T, name)
    gpuloop.write_part(p, lines)
    return p
jobs = [('A', [part('a1', ['content/props/crate/', 'content/props/barrel/']), part('a2', ['crate_03', 'barrel_a_normal', 'zz'])]),
        ('B', [part('b1', ['content/armor/set_b/']), part('b2', ['set_b_legs', 'foo']), part('b3', ['', '_x'])]),
        ('C', [part('c1', ['content/']), part('c2', ['nothing'])])]
a = types.SimpleNamespace(budget_min=5, targets=os.path.join(T, 'targets.tsv'), gpuprod=None, priority=False,
                          cpu_max=None, cpu_batch_max=float(sys.argv[1]), cpu_threads=2, job_min=1, slice_min=9,
                          no_merge=True)
L = gpuloop.Loop(a)
got = {}
for name, parts in jobs:
    L.run_job(name, parts, set(), 'tid', 'test: ' + name, then=lambda d, n, h, name=name: got.__setitem__(name, [d, n, h]))
assert not got, 'small jobs ran before the flush: %r' % got
assert len(L.small) == 3
L.flush_small()
st = {v['name']: [v['status'], v['batch'], v['cpu']] for v in L.state.values() if isinstance(v, dict) and 'name' in v}
print(json.dumps({'got': got, 'state': st}, sort_keys=True))
'''
    PLANTS = ['content/props/crate/crate_03', 'content/props/barrel/barrel_a_normal', 'content/armor/set_b/set_b_legs']

    def run_case(self, cpu_batch_max, tools, extra):
        game = S.TempGame(KNOWN)
        self.addCleanup(game.close)
        d = S.tempdir(self)
        S.write_targets(os.path.join(d, 'targets.tsv'), [S.ref_murmur64(n) for n in self.PLANTS] + [12345, 67890])
        b = tool_bin(self, tools)
        env = S.py_env(game.id, CRACKER_BIN=b, T=d, **extra)
        env.pop('GPULOOP_REST', None)
        r = S.run([S.PY, '-c', self.CODE, repr(cpu_batch_max)], cwd=os.path.join(S.ROOT, 'loop'), env=env, timeout=300)
        out = r.stdout.decode('utf-8', 'replace')
        self.assertEqual(r.returncode, 0, out + r.stderr.decode('utf-8', 'replace'))
        import json
        res = json.loads(out.strip().splitlines()[-1])
        self.assertEqual(res['got'], {'A': [True, 2, 2], 'B': [True, 1, 1], 'C': [True, 0, 0]}, out)
        on_cpu = cpu_batch_max > 0
        self.assertEqual(res['state'], {k: ['done', True, on_cpu] for k in 'ABC'}, out)
        self.assertIn('small-job batch: 3 jobs', out)
        self.assertIn('on the %s' % ('CPU' if on_cpu else 'GPU'), out)
        return res

    def test_cpu_batch(self):
        self.run_case(1e18, ['namehash'], {})

    def test_gpu_batch_same_hits(self):
        why = S.gpu_skip_reason()
        if why:
            self.skipTest(why)
        cpu = self.run_case(1e18, ['namehash'], {})
        gpu = self.run_case(0, ['namehash', 'gpuprod', 'gpuq'],
                            {'GPUQ_DIR': os.path.dirname(S.gpuq_path()), 'GPUPROD_CPUMAX': '0'})
        self.assertEqual(cpu['got'], gpu['got'])


if __name__ == '__main__':
    unittest.main()
