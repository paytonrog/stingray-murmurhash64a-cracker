"""Build health: every Go folder (tools/<tool>/, games/<id>/tools/<tool>/) builds and passes `go vet` (the default
analyzers, then `-unsafeptr`, which is not in the default set), packages with tests pass `go test`, and every
committed kernel.ptx is what NVRTC makes of its kernel.cu today.

Builds go to a temp folder, never to bin/. A cgo tool is skipped when gcc is missing, a module that would need a
download is skipped unless STINGRAY_TEST_NETWORK=1, the PTX check is skipped without NVRTC. Skipped with
STINGRAY_TEST_QUICK=1.
"""
import concurrent.futures
import glob
import os
import shutil
import unittest

from . import support as S


def go_cmd(args, d, cgo, timeout=600):
    r = S.run(['go'] + args, cwd=d, timeout=timeout, env=S.go_env(cgo, os.path.join(S.session_dir(), 'gotmp')))
    return r.returncode, (r.stdout + r.stderr).decode('utf-8', 'replace')


@S.skip_if_quick('the build tests')
@unittest.skipIf(not shutil.which('go'), 'go is not on PATH')
class GoBuild(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.results = {}
        out = os.path.join(S.session_dir(), 'build')
        os.makedirs(out, exist_ok=True)

        def one(item):
            name, d = item
            cgo = S.needs_cgo(d)
            res = {'cgo': cgo}
            if cgo and not S.gcc_path():
                res['skip'] = '%s needs cgo and gcc is not on PATH' % name
                return item, res
            try:
                if S.is_main_package(d):
                    ok, msg = S.go_build(d, os.path.join(out, name + '_' + str(abs(hash(d)) % 10000) + S.EXE))
                else:
                    rc, msg = go_cmd(['build', './...'], d, cgo)
                    ok = rc == 0
            except unittest.SkipTest as e:
                res['skip'] = str(e)
                return item, res
            res['build'] = (ok, msg)
            # the default analyzers, then unsafeptr on its own: `go vet` leaves unsafeptr out of its default set, and
            # naming one analyzer runs only that one, so it takes a second run
            rc, msg = go_cmd(['vet', './...'], d, cgo)
            rc2, msg2 = go_cmd(['vet', '-unsafeptr', './...'], d, cgo)
            res['vet'] = (rc == 0 and rc2 == 0, msg + msg2)
            if glob.glob(os.path.join(d, '**', '*_test.go'), recursive=True):
                rc, msg = go_cmd(['test', './...'], d, cgo)
                res['test'] = (rc == 0, msg)
            return item, res

        with concurrent.futures.ThreadPoolExecutor(4) as ex:
            for item, res in ex.map(one, S.go_module_dirs()):
                cls.results[item] = res

    def each(self, key):
        self.assertTrue(self.results, 'no Go folders found')
        for (name, d), res in sorted(self.results.items()):
            with self.subTest(tool=os.path.relpath(d, S.ROOT).replace(os.sep, '/')):
                if 'skip' in res:
                    self.skipTest(res['skip'])
                if key not in res:
                    continue
                ok, msg = res[key]
                self.assertTrue(ok, 'go %s failed:\n%s' % (key, msg[-2500:]))

    def test_build(self):
        self.each('build')

    def test_vet(self):
        self.each('vet')

    def test_go_test(self):
        self.each('test')


def git_bash():
    """Git for Windows' bash (build.sh is a Git Bash script): bash on PATH unless it is WSL's, else the one next to
    git.exe. None when neither is there."""
    b = shutil.which('bash')
    if b and 'system32' not in b.lower():
        return b
    g = shutil.which('git')
    if g:
        root = os.path.dirname(os.path.dirname(os.path.realpath(g)))       # <Git>/cmd/git.exe or <Git>/bin/git.exe
        for c in (os.path.join(root, 'bin', 'bash.exe'), os.path.join(root, 'usr', 'bin', 'bash.exe')):
            if os.path.isfile(c):
                return c
    return None


@unittest.skipIf(not git_bash(), 'Git Bash not found')
class BuildScript(unittest.TestCase):
    def test_no_cgo_skips_cgo_tools(self):
        # naming only cgo tools with --no-cgo builds nothing (bin/ is not written), so this is cheap and safe
        cgo = [os.path.basename(d) for _, d in S.go_module_dirs() if S.needs_cgo(d)]
        if not cgo:
            self.skipTest('no cgo tools')
        for args, env in ((['--no-cgo'] + cgo, None), (cgo, dict(os.environ, STINGRAY_NO_CGO='1'))):
            with self.subTest(args=args, env=bool(env)):
                r = S.run([git_bash(), os.path.join(S.ROOT, 'build.sh')] + args, cwd=S.ROOT, timeout=60, env=env)
                out = (r.stdout + r.stderr).decode('utf-8', 'replace')
                self.assertEqual(r.returncode, 0, out)
                for t in cgo:
                    self.assertIn('skipped bin/%s.exe' % t, out)
                self.assertNotIn('built ', out)


def strip_ptx(text):
    """PTX without its comment lines: the compiler's version banner is the only part that differs between NVRTC builds
    of the same source (tools/cuda/mkptx.py)."""
    return [l.rstrip() for l in text.splitlines() if l.strip() and not l.lstrip().startswith('//')]


@S.skip_if_quick('the PTX check')
class Kernels(unittest.TestCase):
    def test_committed_ptx_matches_kernel_source(self):
        kernels = sorted(glob.glob(os.path.join(S.ROOT, 'tools', '*', 'kernel.cu')))
        if not kernels:
            self.skipTest('no tools/*/kernel.cu')
        tools = [os.path.basename(os.path.dirname(k)) for k in kernels]
        outname = '_test_kernel_%d.ptx' % os.getpid()
        for t in tools:
            self.addCleanup(lambda p=os.path.join(S.ROOT, 'tools', t, outname): os.path.exists(p) and os.remove(p))
        env = S.py_env(None, MKPTX_OUT=outname)
        # NVRTC loads its builtins DLL with a plain LoadLibrary, which os.add_dll_directory (used by mkptx.py) does
        # not cover: under the bare interpreter it fails unless the NVRTC folder is on PATH. Find it as mkptx does.
        find = S.run_py(['-c', 'import sys; sys.path.insert(0, sys.argv[1]); import mkptx, os; '
                               'print(os.path.dirname(mkptx.find_nvrtc()))', os.path.join(S.ROOT, 'tools', 'cuda')])
        if find.returncode != 0:
            self.skipTest('NVRTC is not installed (see tools/cuda/mkptx.py)')
        env['PATH'] = find.stdout.decode().strip() + os.pathsep + env.get('PATH', '')
        r = S.run_py([os.path.join(S.ROOT, 'tools', 'cuda', 'mkptx.py')] + tools, timeout=600, env=env)
        err = (r.stdout + r.stderr).decode('utf-8', 'replace')
        if r.returncode != 0 and 'NVRTC not found' in err:
            self.skipTest('NVRTC is not installed (see tools/cuda/mkptx.py)')
        self.assertEqual(r.returncode, 0, err[-2000:])
        for t in tools:
            with self.subTest(tool=t):
                with open(os.path.join(S.ROOT, 'tools', t, 'kernel.ptx'), encoding='utf-8', errors='replace') as f:
                    committed = strip_ptx(f.read())
                with open(os.path.join(S.ROOT, 'tools', t, outname), encoding='utf-8', errors='replace') as f:
                    fresh = strip_ptx(f.read())
                self.assertTrue(committed == fresh, 'tools/%s/kernel.ptx is not what kernel.cu compiles to: run '
                                '`./build.sh kernels` (first difference at line %d)'
                                % (t, next((i for i, (a, b) in enumerate(zip(committed, fresh)) if a != b),
                                           min(len(committed), len(fresh)))))


if __name__ == '__main__':
    unittest.main()
